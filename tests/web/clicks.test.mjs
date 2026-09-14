import test from "node:test";
import assert from "node:assert/strict";

import {
  TAP_SLOP,
  LONG_PRESS,
  DOUBLE_TAP_TIME,
  DOUBLE_TAP_SLOP,
  VIBRATE_MS,
  createGestures,
} from "../../src/deskrtc/web/clicks.js";

/** A fresh machine, and the tools to drive it. */
function machine() {
  const g = createGestures();
  return {
    g,
    /** Lands the only finger of the gesture. */
    down: (t, x, y, extra = {}) =>
      g.down({ t, x, y, fingers: 1, ...extra }),
    move: (t, x, y, extra = {}) => g.move({ t, x, y, fingers: 1, ...extra }),
    up: (t, x, y, extra = {}) => g.up({ t, x, y, fingers: 0, ...extra }),
  };
}

/** A short tap at (x, y): lands at `t`, lifts 80 ms later. */
function tap(m, t, x, y) {
  m.down(t, x, y);
  return m.up(t + 80, x, y);
}

// --- The short tap ----------------------------------------------------------

test("a short tap clicks left at the landing point", () => {
  const m = machine();
  assert.deepEqual(m.down(0, 100, 200), []);
  assert.deepEqual(m.up(80, 100, 200),
                   [{ do: "click", button: "left", x: 100, y: 200 }]);
});

test("the click leaves at the landing point, not at the lift point", () => {
  // A finger is wide: it drifts inside the slop while it presses. The user
  // aimed at the point where he landed.
  const m = machine();
  m.down(0, 100, 200);
  m.move(40, 100 + TAP_SLOP - 1, 200);
  assert.deepEqual(m.up(80, 100 + TAP_SLOP - 1, 200),
                   [{ do: "click", button: "left", x: 100, y: 200 }]);
});

test("a drift inside the slop moves nothing at all", () => {
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.move(40, 100 + TAP_SLOP - 1, 200), []);
});

test("crossing the slop follows the cursor and clicks nothing", () => {
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.move(40, 100 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
  assert.deepEqual(m.up(80, 100 + TAP_SLOP + 1, 200), []);
});

test("the slop is a distance, not a difference per axis", () => {
  // 12 px on each axis are 17 px of travel: the gesture has moved.
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.move(40, 112, 212), [{ do: "follow", x: 112, y: 212 }]);
});

test("once it follows, it follows every move", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.move(40, 200, 200);
  assert.deepEqual(m.move(56, 201, 200), [{ do: "follow", x: 201, y: 200 }]);
  assert.deepEqual(m.move(72, 202, 200), [{ do: "follow", x: 202, y: 200 }]);
});

// --- The long press ---------------------------------------------------------

test("a still finger held long right-clicks at the landing point", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.move(300, 100 + TAP_SLOP - 1, 200);
  assert.deepEqual(m.g.expire(LONG_PRESS),
                   [{ do: "click", button: "right", x: 100, y: 200 },
                    { do: "vibrate", ms: VIBRATE_MS }]);
});

test("after the right click, the lift sends nothing", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.g.expire(LONG_PRESS);
  assert.deepEqual(m.up(LONG_PRESS + 200, 100, 200), []);
});

test("after the right click, the finger still drives the cursor", () => {
  // The context menu is open on the PC, and the user must be able to reach
  // one of its entries.
  const m = machine();
  m.down(0, 100, 200);
  m.g.expire(LONG_PRESS);
  assert.deepEqual(m.move(LONG_PRESS + 100, 300, 400),
                   [{ do: "follow", x: 300, y: 400 }]);
});

test("a right click is not a tap: it arms no drag", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.g.expire(LONG_PRESS);
  m.up(LONG_PRESS + 100, 100, 200);
  // Second tap right away, held and moved: it must follow, not drag.
  m.down(LONG_PRESS + 200, 100, 200);
  assert.deepEqual(m.move(LONG_PRESS + 400, 200, 200),
                   [{ do: "follow", x: 200, y: 200 }]);
});

