import test from "node:test";
import assert from "node:assert/strict";

import {
  FLING_WINDOW,
  FLING_IDLE,
  MIN_FLING_SPAN,
  FLING_MIN_SPEED,
  GLIDE_MIN_SPEED,
  MAX_FLING_SPEED,
  MAX_SAMPLES,
  INERTIA,
  createFlingTracker,
  glideStep,
} from "../../src/deskrtc/web/momentum.js";
import { MAX_DT } from "../../src/deskrtc/web/mouse.js";

const near = (a, b, tolerance = 1e-9) =>
  assert.ok(Math.abs(a - b) <= tolerance, `${a} ≠ ${b} (within ${tolerance})`);

/** Tracker fed with `points`, then the velocity read at `now`. */
function velocityOf(points, now) {
  const tracker = createFlingTracker();
  for (const [t, x, y] of points) tracker.push(t, x, y);
  return tracker.velocity(now);
}

// --- The flick velocity -----------------------------------------------------

test("two points give the velocity of the straight line between them", () => {
  // 100 px in 50 ms is 2000 px/s.
  const v = velocityOf([[0, 0, 0], [0.05, 100, 0]], 0.05);
  near(v.vx, 2000);
  near(v.vy, 0);
});

test("the two axes are measured together", () => {
  const v = velocityOf([[0, 0, 0], [0.05, -100, 50]], 0.05);
  near(v.vx, -2000);
  near(v.vy, 1000);
});

test("only the points of the window count", () => {
  // The first point is outside the window: it must not damp anything. The
  // measure is therefore the one of the last 50 ms, 2000 px/s, and not the
  // average since the start of the drag.
  const old = 1 - FLING_WINDOW - 0.1;
  const v = velocityOf([[old, 0, 0], [0.95, 0, 0], [1, 100, 0]], 1);
  near(v.vx, 2000);
});

/**
 * A drag of 2000 px/s sampled at 60 Hz, then a hold of `hold` seconds before
 * the lift. Returns the velocity read at the lift.
 *
 * A real gesture gives one sample per frame. A hold produces no sample at
 * all: it is only visible in the gap between the last one and the lift.
 */
function dragThenHold(hold) {
  const points = [];
  for (let i = 0; i < 4; i += 1) points.push([i * 0.016, i * 32, 0]);
  return velocityOf(points, 3 * 0.016 + hold);
}

test("a finger stopped before the lift does not fling", () => {
  // The gesture that aims: the finger drags, stops on the target, then
  // lifts. The image must stay where the finger left it.
  assert.deepEqual(dragThenHold(FLING_IDLE + 0.001), { vx: 0, vy: 0 });
});

test("a hold shorter than the idle delay still flings", () => {
  near(dragThenHold(FLING_IDLE - 0.001).vx, 2000);
});

test("a pause inside the window damps the velocity", () => {
  // 100 px travelled, then 50 ms of hold, inside the window: the measure
  // divides by the WHOLE span, not by the moving part alone. The flick is
  // therefore half as fast as the same travel without the pause.
  const moving = velocityOf([[0, 0, 0], [0.05, 100, 0]], 0.05);
  const paused = velocityOf([[0, 0, 0], [0.05, 100, 0], [0.1, 100, 0]], 0.1);
  near(paused.vx, moving.vx / 2);
});

test("one single point gives nothing", () => {
  assert.deepEqual(velocityOf([[0, 10, 10]], 0), { vx: 0, vy: 0 });
});

test("no point gives nothing", () => {
  assert.deepEqual(velocityOf([], 0), { vx: 0, vy: 0 });
});

test("points of the same instant give nothing", () => {
  // The clock of the browser can deliver two events with the same timestamp.
  // Dividing by that span would give an infinite velocity.
  const v = velocityOf([[1, 0, 0], [1, 60, 0], [1, 120, 0]], 1);
  assert.deepEqual(v, { vx: 0, vy: 0 });
});

test("a span shorter than the minimum gives nothing", () => {
  const t = MIN_FLING_SPAN / 2;
  assert.deepEqual(velocityOf([[0, 0, 0], [t, 10, 0]], t), { vx: 0, vy: 0 });
});

test("a slow drag does not fling", () => {
  // Below the threshold, the glide would be a drift of a few pixels after the
  // finger: the image must stop with the finger.
  const slow = (FLING_MIN_SPEED - 1) * 0.05;
  assert.deepEqual(velocityOf([[0, 0, 0], [0.05, slow, 0]], 0.05),
                   { vx: 0, vy: 0 });
});

test("a drag just above the threshold flings", () => {
  const fast = (FLING_MIN_SPEED + 1) * 0.05;
  const v = velocityOf([[0, 0, 0], [0.05, fast, 0]], 0.05);
  near(v.vx, FLING_MIN_SPEED + 1);
});

test("the velocity is capped, and the direction is kept", () => {
  // A single mad event — a clock that jumps, a browser that coalesces — must
  // not throw the image across the desktop.
  const v = velocityOf([[0, 0, 0], [0.01, 3000, 4000]], 0.01);
  const speed = Math.hypot(v.vx, v.vy);
  near(speed, MAX_FLING_SPEED, 1e-6);
  // 3:4:5 triangle: the direction survives the cap.
  near(v.vx / speed, 0.6, 1e-9);
  near(v.vy / speed, 0.8, 1e-9);
});

