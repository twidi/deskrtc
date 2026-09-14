import test from "node:test";
import assert from "node:assert/strict";

import {
  MAX_DT,
  ZONES_PER_SECOND,
  MOUSE_EDGE_BAND,
  TOUCH_EDGE_BAND,
  edgeScroll,
} from "../../src/deskrtc/web/mouse.js";
import { View } from "../../src/deskrtc/web/zoom.js";

/** Zone of 800×600, band of 16 px, one frame of 100 ms. */
function edge(x, y, overrides = {}) {
  return edgeScroll({
    x, y, zoneWidth: 800, zoneHeight: 600, band: 16, dt: 0.1,
    ...overrides,
  });
}

/** The move alone: `atEdge` has its own tests. */
function motion(x, y, overrides = {}) {
  const { dx, dy } = edge(x, y, overrides);
  return { dx, dy };
}

test("at the centre, nothing scrolls", () => {
  assert.deepEqual(motion(400, 300), { dx: 0, dy: 0 });
});

test("at 3 % from the edge, nothing scrolls", () => {
  // The request is explicit: the scroll must not happen by accident. 24 px
  // out of 800 is 3 %, and it is outside the band of 16.
  assert.deepEqual(motion(24, 300), { dx: 0, dy: 0 });
  assert.deepEqual(motion(776, 300), { dx: 0, dy: 0 });
});

test("at the left edge, the image slides to the right", () => {
  // Sliding the image to the RIGHT discovers what is on the LEFT.
  const { dx, dy } = edge(2, 300);
  assert.equal(dx, ZONES_PER_SECOND * 800 * 0.1);
  assert.equal(dy, 0);
});

test("at the right edge, the image slides to the left", () => {
  const { dx, dy } = edge(798, 300);
  assert.equal(dx, -ZONES_PER_SECOND * 800 * 0.1);
  assert.equal(dy, 0);
});

test("at the top edge, the image slides downwards", () => {
  const { dx, dy } = edge(400, 1);
  assert.equal(dx, 0);
  assert.equal(dy, ZONES_PER_SECOND * 600 * 0.1);
});

test("at the bottom edge, the image slides upwards", () => {
  const { dx, dy } = edge(400, 599);
  assert.equal(dx, 0);
  assert.equal(dy, -ZONES_PER_SECOND * 600 * 0.1);
});

test("in a corner, both axes scroll", () => {
  const { dx, dy } = edge(1, 1);
  assert.ok(dx > 0);
  assert.ok(dy > 0);
});

test("the band is exactly `band` pixels wide", () => {
  assert.equal(edge(15.9, 300).dx > 0, true);
  assert.equal(edge(16, 300).dx, 0);
  assert.equal(edge(784, 300).dx, 0);
  assert.equal(edge(784.1, 300).dx < 0, true);
});

test('a zone narrower than two bands stays "at the edge"', () => {
  // The move cancels itself out, but the pointer IS at the edge. `atEdge`
  // says it, and that is all this module decides: `app.js` adds its own
  // conditions, and it does stop here, for lack of a move. The resize, for
  // its part, restarts the loop through `requestFrame()`.
  assert.equal(edge(10, 300, { zoneWidth: 20, band: 16 }).atEdge, true);
});

test("a pointer that has left the zone stays in its band", () => {
  // The finger often passes the edge of the screen by a few pixels.
  assert.ok(edge(-5, 300).dx > 0);
  assert.ok(edge(805, 300).dx < 0);
});

test("the speed is a fraction of the zone, not a fixed number of pixels", () => {
  assert.equal(edge(1, 300, { zoneWidth: 800 }).dx,
               ZONES_PER_SECOND * 800 * 0.1);
  assert.equal(edge(1, 300, { zoneWidth: 1600 }).dx,
               ZONES_PER_SECOND * 1600 * 0.1);
});

test("the speed on screen does not depend on the zoom", () => {
  // `edgeScroll` receives NO zoom: its output is in screen pixels, and it
  // only depends on the zone. The perceived speed is therefore the same at 2×
  // and at 8×. In DESKTOP pixels, it is four times slower at 8× — and that is
  // exactly what we want when aiming precisely.
  const slide = edge(1, 225, { zoneWidth: 800, zoneHeight: 450 }).dx;

  /** DESKTOP pixels travelled by the screen point (1, 225), at this zoom. */
  function travelled(scale) {
    const view = zoomedView(scale);
    const before = view.screenToDesktop(1, 225).x;
    view.panBy(slide, 0);
    return before - view.screenToDesktop(1, 225).x;
  }

  assert.ok(travelled(2) > 0, "the image must be able to slide at 2×");
  assert.ok(Math.abs(travelled(2) / travelled(8) - 4) < 1e-9,
            `${travelled(2)} / ${travelled(8)} ≠ 4`);
});

// --- `atEdge`: must another frame be asked for? ----------------------------

test("atEdge is true in a band, false elsewhere", () => {
  assert.equal(edge(1, 300).atEdge, true);
  assert.equal(edge(799, 300).atEdge, true);
  assert.equal(edge(400, 1).atEdge, true);
  assert.equal(edge(400, 599).atEdge, true);
  assert.equal(edge(400, 300).atEdge, false);
});

