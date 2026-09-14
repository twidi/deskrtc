// The wheel towards the PC: three fingers, and the conversion of an amount.
// **Pure computation, no DOM, no clock.**
//
// Like `zoom.js`, `mouse.js`, `momentum.js` and `clicks.js`, this module
// touches no browser API at all — every instant arrives as an argument, in
// milliseconds, as the DOM gives them. It tests itself under Node.
//
// Two things live here, and they do not talk to each other:
//
// 1. **The amount**, in the space of the PAGE. One division by the zoom, one
//    multiplication by the taste of the user, and nothing else.
// 2. **The gesture.** Three fingers own the gesture until the last one
//    lifts, and only a lift throws a flick.
//
// **What is NOT here.** The unit of the portal — twelve pixels of content
// per axis unit — and the sign of each axis are properties of the portal and
// of the compositor, so they live in `inject.py`, next to the conversion of
// the coordinates. The page speaks the only space it owns, the pixels of the
// video it receives, exactly as a `pointer` message does. A browser that
// carried a constant of KWin would be a browser to correct the day the
// compositor changes.
//
// The rule and its measurements are section 22 of the design.

/**
 * Travel from which three fingers start to scroll, in screen px.
 *
 * The same value as the slop of a finger (`clicks.js`), and for a reason of
 * its own: three fingers never land at the same instant, so their centroid
 * jumps while the third one arrives.
 */
export const SCROLL_SLOP = 16;