test("the window is measured from the lift, not from the last sample", () => {
  // Every sample here is inside the window of the LAST push. The lift comes
  // later: the oldest one falls out of the window, and it must no longer damp
  // the measure. Mutation: without the filter of `velocity`, the span is the
  // whole 90 ms and the flick reads 1556 px/s instead of 2000.
  const points = [[0, 0, 0], [0.02, 0, 0], [0.09, 140, 0]];
  near(velocityOf(points, 0.105).vx, 2000);
});

test("a long drag only keeps the samples of the window", () => {
  // Two seconds of drag at 60 Hz are 120 events. The tracker must not grow
  // with the gesture: the measure never needs more than the last 100 ms.
  const tracker = createFlingTracker();
  for (let i = 0; i < 120; i += 1) tracker.push(i * 0.016, i * 10, 0);
  assert.ok(tracker.size() <= Math.ceil(FLING_WINDOW / 0.016) + 1,
            `${tracker.size()} samples kept`);
});

test("a point that is not a finite number is refused", () => {
  const tracker = createFlingTracker();
  tracker.push(0, 0, 0);
  tracker.push(0.05, Number.NaN, 10);
  tracker.push(0.05, 10, Number.POSITIVE_INFINITY);
  tracker.push(Number.NaN, 10, 10);
  assert.equal(tracker.size(), 1);
});

test("a velocity asked at an impossible instant gives nothing", () => {
  const v = velocityOf([[0, 0, 0], [0.05, 300, 0]], Number.NaN);
  assert.deepEqual(v, { vx: 0, vy: 0 });
});

test("clear empties the samples", () => {
  const tracker = createFlingTracker();
  tracker.push(0, 0, 0);
  tracker.push(0.05, 100, 0);
  tracker.clear();
  assert.equal(tracker.size(), 0);
  assert.deepEqual(tracker.velocity(0.05), { vx: 0, vy: 0 });
});

test("the bound drops the oldest samples, never the newest", () => {
  // A frozen clock keeps every sample inside the window: without the bound,
  // a long drag would make the list grow without any end.
  const tracker = createFlingTracker();
  const total = MAX_SAMPLES * 4;
  for (let i = 0; i < total; i += 1) tracker.push(1, i, 0);
  assert.equal(tracker.size(), MAX_SAMPLES);

  const end = total - 1 + 100;
  tracker.push(1.05, end, 0);
  assert.equal(tracker.size(), MAX_SAMPLES);
  // That last push evicted one more sample: the survivors run from
  // `total − MAX_SAMPLES + 1` to `total − 1`, plus the new point. The flick
  // is measured between the two ends of what is left.
  const oldest = total - MAX_SAMPLES + 1;
  near(tracker.velocity(1.05).vx, (end - oldest) / 0.05);
});

// --- The glide --------------------------------------------------------------

/** One step of 16 ms, the usual frame of a screen at 60 Hz. */
const step = (overrides = {}) =>
  glideStep({ vx: 1000, vy: 0, dt: 0.016, timeConstant: 0.5, ...overrides });

test("the first frame moves nothing, and does not stop the glide", () => {
  // The trap of `edgeScroll`: the first frame of a cycle has no elapsed time.
  // A `moving` that depended on `dt` would stop the loop before it started.
  const s = step({ dt: 0 });
  assert.equal(s.dx, 0);
  assert.equal(s.dy, 0);
  assert.equal(s.vx, 1000);
  assert.equal(s.moving, true);
});

// `dt` of `MAX_DT` and `tau` of 0.2 s: the exponent is exactly −0.5, and the
// frame is the longest one that is not capped.
test("the velocity decays by exp(-dt/tau)", () => {
  const s = step({ dt: MAX_DT, timeConstant: 0.2 });
  near(s.vx, 1000 * Math.exp(-0.5));
});

test("the move of a step is the integral of the velocity", () => {
  // v0 × tau × (1 − exp(−dt/tau)), and not v0 × dt: the velocity falls
  // DURING the frame.
  const s = step({ dt: MAX_DT, timeConstant: 0.2 });
  near(s.dx, 1000 * 0.2 * (1 - Math.exp(-0.5)));
});

test("the two axes glide together, each one with its sign", () => {
  const s = step({ vx: -1000, vy: 500, dt: 0.1, timeConstant: 0.4 });
  assert.ok(s.dx < 0 && s.vx < 0);
  assert.ok(s.dy > 0 && s.vy > 0);
  // Same decay on both axes: the direction of the glide does not turn.
  near(s.vx / -1000, s.vy / 500);
});

/** Plays a whole glide and returns the travel and the number of frames. */
function fullGlide({ vx = 2000, vy = 0, dt = 0.016, timeConstant = 0.5 } = {}) {
  let v = { vx, vy };
  let travel = { x: 0, y: 0 };
  let frames = 0;
  let moving = true;
  while (moving && frames < 10000) {
    const s = glideStep({ ...v, dt: frames === 0 ? 0 : dt, timeConstant });
    v = { vx: s.vx, vy: s.vy };
    travel = { x: travel.x + s.dx, y: travel.y + s.dy };
    moving = s.moving;
    frames += 1;
  }
  return { travel, frames };
}

