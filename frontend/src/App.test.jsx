import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';
import { toast } from 'react-toastify';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

vi.mock('axios');

class FakeSocket {
  static instances = [];
  constructor(url) {
    this.url = url;
    FakeSocket.instances.push(this);
  }
  close() {}
  send(msg) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

const quip = (timestamp, text) => ({ timestamp, text, audio_url: `/audio/${timestamp}.mp3` });
const partialJob = (quips) => ({ data: { status: 'analyzing', result: { partial: { quips, ready_until: 20 } } } });
const stylesResponse = { data: { styles: ['hype', 'deadpan', 'broadcast'], default: 'hype' } };

let clock;
beforeEach(() => {
  localStorage.clear(); // a job saved by one test must not be resumed by the next
  FakeSocket.instances = [];
  vi.stubGlobal('WebSocket', FakeSocket);
  URL.createObjectURL = vi.fn(() => 'blob:local');
  URL.revokeObjectURL = vi.fn();
  clock = 0;
  vi.spyOn(Date, 'now').mockImplementation(() => (clock += 10000)); // every call is past the partial-fetch throttle
  vi.spyOn(toast, 'error').mockImplementation(() => {});
});
afterEach(() => {
  cleanup(); // unmount first: a still-mounted App must not call axios after the mocks are reset
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

describe('style dropdown', () => {
  it('lists the server styles and selects the default', async () => {
    axios.get.mockResolvedValue(stylesResponse);
    render(<App />);
    const select = screen.getByLabelText('Commentary style');
    await waitFor(() => expect(select).toHaveValue('hype'));
    expect([...select.options].map((o) => o.textContent)).toEqual(['Hype', 'Deadpan', 'Broadcast']);
  });

  it('shows the server error and keeps uploads disabled when the styles cannot load', async () => {
    axios.get.mockRejectedValue({ response: { data: { detail: 'styles are down' } } });
    const { container } = render(<App />);
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('styles are down', { position: 'top-right' }));
    expect(screen.getByLabelText('Commentary style').options).toHaveLength(0);
    expect(container.querySelector('input[type="file"]')).toBeDisabled();
  });
});

describe('upload size limit', () => {
  const pick = (container, file) => fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [file] } });

  it('rejects an oversized clip before uploading', async () => {
    axios.get.mockResolvedValue({ data: { ...stylesResponse.data, max_upload_mb: 2048 } });
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    const big = new File(['x'], 'big.mp4', { type: 'video/mp4' });
    Object.defineProperty(big, 'size', { value: 3 * 1024 ** 3 });
    pick(container, big);
    expect(toast.error).toHaveBeenCalledWith('This clip is 3 GB; the limit is 2 GB. Trim it on your phone first.', { position: 'top-right' });
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('refuses a file type the server cannot take and names the accepted ones', async () => {
    axios.get.mockResolvedValue(stylesResponse);
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    expect(container.querySelector('input[type="file"]')).toHaveAttribute('accept', '.mp4,.mov,.avi');
    pick(container, new File(['x'], 'dance.mkv', { type: 'video/x-matroska' }));
    expect(toast.error).toHaveBeenCalledWith('This file type is not supported. Choose an .mp4, .mov, .avi video.', { position: 'top-right' });
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('uploads a clip under the limit', async () => {
    axios.get.mockResolvedValue({ data: { ...stylesResponse.data, max_upload_mb: 2048 } });
    axios.post.mockResolvedValue({ data: { job_id: 'j1' } });
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    pick(container, new File(['x'], 'ok.mp4', { type: 'video/mp4' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalled());
  });
});

describe('progressive results', () => {
  const jobGets = (...responses) => {
    const queue = [...responses];
    axios.get.mockImplementation((url) => {
      if (url.endsWith('/api/styles')) return Promise.resolve(stylesResponse);
      return Promise.resolve(queue.length > 1 ? queue.shift() : queue[0]);
    });
  };
  const startJob = async () => {
    axios.get.mockResolvedValue(stylesResponse);
    axios.post.mockResolvedValue({ data: { job_id: 'j1' } });
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    const input = container.querySelector('input[type="file"]');
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(['x'], 'clip.mp4', { type: 'video/mp4' })] } });
    });
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    return FakeSocket.instances[0];
  };

  it('shows partial quips as windows finish and keeps earlier ones', async () => {
    const socket = await startJob();
    jobGets(partialJob([quip(1, 'first quip')]), partialJob([quip(1, 'first quip'), quip(9, 'second quip')]));

    await act(async () => { socket.send({ status: 'analyzing', progress: 30, message: 'window 1' }); });
    expect(await screen.findByText(/first quip/)).toBeInTheDocument();
    expect(screen.queryByText(/second quip/)).not.toBeInTheDocument();

    await act(async () => { socket.send({ status: 'analyzing', progress: 50, message: 'window 2' }); });
    expect(await screen.findByText(/second quip/)).toBeInTheDocument();
    expect(screen.getByText(/first quip/)).toBeInTheDocument();
  });

