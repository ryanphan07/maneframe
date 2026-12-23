"""The online voice service stops answering: the breaker in tts.py (fake client, fake clock, no real waits)."""
import asyncio
import logging
from unittest.mock import MagicMock

import aiohttp
import pytest
from edge_tts.exceptions import NoAudioReceived, WebSocketError

from app.config import settings
from app.services import commentary as commentary_module
from app.services import llm as llm_module
from app.services import tts as tts_module
from app.services import video_processor as vp

BIG = b"\xff\xfb\x90\x00" * 100


class FakeClock:
    """Stands in for the `time` module inside tts.py."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class FakeService:
    """Each call takes the next entry of `script`, then `default`: "ok", "hang" or an exception to raise.
    "hang" raises the timeout at once, which is what asyncio.wait_for gives after waiting."""

    def __init__(self):
        self.calls = []
        self.script = []
        self.default = "hang"

    def __call__(self, text, voice, rate=None):
        service = self

        class Client:
            async def save(self, path):
                service.calls.append(text)
                behavior = service.script.pop(0) if service.script else service.default
                await asyncio.sleep(0)  # let parallel lines run while this call is open
                if behavior == "hang":
                    raise asyncio.TimeoutError()
                if behavior != "ok":
                    raise behavior
                with open(path, "wb") as f:
                    f.write(BIG)

        return Client()


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(tts_module, "time", fake)
    return fake


@pytest.fixture
def service(monkeypatch):
    fake = FakeService()
    monkeypatch.setattr(settings, "TTS_ENABLED", True)
    monkeypatch.setattr(settings, "TTS_RETRIES", 1)
    monkeypatch.setattr(settings, "TTS_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(tts_module, "Communicate", fake)
    monkeypatch.setattr(tts_module, "measure_duration", lambda p: 1.5)
    return fake


async def line(i, job="job1"):
    return await tts_module.generate_audio_clip({"timestamp": float(i), "text": f"line {i}"}, video_id=job)


async def open_breaker(service):
    assert await line(0) is None and await line(1) is None
    assert len(service.calls) == 4
    service.calls.clear()


@pytest.mark.anyio
async def test_hanging_service_gets_four_calls_for_twenty_lines(clock, service, caplog):
    with caplog.at_level(logging.INFO, logger="maneframe.tts"):
        out = [await line(i) for i in range(20)]
    assert out == [None] * 20
    assert len(service.calls) == 4
    assert caplog.text.count("could not be reached for 2 lines") == 1
    assert caplog.text.count("TTS failed for") == 2  # skipped lines are not logged one by one


@pytest.mark.anyio
async def test_a_second_job_does_not_wait_again(clock, service):
    await open_breaker(service)
    assert await line(2, job="job2") is None
    assert service.calls == []


@pytest.mark.anyio
async def test_a_skipped_line_creates_no_files(clock, service, tmp_path, monkeypatch):
    await open_breaker(service)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    assert await line(2) is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.anyio
async def test_successful_trial_restores_normal_service(clock, service, caplog):
    await open_breaker(service)
    clock.now += tts_module.BREAKER_PAUSE_SECONDS - 0.1
    assert await line(2) is None and service.calls == []
    clock.now += 0.1
    service.default = "ok"
    with caplog.at_level(logging.INFO, logger="maneframe.tts"):
        assert await line(3) and await line(4)
    assert len(service.calls) == 2
    assert caplog.text.count("answers again") == 1
    service.script = ["hang"]  # normal again: the retry is back
    assert await line(5) and len(service.calls) == 4


@pytest.mark.anyio
async def test_failed_trial_is_one_call_and_starts_a_new_pause(clock, service):
    await open_breaker(service)
    clock.now += tts_module.BREAKER_PAUSE_SECONDS
    assert await line(2) is None
    assert len(service.calls) == 1  # no retry
    clock.now += tts_module.BREAKER_PAUSE_SECONDS - 0.1
    assert await line(3) is None and len(service.calls) == 1
    clock.now += 0.1
    assert await line(4) is None and len(service.calls) == 2


@pytest.mark.anyio
async def test_the_new_pause_starts_when_the_trial_fails(clock, service, monkeypatch):
    await open_breaker(service)
    clock.now += tts_module.BREAKER_PAUSE_SECONDS

    def slow_timeout(text, voice, rate=None):
        class Client:
            async def save(self, path):
                clock.now += 30
                raise asyncio.TimeoutError()

        return Client()

    monkeypatch.setattr(tts_module, "Communicate", slow_timeout)
    assert await line(2) is None
    assert tts_module._breaker.paused_until == clock.now + tts_module.BREAKER_PAUSE_SECONDS


@pytest.mark.anyio
async def test_success_between_two_failures_resets_the_count(clock, service):
    service.script = ["hang", "hang", "ok", "hang", "hang", "ok"]
    out = [await line(i) for i in range(4)]
    assert [bool(o) for o in out] == [False, True, False, True]
    assert len(service.calls) == 6


ANSWERS = [
    aiohttp.ClientResponseError(MagicMock(), (), status=403),
    aiohttp.ClientResponseError(MagicMock(), (), status=503),
    NoAudioReceived("No audio was received."),
]


@pytest.mark.anyio
@pytest.mark.parametrize("answer", ANSWERS, ids=["403", "503", "no-audio"])
async def test_answers_never_open_the_breaker(clock, service, answer):
    service.default = answer
    for i in range(5):
        assert await line(i) is None
    service.default = "ok"
    assert await line(5)


@pytest.mark.anyio
async def test_an_answer_resets_the_count_and_closes_after_a_trial(clock, service):
    forbidden = ANSWERS[0]
    service.script = ["hang", "hang", forbidden, "hang", "hang"]
    for i in range(3):
        await line(i)
    assert len(service.calls) == 5
    await line(3)  # second failed line in a row: opens
    clock.now += tts_module.BREAKER_PAUSE_SECONDS
    service.script = [forbidden]
    await line(4)
    service.default = "ok"
    assert await line(5)


@pytest.mark.anyio
@pytest.mark.parametrize("error", [
    ConnectionResetError("reset"),
    aiohttp.ClientConnectionError("cannot connect"),
    aiohttp.ServerDisconnectedError(),
    aiohttp.ServerTimeoutError(),
    WebSocketError("socket error"),
], ids=lambda e: type(e).__name__)
async def test_connection_errors_open_the_breaker(clock, service, error):
    service.default = error
    for i in range(5):
        assert await line(i) is None
    assert len(service.calls) == 4


@pytest.mark.anyio
async def test_only_one_trial_runs_for_parallel_lines(clock, service):
    await open_breaker(service)
    clock.now += tts_module.BREAKER_PAUSE_SECONDS
    service.default = "ok"
    out = await asyncio.gather(*(line(i) for i in range(2, 7)))
    assert len(service.calls) == 1
    assert sum(o is not None for o in out) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("engine", ["piper", "kokoro"])
async def test_offline_engines_never_touch_the_breaker(clock, service, monkeypatch, engine):
    await open_breaker(service)
    state = (tts_module._breaker.failed_lines, tts_module._breaker.paused_until)

    async def offline(text, path):
        if text == "line 3":
            raise asyncio.TimeoutError()
        with open(path, "wb") as f:
            f.write(BIG)

    monkeypatch.setattr(settings, "TTS_ENGINE", engine)
    monkeypatch.setattr(tts_module, f"{engine}_available", lambda: True)
    monkeypatch.setattr(tts_module, "_synthesize", offline)
    assert await line(2)
    assert await line(3) is None and await line(4)
    assert (tts_module._breaker.failed_lines, tts_module._breaker.paused_until) == state


@pytest.mark.anyio
async def test_job_completes_as_text_when_the_service_hangs(clock, service, monkeypatch):
    monkeypatch.setattr(settings, "TTS_START_STAGGER_SECONDS", 0)
    monkeypatch.setattr(settings, "TTS_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "MIN_QUIP_GAP_SEC", 2.5)
    monkeypatch.setattr(settings, "WINDOW_SECONDS", 8.0)
    monkeypatch.setattr(vp, "get_video_duration", lambda p: 80.0)
    monkeypatch.setattr(vp, "compute_crop_box", lambda p, d: None)
    monkeypatch.setattr(vp, "sample_window_frames", lambda p, s, e, n, w, box=None: [{"timestamp": s, "image_data": "abc"}])

    async def analyze(frames, start, end, previous=None, label="", **_):
        return llm_module.WindowResult([{"timestamp": start + 1.0, "text": f"first {start}"},
                                        {"timestamp": start + 5.0, "text": f"second {start}"}])

    monkeypatch.setattr(llm_module, "analyze_window", analyze)
    result = await commentary_module.process_video_commentary("v.mp4")
    assert len(result.quips) == 20
    assert all(q.text and q.audio_url is None for q in result.quips)
    assert result.audio_available is False
    assert len(service.calls) == 4
