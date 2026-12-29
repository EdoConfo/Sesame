/**
 * Movement of the vault door: a round door cut by an S into two leaves shaped like sesame seeds.
 *
 * The door is moved outside React, because it changes at every frame. Each mode only sets the
 * targets of a few springs; every frame then moves the springs and draws their values.
 */
import { createEffects } from './effects.ts';
import { leafPath, type Side } from './geometry.ts';
import { look, lookVersion, type Look } from './look.ts';
import { cavityMarkup, doorMarkup, leafMarkup } from './markup.ts';
import { Spring } from './spring.ts';

/**
 * What the door shows: its opening animation, rest, somebody speaking, a clip just received, the
 * wait for the backend, an access or a refusal.
 */
export type DoorMode =
  'intro' | 'idle' | 'recording' | 'received' | 'waiting' | 'granted' | 'denied';

/** Options of {@link createDoor}. */
export interface DoorOptions {
  /** Called when the leaves have shut, after the opening animation or an access. */
  readonly onReady: () => void;
  /** Tells whether to play the opening animation, always played if omitted. */
  readonly wantsOpening?: () => boolean;
}

/** Controls of a door on screen. */
export interface DoorEngine {
  /** Starts the animation of a mode. */
  setMode(mode: DoorMode): void;
  /** Sets where to read the loudness of the voice, in [0, 1]; null when nobody records. */
  setLevel(read: (() => number) | null): void;
  /** Stops everything and shuts the door at once. */
  reset(): void;
  /** Stops everything and removes the door from the page. */
  destroy(): void;
}

const sides: readonly Side[] = ['L', 'R'];

/** Rotation of the leaves, in degrees, when they open towards the user. */
const openAngle = 100;

/** Rotation of the leaves, in degrees, when the user goes out between them. */
const exitAngle = 178;

/** A moment that never comes, or that passed long ago, in seconds. */
const never = Infinity;
const longAgo = -10;

/** Number of doors created, to give each one its own identifiers in the page. */
let instances = 0;

function clamp(value: number): number {
  return Math.max(0, Math.min(1, value));
}

/** Tells whether an animation straightens the S, which makes two half-moons of the leaves. */
function isHalfMoons(motion: Look['granted']): boolean {
  return motion === 'merge' || motion === 'mslide';
}

/**
 * Draws a door in an element and starts to move it.
 *
 * @param host - Element that holds the door, already in the page.
 * @param options - What to call when the leaves have shut and whether to play the opening.
 * @returns The controls of the door.
 */
