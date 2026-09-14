// Inertia of the pan on a touch screen. **Pure computation, no DOM.**
//
// Like `zoom.js` and `mouse.js`, this module touches neither `document`, nor
// `window`, nor any browser API whatsoever — not even the clock: every
// instant comes in as an argument. It tests itself under Node (`node --test
// 'tests/web/**/*.test.mjs'`).
//
// **The problem.** Zoomed in on the phone, the desktop is much wider than the
// screen. To cross it, the finger has to drag, lift, land again, drag again.
// Every native scroll view answers that with a flick: the image keeps going
// after the finger, and slows down.
//
// **The rule.** Two steps, one for each end of the gesture.
//
// 1. **While the finger drags**, the caller pushes the travelled distance
//    with its instant. On the lift, `velocity()` gives the speed of the last
//    `FLING_WINDOW` seconds — not the average of the whole drag.
// 2. **After the lift**, `glideStep()` slides the image, and the speed decays
//    as `exp(-t / tau)`. `tau` is the inertia of the Settings pane, in
//    seconds.
//
// **Why an exponential and not a constant deceleration.** The travel of a
// whole glide is exactly `v0 × tau`, whatever the frequency of the screen.
// The setting therefore says something readable: at 0.35 s, a flick of
// 2000 px/s carries the image 700 px further. A constant deceleration would
// give a travel in `v0² / 2a`, which doubles when the flick is 1.4 times
// faster.
//
// **Touch only.** A mouse has a wheel and a drag with a button pressed: the
// hand holds the image and releases it where it wants. Nothing asks for
// inertia there. The caller (`app.js`) only feeds this module from the Touch
// Events.

import { MAX_DT } from "./mouse.js";

/**
 * Duration of the measure window of the flick, in seconds.
 *
 * Only the end of the gesture decides the glide. A drag of two seconds that
 * ends slowly must not fling, even if its average was fast. 100 ms is the
 * window of the native scroll views (Android `VelocityTracker`).
 */
export const FLING_WINDOW = 0.1;

/**
 * Delay after which a motionless finger no longer flings, in seconds.
 *
 * The gesture that aims: the finger drags, stops on the target, then lifts.
 * Without this delay, the last move of the drag — 100 ms old, still inside
 * the window — would throw the image away exactly when the user has just
 * placed it.
 */
export const FLING_IDLE = 0.06;

/**
 * Shortest span that can be divided, in seconds.
 *
 * Two events can carry the SAME timestamp: the browser coalesces, and the
 * clock of a phone is not infinitely fine. Dividing by that span gives an
 * infinite speed.
 */
export const MIN_FLING_SPAN = 0.005;

/**
 * Speed under which the lift does not start a glide, in px/s.
 *
 * A slow drag must stop with the finger. 80 px/s over 0.35 s of inertia is a
 * drift of 28 px: already visible, and it is not what the user asked for.
 */
export const FLING_MIN_SPEED = 80;

/**
 * Speed under which the glide stops, in px/s.
 *
 * The exponential never reaches zero. Without this floor, the loop would
 * paint frames for ever for a move of a hundredth of a pixel — on the
 * battery of the phone.
 */
export const GLIDE_MIN_SPEED = 24;

/**
 * Highest speed of a flick, in px/s.
 *
 * A clock that jumps, or two events coalesced into one, give a speed that no
 * finger can produce. 8000 px/s is about twenty screen widths of a phone per
 * second: beyond that, it is a measurement fault, not a gesture.
 */
export const MAX_FLING_SPEED = 8000;

/**
 * Highest number of samples kept.
 *
 * The window alone does not bound the list: a frozen clock keeps every
 * sample inside it. At 120 Hz, 100 ms hold twelve samples, so the bound is
 * never reached by a normal gesture.
 */
export const MAX_SAMPLES = 32;

/**
 * Time constant of the glide, in seconds. **Default.**
 *
 * Adjustable in the Settings pane of the panel, from 0 — inertia off — to
 * 1 s, and remembered per device. The travel of a glide is `v0 × tau`.
 */
export const INERTIA = 0.35;

/** Is the number usable in a computation? */
function usable(v) {
  return typeof v === "number" && Number.isFinite(v);
}

const NO_VELOCITY = { vx: 0, vy: 0 };

/**
 * Memory of the last positions of a pan, to measure the flick.
 *
 * The caller pushes the **cumulated travel** of the image, not the position
 * of the finger. The two differ: lifting one finger of a pinch moves the
 * reference point of the gesture by several hundred pixels without moving
 * the image by one. A tracker fed with the finger would read that jump as a
 * flick.
 */
