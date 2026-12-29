/**
 * Stand-ins for the microphone and the recorder of the browser, for the tests.
 */
import { vi } from 'vitest';

/** What the tests can decide and look at. */
export interface FakeMicrophone {
  /** Asks the browser for the microphone; it can be made slower or refused. */
  readonly getUserMedia: ReturnType<typeof vi.fn<() => Promise<MediaStream>>>;
  /** Asks the browser whether the microphone is allowed. */
  readonly queryPermission: ReturnType<typeof vi.fn<() => Promise<{ state: PermissionState }>>>;
  /** Every stream opened so far. */
  readonly streams: FakeStream[];
  /** Every recorder created so far. */
  readonly recorders: FakeRecorder[];
  /** Every audio context created so far. */
  readonly contexts: FakeContext[];
  /** Sample in [-1, 1] heard by the microphone all the time. */
  sample: number;
  /** State of the audio contexts that will be created. */
  contextState: AudioContextState;
  /** Opens a stream, as the browser does by default. */
  readonly openStream: () => MediaStream;
  /** Number of streams that were not closed. */
  readonly openCount: () => number;
}

/** A stream with one audio track. */
export class FakeStream {
  readonly track = {
    readyState: 'live' as MediaStreamTrackState,
    muted: false,
    stop: () => {
      this.track.readyState = 'ended';
    },
  };
  getTracks = () => [this.track];
  getAudioTracks = () => [this.track];
}

/** A recorder that gives one chunk of fake data when stopped. */
export class FakeRecorder extends EventTarget {
  readonly mimeType = 'audio/webm';
  state: RecordingState = 'inactive';

  constructor(readonly stream: MediaStream) {
    super();
  }

  start(): void {
    this.state = 'recording';
  }

  stop(): void {
    this.state = 'inactive';
    const event = new Event('dataavailable');
    Object.defineProperty(event, 'data', { value: new Blob(['clip']) });
    this.dispatchEvent(event);
    this.dispatchEvent(new Event('stop'));
  }
}

/** An audio context whose analyser hears a constant sound. */
export class FakeContext {
  readonly resume = vi.fn(() => Promise.resolve());

  constructor(
    public state: AudioContextState,
    private readonly hear: () => number,
  ) {}

  createAnalyser() {
    return {
      fftSize: 2048,
      context: this,
      getFloatTimeDomainData: (samples: Float32Array) => samples.fill(this.hear()),
    };
  }

  createMediaStreamSource() {
    return { connect: () => undefined };
  }

  close(): Promise<void> {
    this.state = 'closed';
    return Promise.resolve();
  }
}

/** Shows or hides the page, telling its listeners. */
export function setPageHidden(hidden: boolean): void {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(hidden);
  document.dispatchEvent(new Event('visibilitychange'));
}

/**
 * Installs a microphone that is allowed, opens at once and hears a voice, and a clock that moves
 * only when the test says so.
 *
 * Undo it with `vi.useRealTimers`, `vi.unstubAllGlobals` and `vi.restoreAllMocks`.
 *
 * @returns The stand-ins, to change how they behave and to see how they were used.
 */
export function fakeMicrophone(): FakeMicrophone {
  vi.useFakeTimers();
  const openStream = () => {
    const stream = new FakeStream();
    fake.streams.push(stream);
    return stream as unknown as MediaStream;
  };
  const fake: FakeMicrophone = {
    getUserMedia: vi.fn(() => Promise.resolve(openStream())),
    queryPermission: vi.fn(() => Promise.resolve({ state: 'granted' as PermissionState })),
    streams: [],
    recorders: [],
    contexts: [],
    sample: 0.1,
    contextState: 'running',
    openStream,
    openCount: () => fake.streams.filter(({ track }) => track.readyState === 'live').length,
  };
  vi.stubGlobal(
    'MediaRecorder',
    class extends FakeRecorder {
      constructor(stream: MediaStream) {
        super(stream);
        fake.recorders.push(this);
      }
    },
  );
  vi.stubGlobal(
    'AudioContext',
    class extends FakeContext {
      constructor() {
        super(fake.contextState, () => fake.sample);
        fake.contexts.push(this);
      }
    },
  );
  Object.defineProperty(navigator, 'mediaDevices', {
    value: { getUserMedia: fake.getUserMedia },
    configurable: true,
  });
  Object.defineProperty(navigator, 'permissions', {
    value: { query: fake.queryPermission },
    configurable: true,
  });
  return fake;
}
