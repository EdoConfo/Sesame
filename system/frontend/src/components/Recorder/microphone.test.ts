import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { recorderAudioConstraints } from './audioConstraints.ts';
import { fakeMicrophone, type FakeMicrophone } from './fakeMicrophone.ts';
import {
  closeMicrophone,
  dropMicrophone,
  returnMicrophone,
  takeMicrophone,
  warmMicrophone,
} from './microphone.ts';

let fake: FakeMicrophone;

/** Makes the next opening wait until the returned function is called. */
function holdOpening(): () => void {
  let finish = () => {};
  fake.getUserMedia.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(fake.openStream());
      }),
  );
  return () => finish();
}

beforeEach(() => {
  fake = fakeMicrophone();
});

afterEach(() => {
  // The state of the microphone is shared by the whole page, and so by every test.
  dropMicrophone();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('takeMicrophone', () => {
  it('opens the microphone once for two recordings', async () => {
    const first = await takeMicrophone();
    returnMicrophone(first);
    const second = await takeMicrophone();

    expect(second).toBe(first);
    expect(fake.getUserMedia).toHaveBeenCalledOnce();
    expect(fake.getUserMedia).toHaveBeenCalledWith({ audio: recorderAudioConstraints });
  });

  it('opens it again if the system took it away', async () => {
    returnMicrophone(await takeMicrophone());
    if (fake.streams[0] !== undefined) {
      fake.streams[0].track.muted = true;
    }
    await takeMicrophone();

    expect(fake.getUserMedia).toHaveBeenCalledTimes(2);
    expect(fake.openCount()).toBe(1);
  });

  it('wakes up the suspended sound', async () => {
    fake.contextState = 'suspended';
    await takeMicrophone();
    expect(fake.contexts[0]?.resume).toHaveBeenCalledOnce();
  });

  it('waits for an opening already in progress', async () => {
    const finish = holdOpening();
    const warming = warmMicrophone();
    await vi.advanceTimersByTimeAsync(0);
    const taking = takeMicrophone();
    finish();
    await Promise.all([warming, taking]);

    expect(fake.getUserMedia).toHaveBeenCalledOnce();
    expect(fake.openCount()).toBe(1);
  });

  it('works without Web Audio', async () => {
    vi.stubGlobal('AudioContext', undefined);
    const microphone = await takeMicrophone();
    expect(microphone.analyser).toBeNull();
    returnMicrophone(microphone);
    expect(fake.openCount()).toBe(1);
  });
});

describe('closing the microphone', () => {
  it('happens after a minute without recordings', async () => {
    returnMicrophone(await takeMicrophone());
    vi.advanceTimersByTime(59_999);
    expect(fake.openCount()).toBe(1);
    vi.advanceTimersByTime(1);
    expect(fake.openCount()).toBe(0);
    expect(fake.contexts[0]?.state).toBe('closed');
  });

  it('does not happen during a recording longer than the wait', async () => {
    returnMicrophone(await takeMicrophone());
    await takeMicrophone();
    vi.advanceTimersByTime(120_000);
    expect(fake.openCount()).toBe(1);
  });

  it('waits for the end of the recording in progress', async () => {
    const microphone = await takeMicrophone();
    dropMicrophone();
    expect(fake.openCount()).toBe(1);
    returnMicrophone(microphone);
    expect(fake.openCount()).toBe(0);
  });

  it('is not forgotten if asked while a recording is opening the microphone', async () => {
    const finish = holdOpening();
    const taking = takeMicrophone();
    dropMicrophone();
    finish();
    returnMicrophone(await taking);
    expect(fake.openCount()).toBe(0);
  });
});

describe('warmMicrophone', () => {
  it('makes the microphone ready before the first recording', async () => {
    await warmMicrophone();
    expect(fake.openCount()).toBe(1);
    await takeMicrophone();
    expect(fake.getUserMedia).toHaveBeenCalledOnce();
  });

  it.each(['prompt', 'denied'] as const)('does nothing if the permission is %s', async (state) => {
    fake.queryPermission.mockResolvedValue({ state });
    await warmMicrophone();
    expect(fake.getUserMedia).not.toHaveBeenCalled();
  });

  it('does nothing if the browser cannot tell the permission', async () => {
    fake.queryPermission.mockRejectedValue(new TypeError('Unknown permission'));
    await warmMicrophone();
    expect(fake.getUserMedia).not.toHaveBeenCalled();
  });

  it('opens nothing if dropped while asking for the permission', async () => {
    const warming = warmMicrophone();
    dropMicrophone();
    await warming;
    expect(fake.getUserMedia).not.toHaveBeenCalled();
  });

  it('closes the microphone if dropped while opening it', async () => {
    const finish = holdOpening();
    const warming = warmMicrophone();
    await vi.advanceTimersByTimeAsync(0);
    expect(fake.getUserMedia).toHaveBeenCalledOnce();
    dropMicrophone();
    finish();
    await warming;
    expect(fake.openCount()).toBe(0);
  });

  it('leaves a failed opening to the next recording', async () => {
    fake.getUserMedia.mockRejectedValueOnce(new DOMException('Busy', 'NotReadableError'));
    await warmMicrophone();
    await takeMicrophone();
    expect(fake.openCount()).toBe(1);
  });

  it('still works after a recording that closed the microphone', async () => {
    closeMicrophone(await takeMicrophone());
    await warmMicrophone();
    expect(fake.openCount()).toBe(1);
  });
});