export function createFlingTracker() {
  /** `{t, x, y}`, oldest first. */
  let samples = [];

  return {
    /**
     * Adds a position.
     *
     * @param {number} t  instant, in seconds
     * @param {number} x  cumulated travel of the image on the x axis, in px
     * @param {number} y  same, on the y axis
     */
    push(t, x, y) {
      if (![t, x, y].every(usable)) return;
      samples = samples.filter((s) => t - s.t <= FLING_WINDOW);
      samples.push({ t, x, y });
      if (samples.length > MAX_SAMPLES) {
        samples = samples.slice(samples.length - MAX_SAMPLES);
      }
    },

    /** Forgets everything. The next gesture starts from zero. */
    clear() {
      samples = [];
    },

    /** Number of samples kept. Serves the tests. */
    size() {
      return samples.length;
    },

    /**
     * Speed of the flick at the instant `now`, in px/s.
     *
     * @param {number} now  instant of the lift, in seconds
     * @returns {{vx: number, vy: number}} zero if there is no flick
     */
    velocity(now) {
      if (!usable(now)) return { ...NO_VELOCITY };
      const window = samples.filter((s) => now - s.t <= FLING_WINDOW);
      if (window.length < 2) return { ...NO_VELOCITY };
      const first = window[0];
      const last = window[window.length - 1];
      // The finger has stopped before the lift: the gesture placed the image,
      // it did not throw it.
      if (now - last.t > FLING_IDLE) return { ...NO_VELOCITY };
      const span = last.t - first.t;
      if (span < MIN_FLING_SPAN) return { ...NO_VELOCITY };

      const vx = (last.x - first.x) / span;
      const vy = (last.y - first.y) / span;
      const speed = Math.hypot(vx, vy);
      if (speed < FLING_MIN_SPEED) return { ...NO_VELOCITY };
      // The cap scales BOTH axes: capping each one on its own would turn the
      // direction of the glide.
      if (speed > MAX_FLING_SPEED) {
        const k = MAX_FLING_SPEED / speed;
        return { vx: vx * k, vy: vy * k };
      }
      return { vx, vy };
    },
  };
}

const NO_GLIDE = { vx: 0, vy: 0, dx: 0, dy: 0, moving: false };

/**
 * One frame of glide: the move to apply, and the speed that is left.
 *
 * The sign is the one of `View.panBy`, which is the one of the finger: a
 * flick to the right slides the image to the right.
 *
 * Nothing here knows the `View`. `View.panBy` already clamps, so a desktop
 * that can no longer slide on that side does not move — and the caller stops
 * the glide when it sees that nothing moved.
 *
 * @param {object} o
 * @param {number} o.vx              current speed on the x axis, in px/s
 * @param {number} o.vy              same, on the y axis
 * @param {number} o.dt              time since the previous frame, in s
 * @param {number} [o.timeConstant]  inertia `tau`, in seconds. 0 = off.
 * @returns {{vx: number, vy: number, dx: number, dy: number,
 *            moving: boolean}}
 *
 * `moving` tells whether the glide goes on, **independently of the elapsed
 * time**. The caller uses it to know whether it must ask for another frame.
 * Without that independence, the very first frame of a cycle — the one where
 * `dt` is 0 — would report a stop, and the glide would never start. That is
 * the same trap as `atEdge` in `mouse.js`.
 */
export function glideStep({ vx, vy, dt, timeConstant = INERTIA }) {
  if (![vx, vy, dt, timeConstant].every(usable)) return { ...NO_GLIDE };
  // The slider goes down to 0: that position is the off position.
  if (timeConstant <= 0) return { ...NO_GLIDE };

  const speed = Math.hypot(vx, vy);
  const moving = speed >= GLIDE_MIN_SPEED;
  if (dt <= 0) return { vx, vy, dx: 0, dy: 0, moving };

  // A tab put in the background receives no frame. On its return, the
  // elapsed time can be several seconds, and the whole glide would apply in
  // one single jump. `MAX_DT` is the same cap as the edge scroll.
  const duration = Math.min(dt, MAX_DT);
  const left = Math.exp(-duration / timeConstant);
  // Exact integral of `v0 × exp(-t / tau)` over the frame, and not
  // `v0 × dt`: the speed falls DURING the frame. The travel of a whole glide
  // is then `v0 × tau`, whatever the frequency of the screen.
  const dx = vx * timeConstant * (1 - left);
  const dy = vy * timeConstant * (1 - left);
  const restX = vx * left;
  const restY = vy * left;
  return {
    vx: restX,
    vy: restY,
    dx,
    dy,
    moving: Math.hypot(restX, restY) >= GLIDE_MIN_SPEED,
  };
}
