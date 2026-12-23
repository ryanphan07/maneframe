import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import VideoPlayer from './VideoPlayer';

const API = 'http://api.test';
const LOCAL = 'blob:local-file';

const player = (props = {}) => (
  <VideoPlayer videoUrl={LOCAL} jobId="j1" apiBase={API} commentaryQuips={[]} processingStatus="analyzing" {...props} />
);
const videoOf = (container) => container.querySelector('video');
const setVideo = (video, values) => {
  Object.entries(values).forEach(([key, value]) => Object.defineProperty(video, key, { value, configurable: true, writable: true }));
};

describe('playback fallback to the server copy', () => {
  it('keeps the local file when it decodes', () => {
    const { container } = render(player());
    const video = videoOf(container);
    setVideo(video, { videoWidth: 640 });
    fireEvent.loadedMetadata(video);
    expect(video).toHaveAttribute('src', LOCAL);
  });

  it('switches to the server URL on a video error', () => {
    const { container } = render(player());
    fireEvent.error(videoOf(container));
    expect(videoOf(container)).toHaveAttribute('src', `${API}/api/jobs/j1/video`);
  });

  it('switches to the server URL when the video has no decodable frames (videoWidth 0)', () => {
    const { container } = render(player());
    const video = videoOf(container);
    setVideo(video, { videoWidth: 0 });
    fireEvent.loadedMetadata(video);
    expect(video).toHaveAttribute('src', `${API}/api/jobs/j1/video`);
  });

  it('waits for the conversion (no src, notice shown) until the server copy exists', () => {
    const { container, rerender } = render(player({ processingStatus: 'extracting' }));
    fireEvent.error(videoOf(container));
    expect(videoOf(container)).not.toHaveAttribute('src');
    expect(screen.getByRole('status')).toHaveTextContent(/Converting it for playback/);
    rerender(player({ processingStatus: 'analyzing' }));
    expect(videoOf(container)).toHaveAttribute('src', `${API}/api/jobs/j1/video`);
  });

  it('reports a failure when the server copy cannot be played either', () => {
    const { container } = render(player());
    fireEvent.error(videoOf(container));
    fireEvent.error(videoOf(container));
    expect(screen.getByRole('alert')).toHaveTextContent(/could not be played/);
  });
});

