import test from "node:test";
import assert from "node:assert/strict";

import {
  SCROLL_SLOP,
  centroid,
  createScroll,
  travelFromScreen,
  travelFromWheel,
} from "../../src/deskrtc/web/scroll.js";

const near = (a, b, tolerance = 1e-9) =>
  assert.ok(Math.abs(a - b) <= tolerance, `${a} ≠ ${b} (within ${tolerance})`);

/** Three fingers in a row, at the same height. */
const three = (x, y) => [{ x: x - 40, y }, { x, y }, { x: x + 40, y }];

// --- The middle of the fingers ---------------------------------------------

test("the centroid is the middle of the fingers, not the first one", () => {
  assert.deepEqual(centroid([{ x: 0, y: 0 }, { x: 30, y: 60 }]),
                   { x: 15, y: 30, count: 2 });
});

test("the centroid of three fingers counts three", () => {
  const middle = centroid(three(100, 200));
  near(middle.x, 100);
  near(middle.y, 200);
  assert.equal(middle.count, 3);
});

test("no finger, or a finger without coordinates, gives nothing", () => {
  assert.equal(centroid([]), null);
  assert.equal(centroid(null), null);
  assert.equal(centroid([{ x: 1, y: Number.NaN }]), null);
  assert.equal(centroid([{ x: 1 }]), null);
});

// --- The amount, in the space of the page ---------------------------------
//
// The reference phone: a zone of 412×915 for a video of 1920×1080, so
// `base()` is 0.2146. `factor()` is that times the zoom.
//
// What the page produces is a travel of the CONTENT, in video pixels, with
// the signs of the screen. The unit of the portal and its inversions belong
// to `inject.py`, and `tests/test_inject.py` pins them.

const BASE = Math.min(412 / 1920, 915 / 1080);

test("at factor 1 the travel of the content is the travel of the finger", () => {
  assert.deepEqual(travelFromScreen({ dx: 0, dy: 120, factor: 1 }),
                   { dx: 0, dy: 120 });
});

test("the zoom is divided out, so the content follows the finger", () => {
  // 120 screen px at zoom 1 on the phone are 559 video px of content, and
  // 559 video px seen at `factor` 0.2146 are 120 px on the screen again.
  const travel = travelFromScreen({ dx: 0, dy: 120, factor: BASE });
  near(travel.dy, 120 / BASE);
  near(travel.dy * BASE, 120);
});

test("the same travel asks for less content when the zoom grows", () => {
  const far = travelFromScreen({ dx: 0, dy: 120, factor: BASE });
  const close = travelFromScreen({ dx: 0, dy: 120, factor: BASE * 4 });
  near(close.dy, far.dy / 4);
});

test("the signs are the ones of the screen, y downwards", () => {
  // No inversion at all here: fingers that go up carry a negative travel,
  // and that is what the content must do. The portal has its own signs, and
  // they are measured in `inject.py`.
  const up = travelFromScreen({ dx: 0, dy: -120, factor: 1 });
  assert.equal(up.dy, -120);
  const right = travelFromScreen({ dx: 120, dy: 0, factor: 1 });
  assert.equal(right.dx, 120);
});

test("the speed multiplies, and nothing else does", () => {
  const plain = travelFromScreen({ dx: 60, dy: 120, factor: BASE });
  const twice = travelFromScreen({ dx: 60, dy: 120, factor: BASE, speed: 2 });
  near(twice.dx, plain.dx * 2);
  near(twice.dy, plain.dy * 2);
});

test("no margin is ever removed from a travel", () => {
  // A letterbox offsets the POSITION of a point, never the length of a
  // travel. The proof: the amount depends on nothing but the travel, the
  // factor and the speed — there is no room for a margin in the signature.
  const travel = travelFromScreen({ dx: 0, dy: 100, factor: 0.5 });
  near(travel.dy, 200);
});