  it('shows no commentary list while the response has no partial yet', async () => {
    const socket = await startJob();
    jobGets({ data: { status: 'analyzing', result: null } });
    await act(async () => { socket.send({ status: 'analyzing', progress: 20, message: 'start' }); });
    await waitFor(() => expect(axios.get).toHaveBeenCalledWith(expect.stringContaining('/api/jobs/j1')));
    expect(screen.queryByText('Commentary')).not.toBeInTheDocument();
  });

  it('clears the partial list and shows the error when the job fails', async () => {
    const socket = await startJob();
    jobGets(partialJob([quip(1, 'first quip')]));
    await act(async () => { socket.send({ status: 'analyzing', progress: 30 }); });
    expect(await screen.findByText(/first quip/)).toBeInTheDocument();

    await act(async () => { socket.send({ status: 'error', progress: 30, message: 'The AI model is not reachable' }); });
    expect(screen.queryByText(/first quip/)).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('The AI model is not reachable');
  });

  it('does not apply a late partial response after the job has failed', async () => {
    const socket = await startJob();
    let release;
    axios.get.mockImplementation((url) => (url.endsWith('/api/styles')
      ? Promise.resolve(stylesResponse)
      : new Promise((resolve) => { release = () => resolve(partialJob([quip(1, 'late quip')])); })));
    await act(async () => { socket.send({ status: 'analyzing', progress: 30 }); });
    await act(async () => { socket.send({ status: 'error', progress: 30, message: 'boom' }); });
    await act(async () => { release(); });
    expect(screen.queryByText(/late quip/)).not.toBeInTheDocument();
  });
});