test("the long press does not fire once the slop is crossed", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.move(100, 300, 200);
  assert.deepEqual(m.g.expire(LONG_PRESS), []);
});

test("the long press does not fire on an empty screen", () => {
  const m = machine();
  assert.deepEqual(m.g.expire(LONG_PRESS), []);
});

test("a timer of the previous gesture does not right-click the new one", () => {
  // The caller arms a timer on every landing. A tap lifted at 80 ms leaves
  // its timer running: it fires at 500 ms, while the NEXT gesture has been
  // pending for 300 ms only. Without the reading of `t`, that gesture would
  // right-click 200 ms too early.
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 400, 400);
  assert.deepEqual(m.g.expire(LONG_PRESS), [], "the stale timer");
  assert.deepEqual(m.g.expire(200 + LONG_PRESS).length, 2, "its own timer");
});

test("the long press does not fire twice", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.g.expire(LONG_PRESS);
  assert.deepEqual(m.g.expire(LONG_PRESS + 500), []);
});

// --- Two taps, and the drag -------------------------------------------------

test("two taps send two clicks, and nothing more", () => {
  // The double click belongs to KDE: two pairs leave, it decides.
  const m = machine();
  assert.deepEqual(tap(m, 0, 100, 200),
                   [{ do: "click", button: "left", x: 100, y: 200 }]);
  assert.deepEqual(tap(m, 200, 102, 201),
                   [{ do: "click", button: "left", x: 102, y: 201 }]);
});

test("the second tap held and moved presses left, then follows", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  assert.deepEqual(m.down(200, 102, 201), []);
  // The press carries the LANDING of the second tap, and it leaves at the
  // crossing of the slop.
  assert.deepEqual(m.move(300, 102 + TAP_SLOP + 1, 201),
                   [{ do: "press", button: "left", x: 102, y: 201 },
                    { do: "follow", x: 102 + TAP_SLOP + 1, y: 201 }]);
});

test("the drag presses only once, then follows", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 200, 200);
  assert.deepEqual(m.move(316, 210, 200), [{ do: "follow", x: 210, y: 200 }]);
});

test("the drag releases on the lift, at the point it was lifted", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  assert.deepEqual(m.up(400, 310, 410),
                   [{ do: "release", button: "left", x: 310, y: 410 }]);
});

test("a second tap that never moves is a tap, not a drag", () => {
  // Held still then lifted: it sends its click, and there is nothing to
  // undo. The long press stays suppressed.
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  assert.deepEqual(m.g.expire(200 + LONG_PRESS), []);
  assert.deepEqual(m.up(200 + LONG_PRESS + 100, 100, 200),
                   [{ do: "click", button: "left", x: 100, y: 200 }]);
});