test("a value that is not usable gives no travel at all", () => {
  for (const bad of [
    { dx: Number.NaN, dy: 1, factor: 1 },
    { dx: 1, dy: Number.POSITIVE_INFINITY, factor: 1 },
    { dx: 1, dy: 1, factor: Number.NaN },
    { dx: 1, dy: 1, factor: 1, speed: Number.NaN },
  ]) {
    assert.deepEqual(travelFromScreen(bad), { dx: 0, dy: 0 },
                     JSON.stringify(bad));
  }
});

test("a factor or a speed of zero gives no travel", () => {
  // `factor` is zero before the video has dimensions, and dividing by it
  // would send an infinity to the server.
  assert.deepEqual(travelFromScreen({ dx: 1, dy: 1, factor: 0 }),
                   { dx: 0, dy: 0 });
  assert.deepEqual(travelFromScreen({ dx: 1, dy: 1, factor: -1 }),
                   { dx: 0, dy: 0 });
  assert.deepEqual(travelFromScreen({ dx: 1, dy: 1, factor: 1, speed: 0 }),
                   { dx: 0, dy: 0 });
});

test("a travel of zero carries no negative zero", () => {
  // `-0` is not wrong on the wire, but it makes a payload read like a
  // mistake.
  const travel = travelFromWheel({ deltaX: 0, deltaY: 0, factor: 1 });
  assert.deepEqual(travel, { dx: 0, dy: 0 });
  assert.ok(!Object.is(travel.dx, -0) && !Object.is(travel.dy, -0));
});

// --- The wheel of the client -----------------------------------------------

test("a wheel delta is negated on its way in", () => {
  // A wheel says "scroll this way", a finger says "the content came this
  // way". One rule then serves both.
  const wheel = travelFromWheel({ deltaX: 0, deltaY: 120, factor: 1 });
  const finger = travelFromScreen({ dx: 0, dy: -120, factor: 1 });
  assert.deepEqual(wheel, finger);
});

test("the horizontal wheel asks for a horizontal travel", () => {
  const travel = travelFromWheel({ deltaX: 120, deltaY: 0, factor: 1 });
  assert.equal(travel.dy, 0);
  assert.equal(travel.dx, -120);
});

// --- The gesture -----------------------------------------------------------

/** A machine, and the tools to drive it. */
function machine() {
  const g = createScroll();
  return {
    g,
    land: (points) => g.fingers(points),
    move: (points) => g.move(points),
  };
}

test("two fingers start nothing", () => {
  const m = machine();
  assert.deepEqual(m.land([{ x: 0, y: 0 }, { x: 10, y: 0 }]), []);
  assert.equal(m.g.owns(), false);
  assert.deepEqual(m.move([{ x: 0, y: 100 }, { x: 10, y: 100 }]), []);
});

test("three fingers own the gesture from the landing", () => {
  const m = machine();
  m.land(three(100, 200));
  assert.equal(m.g.owns(), true, "the pan must not take over");
  assert.equal(m.g.scrolling(), false, "but nothing is sent yet");
});

test("inside the slop, nothing is sent", () => {
  const m = machine();
  m.land(three(100, 200));
  assert.deepEqual(m.move(three(100, 200 - SCROLL_SLOP + 1)), []);
});

test("crossing the slop places the cursor, ONCE, at the landing", () => {
  const m = machine();
  m.land(three(100, 200));
  const out = m.move(three(100, 200 - SCROLL_SLOP - 1));
  assert.deepEqual(out[0], { do: "place", x: 100, y: 200 });
  near(out[1].dy, -SCROLL_SLOP - 1);

  // The fingers drift: no second placing, ever.
  const later = m.move(three(300, 400));
  assert.deepEqual(later.map((i) => i.do), ["scroll"]);
});

test("each move sends the travel since the previous one", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));            // crosses the slop
  assert.deepEqual(m.move(three(100, 60)), [{ do: "scroll", dx: 0, dy: -40 }]);
  assert.deepEqual(m.move(three(120, 60)), [{ do: "scroll", dx: 20, dy: 0 }]);
});

test("a move with another count sends nothing", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.move([{ x: 100, y: 60 }, { x: 140, y: 60 }]), []);
});

// --- Who ends the gesture, and who throws ---------------------------------