describe('resume after a page refresh', () => {
  const saved = { jobId: 'j9', fileName: 'big.mov', style: 'deadpan' };
  const serve = (jobResponse) => {
    axios.get.mockImplementation((url) => {
      if (url.endsWith('/api/styles')) return Promise.resolve(stylesResponse);
      if (url.endsWith('/labels')) return Promise.resolve({ data: { labels: [], label_options: [], qualities: [] } });
      return jobResponse;
    });
  };

  it('stores the job id, filename and style when an upload starts, and clears it on the next upload', async () => {
    axios.get.mockResolvedValue(stylesResponse);
    axios.post.mockResolvedValueOnce({ data: { job_id: 'j1' } });
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    const input = container.querySelector('input[type="file"]');
    await act(async () => { fireEvent.change(input, { target: { files: [new File(['x'], 'clip.mp4', { type: 'video/mp4' })] } }); });
    expect(JSON.parse(localStorage.getItem('maneframe.job'))).toEqual({ jobId: 'j1', fileName: 'clip.mp4', style: 'hype' });

    // the old entry stays until the server accepts the next upload
    axios.post.mockImplementationOnce(() => { expect(JSON.parse(localStorage.getItem('maneframe.job')).jobId).toBe('j1'); return Promise.resolve({ data: { job_id: 'j2' } }); });
    await act(async () => { FakeSocket.instances[0].send({ status: 'error', progress: 0, message: 'x' }); });
    await act(async () => { fireEvent.change(input, { target: { files: [new File(['x'], 'next.mp4', { type: 'video/mp4' })] } }); });
    expect(JSON.parse(localStorage.getItem('maneframe.job')).jobId).toBe('j2');
  });

  it('keeps the finished job and its commentary when the server is busy', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve({ data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } }));
    const { container } = render(<App />);
    await screen.findByText(/done quip/);
    axios.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: 'Another clip is still being processed.' } } });
    await act(async () => {
      fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(['x'], 'next.mp4', { type: 'video/mp4' })] } });
    });
    expect(toast.error).toHaveBeenCalledWith('Another clip is still being processed.', { position: 'top-right' });
    expect(screen.getByText(/done quip/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download video' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('maneframe.job'))).toEqual(saved);
  });

  const finishedResponse = { data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } };
  const uploadNext = async (container) => {
    await act(async () => {
      fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(['x'], 'next.mp4', { type: 'video/mp4' })] } });
    });
  };
  const showFinishedJob = async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve(finishedResponse));
    const view = render(<App />);
    await screen.findByText(/done quip/);
    return view;
  };

  it.each([
    ['the server answers 500', { response: { status: 500, data: { detail: 'The disk is full.' } } }, 'The disk is full.'],
    ['the connection drops', new Error('Network Error'), 'Failed to upload video.'],
  ])('keeps the finished job and its commentary when %s', async (_name, error, reason) => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { container } = await showFinishedJob();
    axios.post.mockRejectedValueOnce(error);
    await uploadNext(container);
    expect(toast.error).toHaveBeenCalledWith(reason, { position: 'top-right' });
    expect(screen.getByText(/done quip/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download video' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('maneframe.job'))).toEqual(saved);
  });

  it('shows the reason and frees the file button when an upload fails with no finished job', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    axios.get.mockResolvedValue(stylesResponse);
    axios.post.mockRejectedValueOnce({ response: { status: 500, data: { detail: 'The disk is full.' } } });
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    await uploadNext(container);
    expect(screen.getByRole('alert')).toHaveTextContent('The disk is full.');
    expect(container.querySelector('input[type="file"]')).toBeEnabled();
  });

  it('replaces a restored job when the next upload succeeds', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { container } = await showFinishedJob();
    axios.post.mockRejectedValueOnce(new Error('Network Error'));
    await uploadNext(container);
    axios.post.mockResolvedValueOnce({ data: { job_id: 'j10' } });
    await uploadNext(container);
    expect(screen.queryByText(/done quip/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Download video' })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('maneframe.job')).jobId).toBe('j10');
    expect(FakeSocket.instances[0].url).toContain('/ws/analyze/j10');
  });

  it('reconnects the WebSocket and shows partial quips for a running job', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve(partialJob([quip(1, 'resumed quip')])));
    const { container } = render(<App />);
    expect(await screen.findByText(/resumed quip/)).toBeInTheDocument();
    await waitFor(() => expect(FakeSocket.instances).toHaveLength(1));
    expect(FakeSocket.instances[0].url).toContain('/ws/analyze/j9');
    expect(container.querySelector('video').getAttribute('src')).toContain('/api/jobs/j9/video');
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('deadpan'));
  });

  it('shows the result and plays the server copy for a completed job', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve({ data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } }));
    const { container } = render(<App />);
    expect(await screen.findByText(/done quip/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download video' })).toBeInTheDocument();
    expect(container.querySelector('video').getAttribute('src')).toContain('/api/jobs/j9/video');
    expect(FakeSocket.instances).toHaveLength(0);
  });

  it('requests the export with the chosen aspect and range and names the file after them', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve({ data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } }));
    render(<App />);
    await screen.findByText(/done quip/);
    axios.post.mockResolvedValueOnce({ data: { url: '/api/jobs/j9/export.mp4?captions=1&aspect=9%3A16&start=2&end=15' } });
    const downloads = [];
    const realCreate = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tag) => {
      const el = realCreate(tag);
      if (tag === 'a') el.click = () => downloads.push({ href: el.href, name: el.download });
      return el;
    });
    fireEvent.change(screen.getByLabelText('Video size'), { target: { value: '9:16' } });
    fireEvent.change(screen.getByLabelText(/Start/), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText(/End/), { target: { value: '15' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Download video' })); });
    expect(axios.post).toHaveBeenCalledWith(expect.stringContaining('/api/jobs/j9/export'), null, { params: { captions: 1, aspect: '9:16', start: 2, end: 15 } });
    expect(downloads).toHaveLength(1);
    expect(downloads[0].href).toContain('/api/jobs/j9/export.mp4?captions=1&aspect=9%3A16&start=2&end=15');
    expect(downloads[0].name).toBe('maneframe_big_9x16_2-15s.mp4');
  });

  it('Set start and Set end read the position of the player', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.resolve({ data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } }));
    const { container } = render(<App />);
    await screen.findByText(/done quip/);
    container.querySelector('video').currentTime = 7.26;
    fireEvent.click(screen.getByRole('button', { name: 'Set start' }));
    expect(screen.getByLabelText(/Start/)).toHaveValue(7.3);
  });

  it('clears the saved job and shows a notice when the server answers 404', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.reject({ response: { status: 404 } }));
    const { container } = render(<App />);
    expect(await screen.findByRole('status')).toHaveTextContent(/no longer on the server/);
    expect(localStorage.getItem('maneframe.job')).toBeNull();
    expect(container.querySelector('video')).toBeNull();
    expect(FakeSocket.instances).toHaveLength(0);
  });

  it('keeps the saved job when the server is unreachable', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify(saved));
    serve(Promise.reject(new Error('network')));
    render(<App />);
    await waitFor(() => expect(axios.get).toHaveBeenCalledWith(expect.stringContaining('/api/jobs/j9')));
    expect(localStorage.getItem('maneframe.job')).not.toBeNull();
  });
});

