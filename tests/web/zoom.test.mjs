// Tests of `src/deskrtc/web/zoom.js`, under `node --test`. Zero dependency.
//
// `zoom.js` is pure computation: no DOM, no `window`. That is deliberate,
// because the zoom state will later serve to convert a tap on the phone into
// desktop coordinates. It must therefore be testable here, cold.
import test from "node:test";
import assert from "node:assert/strict";

import { View } from "../../src/deskrtc/web/zoom.js";

// Desktop 1920x1080 in a square zone: letterbox at the top and the bottom.
// base = min(900/1920, 900/1080) = 0.46875
const SQUARE = {
  desktopWidth: 1920, desktopHeight: 1080,
  zoneWidth: 900, zoneHeight: 900,
};

// Zone with the same ratio as the desktop: no letterbox. base = 0.5
const EXACT = {
  desktopWidth: 1920, desktopHeight: 1080,
  zoneWidth: 960, zoneHeight: 540,
};

const near = (a, b, tolerance = 1e-6) =>
  assert.ok(Math.abs(a - b) <= tolerance, `${a} ≠ ${b} (within ${tolerance})`);

test("scale 1: the whole image fits in the zone, centred", () => {
  const view = new View(SQUARE);
  assert.equal(view.scale, 1);
  near(view.base(), 0.46875);
  // Constraining axis: stuck to the edge. Free axis: centred.
  near(view.tx, 0);
  near(view.ty, (900 - 0.46875 * 1080) / 2); // 196.875
  assert.deepEqual(view.visibleArea(),
    { x0: 0, y0: 0, x1: 1920, y1: 1080, width: 1920, height: 1080 });
  const centre = view.screenToDesktop(450, 450);
  near(centre.x, 960);
  near(centre.y, 540);
});

test("the letterbox does not exist when the ratios coincide", () => {
  const view = new View(EXACT);
  near(view.base(), 0.5);
  near(view.tx, 0);
  near(view.ty, 0);
  assert.deepEqual(view.visibleArea(),
    { x0: 0, y0: 0, x1: 1920, y1: 1080, width: 1920, height: 1080 });
});

test("zoomBy keeps the desktop point under the cursor", () => {
  // Zone without letterbox: the image covers the whole zone after the zoom,
  // so no clamping comes to thwart the anchor point.
  for (const [x, y] of [[480, 270], [0, 0], [120, 500], [959, 12], [733.5, 401.25]]) {
    const view = new View(EXACT);
    const point = view.screenToDesktop(x, y);
    view.zoomBy(2, x, y);
    const back = view.desktopToScreen(point.x, point.y);
    near(back.x, x);
    near(back.y, y);
  }
  const view = new View(SQUARE);
  view.zoomBy(2, 450, 450);
  assert.equal(view.scale, 2);
  assert.deepEqual(view.visibleArea(),
    { x0: 480, y0: 60, x1: 1440, y1: 1020, width: 960, height: 960 });
});

test("the clamping wins over the anchor point", () => {
  // Zoom around a high point in the image: keeping that point under the
  // cursor would leave an empty band under the image. The invariant wins.
  const view = new View(SQUARE);
  const point = view.screenToDesktop(120, 300);
  view.zoomBy(2, 120, 300);
  near(view.ty, 0);              // stuck at the top, no gap
  const back = view.desktopToScreen(point.x, point.y);
  near(back.x, 120);             // the free axis, for its part, held
  assert.ok(back.y < 300, `${back.y} should have slid upwards`);
});

test("zoomBy 2 halves the visible area when there is no letterbox", () => {
  const view = new View(EXACT);
  const before = view.visibleArea();
  view.zoomBy(2, 480, 270);
  const after = view.visibleArea();
  assert.equal(after.width, before.width / 2);
  assert.equal(after.height, before.height / 2);
  assert.deepEqual(after,
    { x0: 480, y0: 270, x1: 1440, y1: 810, width: 960, height: 540 });
});

test("a huge pan touches the edge without ever passing it", () => {
  const view = new View(SQUARE);
  view.zoomBy(2, 450, 450);

  view.panBy(1e6, 1e6);
  let visible = view.visibleArea();
  assert.equal(visible.x0, 0);
  assert.equal(visible.y0, 0);
  near(view.tx, 0);
  near(view.ty, 0);

  view.panBy(-1e6, -1e6);
  visible = view.visibleArea();
  assert.equal(visible.x1, 1920);
  assert.equal(visible.y1, 1080);
  near(view.tx, 900 - 0.9375 * 1920);
  near(view.ty, 900 - 0.9375 * 1080);
});

test("scale stays in [1, scaleMax]", () => {
  const view = new View(SQUARE);
  view.setScale(1000, 450, 450);
  assert.equal(view.scale, 8);
  view.zoomBy(100, 450, 450);
  assert.equal(view.scale, 8);
  view.setScale(-3, 450, 450);
  assert.equal(view.scale, 1);

  const capped = new View({ ...SQUARE, scaleMax: 3 });
  capped.zoomBy(10, 0, 0);
  assert.equal(capped.scale, 3);
});

test("zooming out at scale 1 changes nothing", () => {
  const view = new View(SQUARE);
  const before = view.transformCss();
  view.zoomBy(0.1, 100, 800);
  assert.equal(view.scale, 1);
  assert.equal(view.transformCss(), before);
  assert.deepEqual(view.visibleArea(),
    { x0: 0, y0: 0, x1: 1920, y1: 1080, width: 1920, height: 1080 });
});

test("a pan at scale 1 does not move the image", () => {
  const view = new View(SQUARE);
  const before = view.transformCss();
  view.panBy(-300, 250);
  assert.equal(view.transformCss(), before);
});