test("atEdge does not depend on the elapsed time", () => {
  // That is its whole reason to exist: the FIRST frame of a cycle has a zero
  // elapsed time, therefore a zero move. If the caller stopped there, the
  // scroll would never start.
  const r = edge(1, 300, { dt: 0 });
  assert.deepEqual({ dx: r.dx, dy: r.dy }, { dx: 0, dy: 0 });
  assert.equal(r.atEdge, true);
});

test("atEdge is false on a non-conforming input", () => {
  assert.equal(edge(NaN, 300).atEdge, false);
  assert.equal(edge(1, 300, { band: 0 }).atEdge, false);
  assert.equal(edge(1, 300, { zoneWidth: 0 }).atEdge, false);
});

test("the speed is proportional to the elapsed time", () => {
  assert.equal(edge(1, 300, { dt: 0.05 }).dx, edge(1, 300, { dt: 0.1 }).dx / 2);
});

test("a long time is capped at MAX_DT", () => {
  // Tab back in the foreground after several seconds: without a cap, the
  // image would jump from one end of the desktop to the other.
  assert.equal(edge(1, 300, { dt: 30 }).dx, edge(1, 300, { dt: MAX_DT }).dx);
});

test("a zero or negative time does nothing", () => {
  assert.deepEqual(motion(1, 1, { dt: 0 }), { dx: 0, dy: 0 });
  assert.deepEqual(motion(1, 1, { dt: -1 }), { dx: 0, dy: 0 });
});

test("a zero band disables the scroll", () => {
  assert.deepEqual(motion(0, 0, { band: 0 }), { dx: 0, dy: 0 });
});

test("a zone narrower than two bands does not scroll", () => {
  // The point is in BOTH bands at once. The two cancel each other out,
  // rather than arbitrarily choosing one direction.
  assert.equal(motion(10, 300, { zoneWidth: 20, band: 16 }).dx, 0);
});

test("a non-finite value does nothing", () => {
  for (const bad of [NaN, Infinity, -Infinity, undefined, null, "4"]) {
    assert.deepEqual(motion(bad, 300), { dx: 0, dy: 0 }, String(bad));
    assert.deepEqual(motion(1, 300, { dt: bad }), { dx: 0, dy: 0 },
                     String(bad));
  }
});

test("the speed and the time cap keep their decided value", () => {
  // Half a zone per second: set by trial, on a phone. The other tests express
  // their expectation AS A FUNCTION of this constant, so changing it would
  // not make them fall — but it would make the durations quoted at the head
  // of this module wrong.
  assert.equal(ZONES_PER_SECOND, 0.5);
  // One tenth of a second: beyond that, a tab back in the foreground would
  // make the image jump from one end of the desktop to the other.
  assert.equal(MAX_DT, 0.1);
});

test("the two bands keep their decided value", () => {
  // They are in the spec and in the head of the user: 4 px of band for a
  // mouse, 16 px for a finger. The travel from which a finger drives the
  // pointer left this module with the clicks: it is `TAP_SLOP` of
  // `clicks.js`, which governs the tap, the long press and the drag at once.
  assert.equal(MOUSE_EDGE_BAND, 4);
  assert.equal(TOUCH_EDGE_BAND, 16);
});

// --- What it gives once plugged onto the View ------------------------------

/** View 1920×1080 in a zone of 800×450, zoomed to `scale`. */
function zoomedView(scale) {
  const view = new View({ desktopWidth: 1920, desktopHeight: 1080,
                          zoneWidth: 800, zoneHeight: 450 });
  view.setScale(scale, 400, 225);
  return view;
}

test("at 1×, the edge moves nothing: there is nothing to discover", () => {
  const view = zoomedView(1);
  const before = view.transformCss();
  const { dx, dy } = edge(1, 1, { zoneWidth: 800, zoneHeight: 450 });
  view.panBy(dx, dy);
  assert.equal(view.transformCss(), before);
});

test("zoomed, the left edge discovers the left of the desktop", () => {
  const view = zoomedView(4);
  const before = view.visibleArea().x0;
  for (let i = 0; i < 10; i += 1) {
    const { dx, dy } = edge(1, 225, { zoneWidth: 800, zoneHeight: 450 });
    view.panBy(dx, dy);
  }
  assert.ok(view.visibleArea().x0 < before);
});

test("the scroll stops at the edge of the desktop", () => {
  const view = zoomedView(4);
  // Enough frames to pass the left edge of the desktop by a wide margin.
  for (let i = 0; i < 200; i += 1) {
    const { dx, dy } = edge(1, 225, { zoneWidth: 800, zoneHeight: 450 });
    view.panBy(dx, dy);
  }
  assert.equal(view.visibleArea().x0, 0);
});

test("the pointer follows the scroll, without the finger moving", () => {
  // The SCREEN point does not move, but the DESKTOP point under it moves to
  // the left as the image slides. That is what makes the pointer of the PC
  // advance when the finger stays stuck to the edge.
  const view = zoomedView(4);
  const before = view.screenToDesktop(1, 225).x;
  const { dx, dy } = edge(1, 225, { zoneWidth: 800, zoneHeight: 450 });
  view.panBy(dx, dy);
  assert.ok(view.screenToDesktop(1, 225).x < before);
});
