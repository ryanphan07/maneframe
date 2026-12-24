"""An upload that does not fit on the disk is a 507 that says so. Free space and volume ids are faked."""
import errno
import os
import shutil
import tempfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.config import settings
from app.main import app
from app.services.jobs import job_store

GIB = 1024 ** 3
BODY = 100 * 1024 * 1024  # the declared size of a faked upload
MULTIPART = "multipart/form-data; boundary=b"


@pytest.fixture
def videos():
    return main_module.VIDEO_DIR  # the per-test folder set by conftest's isolated_data_dirs


@pytest.fixture
def ran(monkeypatch):
    calls = []
    monkeypatch.setattr(main_module, "run_pipeline", lambda *a, **k: calls.append(1))
    return calls


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def disk(monkeypatch, tmp_path):
    """Fake the temp folder's and the video folder's volumes. `free` is keyed by "temp" and "videos"."""
    state = SimpleNamespace(same_volume=True, free={"temp": 100 * GIB, "videos": 100 * GIB})
    temp_dir = str(tmp_path / "systemp")
    os.makedirs(temp_dir)

    def which(folder):
        return "temp" if folder == temp_dir else "videos"

    monkeypatch.setattr(tempfile, "gettempdir", lambda: temp_dir)
    monkeypatch.setattr(main_module, "_volume_id", lambda folder: 1 if state.same_volume or which(folder) == "videos" else 2, raising=False)
    monkeypatch.setattr(main_module, "_drive_name", lambda folder: " on drive T:" if which(folder) == "temp" else " on drive V:", raising=False)
    monkeypatch.setattr(
        main_module.shutil, "disk_usage",
        lambda folder: SimpleNamespace(free=state.free["videos" if state.same_volume else which(folder)]),
    )
    return state


def declare(client, size=BODY):
    return client.post("/api/upload", content=b"x" * 10, headers={"content-length": str(size), "content-type": MULTIPART})


def upload(client, data=b"x" * 2048):
    return client.post("/api/upload", files={"file": ("clip.avi", data, "video/x-msvideo")})


def assert_nothing_kept(videos, ran):
    assert os.listdir(videos) == [] and not ran and not job_store._jobs


def assert_no_paths(detail, videos, tmp_path):
    assert "\\" not in detail and "/" not in detail
    assert videos not in detail and str(tmp_path) not in detail


def test_room_for_one_copy_but_not_two_on_one_volume_is_refused(client, disk, videos, ran, tmp_path):
    disk.free["videos"] = BODY + BODY // 2
    resp = declare(client)
    assert resp.status_code == 507
    assert resp.json()["detail"] == (
        "This clip needs 0.2 GB free on drive V: and 0.1 GB is free. Free up some space and try again."
    )
    assert_nothing_kept(videos, ran)
    assert_no_paths(resp.json()["detail"], videos, tmp_path)


def test_the_message_rounds_the_need_up_and_the_free_space_down(client, disk, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 2048)
    disk.free["videos"] = int(1.29 * GIB)
    resp = declare(client, int(1.5 * GIB))
    assert resp.status_code == 507
    assert "needs 3.0 GB free" in resp.json()["detail"] and "1.2 GB is free" in resp.json()["detail"]


def test_two_volumes_with_room_for_one_copy_each_are_accepted(client, disk, ran):
    disk.same_volume = False
    disk.free = {"temp": 3000, "videos": 3000}  # one copy of the small upload below, not two
    resp = upload(client)
    assert resp.status_code == 200 and ran


@pytest.mark.parametrize("short, drive", [("temp", "T:"), ("videos", "V:")])
def test_the_short_volume_of_two_is_named(client, disk, videos, ran, tmp_path, short, drive):
    disk.same_volume = False
    disk.free[short] = BODY - 1
    resp = declare(client)
    assert resp.status_code == 507
    assert f"on drive {drive}" in resp.json()["detail"]
    assert_nothing_kept(videos, ran)
    assert_no_paths(resp.json()["detail"], videos, tmp_path)


def test_space_freed_by_the_purge_lets_the_upload_through(client, disk, ran, monkeypatch):
    disk.free["videos"] = 0
    purges = []

    def purge():
        purges.append(1)
        disk.free["videos"] = 100 * GIB
        return 1

    monkeypatch.setattr(main_module, "purge_expired_jobs", purge)
    resp = upload(client)
    assert resp.status_code == 200 and ran and purges


def test_free_space_that_cannot_be_read_does_not_block(client, disk, ran, monkeypatch):
    def broken(folder):
        raise OSError("no such drive")

    monkeypatch.setattr(main_module.shutil, "disk_usage", broken)
    resp = upload(client)
    assert resp.status_code == 200 and ran


def fill_disk_while_saving(error):
    def copy(source, target, *args):
        target.write(source.read(16))
        raise OSError(error, os.strerror(error), target.name)

    return copy


def test_disk_filling_up_while_saving_is_507_and_leaves_nothing(client, videos, ran, tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(main_module.shutil, "copyfileobj", fill_disk_while_saving(errno.ENOSPC))
        resp = upload(client)
    assert resp.status_code == 507
    assert resp.json()["detail"] == (
        "The disk filled up while the clip was being saved. Free up some space and try again."
    )
    assert_nothing_kept(videos, ran)
    assert_no_paths(resp.json()["detail"], videos, tmp_path)

    assert upload(client).status_code == 200 and ran


def test_another_save_error_is_still_a_500(videos, ran, monkeypatch):
    monkeypatch.setattr(main_module.shutil, "copyfileobj", fill_disk_while_saving(errno.EACCES))
    with TestClient(app, raise_server_exceptions=False) as c:
        resp = upload(c)
    assert resp.status_code == 500
    assert resp.json()["detail"] == "Internal server error"
    assert_nothing_kept(videos, ran)


def test_an_upload_over_the_limit_is_still_413(client, disk, videos, ran, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    disk.free["videos"] = 0
    resp = declare(client, 5 * 1024 * 1024)
    assert resp.status_code == 413
    assert_nothing_kept(videos, ran)


@pytest.mark.parametrize("folder, expected", [
    ("C:\\Users\\someone\\uploads", " on drive C:"),
    ("\\\\server\\share\\uploads", ""),
])
def test_only_a_drive_letter_is_named(folder, expected, monkeypatch):
    monkeypatch.setattr(main_module.os.path, "abspath", lambda p: p)
    assert main_module._drive_name(folder) == expected