test("round trip screen → desktop → screen", () => {
  const view = new View(SQUARE);
  view.zoomBy(3.7, 231, 619);
  view.panBy(-41, 17);
  for (const [x, y] of [[0, 0], [450, 450], [899, 899], [12.5, 733.25]]) {
    const desktop = view.screenToDesktop(x, y);
    const back = view.desktopToScreen(desktop.x, desktop.y);
    near(back.x, x);
    near(back.y, y);
  }
});

test("screenToDesktop is not clamped: the letterbox falls outside the image", () => {
  const view = new View(SQUARE);
  const top = view.screenToDesktop(450, 0);
  assert.ok(top.y < 0, `${top.y} should be negative`);
  const bottom = view.screenToDesktop(450, 900);
  assert.ok(bottom.y > 1080, `${bottom.y} should exceed 1080`);
});

test("fit restores the initial state", () => {
  const view = new View(SQUARE);
  const start = view.transformCss();
  view.zoomBy(5, 700, 200);
  view.panBy(-120, 90);
  assert.notEqual(view.transformCss(), start);
  view.fit();
  assert.equal(view.scale, 1);
  assert.equal(view.transformCss(), start);
  assert.deepEqual(view.visibleArea(),
    { x0: 0, y0: 0, x1: 1920, y1: 1080, width: 1920, height: 1080 });
});

test("resize keeps the desktop point at the centre and the scale", () => {
  const view = new View(SQUARE);
  view.zoomBy(2, 450, 450);
  const before = view.screenToDesktop(450, 450);
  view.resize({ zoneWidth: 600, zoneHeight: 600 });
  assert.equal(view.scale, 2);
  near(view.base(), 0.3125);
  const after = view.screenToDesktop(300, 300);
  near(after.x, before.x);
  near(after.y, before.y);
});

test("resize re-centres the letterbox at scale 1", () => {
  const view = new View(SQUARE);
  view.resize({ zoneWidth: 1920, zoneHeight: 1080 });
  near(view.tx, 0);
  near(view.ty, 0);
  assert.equal(view.transformCss(), "translate(0px, 0px) scale(1)");
});

test("transformCss: exact format", () => {
  const view = new View(SQUARE);
  assert.equal(view.transformCss(), "translate(0px, 196.875px) scale(0.46875)");
  view.zoomBy(2, 450, 450);
  assert.equal(view.transformCss(), "translate(-450px, -56.25px) scale(0.9375)");
});

test("no gap appears when the image is larger than the zone", () => {
  const view = new View(SQUARE);
  view.zoomBy(4, 10, 890);
  // Sweep of absurd pans: the top-left corner of the image stays above and to
  // the left of the zone, the bottom-right corner below and to the right.
  for (const [dx, dy] of [[5000, 0], [-5000, 0], [0, 5000], [0, -5000],
                          [1234, -987], [-3, 4]]) {
    view.panBy(dx, dy);
    assert.ok(view.tx <= 1e-9, `tx = ${view.tx}`);
    assert.ok(view.ty <= 1e-9, `ty = ${view.ty}`);
    assert.ok(view.tx + view.factor() * 1920 >= 900 - 1e-9);
    assert.ok(view.ty + view.factor() * 1080 >= 900 - 1e-9);
  }
});

test("the pinch: zoomBy then panBy, both fingers stay on their point", () => {
  const view = new View(SQUARE);
  view.zoomBy(3, 450, 450);
  // Two fingers, then spread and slide of the middle.
  const a = { x: 300, y: 400 }, b = { x: 600, y: 500 };
  const a2 = { x: 200, y: 350 }, b2 = { x: 700, y: 560 };
  const dist = (p, q) => Math.hypot(q.x - p.x, q.y - p.y);
  const middle = (p, q) => ({ x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 });

  const m1 = middle(a, b), m2 = middle(a2, b2);
  const point = view.screenToDesktop(m1.x, m1.y);
  view.zoomBy(dist(a2, b2) / dist(a, b), m1.x, m1.y);
  view.panBy(m2.x - m1.x, m2.y - m1.y);
  // The desktop point that was under the middle finds itself there, at the
  // new middle.
  const back = view.desktopToScreen(point.x, point.y);
  near(back.x, m2.x);
  near(back.y, m2.y);
});

test("a degenerate zone produces neither NaN nor a division by zero", () => {
  const view = new View({ ...SQUARE, zoneWidth: 0, zoneHeight: 0 });
  assert.ok(Number.isFinite(view.base()) && view.base() > 0);
  assert.ok(Number.isFinite(view.tx) && Number.isFinite(view.ty));
  const p = view.screenToDesktop(0, 0);
  assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y));
  const v = view.visibleArea();
  for (const key of ["x0", "y0", "x1", "y1", "width", "height"]) {
    assert.ok(Number.isInteger(v[key]), `${key} = ${v[key]}`);
  }
});

test("visibleArea returns integers, always inside the image", () => {
  const view = new View({ desktopWidth: 1913, desktopHeight: 1077,
                          zoneWidth: 733, zoneHeight: 411 });
  view.zoomBy(2.7183, 311, 207);
  view.panBy(-53.7, 91.3);
  const v = view.visibleArea();
  for (const key of ["x0", "y0", "x1", "y1", "width", "height"]) {
    assert.ok(Number.isInteger(v[key]), `${key} = ${v[key]}`);
  }
  assert.ok(v.x0 >= 0 && v.y0 >= 0);
  assert.ok(v.x1 <= 1913 && v.y1 <= 1077);
  assert.equal(v.width, v.x1 - v.x0);
  assert.equal(v.height, v.y1 - v.y0);
});