describe('cancel a running job', () => {
  const button = () => screen.queryByRole('button', { name: 'Cancel' });
  const fileInput = (container) => container.querySelector('input[type="file"]');
  const pick = async (container, name = 'clip.mp4') => {
    await act(async () => {
      fireEvent.change(fileInput(container), { target: { files: [new File(['x'], name, { type: 'video/mp4' })] } });
    });
  };
  const finished = { data: { status: 'completed', progress: 100, result: { quips: [quip(2, 'done quip')], total_windows: 3, skipped: [] } } };
  const open = async () => {
    axios.get.mockImplementation((url) => {
      if (url.endsWith('/api/styles')) return Promise.resolve(stylesResponse);
      if (url.endsWith('/labels')) return Promise.resolve({ data: { labels: [], label_options: [], qualities: [] } });
      return Promise.resolve(finished);
    });
    const view = render(<App />);
    await waitFor(() => expect(screen.getByLabelText('Commentary style')).toHaveValue('hype'));
    return view;
  };
  const startJob = async () => {
    const view = await open();
    axios.post.mockResolvedValueOnce({ data: { job_id: 'j1' } });
    await pick(view.container);
    return view;
  };
  const clickCancel = async () => { await act(async () => { fireEvent.click(button()); }); };
  const answer = (yes) => vi.stubGlobal('confirm', vi.fn(() => yes));

  it('shows no button before the server accepts the clip', async () => {
    const { container } = await open();
    let accept;
    axios.post.mockImplementationOnce(() => new Promise((resolve) => { accept = () => resolve({ data: { job_id: 'j1' } }); }));
    await pick(container);
    expect(button()).not.toBeInTheDocument();
    await act(async () => { accept(); });
    expect(button()).toBeInTheDocument();
  });

  it('shows no button while a new upload is sent after a finished job', async () => {
    const { container } = await startJob();
    await act(async () => { FakeSocket.instances[0].send({ status: 'completed', progress: 100 }); });
    expect(button()).not.toBeInTheDocument();
    axios.post.mockImplementationOnce(() => new Promise(() => {}));
    await pick(container, 'next.mp4');
    expect(screen.getByText('Uploading')).toBeInTheDocument();
    expect(button()).not.toBeInTheDocument();
  });

  it('cancels after a yes, forgets the job and frees the file button', async () => {
    const { container } = await startJob();
    answer(true);
    let release;
    axios.post.mockImplementationOnce(() => new Promise((resolve) => { release = () => resolve({ data: { status: 'error' } }); }));
    await clickCancel();
    expect(window.confirm).toHaveBeenCalledWith('Stop working on this clip? The commentary so far will be deleted.');
    expect(screen.getByRole('button', { name: 'Cancelling…' })).toBeDisabled();
    await act(async () => { release(); });
    expect(axios.post).toHaveBeenLastCalledWith(expect.stringMatching(/\/api\/jobs\/j1\/cancel$/));
    expect(localStorage.getItem('maneframe.job')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Cancelled. You can choose another clip.');
    expect(fileInput(container)).toBeEnabled();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:local');
    expect(container.querySelector('video')).toBeNull();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('posts nothing after a no', async () => {
    await startJob();
    answer(false);
    await clickCancel();
    expect(axios.post).toHaveBeenCalledTimes(1); // the upload
    expect(button()).toBeEnabled();
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('shows why a cancel was refused, reconnects and shows the result', async () => {
    await startJob();
    answer(true);
    axios.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: 'This clip is already finished.' } } });
    await clickCancel();
    expect(toast.error).toHaveBeenCalledWith('This clip is already finished.', { position: 'top-right' });
    expect(FakeSocket.instances).toHaveLength(2);
    expect(FakeSocket.instances[1].url).toContain('/ws/analyze/j1');
    await act(async () => { FakeSocket.instances[1].send({ status: 'completed', progress: 100 }); });
    expect(await screen.findByText(/done quip/)).toBeInTheDocument();
    expect(button()).not.toBeInTheDocument();
  });

  it('cancels a job resumed after a refresh', async () => {
    localStorage.setItem('maneframe.job', JSON.stringify({ jobId: 'j9', fileName: 'big.mov', style: 'hype' }));
    axios.get.mockImplementation((url) => Promise.resolve(url.endsWith('/api/styles') ? stylesResponse : partialJob([quip(1, 'resumed quip')])));
    const { container } = render(<App />);
    await screen.findByText(/resumed quip/);
    answer(true);
    axios.post.mockResolvedValueOnce({ data: { status: 'error' } });
    await clickCancel();
    expect(axios.post).toHaveBeenCalledWith(expect.stringMatching(/\/api\/jobs\/j9\/cancel$/));
    expect(screen.queryByText(/resumed quip/)).not.toBeInTheDocument();
    expect(localStorage.getItem('maneframe.job')).toBeNull();
    expect(fileInput(container)).toBeEnabled();
  });
});