test("a drag that ends forgets its first tap", () => {
  // The release of a drag is not a tap. Without that, the tap that armed the
  // drag would still be fresh when the finger lands again, and the next move
  // would drag a second time — an object moved on the desktop, which the
  // design refuses.
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(100, 100, 200);
  m.move(150, 300, 200);
  m.up(200, 300, 200);

  m.down(250, 100, 200);
  assert.deepEqual(m.move(300, 100 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

test("a second tap too late does not arm the drag", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(80 + DOUBLE_TAP_TIME + 1, 100, 200);
  assert.deepEqual(m.move(500, 300, 200), [{ do: "follow", x: 300, y: 200 }]);
});

test("a second tap too far does not arm the drag", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100 + DOUBLE_TAP_SLOP + 1, 200);
  assert.deepEqual(m.move(300, 300, 200), [{ do: "follow", x: 300, y: 200 }]);
});

test("the window of the second tap starts at the LIFT of the first", () => {
  // A long first tap must not eat the window of the pair: what the user
  // feels is the silence between the two, not the length of the first.
  const m = machine();
  m.down(0, 100, 200);
  m.up(400, 100, 200);
  m.down(400 + DOUBLE_TAP_TIME - 1, 100, 200);
  assert.deepEqual(m.move(700, 100 + TAP_SLOP + 1, 200),
                   [{ do: "press", button: "left", x: 100, y: 200 },
                    { do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

test("a third tap can arm a drag too", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  tap(m, 200, 100, 200);
  m.down(400, 100, 200);
  assert.deepEqual(m.move(500, 100 + TAP_SLOP + 1, 200),
                   [{ do: "press", button: "left", x: 100, y: 200 },
                    { do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

// --- Several fingers --------------------------------------------------------

test("a second finger cancels the click candidate", () => {
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.g.down({ t: 100, x: 300, y: 200, fingers: 2 }), []);
  assert.deepEqual(m.g.up({ t: 200, x: 300, y: 200, fingers: 1 }), []);
  assert.deepEqual(m.g.up({ t: 240, x: 100, y: 200, fingers: 0 }), []);
});

test("a second finger cancels the long press", () => {
  // Two fingers still on the screen are a pinch that has not moved yet, not
  // a press. The second one lands EARLY and the timer fires late, so that a
  // machine which took the pinch for a new single-finger gesture would
  // right-click here: its own long press would be ripe.
  const m = machine();
  m.down(0, 100, 200);
  m.g.down({ t: 50, x: 300, y: 200, fingers: 2 });
  assert.deepEqual(m.g.expire(LONG_PRESS), [], "the timer of the first");
  assert.deepEqual(m.g.expire(50 + LONG_PRESS), [], "a timer of the pinch");
});

test("a second finger landing during a drag releases the button at once", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  assert.deepEqual(m.g.down({ t: 350, x: 500, y: 400, fingers: 2 }),
                   [{ do: "release", button: "left", x: 300, y: 400 }]);
});

test("the finger left after a pinch drives the cursor and nothing else", () => {
  const m = machine();
  m.g.down({ t: 0, x: 100, y: 200, fingers: 1 });
  m.g.down({ t: 50, x: 300, y: 200, fingers: 2 });
  m.g.move({ t: 100, x: 320, y: 200, fingers: 2 });
  // One finger lifted: the other one stays down.
  assert.deepEqual(m.g.up({ t: 200, x: 320, y: 200, fingers: 1 }), []);
  // It moves the cursor…
  assert.deepEqual(m.g.move({ t: 300, x: 400, y: 200, fingers: 1 }),
                   [{ do: "follow", x: 400, y: 200 }]);
  // …it never right-clicks…
  assert.deepEqual(m.g.expire(200 + LONG_PRESS), []);
  // …and its lift clicks nothing.
  assert.deepEqual(m.g.up({ t: 400, x: 400, y: 200, fingers: 0 }), []);
});

test("the finger left after a pinch arms no drag either", () => {
  const m = machine();
  m.g.down({ t: 0, x: 100, y: 200, fingers: 1 });
  m.g.down({ t: 50, x: 300, y: 200, fingers: 2 });
  m.g.up({ t: 100, x: 300, y: 200, fingers: 1 });
  m.g.up({ t: 150, x: 300, y: 200, fingers: 0 });
  // That lift was not a tap: the next finger must not drag.
  m.down(200, 300, 200);
  assert.deepEqual(m.move(300, 300 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 300 + TAP_SLOP + 1, y: 200 }]);
});

test("three fingers cancel everything, and a drag releases", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  assert.deepEqual(m.g.down({ t: 350, x: 500, y: 400, fingers: 3 }),
                   [{ do: "release", button: "left", x: 300, y: 400 }]);
  assert.deepEqual(m.g.expire(350 + LONG_PRESS), []);
});

// --- The glide of the inertia -----------------------------------------------

test("a finger landing on a gliding image clicks nothing", () => {
  const m = machine();
  m.down(0, 100, 200, { gliding: true });
  assert.deepEqual(m.up(80, 100, 200), []);
});

test("a finger that stopped a glide arms no drag", () => {
  const m = machine();
  m.down(0, 100, 200, { gliding: true });
  m.up(80, 100, 200);
  m.down(200, 100, 200);
  assert.deepEqual(m.move(300, 100 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

test("a finger that stopped a glide never right-clicks", () => {
  const m = machine();
  m.down(0, 100, 200, { gliding: true });
  assert.deepEqual(m.g.expire(LONG_PRESS), []);
});

test("a finger that stopped a glide still drives the cursor", () => {
  const m = machine();
  m.down(0, 100, 200, { gliding: true });
  assert.deepEqual(m.move(100, 300, 200), [{ do: "follow", x: 300, y: 200 }]);
});

// --- A gesture taken back in flight ----------------------------------------

test("a finger cut while it stays down is taken back by its next move", () => {
  // `blur` on a notification cuts the gesture, and no lift ever comes. The
  // finger must not stay dead until it is lifted.
  const m = machine();
  m.down(0, 100, 200);
  m.g.cancel();
  // The first move only places the reference, like a landing.
  assert.deepEqual(m.move(100, 300, 200), []);
  assert.deepEqual(m.move(200, 300 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 300 + TAP_SLOP + 1, y: 200 }]);
});

test("the finger taken back needs the slop, like any other", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.g.cancel();
  m.move(100, 300, 200);
  assert.deepEqual(m.move(200, 300 + TAP_SLOP - 1, 200), []);
});

test("the finger taken back clicks nothing at all", () => {
  // We did not see it land: neither where, nor when. A click would be a
  // click the user never asked for.
  const m = machine();
  m.down(0, 100, 200);
  m.g.cancel();
  m.move(100, 300, 200);
  assert.deepEqual(m.g.expire(100 + LONG_PRESS), [], "no right click");
  assert.deepEqual(m.up(300, 300, 200), [], "and no left click");
});

test("a move with no gesture at all is taken back the same way", () => {
  const m = machine();
  assert.deepEqual(m.move(0, 100, 200), []);
  assert.deepEqual(m.move(100, 100 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

// --- Cancellation -----------------------------------------------------------

test("a cancellation during a drag releases the button", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  assert.deepEqual(m.g.cancel(),
                   [{ do: "release", button: "left", x: 300, y: 400 }]);
});

test("a cancellation outside a drag releases nothing", () => {
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.g.cancel(), []);
});

test("a cancellation forgets the tap: the next one does not drag", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.g.cancel();
  m.down(200, 100, 200);
  assert.deepEqual(m.move(300, 100 + TAP_SLOP + 1, 200),
                   [{ do: "follow", x: 100 + TAP_SLOP + 1, y: 200 }]);
});

test("a cancellation kills the click and the long press", () => {
  const m = machine();
  m.down(0, 100, 200);
  m.g.cancel();
  assert.deepEqual(m.g.expire(LONG_PRESS), []);
  assert.deepEqual(m.up(300, 100, 200), []);
});

test("a cancellation releases only once", () => {
  const m = machine();
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  m.g.cancel();
  assert.deepEqual(m.g.cancel(), []);
});

// --- What the caller must know ---------------------------------------------

test("held() names the button that is down, for the safety release", () => {
  const m = machine();
  assert.equal(m.g.held(), null);
  tap(m, 0, 100, 200);
  m.down(200, 100, 200);
  m.move(300, 300, 400);
  assert.equal(m.g.held(), "left");
  m.up(400, 300, 400);
  assert.equal(m.g.held(), null);
});

test("a number that is not usable changes nothing", () => {
  const m = machine();
  m.down(0, 100, 200);
  assert.deepEqual(m.move(Number.NaN, 300, 200), []);
  assert.deepEqual(m.move(100, Number.POSITIVE_INFINITY, 200), []);
  // The gesture is still a tap: nothing was applied.
  assert.deepEqual(m.up(80, 100, 200),
                   [{ do: "click", button: "left", x: 100, y: 200 }]);
});

// --- The constants ----------------------------------------------------------

test("the constants keep their decided values", () => {
  assert.equal(TAP_SLOP, 16);
  assert.equal(LONG_PRESS, 500);
  assert.equal(DOUBLE_TAP_TIME, 300);
  assert.equal(DOUBLE_TAP_SLOP, 32);
  assert.equal(VIBRATE_MS, 10);
});
