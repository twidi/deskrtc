// Touch gesture machine of the clicks, in mouse mode. **Pure computation.**
//
// Like `zoom.js`, `mouse.js` and `momentum.js`, this module touches neither
// `document`, nor `window`, nor any browser API whatsoever — not even the
// clock: every instant arrives as an argument, in **milliseconds**, as the
// DOM gives them. It tests itself under Node.
//
// **Durations are in milliseconds here**, and not in seconds like
// `momentum.js`: these constants are delays of the hand, and the caller
// passes them straight to `setTimeout`. The velocity of a flick needs a rate,
// so it needs seconds; a long press does not.
//
// **What this module decides.** One finger, in mouse mode: does this gesture
// click, right-click, drag, or only move the cursor? It answers with
// INTENTS, and it applies nothing:
//
// | Intent | What the caller does |
// |---|---|
// | `{do: "follow", x, y}`             | the cursor of the PC follows |
// | `{do: "click", button, x, y}`      | a press then a release, at once |
// | `{do: "press", button, x, y}`      | the button closes and stays down |
// | `{do: "release", button, x, y}`    | the button opens |
// | `{do: "vibrate", ms}`              | the phone confirms a right click |
//
// **The mouse is not here.** It has its own buttons and its own hover: a
// press is a press. This machine exists because a finger has neither.
//
// **The gesture table** lives in section 21.4 of the design. The two rules
// that are not obvious:
//
// - a gesture is a candidate for a click, a long press or a drag only if it
//   **started with one finger and stayed one finger**. Every change of the
//   finger count kills every candidate, and releases a drag;
// - the drag candidate — the second tap of a pair — **suppresses the long
//   press**. A still second tap is a drag that hesitates, not a right click.

/**
 * Travel from which the gesture stops being a click, in screen px.
 *
 * It governs the three gestures — the short tap, the long press, the start of
 * the drag — and it cannot govern only one of them: the cursor follow starts
 * the moment it is crossed, and a gesture that has moved is never a click.
 *
 * A finger is wide and it drifts. 16 px are about 3 mm on a phone, twice the
 * 8 dp of Android, and the threshold costs nothing: when the follow starts,
 * the cursor jumps under the finger wherever it was, so the size of that jump
 * never depended on this value — only the moment does.
 */
export const TAP_SLOP = 16;

/** Delay after which a still finger right-clicks, in ms. Android uses it too. */
export const LONG_PRESS = 500;

/**
 * Window of the second tap, in ms, counted from the LIFT of the first.
 *
 * It arms the drag, and nothing else: the double click belongs to KDE, which
 * receives two pairs and decides with the interval of the user. Too wide a
 * window would invent a drag — so it would move an object on the desktop —
 * and too narrow a one only asks the user to try again.
 */
export const DOUBLE_TAP_TIME = 300;

/** Distance between the two taps of a pair, in screen px. Same reason to stay tight. */
export const DOUBLE_TAP_SLOP = 32;

/** Length of the vibration that confirms a right click, in ms. */
export const VIBRATE_MS = 10;