test("a lift throws the flick, and only from a scroll in progress", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.g.lift({ vx: 0, vy: -500 }),
                   [{ do: "flick", vx: 0, vy: -500 }]);
});

test("a lift before the slop throws nothing", () => {
  const m = machine();
  m.land(three(100, 200));
  assert.deepEqual(m.g.lift({ vx: 0, vy: -500 }), []);
});

test("a lift with no velocity throws nothing", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.g.lift(null), []);
  const other = machine();
  other.land(three(100, 200));
  other.move(three(100, 100));
  assert.deepEqual(other.g.lift({ vx: 0, vy: 0 }), []);
});

test("a fourth finger ends the scroll and throws nothing", () => {
  // A landing is a gesture that says something else, and 20.4 already stops
  // a glide on one.
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.g.fingers([...three(100, 100), { x: 300, y: 100 }]), []);
  assert.equal(m.g.scrolling(), false);
  assert.deepEqual(m.move(three(100, 40)), [], "and no scroll follows");
});

test("a cancellation ends the scroll and throws nothing", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.g.cancel(), [{ do: "stop" }]);
  assert.equal(m.g.scrolling(), false);
});

test("a cancellation keeps the gesture OWNED while fingers remain", () => {
  // `touchcancel` may cancel a SUBSET of the touches. Going idle there would
  // hand the gesture back to the pinch in the middle of the hand, and would
  // let a later landing scroll at the position of the gesture before.
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  m.g.cancel();
  assert.equal(m.g.owns(), true);
  assert.deepEqual(m.move(three(100, 50)), [], "and it stays inert");

  m.g.fingers([]);
  assert.equal(m.g.owns(), false, "the empty screen is what frees it");
});

test("forget() frees the gesture at once, fingers down or not", () => {
  // The mode switched off: the pinch and the follow are all that is left in
  // that mode, and they must not stay smothered until the next lift.
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.deepEqual(m.g.forget(), [{ do: "stop" }]);
  assert.equal(m.g.owns(), false);
});

test("forget() on nothing says nothing", () => {
  assert.deepEqual(createScroll().forget(), []);
});

test("a cancellation with no gesture says nothing", () => {
  assert.deepEqual(createScroll().cancel(), []);
});

// --- Nothing re-arms until the screen is empty ----------------------------

test("3 to 2 to 3 does not start a second scroll", () => {
  // A finger bounces or replaces itself. Read without the rule, "a scroll
  // starts at three fingers" would place the cursor again in the middle of
  // the same movement of the hand.
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  m.g.lift({ vx: 0, vy: -500 });
  m.g.fingers([{ x: 60, y: 100 }, { x: 100, y: 100 }]);

  m.g.fingers(three(100, 100));
  assert.equal(m.g.scrolling(), false);
  assert.deepEqual(m.move(three(100, 40)), []);
});

test("3 to 4 to 3 does not start a second scroll", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  m.g.fingers([...three(100, 100), { x: 300, y: 100 }]);
  m.g.fingers(three(100, 100));
  assert.deepEqual(m.move(three(100, 40)), []);
});

test("the screen emptied lets the next gesture start", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  m.g.lift({ vx: 0, vy: -500 });
  m.g.fingers([]);
  assert.equal(m.g.owns(), false);

  m.land(three(100, 200));
  m.move(three(100, 100));
  assert.equal(m.g.scrolling(), true);
});

test("the gesture is owned until the screen is empty, whatever happens", () => {
  const m = machine();
  m.land(three(100, 200));
  m.move(three(100, 100));
  for (const points of [[{ x: 1, y: 1 }, { x: 2, y: 2 }],
                        [{ x: 1, y: 1 }],
                        [...three(100, 100), { x: 9, y: 9 }]]) {
    m.g.fingers(points);
    assert.equal(m.g.owns(), true, JSON.stringify(points));
  }
  m.g.fingers([]);
  assert.equal(m.g.owns(), false);
});

// --- The constants ---------------------------------------------------------

test("the slop keeps its decided value", () => {
  assert.equal(SCROLL_SLOP, 16);
});
