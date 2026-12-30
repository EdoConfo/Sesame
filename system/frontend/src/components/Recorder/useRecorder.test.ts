import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeMicrophone, type FakeMicrophone } from './fakeMicrophone.ts';
import { dropMicrophone } from './microphone.ts';
import { useRecorder } from './useRecorder.ts';

let fake: FakeMicrophone;

function setUp(maxDurationSeconds = 5) {
  const onRecorded = vi.fn<(clip: Blob) => void>();
  const hook = renderHook(() => useRecorder({ maxDurationSeconds, onRecorded }));
  const start = () => act(() => hook.result.current.start());
  return { ...hook, onRecorded, start };
}

beforeEach(() => {
  fake = fakeMicrophone();
});

afterEach(() => {
  cleanup();
  dropMicrophone();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('useRecorder', () => {
  it('gives the clip in the format of the browser and closes the microphone', async () => {
    const { result, onRecorded, start } = setUp();
    await start();
    expect(result.current.status).toBe('recording');
    expect(result.current.analyser).not.toBeNull();

    act(() => result.current.stop());
    expect(onRecorded.mock.calls[0]?.[0].type).toBe('audio/webm');
    expect(result.current.status).toBe('recorded');
    expect(result.current.analyser).toBeNull();
    expect(fake.openCount()).toBe(0);
    expect(fake.contexts[0]?.state).toBe('closed');
  });

  it('stops by itself at the maximum length', async () => {
    const { result, onRecorded, start } = setUp(2);
    await start();
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(Math.floor(result.current.elapsedSeconds)).toBe(1);
    expect(onRecorded).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(onRecorded).toHaveBeenCalledOnce();
    expect(result.current.reachedMaxDuration).toBe(true);
  });

  it('tells a denied microphone from a missing one', async () => {
    const { result, start } = setUp();
    fake.getUserMedia.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    await start();
    expect(result.current.status).toBe('denied');

    fake.getUserMedia.mockRejectedValueOnce(new DOMException('No device', 'NotFoundError'));
    await start();
    expect(result.current.status).toBe('unavailable');
  });

  it('reports a browser that cannot record', async () => {
    vi.stubGlobal('MediaRecorder', undefined);
    const { result, start } = setUp();
    await start();
    expect(result.current.status).toBe('unavailable');
    expect(fake.getUserMedia).not.toHaveBeenCalled();
  });

  it('releases the microphone without a clip when removed while recording', async () => {
    const { onRecorded, start, unmount } = setUp();
    await start();
    unmount();
    expect(fake.openCount()).toBe(0);
    expect(fake.contexts[0]?.state).toBe('closed');
    expect(onRecorded).not.toHaveBeenCalled();
  });
});