/** Is the number usable in a comparison? */
function usable(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/** Travel between two points. */
function travel(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/**
 * The machine of one gesture at a time.
 *
 * States, and what each one still allows:
 *
 * - `idle`: no finger on the image;
 * - `pending`: one finger down, slop not crossed. Click and long press;
 * - `armed`: same, but it is the second tap of a pair. Click and **drag**,
 *   no long press;
 * - `following`: the slop is crossed, the cursor follows, no button;
 * - `dragging`: the slop is crossed from `armed`, the left button is down;
 * - `consumed`: a finger that can no longer click — the right click already
 *   left, or the gesture stopped a glide, or several fingers have been down.
 *   It still drives the cursor;
 * - `adopted`: a finger seen moving while the machine had no gesture at all.
 *   It drives the cursor after the slop, and it clicks nothing: we did not
 *   see it land;
 * - `multi`: two fingers or more. `app.js` owns the pinch and the pan.
 */
export function createGestures() {
  let state = "idle";
  /** Landing point of the current gesture. */
  let origin = null;
  /** Instant of that landing, in ms. */
  let started = 0;
  /** Last point seen, to release a drag where the finger really is. */
  let last = null;
  /** Lift of the last real tap: `{t, x, y}`, or `null`. Arms the drag. */
  let lastTap = null;

  /** Forgets the gesture. The drag, if any, is released by the caller. */
  function reset() {
    state = "idle";
    origin = null;
    last = null;
  }

  /** Release of the drag in progress, or nothing. */
  function releaseDrag() {
    if (state !== "dragging") return [];
    const at = last ?? origin;
    return [{ do: "release", button: "left", x: at.x, y: at.y }];
  }

  return {
    /**
     * A finger lands.
     *
     * @param {object} o
     * @param {number} o.t         instant, in ms
     * @param {number} o.x         abscissa in the zone, in px CSS
     * @param {number} o.y         ordinate in the zone, in px CSS
     * @param {number} o.fingers   fingers on the IMAGE after this landing
     * @param {boolean} [o.gliding] was the image gliding (20) ?
     * @returns {object[]} intents
     */
    down({ t, x, y, fingers, gliding = false }) {
      if (![t, x, y].every(usable)) return [];
      // Several fingers: the pinch and the pan take over, and a drag that was
      // running must not keep its button down while the image moves under a
      // pointer that no longer follows anything.
      if (fingers !== 1) {
        const out = releaseDrag();
        reset();
        state = "multi";
        lastTap = null;
        return out;
      }
      // A first finger while a button is held: the previous gesture lost its
      // lift. Close it before opening another one.
      const out = releaseDrag();
      origin = { x, y };
      last = { x, y };
      started = t;
      if (gliding) {
        // The gesture that catches a gliding image. It clicks nothing, and it
        // arms nothing: a tap that clicked nothing is not the first tap of a
        // drag.
        state = "consumed";
        lastTap = null;
        return out;
      }
      const pair = lastTap !== null
        && t - lastTap.t <= DOUBLE_TAP_TIME
        && travel(lastTap, origin) <= DOUBLE_TAP_SLOP;
      state = pair ? "armed" : "pending";
      // Consumed in both cases: a pair is never chained into a triple.
      lastTap = null;
      return out;
    },

    /** The finger moves. Same parameters as `down`. */
    move({ t, x, y, fingers }) {
      if (![t, x, y].every(usable)) return [];
      if (fingers !== 1 || state === "multi") return [];
      const now = { x, y };
      if (state === "idle") {
        // A finger that moves while no gesture is open: it was cut while it
        // stayed down — `blur` on a notification, the mode toggled, the zone
        // left. We take it back HERE, otherwise it would stay dead until it
        // is lifted and nothing would tell the user. It drives the cursor
        // after the slop, and it clicks nothing: we did not see it land, so
        // we know neither where nor when.
        state = "adopted";
        origin = now;
        last = now;
        started = t;
        return [];
      }
      last = now;
      if (state === "following" || state === "dragging"
          || state === "consumed") {
        return [{ do: "follow", x, y }];
      }
      // `pending`, `armed` or `adopted`: still inside the slop.
      if (travel(origin, now) <= TAP_SLOP) return [];
      if (state === "adopted") {
        state = "consumed";
        return [{ do: "follow", x, y }];
      }
      if (state === "armed") {
        state = "dragging";
        // The press carries the LANDING of the second tap, not the point of
        // the crossing: the button must close on what is under the finger,
        // and the finger has had the right to drift by `TAP_SLOP`.
        return [{ do: "press", button: "left", x: origin.x, y: origin.y },
                { do: "follow", x, y }];
      }
      state = "following";
      return [{ do: "follow", x, y }];
    },

    /** The finger lifts. `fingers` is what REMAINS on the image. */
    up({ t, x, y, fingers }) {
      if (![t, x, y].every(usable)) return [];
      if (state === "idle") return [];
      // A finger lifted out of several: what is left drives the cursor and
      // nothing else. Its own lift will be no tap at all.
      if (fingers > 0) {
        const out = releaseDrag();
        state = "consumed";
        origin = { x, y };
        last = { x, y };
        lastTap = null;
        return out;
      }
      const from = state;
      const at = origin;
      const now = { x, y };
      reset();
      if (from === "dragging") {
        return [{ do: "release", button: "left", x: now.x, y: now.y }];
      }
      if (from === "pending" || from === "armed") {
        // The click leaves at the LANDING point: that is where the user
        // aimed, and a finger drifts while it presses.
        lastTap = { t, x: at.x, y: at.y };
        return [{ do: "click", button: "left", x: at.x, y: at.y }];
      }
      // `following`, `consumed`, `multi`: no button, and no tap to remember.
      lastTap = null;
      return [];
    },

    /**
     * The timer of the long press fired, at `t`.
     *
     * `t` is read, not trusted: a timer of the PREVIOUS gesture can fire
     * while a new one is pending, and it must not right-click 200 ms too
     * early.
     */
    expire(t) {
      if (state !== "pending" || !usable(t) || t - started < LONG_PRESS) {
        return [];
      }
      // A right click is not a tap: it arms no drag, and the lift that
      // follows sends nothing.
      state = "consumed";
      lastTap = null;
      return [{ do: "click", button: "right", x: origin.x, y: origin.y },
              { do: "vibrate", ms: VIBRATE_MS }];
    },

    /**
     * The gesture is taken away: `touchcancel`, a lost focus, a locked
     * screen, the mode switched off.
     */
    cancel() {
      const out = releaseDrag();
      reset();
      lastTap = null;
      return out;
    },

    /** Name of the button that is down, or `null`. Serves the safety release. */
    held() {
      return state === "dragging" ? "left" : null;
    },
  };
}
