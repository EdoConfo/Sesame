import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { Recorder } from './index.ts';

/** Stands in for the browser MediaRecorder: emits one chunk of fake data when stopped. */
class FakeMediaRecorder extends EventTarget {
  static instances: FakeMediaRecorder[] = [];
  readonly mimeType = 'audio/webm';
  state: RecordingState = 'inactive';

  constructor(readonly stream: MediaStream) {
    super();
    FakeMediaRecorder.instances.push(this);
  }

  start(): void {
    this.state = 'recording';
  }

  stop(): void {
    this.state = 'inactive';
    const event = new Event('dataavailable') as BlobEvent;
    Object.defineProperty(event, 'data', { value: new Blob(['clip'], { type: this.mimeType }) });
    this.dispatchEvent(event);
    this.dispatchEvent(new Event('stop'));
  }
}

/** Stands in for the Web Audio context: an analyser returning a silent spectrum. */
class FakeAudioContext {
  static instances: FakeAudioContext[] = [];
  readonly sampleRate = 48000;
  closed = false;

  constructor() {
    FakeAudioContext.instances.push(this);
  }

  createAnalyser() {
    return {
      fftSize: 2048,
      frequencyBinCount: 1024,
      minDecibels: -100,
      maxDecibels: -30,
      context: this,
      getFloatFrequencyData: (array: Float32Array) => array.fill(-100),
    };
  }

  createMediaStreamSource() {
    return { connect: vi.fn() };
  }

  close(): Promise<void> {
    this.closed = true;
    return Promise.resolve();
  }
}

const stopTrack = vi.fn();
const getUserMedia = vi.fn<(constraints: MediaStreamConstraints) => Promise<MediaStream>>();

function fakeStream(): MediaStream {
  return { getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream;
}

function renderRecorder(maxDurationSeconds = 5) {
  const onRecorded = vi.fn<(clip: Blob) => void>();
  const onDiscarded = vi.fn<() => void>();
  const view = render(
    <I18nProvider>
      <Recorder
        maxDurationSeconds={maxDurationSeconds}
        onRecorded={onRecorded}
        onDiscarded={onDiscarded}
      />
    </I18nProvider>,
  );
  return { onRecorded, onDiscarded, view };
}

async function click(name: string) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }));
  });
}

beforeEach(() => {
  window.localStorage.clear();
  FakeMediaRecorder.instances = [];
  FakeAudioContext.instances = [];
  getUserMedia.mockReset().mockResolvedValue(fakeStream());
  stopTrack.mockReset();
  vi.stubGlobal('MediaRecorder', FakeMediaRecorder);
  vi.stubGlobal('AudioContext', FakeAudioContext);
  vi.stubGlobal(
    'requestAnimationFrame',
    vi.fn(() => 1),
  );
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  Object.defineProperty(navigator, 'mediaDevices', {
    value: { getUserMedia },
    configurable: true,
  });
  // The test environment has no canvas: give the spectrogram a context that records nothing.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (
    this: HTMLCanvasElement,
  ) {
    return {
      canvas: this,
      clearRect: vi.fn(),
      drawImage: vi.fn(),
      fillRect: vi.fn(),
      fillStyle: '',
    } as unknown as CanvasRenderingContext2D;
  } as unknown as HTMLCanvasElement['getContext']);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Recorder', () => {
  it('asks for a mono microphone with every browser filter disabled', async () => {
    renderRecorder();
    await click(enMessages['recorder.start']);

    expect(getUserMedia).toHaveBeenCalledWith({
      audio: {
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
  });

  it('records a clip and gives it to the parent as a Blob', async () => {
    const { onRecorded } = renderRecorder();
    await click(enMessages['recorder.start']);
    expect(FakeMediaRecorder.instances[0]?.state).toBe('recording');
    expect(screen.getByRole('img', { name: enMessages['recorder.spectrogram'] })).toBeDefined();

    await click(enMessages['recorder.stop']);

    expect(onRecorded).toHaveBeenCalledOnce();
    const clip = onRecorded.mock.calls[0]?.[0];
    expect(clip).toBeInstanceOf(Blob);
    expect(clip?.type).toBe('audio/webm');
    expect(screen.getByText(enMessages['recorder.recorded'])).toBeDefined();
    expect(stopTrack).toHaveBeenCalled();
    expect(FakeAudioContext.instances[0]?.closed).toBe(true);
  });

  it('draws the live spectrogram while recording', async () => {
    renderRecorder();
    await click(enMessages['recorder.start']);
    expect(requestAnimationFrame).toHaveBeenCalled();
  });

  it('stops by itself at the maximum length and says so', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] });
    const { onRecorded } = renderRecorder(2);
    await click(enMessages['recorder.start']);
    expect(screen.getByText('Recording: 0 of 2 seconds')).toBeDefined();

    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(screen.getByText('Recording: 1 of 2 seconds')).toBeDefined();
    expect(onRecorded).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(onRecorded).toHaveBeenCalledOnce();
    expect(screen.getByText(enMessages['recorder.maxLengthReached'])).toBeDefined();
  });

  it('discards the clip and records again on retry', async () => {
    const { onRecorded, onDiscarded } = renderRecorder();
    await click(enMessages['recorder.start']);
    await click(enMessages['recorder.stop']);
    await click(enMessages['recorder.retry']);

    expect(onDiscarded).toHaveBeenCalledOnce();
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    expect(FakeMediaRecorder.instances[1]?.state).toBe('recording');
    await click(enMessages['recorder.stop']);
    expect(onRecorded).toHaveBeenCalledTimes(2);
  });

  it('shows a clear message when the microphone is denied', async () => {
    getUserMedia.mockRejectedValue(new DOMException('Denied', 'NotAllowedError'));
    const { onRecorded } = renderRecorder();
    await click(enMessages['recorder.start']);

    expect(screen.getByRole('alert').textContent).toBe(enMessages['recorder.permissionDenied']);
    expect(screen.getByRole('button', { name: enMessages['recorder.start'] })).toBeDefined();
    expect(onRecorded).not.toHaveBeenCalled();
  });

  it('shows the permission request while the browser asks', async () => {
    getUserMedia.mockReturnValue(new Promise(() => undefined));
    renderRecorder();
    await click(enMessages['recorder.start']);

    expect(screen.getByText(enMessages['recorder.permissionRequest'])).toBeDefined();
  });

  it('reports a missing microphone', async () => {
    getUserMedia.mockRejectedValue(new DOMException('No device', 'NotFoundError'));
    renderRecorder();
    await click(enMessages['recorder.start']);

    expect(screen.getByRole('alert').textContent).toBe(enMessages['recorder.unavailable']);
  });

  it('reports a browser without MediaRecorder', async () => {
    vi.stubGlobal('MediaRecorder', undefined);
    renderRecorder();
    await click(enMessages['recorder.start']);

    expect(getUserMedia).not.toHaveBeenCalled();
    expect(screen.getByRole('alert').textContent).toBe(enMessages['recorder.unavailable']);
  });

  it('releases the microphone without a clip when removed while recording', async () => {
    const { onRecorded, view } = renderRecorder();
    await click(enMessages['recorder.start']);
    view.unmount();

    expect(stopTrack).toHaveBeenCalled();
    expect(FakeAudioContext.instances[0]?.closed).toBe(true);
    expect(onRecorded).not.toHaveBeenCalled();
  });

  it('shows its texts in Italian', async () => {
    window.localStorage.setItem('sesame.language', 'it');
    renderRecorder();
    expect(screen.getByRole('button', { name: 'Inizia a registrare' })).toBeDefined();
  });
});