describe('commentary playback while the list grows', () => {
  let clips;
  beforeEach(() => {
    clips = [];
    vi.stubGlobal('Audio', class {
      constructor(url) {
        this.url = url;
        this.volume = 1; // a new Audio element starts at full volume, not muted
        this.muted = false;
        clips.push(this);
      }
      play() { return Promise.resolve(); }
      pause() {}
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  const quip = (timestamp, text) => ({ timestamp, text, audio_url: `/audio/${timestamp}.mp3` });
  const tick = (video, time) => {
    setVideo(video, { currentTime: time });
    act(() => { fireEvent.timeUpdate(video); });
  };

  it('shows the partial list and the ready-until notice', () => {
    render(player({ commentaryQuips: [quip(1, 'first')], readyUntil: 65 }));
    expect(screen.getByText('first')).toBeInTheDocument();
    expect(screen.getByText(/Commentary ready up to 1:05/)).toBeInTheDocument();
  });

  it('lists a dropped quip as skipped, with the reason, and never plays it', () => {
    const dropped = [{ timestamp: 2, text: 'too crowded', reason: 'It would have talked over the line before it.' }];
    const { container } = render(player({ commentaryQuips: [quip(1, 'first'), quip(6, 'third')], dropped, processingStatus: 'completed', jobId: null }));
    const rows = [...container.querySelectorAll('.commentary-display > div')].map((row) => row.textContent);
    expect(rows[1]).toBe('2s: too crowded Skipped: It would have talked over the line before it.');
    expect(rows).toHaveLength(3);
    const video = videoOf(container);
    setVideo(video, { paused: false, volume: 1 });
    tick(video, 2.5);
    expect(clips.map((c) => c.url)).toEqual(['/audio/1.mp3']);
  });

  it.each([
    ['keeps the volume the listener chose while a clip was ducking', [0.8], 0.8],
    ['keeps it when the listener ends on the ducked level', [0.8, 0.3], 0.3],
    ['restores the earlier volume when the listener changed nothing', [], 1],
  ])('%s', (_name, changes, expected) => {
    const { container } = render(player({ commentaryQuips: [quip(1, 'first')] }));
    const video = videoOf(container);
    setVideo(video, { paused: false, volume: 1 });
    tick(video, 1.5);
    fireEvent.volumeChange(video); // the event for the ducking itself
    expect(video.volume).toBe(0.3);
    changes.forEach((volume) => {
      setVideo(video, { volume });
      fireEvent.volumeChange(video);
    });
    act(() => { clips[0].onended(); });
    expect(video.volume).toBe(expected);
  });

  const startLine = (values, quips = [quip(1, 'first')]) => {
    const { container } = render(player({ commentaryQuips: quips }));
    const video = videoOf(container);
    setVideo(video, { paused: false, volume: 1, muted: false, ...values });
    tick(video, 1.5);
    fireEvent.volumeChange(video); // the event for the ducking itself
    return video;
  };
  const change = (video, values) => {
    setVideo(video, values);
    fireEvent.volumeChange(video);
  };

  it('never raises a quiet video, and plays the line at the same level', () => {
    const video = startLine({ volume: 0.1 });
    expect(video.volume).toBe(0.1);
    expect(clips[0].volume).toBe(0.1);
    act(() => { clips[0].onended(); });
    expect(video.volume).toBe(0.1);
  });

  it('lowers a full-volume video and plays the line at full volume', () => {
    const video = startLine({ volume: 1 });
    expect(video.volume).toBe(0.3);
    expect(clips[0].volume).toBe(1);
    expect(clips[0].muted).toBe(false);
  });

  it('mutes and unmutes the line that is playing', () => {
    const video = startLine({});
    change(video, { muted: true });
    expect(clips[0].muted).toBe(true);
    change(video, { muted: false });
    expect(clips[0].muted).toBe(false);
    expect(clips[0].volume).toBe(1);
    act(() => { clips[0].onended(); });
    expect(video.volume).toBe(1);
  });

  it('starts a line muted when the video is already muted', () => {
    startLine({ muted: true });
    expect(clips[0].muted).toBe(true);
  });

  it('applies a slider change to the playing line and keeps it afterwards', () => {
    const video = startLine({});
    change(video, { volume: 0.6 });
    expect(clips[0].volume).toBe(0.6);
    act(() => { clips[0].onended(); });
    expect(video.volume).toBe(0.6);
  });

  it('does not lower the video twice or lose the level across two lines in a row', () => {
    const video = startLine({ volume: 0.8 }, [quip(1, 'first'), quip(1.2, 'second')]);
    act(() => { clips[0].onended(); });
    fireEvent.volumeChange(video);
    expect(video.volume).toBe(0.3);
    expect(clips[1].volume).toBe(0.8);
    act(() => { clips[1].onended(); });
    expect(video.volume).toBe(0.8);
  });

  it('plays a quip once and never replays it after the list refreshes', () => {
    const a = quip(1, 'first');
    const { container, rerender } = render(player({ commentaryQuips: [a], readyUntil: 4 }));
    const video = videoOf(container);
    setVideo(video, { paused: false, volume: 1 });

    tick(video, 1.5);
    expect(clips.map((c) => c.url)).toEqual(['/audio/1.mp3']);
    act(() => { clips[0].onended(); });

    rerender(player({ commentaryQuips: [a, quip(3, 'second')], readyUntil: 8 }));
    tick(video, 3.5);
    expect(clips.map((c) => c.url)).toEqual(['/audio/1.mp3', '/audio/3.mp3']); // the new quip plays, the old one does not repeat
    act(() => { clips[1].onended(); });

    rerender(player({ commentaryQuips: [a, quip(3, 'second'), quip(6, 'third')], readyUntil: 12 }));
    tick(video, 3.6);
    expect(clips).toHaveLength(2);
  });
});