test("the travel of a whole glide is v0 × tau, minus the tail cut off", () => {
  // The exact integral gives v0 × tau. The glide stops under
  // `GLIDE_MIN_SPEED`, so the missing tail is GLIDE_MIN_SPEED × tau.
  const { travel } = fullGlide({ vx: 2000, timeConstant: 0.5 });
  const whole = 2000 * 0.5;
  const tail = GLIDE_MIN_SPEED * 0.5;
  near(travel.x, whole - tail, 1);
});

test("the travel does not depend on the frame rate", () => {
  const at60 = fullGlide({ dt: 1 / 60 }).travel.x;
  const at120 = fullGlide({ dt: 1 / 120 }).travel.x;
  const at30 = fullGlide({ dt: 1 / 30 }).travel.x;
  near(at120, at60, 1);
  near(at30, at60, 1);
  // The slower screen takes fewer frames for the same travel.
  assert.ok(fullGlide({ dt: 1 / 120 }).frames
            > fullGlide({ dt: 1 / 30 }).frames);
});

test("a bigger time constant glides further", () => {
  const shortGlide = fullGlide({ timeConstant: 0.2 }).travel.x;
  const longGlide = fullGlide({ timeConstant: 0.8 }).travel.x;
  assert.ok(longGlide > shortGlide * 3, `${longGlide} vs ${shortGlide}`);
});

test("the glide stops under the minimal speed", () => {
  const s = step({ vx: GLIDE_MIN_SPEED / 2, vy: 0, dt: 0.016 });
  assert.equal(s.moving, false);
  // The last move is still applied: the image does not jump back.
  assert.ok(s.dx > 0);
});

test("the minimal speed counts the two axes together", () => {
  // Two components under the threshold, but a speed above it: the glide goes
  // on. A test per axis would have let a diagonal die too early.
  const half = GLIDE_MIN_SPEED * 0.8;
  const s = glideStep({ vx: half, vy: half, dt: 0, timeConstant: 0.5 });
  assert.equal(s.moving, true);
});

test("`moving` looks at the speed that is LEFT, not at the one that came in", () => {
  // A long frame can cross the threshold in one single step. Reporting the
  // speed of the entry would ask for one more frame for nothing.
  const s = glideStep({
    vx: GLIDE_MIN_SPEED * 1.01, vy: 0, dt: 0.1, timeConstant: 0.05,
  });
  assert.ok(s.dx > 0);
  assert.equal(s.moving, false);
});

test("a negative elapsed time moves nothing, and does not speed up", () => {
  // `requestAnimationFrame` gives growing timestamps. A clock put back would
  // give `dt < 0`, and the exponential would then MULTIPLY the speed: the
  // image would fly away instead of stopping.
  assert.deepEqual(step({ dt: -0.5 }),
                   { vx: 1000, vy: 0, dx: 0, dy: 0, moving: true });
});

test("no time constant, no inertia", () => {
  // The slider of the Settings pane goes down to 0: that is the off position.
  for (const timeConstant of [0, -1]) {
    const s = step({ timeConstant });
    assert.deepEqual(s, { vx: 0, vy: 0, dx: 0, dy: 0, moving: false });
  }
});

test("a frame longer than the cap does not teleport the image", () => {
  // A tab in the background receives no frame. On its return, the elapsed
  // time can be several seconds: the whole glide would apply in one jump.
  const capped = step({ dt: MAX_DT });
  const huge = step({ dt: 5 });
  assert.deepEqual(huge, capped);
});

test("a value that is not a finite number stops everything", () => {
  const zero = { vx: 0, vy: 0, dx: 0, dy: 0, moving: false };
  assert.deepEqual(step({ vx: Number.NaN }), zero);
  assert.deepEqual(step({ vy: Number.POSITIVE_INFINITY }), zero);
  assert.deepEqual(step({ dt: Number.NaN }), zero);
  assert.deepEqual(step({ timeConstant: Number.NaN }), zero);
});

test("the default time constant applies when none is given", () => {
  const s = glideStep({ vx: 1000, vy: 0, dt: 0.1 });
  near(s.vx, 1000 * Math.exp(-0.1 / INERTIA));
});

// --- The constants ----------------------------------------------------------

test("the constants keep their measured values", () => {
  // Pinned: a change of one of them changes the feel of the gesture on the
  // phone, and no other test would fail.
  assert.equal(FLING_WINDOW, 0.1);
  assert.equal(FLING_IDLE, 0.06);
  assert.equal(MIN_FLING_SPAN, 0.005);
  assert.equal(FLING_MIN_SPEED, 80);
  assert.equal(GLIDE_MIN_SPEED, 24);
  assert.equal(MAX_FLING_SPEED, 8000);
  assert.equal(MAX_SAMPLES, 32);
  assert.equal(INERTIA, 0.35);
});
