import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeMicrophone, setPageHidden, type FakeMicrophone } from '../Recorder/fakeMicrophone.ts';
import { dropMicrophone } from '../Recorder/microphone.ts';
import { timing } from './timing.ts';
import { useHoldToRecord } from './useHoldToRecord.ts';

let fake: FakeMicrophone;

/** Shows the hook with a microphone that is ready, unless told otherwise. */
async function setUp({ enabled = true, ready = true } = {}) {
  const onClip = vi.fn<(clip: Blob) => void>();
  const onStart = vi.fn<() => void>();
  const hook = renderHook(
    (props: { enabled: boolean; ready: boolean }) =>
      useHoldToRecord({ maxDurationSeconds: 5, onClip, onStart, ...props }),
    { initialProps: { enabled, ready } },
  );
  const press = () => act(async () => hook.result.current.press());
  const release = () => act(async () => hook.result.current.release());
  const pass = (milliseconds: number) =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(milliseconds);
    });
  /** Holds the door for a time and releases it. */
  const hold = async (milliseconds: number) => {
    await press();
    await pass(milliseconds);
    await release();
  };
  await pass(0);
  return { ...hook, onClip, onStart, press, release, pass, hold };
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

describe('useHoldToRecord', () => {
  it('hands over the clip recorded while the door was held', async () => {
    const { result, onClip, onStart, press, pass, release } = await setUp();
    await press();
    expect(result.current.status).toBe('recording');
    expect(onStart).toHaveBeenCalledOnce();
    await pass(1000);
    expect(onClip).not.toHaveBeenCalled();
    await release();

    expect(onClip).toHaveBeenCalledOnce();
    expect(onClip.mock.calls[0]?.[0]).toBeInstanceOf(Blob);
    expect(result.current.refused).toBeNull();
  });

  it('opens the microphone once for two clips, and records only while the door is held', async () => {
    const { onClip, pass, hold } = await setUp();
    expect(fake.openCount()).toBe(1);
    expect(fake.recorders).toHaveLength(0);

    await hold(1000);
    await pass(5000);
    expect(fake.recorders.map(({ state }) => state)).toEqual(['inactive']);
    await hold(1000);

    expect(onClip).toHaveBeenCalledTimes(2);
    expect(fake.getUserMedia).toHaveBeenCalledOnce();
  });

  it('does not record when it is not enabled', async () => {
    const { onStart, press } = await setUp({ enabled: false });
    await press();
    expect(onStart).not.toHaveBeenCalled();
    expect(fake.recorders).toHaveLength(0);
  });

  it('hands over the clip when the maximum length is reached', async () => {
    const { result, onClip, press, pass, release } = await setUp();
    await press();
    await pass(6000);
    expect(onClip).toHaveBeenCalledOnce();
    expect(result.current.reachedMaxDuration).toBe(true);
    await release();
    expect(onClip).toHaveBeenCalledOnce();
  });

  it('refuses a clip shorter than the minimum press', async () => {
    const { result, onClip, hold } = await setUp();
    await hold(timing.minHoldMs - 100);
    expect(result.current.refused).toBe('short');
    expect(onClip).not.toHaveBeenCalled();
  });

  it('refuses a clip where nobody speaks, until the next press', async () => {
    fake.sample = 0;
    const { result, onClip, press, hold } = await setUp();
    await hold(2000);
    expect(result.current.refused).toBe('silent');
    expect(onClip).not.toHaveBeenCalled();

    await press();
    expect(result.current.refused).toBeNull();
  });

  it('does not count the voice of the clip before', async () => {
    const { result, onClip, hold } = await setUp();
    await hold(1000);
    fake.sample = 0;
    await hold(1000);
    expect(result.current.refused).toBe('silent');
    expect(onClip).toHaveBeenCalledOnce();
  });

  it('forgets why a clip was refused when asked', async () => {
    const { result, hold } = await setUp();
    await hold(100);
    act(() => result.current.forget());
    expect(result.current.refused).toBeNull();
  });

  it('lets the clip through if the sound is suspended', async () => {
    fake.contextState = 'suspended';
    fake.sample = 0;
    const { result, onClip, hold } = await setUp();
    await hold(1000);
    expect(onClip).toHaveBeenCalledOnce();
    expect(result.current.refused).toBeNull();
  });

  it('lets the clip through without Web Audio', async () => {
    vi.stubGlobal('AudioContext', undefined);
    const { onClip, hold } = await setUp();
    await hold(1000);
    expect(onClip).toHaveBeenCalledOnce();
  });

  it('sends nothing if the door is released before the microphone opens', async () => {
    fake.queryPermission.mockResolvedValue({ state: 'prompt' });
    let allow = () => {};
    fake.getUserMedia.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          allow = () => resolve(fake.openStream());
        }),
    );
    const { result, onClip, press, release, pass } = await setUp();
    await press();
    expect(result.current.status).toBe('requesting');
    await release();
    await act(async () => allow());
    await pass(1000);

    expect(result.current.refused).toBe('short');
    expect(fake.recorders.map(({ state }) => state)).toEqual(['inactive']);
    expect(onClip).not.toHaveBeenCalled();
  });

  it('reports a denied microphone, and tries again at the next press', async () => {
    fake.queryPermission.mockResolvedValue({ state: 'denied' });
    fake.getUserMedia.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    const { result, onClip, hold } = await setUp();
    await hold(1000);
    expect(result.current.status).toBe('denied');
    expect(onClip).not.toHaveBeenCalled();

    await hold(1000);
    expect(onClip).toHaveBeenCalledOnce();
  });
});

describe('the microphone of useHoldToRecord', () => {
  it('is closed after a minute without recordings, and opened again at the press', async () => {
    const { onClip, pass, hold } = await setUp();
    await hold(1000);
    await pass(60_000);
    expect(fake.openCount()).toBe(0);
    await hold(1000);
    expect(onClip).toHaveBeenCalledTimes(2);
  });

  it('is closed while the page is hidden', async () => {
    const { pass } = await setUp();
    act(() => setPageHidden(true));
    expect(fake.openCount()).toBe(0);
    act(() => setPageHidden(false));
    await pass(0);
    expect(fake.openCount()).toBe(1);
  });

  it('is closed when it does not have to be ready any more', async () => {
    const { rerender } = await setUp();
    expect(fake.openCount()).toBe(1);
    rerender({ enabled: true, ready: false });
    expect(fake.openCount()).toBe(0);
  });

  it('is closed after each clip if it does not have to be ready', async () => {
    const { onClip, hold } = await setUp({ ready: false });
    expect(fake.openCount()).toBe(0);
    await hold(1000);
    expect(onClip).toHaveBeenCalledOnce();
    expect(fake.openCount()).toBe(0);
  });

  it('is not opened ahead of time without the permission', async () => {
    fake.queryPermission.mockResolvedValue({ state: 'prompt' });
    await setUp();
    expect(fake.getUserMedia).not.toHaveBeenCalled();
  });

  it('is closed if the screen goes away while it is opening', async () => {
    fake.queryPermission.mockResolvedValue({ state: 'prompt' });
    let allow = () => {};
    fake.getUserMedia.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          allow = () => resolve(fake.openStream());
        }),
    );
    const { unmount, press } = await setUp();
    await press();
    unmount();
    await act(async () => allow());
    expect(fake.recorders).toHaveLength(0);
    expect(fake.openCount()).toBe(0);
  });
});