export function createDoor(host: HTMLElement, options: DoorOptions): DoorEngine {
  const { onReady, wantsOpening = () => true } = options;
  const uid = `door${++instances}`;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  host.innerHTML = doorMarkup();
  const world = host.querySelector('.door-world') as HTMLElement;
  const cavity = host.querySelector('.door-cavity') as HTMLElement;
  const leaves: Readonly<Record<Side, HTMLElement>> = {
    L: host.querySelector('.door-leaf-l') as HTMLElement,
    R: host.querySelector('.door-leaf-r') as HTMLElement,
  };
  const effects = createEffects(
    host.querySelector('.door-fx') as SVGElement,
    host.querySelector('.door-over') as SVGElement,
  );

  const springs = {
    /** Size of the door. */
    scale: new Spring(1, 260, 22),
    /** Distance of each leaf from the cut, as a percentage of the door. */
    gap: new Spring(0, 240, 22),
    /** How open the leaves are, from 0 to 1. */
    swing: new Spring(0, 55, 12),
    /** Loudness of the voice, from 0 to 1. */
    level: new Spring(0, 420, 34),
    /** How much the S is straightened, from 0 to 1. */
    morph: new Spring(0, 36, 12),
    /** Distance covered by the user inside the vault, in pixels. */
    camera: new Spring(0, 5, 4.6),
    /** How shut the second door is, from 0 to 1. */
    slide: new Spring(0, 90, 17),
    /** How far the leaves still have to fly in, from 0 to 1. */
    enter: new Spring(0, 55, 11),
    /** Rotation of the dials on the leaves, in degrees. */
    dial: new Spring(0, 110, 17),
    /** Rotation of the whole door, in degrees. */
    rotation: new Spring(0, 140, 12),
  };

  let mode: DoorMode = 'idle';
  let readLevel: (() => number) | null = null;
  let timers: ReturnType<typeof setTimeout>[] = [];
  /** What to do when the leaves, now moving, meet. */
  let onShut: (() => void) | null = null;
  /** How the leaves move now: the one of the access, or of the opening animation. */
  let motion: Look['granted'] = 'swing';
  /** Rotation of the leaves when they are open, in degrees. */
  let widest = openAngle;
  let shakeAt = longAgo;
  let checkingAt = 0;
  // Values of the last frame, to redraw the heaviest parts only when they change.
  let drawnVersion = -1;
  let drawnMorph = -1;
  let drawnThickness = -1;

  const build = () => {
    const width = host.clientWidth;
    if (width === 0) {
      return;
    }
    drawnMorph = -1;
    drawnThickness = -1;
    drawnVersion = lookVersion;
    cavity.innerHTML = cavityMarkup(width, uid);
    for (const side of sides) {
      leaves[side].innerHTML = leafMarkup(side, width, `${uid}${side}`);
    }
  };

  const later = (ms: number, run: () => void) => {
    timers.push(setTimeout(run, reduced ? 0 : ms));
  };

  const cancelSteps = () => {
    timers.forEach(clearTimeout);
    timers = [];
    onShut = null;
  };

  /** Puts every part in its place, without any movement. */
  const rest = () => {
    for (const spring of Object.values(springs)) {
      spring.set(0);
    }
    springs.scale.set(1);
    springs.slide.set(look.secondDoor ? 1 : 0);
  };

  /** Lets every part go back to its place. */
  const settle = () => {
    // The S looks the same every half turn: the door stops at the nearest one.
    const { rotation } = springs;
    if (Math.abs(rotation.value) > 90) {
      rotation.value -= 180 * Math.round(rotation.value / 180);
    }
    springs.scale.target = 1;
    springs.gap.target = 0;
    springs.rotation.target = 0;
    springs.dial.target = 0;
  };

  /** Shuts the leaves; the thud comes when they really meet. */
  const shut = () => {
    springs.swing.target = 0;
    const halfMoons = isHalfMoons(motion);
    onShut = () => {
      springs.gap.target = 0;
      springs.scale.velocity = -0.9;
      // Only once together does the straight cut of the half-moons bend into the S.
      later(halfMoons ? 250 : 0, () => {
        springs.morph.target = 0;
      });
      later(halfMoons ? 700 : 150, () => {
        springs.dial.target = 0;
      });
      later(halfMoons ? 1150 : 400, () => {
        widest = openAngle;
        motion = 'swing';
        onReady();
      });
    };
  };

  const flyIn = () => {
    springs.enter.set(1);
    springs.enter.target = 0;
    springs.dial.set(-300);
    later(700, () => {
      springs.dial.target = 0;
    });
    later(1700, onReady);
  };

  const leaveVault = () => {
    const halfMoons = look.intro === 'exitm';
    motion = halfMoons ? 'merge' : 'swing';
    widest = halfMoons ? openAngle : exitAngle;
    springs.swing.set(1);
    springs.gap.set(halfMoons ? 0 : 1.6);
    springs.morph.set(halfMoons ? 1 : 0);
    springs.dial.set(-220);
    springs.camera.set(halfMoons ? 800 : 1000);
    springs.camera.target = 0;
    springs.slide.set(0);
    if (look.secondDoor) {
      later(1600, () => {
        springs.slide.target = 1;
      });
    }
    later(look.secondDoor ? 2500 : 2100, shut);
  };

  const playIntro = () => {
    cancelSteps();
    rest();
    motion = 'swing';
    if (reduced || !wantsOpening()) {
      later(0, onReady);
    } else if (look.intro === 'coins') {
      flyIn();
    } else {
      leaveVault();
    }
  };

  const listen = () => {
    effects.clear();
    springs.level.set(0);
    springs.scale.target = 0.95;
  };

  /** Clicks like a lock, with the same start and the same steps every time, whatever was said. */
  const playReceived = () => {
    cancelSteps();
    effects.clear();
    for (const spring of [springs.gap, springs.level, springs.rotation, springs.dial]) {
      spring.set(0);
    }
    springs.scale.set(0.95);
    springs.gap.target = 2.4;
    checkingAt = never;
    later(170, () => {
      springs.gap.target = 0;
      springs.scale.target = 1;
    });
    later(330, () => {
      springs.scale.velocity = -0.7;
    });
    later(480, () => {
      checkingAt = performance.now() / 1000;
    });
  };

  /** Opens in three beats: the dials click round, the leaves unlatch, then they open. */
  const playGranted = () => {
    cancelSteps();
    settle();
    widest = openAngle;
    motion = look.granted;
    const halfMoons = isHalfMoons(motion);
    springs.dial.target = 90;
    if (motion === 'mslide') {
      later(200, () => {
        springs.gap.target = -3;
        springs.morph.target = 1;
      });
      later(800, () => {
        springs.gap.target = 0;
        springs.scale.target = 1.03;
      });
      later(1050, () => {
        springs.scale.target = 1;
      });
    } else if (motion === 'merge') {
      later(250, () => {
        springs.morph.target = 1;
        springs.scale.target = 1.02;
      });
      later(1100, () => {
        springs.scale.target = 1;
      });
    } else if (motion === 'swing') {
      later(380, () => {
        springs.gap.target = 1.6;
      });
    }
    later(halfMoons ? 1500 : 640, () => {
      springs.swing.target = 1;
    });
    if (look.secondDoor) {
      later(halfMoons ? 2100 : 1250, () => {
        springs.slide.target = 0;
      });
    }
  };

  const playDenied = () => {
    cancelSteps();
    settle();
    if (look.denied === 'shake') {
      shakeAt = performance.now() / 1000;
    } else if (look.denied === 'tug') {
      // Somebody pulls the leaves twice, and they do not open.
      springs.gap.target = 3.2;
      springs.scale.target = 0.97;
      later(180, () => {
        springs.gap.target = 0;
      });
      later(380, () => {
        springs.gap.target = 2;
      });
      later(560, () => {
        springs.gap.target = 0;
        springs.scale.target = 1;
      });
    } else {
      // The door starts to turn and hits the bolt.
      springs.rotation.target = 22;
      springs.dial.target = 60;
      later(260, () => {
        springs.rotation.target = -6;
        springs.dial.target = 0;
      });
      later(520, () => {
        springs.rotation.target = 0;
      });
    }
  };

  const goIdle = (previous: DoorMode) => {
    if (previous === 'granted') {
      cancelSteps();
      if (look.secondDoor) {
        springs.slide.target = 1;
      }
      shut();
    } else if (previous === 'intro') {
      // The last steps of the opening may still be running, and must not be cancelled.
      settle();
    } else {
      cancelSteps();
      settle();
      if (previous === 'denied') {
        later(0, onReady);
      }
    }
  };

  const setMode = (next: DoorMode) => {
    const previous = mode;
    mode = next;
    host.dataset.mode = next;
    switch (next) {
      case 'intro':
        playIntro();
        break;
      case 'idle':
        goIdle(previous);
        break;
      case 'recording':
        listen();
        break;
      case 'received':
        playReceived();
        break;
      case 'waiting':
        // The movement of the check goes on until the answer comes.
        break;
      case 'granted':
        playGranted();
        break;
      case 'denied':
        playDenied();
        break;
    }
  };

  /** Moves the door with the voice. */
  const followVoice = (time: number, dt: number) => {
    const { level, scale, gap } = springs;
    // Quick to rise and slower to fall, as the voice is heard.
    level.target = Math.max(readLevel?.() ?? 0, level.target - dt * 2.2);
    const loud = clamp(level.value);
    scale.target = 0.95 + loud * 0.05;
    gap.target = 0.3 + loud * (look.speaking === 'seam' ? 9 : 1.6);
    // With reduced motion only a halo grows with the voice.
    effects.speak(reduced ? 'halo' : look.speaking, time, dt, loud);
  };

  /** Moves the door while a clip is checked; `elapsed` is in seconds. */
  const followCheck = (elapsed: number) => {
    springs.dial.target = 45 * Math.sin(elapsed * 6);
    effects.check(look.checking, elapsed);
    if (look.checking === 'pulse') {
      springs.scale.target = 1 + 0.035 * Math.sin(elapsed * 5);
    } else if (look.checking === 'tremble') {
      springs.gap.target = 0.9 - 0.9 * Math.cos(elapsed * 14);
    } else if (look.checking === 'sway') {
      springs.rotation.target = 14 * Math.sin(elapsed * 4);
    } else if (look.checking === 'whirl') {
      springs.rotation.target = 150 * elapsed;
    }
  };

  const moveSprings = (dt: number) => {
    for (const spring of Object.values(springs)) {
      if (reduced) {
        spring.set(spring.target);
      } else {
        spring.advance(dt);
      }
    }
    if (onShut !== null && springs.swing.value < 0.01) {
      const run = onShut;
      onShut = null;
      run();
    }
  };

  /** Bends or straightens the cut between the leaves. */
  const drawCut = () => {
    const morph = clamp(springs.morph.value);
    if (Math.abs(morph - drawnMorph) <= 0.0005) {
      return;
    }
    drawnMorph = morph;
    for (const side of sides) {
      const d = leafPath(side, morph * morph * (3 - 2 * morph));
      leaves[side].querySelectorAll('.door-cut').forEach((path) => path.setAttribute('d', d));
      // The decoration follows the S, so it fades out as the S disappears.
      leaves[side].querySelector('.door-deco')?.setAttribute('opacity', (1 - morph).toFixed(3));
    }
  };

  const drawThickness = (swing: number) => {
    // Shut, the leaves are flat: their thickness would show through the cut as a second shadow.
    const thickness = clamp(Math.max(swing, Math.abs(springs.enter.value)) * 12 - 0.02);
    if (thickness === drawnThickness) {
      return;
    }
    drawnThickness = thickness;
    host.querySelectorAll<SVGElement>('.door-depth').forEach((layer) => {
      layer.style.opacity = thickness.toFixed(3);
      layer.style.visibility = thickness === 0 ? 'hidden' : '';
    });
  };

  /** Draws the inside of the vault; `spin` is the rotation of the whole door, in degrees. */
  const drawCavity = (swing: number, spin: number) => {
    const slide = look.secondDoor ? clamp(springs.slide.value) : 0;
    const seam = mode === 'recording' && look.speaking === 'seam';
    const voice = seam ? clamp(springs.level.value * 1.6) : 0;
    // The light of the vault goes out as the leaves shut.
    const light = Math.max(clamp(swing * 1.4 - 0.1), clamp(springs.enter.value), voice);
    cavity.querySelector('.door-light')?.setAttribute('opacity', light.toFixed(3));
    const reveal = mode === 'granted' ? clamp(swing * 1.6 - 0.4) * (1 - slide) : 0;
    const check = cavity.querySelector('.door-check');
    // The check mark stays upright when the whole door turns.
    check?.setAttribute('transform', `rotate(${(-spin).toFixed(2)})`);
    check?.setAttribute('opacity', reveal > 0 ? '1' : '0');
    check?.setAttribute('stroke-dashoffset', (1 - reveal).toFixed(3));
    const away = (1 - slide) * 92;
    cavity
      .querySelector('.door-slide-l')
      ?.setAttribute('transform', `translate(${(-away).toFixed(2)} 0)`);
    cavity
      .querySelector('.door-slide-r')
      ?.setAttribute('transform', `translate(${away.toFixed(2)} 0)`);
  };

  const draw = (time: number) => {
    const sinceShake = time - shakeAt;
    const shake =
      sinceShake < 0.8 && !reduced ? Math.sin(sinceShake * 34) * Math.exp(-sinceShake * 5) : 0;
    const swing = Math.max(0, springs.swing.value);
    const enter = springs.enter.value;
    const angle = motion === 'slide' || motion === 'spin' ? 0 : widest * swing;
    const spin = motion === 'spin' ? 180 * swing : 0;
    let apart = 0;
    if (motion === 'slide') {
      apart = 42 * swing;
    } else if (motion === 'spin') {
      apart = 30 * swing;
    }
    // Only the sliding half-moons may overlap for a moment.
    const gap = motion === 'mslide' ? springs.gap.value : Math.max(0, springs.gap.value);
    const shift = gap + Math.abs(shake) * 1.4 + apart + enter * 75;
    const turn = angle - enter * 200;

    drawCut();
    const rotation = springs.rotation.value + spin;
    host.style.transform = `translateX(${(shake * 1.6).toFixed(2)}%) scale(${springs.scale.value.toFixed(4)}) rotate(${rotation.toFixed(2)}deg)`;
    world.style.transform = `translateZ(${Math.max(0, springs.camera.value).toFixed(1)}px)`;
    leaves.L.style.transform = `translateX(${(-shift).toFixed(2)}%) rotateY(${(-turn).toFixed(2)}deg)`;
    leaves.R.style.transform = `translateX(${shift.toFixed(2)}%) rotateY(${turn.toFixed(2)}deg)`;
    const opacity = clamp(1.4 - enter * 1.6);
    const sheen = 0.28 * Math.sin((Math.min(90, angle) * Math.PI) / 180);
    const dial = springs.dial.value + shake * 20;
    for (const leaf of [leaves.L, leaves.R]) {
      leaf.style.opacity = opacity === 1 ? '' : opacity.toFixed(3);
      leaf.querySelector('.door-sheen')?.setAttribute('opacity', sheen.toFixed(3));
      leaf.querySelector('.door-dial')?.setAttribute('transform', `rotate(${dial.toFixed(2)})`);
    }
    drawThickness(swing);
    drawCavity(swing, spin);
  };

  let last = performance.now();
  let request = 0;
  const frame = (now: number) => {
    // After a pause, for example in a hidden tab, the door goes on from where it was.
    const dt = Math.min(0.05, (now - last) / 1000);
    const time = now / 1000;
    last = now;
    if (drawnVersion !== lookVersion) {
      build();
      springs.slide.set(look.secondDoor && springs.swing.target === 0 ? 1 : 0);
    }
    const checking = mode === 'received' || mode === 'waiting';
    if (mode === 'recording') {
      followVoice(time, dt);
    } else if (!checking) {
      effects.clear();
    } else if (time > checkingAt && !reduced) {
      followCheck(time - checkingAt);
    }
    moveSprings(dt);
    draw(time);
    request = requestAnimationFrame(frame);
  };

  // The thickness of the leaves is in pixels, so it depends on the size of the door.
  const observer = new ResizeObserver(build);
  observer.observe(host);
  build();
  request = requestAnimationFrame(frame);

  return {
    setMode,
    setLevel(read) {
      readLevel = read;
    },
    reset() {
      cancelSteps();
      effects.clear();
      rest();
      motion = 'swing';
      widest = openAngle;
      shakeAt = longAgo;
      checkingAt = never;
      mode = 'idle';
      host.dataset.mode = 'idle';
    },
    destroy() {
      cancelSteps();
      cancelAnimationFrame(request);
      observer.disconnect();
      host.replaceChildren();
    },
  };
}