/** Is the number usable in a computation? */
function usable(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Middle of the fingers, and their count.
 *
 * The centroid, and not the first finger: it is the point the hand feels as
 * the centre of its gesture, and it is what the pan of two fingers already
 * uses (17.2).
 */
export function centroid(points) {
  if (!Array.isArray(points) || points.length === 0) return null;
  let x = 0;
  let y = 0;
  for (const point of points) {
    if (!usable(point?.x) || !usable(point?.y)) return null;
    x += point.x;
    y += point.y;
  }
  return { x: x / points.length, y: y / points.length,
           count: points.length };
}

/**
 * Travel to ask of the content, in pixels of the received VIDEO.
 *
 * Two operations, and they are all the page is entitled to:
 *
 * - a division by `factor()`, the screen → video mapping of `zoom.js`, so
 *   that the content follows the finger at every zoom. Without it the scroll
 *   is `factor()` times wrong — five times too slow at zoom 1 on the
 *   reference phone, where `base()` is 0.215;
 * - a multiplication by `speed`, the taste of the user, and the only taste
 *   in this file.
 *
 * **The signs are the ones of the screen**, y downwards: fingers that go up
 * carry a negative travel, and that is what the content must do. The
 * inversions of the portal — the vertical one that exists and the horizontal
 * one that does not — belong to `inject.py`, which measured them.
 *
 * **A delta is not a point.** Nothing removes a margin here: the letterbox
 * offsets the POSITION of a point, never the length of a travel. Adding a
 * margin to a displacement is a pure error, and it is the mistake that
 * falsified the pointer coordinates of the mouse lot (19.4).
 *
 * @param {object} o
 * @param {number} o.dx      travel of the screen on the x axis, in px CSS
 * @param {number} o.dy      travel of the screen on the y axis, in px CSS
 * @param {number} o.factor  `View.factor()`, screen px per video px
 * @param {number} [o.speed] multiplier of the user, 1 by default
 * @returns {{dx: number, dy: number}} zero when nothing is usable
 */
export function travelFromScreen({ dx, dy, factor, speed = 1 }) {
  const nothing = { dx: 0, dy: 0 };
  if (![dx, dy, factor, speed].every(usable)) return nothing;
  if (factor <= 0 || speed <= 0) return nothing;
  return { dx: (dx / factor) * speed + 0, dy: (dy / factor) * speed + 0 };
}

/**
 * The same, for a wheel of the client.
 *
 * The delta of a wheel is **negated** on its way in: a wheel says "scroll
 * this way", a finger says "the content came this way". Negating turns the
 * request into the equivalent travel of a finger, and one single rule then
 * serves both inputs.
 *
 * `deltaX` and `deltaY` are expected already normalised into pixels by the
 * caller — Firefox under Linux counts in LINES, and `app.js` holds the table
 * that knows it.
 */
export function travelFromWheel({ deltaX, deltaY, factor, speed = 1 }) {
  return travelFromScreen({ dx: -deltaX, dy: -deltaY, factor, speed });
}

/**
 * The gesture of three fingers, in mouse mode.
 *
 * It answers with INTENTS, like `clicks.js`, and applies nothing:
 *
 * | Intent | What the caller does |
 * |---|---|
 * | `{do: "place", x, y}`   | the cursor of the PC goes there, ONCE |
 * | `{do: "scroll", dx, dy}`| a travel of the screen to convert and send |
 * | `{do: "flick", dx, dy}` | the travel of the last frames, for the inertia |
 *
 * **The gesture is owned until the last finger lifts.** Three fingers start
 * it; the first change of the count ends it; and nothing — pinch, pan,
 * follow, click, nor another scroll — takes over before the screen is empty.
 * A hand does 3 → 2 → 3 when a finger bounces, and 3 → 4 → 3 when a fourth
 * one visits: neither re-arms anything.
 *
 * **Only a lift throws a flick.** A finger that LANDS is a gesture that says
 * something else, and 20.4 already stops a glide on one. A cancellation
 * throws nothing either: the system took the hand, the user did not lift it.
 */
export function createScroll() {
  /** `"idle"`, `"armed"` (3 fingers, slop not crossed), `"scrolling"`,
   *  `"spent"` (the gesture happened, the screen is not empty yet). */
  let state = "idle";
  /** Centroid of the previous event, to measure a travel. */
  let last = null;
  /** Landing centroid: the point the cursor is placed at, once. */
  let origin = null;

  function reset() {
    state = "idle";
    last = null;
    origin = null;
  }

  return {
    /** Fingers landed or lifted: the complete list, in coordinates of the zone. */
    fingers(points) {
      const now = centroid(points);
      const count = now === null ? 0 : now.count;
      if (count === 0) {
        reset();
        return [];
      }
      if (state === "idle" && count === 3) {
        state = "armed";
        origin = { x: now.x, y: now.y };
        last = { x: now.x, y: now.y };
        return [];
      }
      // Any other change of the count spends the gesture. `spent` is not
      // `idle`: it refuses to start again until the screen is empty.
      if (state !== "idle") state = "spent";
      return [];
    },

    /**
     * The fingers moved. `points` is the complete list.
     *
     * The first crossing of the slop places the cursor and scrolls what is
     * left of the travel. The cursor is placed ONCE: a cursor that followed
     * the centroid would let the fingers drift onto another widget, and the
     * end of the scroll would land elsewhere.
     */
    move(points) {
      if (state !== "armed" && state !== "scrolling") return [];
      const now = centroid(points);
      if (now === null || now.count !== 3) return [];
      if (state === "armed") {
        if (Math.hypot(now.x - origin.x, now.y - origin.y) <= SCROLL_SLOP) {
          return [];
        }
        state = "scrolling";
        last = { x: now.x, y: now.y };
        return [{ do: "place", x: origin.x, y: origin.y },
                { do: "scroll", dx: now.x - origin.x, dy: now.y - origin.y }];
      }
      const out = [{ do: "scroll", dx: now.x - last.x, dy: now.y - last.y }];
      last = { x: now.x, y: now.y };
      return out;
    },

    /**
     * A finger lifted, and the count left three. `velocity` is what the
     * caller measured, in screen px/s, or `null` for no flick.
     */
    lift(velocity) {
      const scrolling = state === "scrolling";
      state = "spent";
      last = null;
      if (!scrolling || velocity === null) return [];
      if (!usable(velocity?.vx) || !usable(velocity?.vy)) return [];
      if (velocity.vx === 0 && velocity.vy === 0) return [];
      return [{ do: "flick", vx: velocity.vx, vy: velocity.vy }];
    },

    /**
     * The gesture is taken away: `touchcancel`, a lost focus, a hidden page.
     *
     * It goes to `spent` and NOT to `idle`, because a `touchcancel` may
     * leave fingers on the glass — the specification allows cancelling a
     * subset. Idle there would hand the gesture back to the pinch in the
     * middle of the hand, and would let a later landing scroll at the
     * position of the gesture before. `fingers([])` is what returns to idle.
     */
    cancel() {
      const under = state !== "idle";
      state = under ? "spent" : "idle";
      last = null;
      // A cancellation throws no flick, ever. The caller stops its glide.
      return under ? [{ do: "stop" }] : [];
    },

    /**
     * The mode is switched off: forget everything, at once.
     *
     * Unlike `cancel`, this one returns to `idle` even with fingers down —
     * 22.3 asks for it, or the pinch and the follow would stay smothered
     * until the next complete lift, in a mode where they are all there is.
     */
    forget() {
      const under = state !== "idle";
      reset();
      return under ? [{ do: "stop" }] : [];
    },

    /** Does the scroll own the gesture? The caller asks before panning. */
    owns() {
      return state !== "idle";
    },

    /** Is a scroll really in progress? Serves the tests. */
    scrolling() {
      return state === "scrolling";
    },
  };
}
