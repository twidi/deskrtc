// Tests of the gestures of `src/deskrtc/web/app.js`, under `node --test`.
//
// `app.js` is a module with side effects: it wires itself to the DOM and
// opens a WebSocket as soon as it is imported. These tests therefore place
// the fake DOM **before** importing it, and drive the real code through its
// own listeners. One single import for the whole file: `node --test` gives
// one process per file, so no other test sees this scenery.
//
// The touch goes through the **Touch Events** since 2026-09-11: Firefox
// Android delivers almost no `pointermove` for the second finger (counted 76
// against 5). Each `touchmove` carries `touches`, the complete and current
// list: no position can be stale.
import test from "node:test";
import assert from "node:assert/strict";

import { log } from "../../src/deskrtc/web/panel.js";
import { GLIDE_MIN_SPEED } from "../../src/deskrtc/web/momentum.js";
import { TAP_SLOP, LONG_PRESS } from "../../src/deskrtc/web/clicks.js";
import { installDom } from "./fake-dom.mjs";

const DESKTOP_WIDTH = 1920;
const DESKTOP_HEIGHT = 1080;
const ZONE_SIDE = 900;
const BASE = Math.min(ZONE_SIDE / DESKTOP_WIDTH, ZONE_SIDE / DESKTOP_HEIGHT);

const fake = installDom({
  ids: ["zone", "screen", "banner", "bar", "menu", "mouse-toggle",
  "keyboard-toggle", "clipboard", "keyboard-pane", "keyboard-text", "keyboard-report", "keyboard-mods",
  "keyboard-top", "keyboard-cluster", "keyboard-strip", "keyboard-more",
  "keyboard-secret", "keyboard-password", "keyboard-reveal",
  "keyboard-grip",
  "keyboard-board", "keyboard-edit", "keyboard-nav", "keyboard-function",
  "keyboard-pad", "keyboard-send", "keyboard-clear",
  "keyboard-actions",
        "panel", "handle", "level", "quality-now", "visible", "fit",
        "toggle-info",
        "toggle-log", "toggle-settings", "info", "log",
        "log-title", "settings", "quality-range", "quality-value",
        "speed-range", "speed-value",
        "edge-range", "edge-value", "edge-help",
        "inertia-range", "inertia-value", "fullscreen",
  "theme-system", "theme-dark", "theme-light",
        "scroll-speed-range", "scroll-speed-value",
        "scroll-inertia-range", "scroll-inertia-value", "reset"],
});

const zone = fake.elements.get("zone");
const video = fake.elements.get("screen");
// The video is INSIDE the zone, as in `index.html`. `app.js` only counts the
// touches whose target is contained in the zone — a thumb on the icon bar
// must not count as a second finger — and a finger on the video has the
// VIDEO as its target, never the zone.
zone.append(video);
zone.width = zone.height = ZONE_SIDE;
fake.elements.get("bar").width = 94;   // two icons of 44 and a gap of 6
fake.elements.get("bar").height = 44;
fake.elements.get("panel").hidden = true;
fake.elements.get("info").hidden = true;
fake.elements.get("log").hidden = true;

// `app.js` reads these globals at import. `ontouchstart` declares that the
// Touch Events exist: without it, `app.js` would accept the touch pointers as
// a fallback, and the sharing between the two families would no longer be
// tested.
globalThis.window.ontouchstart = null;
globalThis.location = { protocol: "http:", host: "example" };
/**
 * Dummy socket: it holds what it is given, and it can be driven.
 *
 * It is born OPEN, which is what the hundred tests written before the
 * reconnection expect. `open()` and `close()` play the handshake and its end
 * for the tests that need them (27), and `count` says how many `app.js`
 * has asked for since the page loaded.
 */
const sends = [];
globalThis.WebSocket = class {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 3;
  /** The socket that `app.js` opened: the tests set `bufferedAmount` on it. */
  static last = null;
  /** How many were built. A reconnection is a new one. */
  static count = 0;

  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.bufferedAmount = 0;
    WebSocket.last = this;
    WebSocket.count += 1;
  }

  send(text) { sends.push(JSON.parse(text)); }

  /** The handshake succeeded. */
  open() {
    this.readyState = 1;
    this.onopen?.();
  }

  /** The link went. */
  close(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code, reason: "" });
  }
};

/**
 * Dummy peer connection, enough to reach the states that matter (27).
 *
 * `app.js` builds one when the server sends `ice-servers`, and a media path
 * that dies is what the reconnection of 27 has to answer — the socket can
 * stay perfectly open while the video is gone.
 */
globalThis.RTCPeerConnection = class {
  static last = null;
  constructor(config) {
    this.config = config;
    this.iceConnectionState = "new";
    this.connectionState = "new";
    this.remoteDescription = null;
    this.closed = false;
    RTCPeerConnection.last = this;
  }
  close() { this.closed = true; }
  addIceCandidate() { return Promise.resolve(); }
  setRemoteDescription(d) { this.remoteDescription = d; return Promise.resolve(); }
  createAnswer() { return Promise.resolve({ type: "answer", sdp: "s" }); }
  setLocalDescription() { return Promise.resolve(); }
  getStats() { return Promise.resolve(new Map()); }

  /** The media path died. */
  iceFails() {
    this.iceConnectionState = "failed";
    this.oniceconnectionstatechange?.();
  }
  /** The same, said by the modern property. */
  connectionFails() {
    this.connectionState = "failed";
    this.onconnectionstatechange?.();
  }
};

// The import must follow the installation of the scenery: hence the
// `await import`.
await import("../../src/deskrtc/web/app.js");

// The handshake of the first socket. Without it `app.js` has never seen one
// open, and it answers the first close with "session expired" instead of
// reconnecting (27).
globalThis.WebSocket.last.open();

video.videoWidth = DESKTOP_WIDTH;
video.videoHeight = DESKTOP_HEIGHT;
video.emit("loadedmetadata");

// --- Tools ------------------------------------------------------------------

/** A dummy `Touch` on the video. The zone is at (0, 0): client = zone. */
const finger = (x, y, identifier = 0) =>
  ({ identifier, clientX: x, clientY: y, target: video });

/** A `Touch` that landed on the icon bar: it is not a finger of the image. */
const barFinger = (x, y, identifier = 9) =>
  ({ identifier, clientX: x, clientY: y,
     target: fake.elements.get("bar") });

/**
 * Emits a touch event with its complete `touches` list.
 *
 * `timeStamp` dates the event, in milliseconds, like the browser does.
 * `app.js` measures the velocity of the flick with it. The default of 0
 * freezes that clock: a gesture that gives no instant of its own therefore
 * throws nothing, and the tests written before the inertia keep their
 * meaning.
 */
const touch = (name, touches, timeStamp = 0) =>
  zone.emit(name, { touches, timeStamp });

/**
 * `transform` applied to the video, decomposed.
 *
 * `transformCss()` rounds: 3 decimals for the pixels, 6 for the factor.
 * Everything recomputed from that string therefore compares to the
 * thousandth, not to the billionth. That is the precision the browser
 * receives.
 */
function readTransform() {
  const m = video.style.transform.match(
    /translate\((-?[\d.]+)px, (-?[\d.]+)px\) scale\(([\d.]+)\)/);
  return { tx: Number(m[1]), ty: Number(m[2]), k: Number(m[3]) };
}

const currentScale = () => readTransform().k / BASE;

/** Desktop point currently under the screen point (x, y). */
function desktopUnder(x, y) {
  const { tx, ty, k } = readTransform();
  return { x: (x - tx) / k, y: (y - ty) / k };
}

/** Current screen position of a desktop point. */
function onScreen(p) {
  const { tx, ty, k } = readTransform();
  return { x: tx + k * p.x, y: ty + k * p.y };
}

/** Symmetric pinch around the centre of the zone, in one single event. */
function zoomTo(factor) {
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  touch("touchmove", [finger(450 - 50 * factor, 450, 0),
                      finger(450 + 50 * factor, 450, 1)]);
  touch("touchend", [finger(450 - 50 * factor, 450, 0)]);
  touch("touchend", []);
  log.entries.length = 0;
}

/** Releases everything and comes back to the whole image. */
function resetAll() {
  touch("touchcancel", []);
  zone.emit("pointerup", { pointerId: 1, pointerType: "mouse" });
  fake.elements.get("fit").emit("click");
  log.entries.length = 0;
}

const contains = (pattern) => log.entries.some((e) => e.includes(pattern));

/** Fires the window `resize` listened to by `app.js`. */
const windowResize = () => fake.window("resize");

// --- Tools of the mouse mode ------------------------------------------------

const mouseIcon = fake.elements.get("mouse-toggle");

/** Switches the mode on or off, through the icon of the bar. */
function mouseMode(active) {
  const state = mouseIcon.attributes["aria-pressed"] === "true";
  if (state !== active) mouseIcon.emit("click");
  sends.length = 0;
  log.entries.length = 0;
}

/** Mouse moves sent to the PC since the last reset. */
const moves = () => sends.filter((m) => m.type === "pointer");

/** Button messages sent to the PC since the last reset. */
const buttons = () => sends.filter((m) => m.type === "button");

/** Scroll messages sent to the PC since the last reset. */
const scrolls = () => sends.filter((m) => m.type === "scroll");

/** Three fingers in a row on the video, at the same height. */
const threeFingers = (x, y) =>
  [finger(x - 40, y, 0), finger(x, y, 1), finger(x + 40, y, 2)];

/** A mouse event of the zone, with its button and the mask of what is down. */
const mouse = (fields) => ({ pointerId: 1, pointerType: "mouse", ...fields });

/** Plays `count` frames of 16 ms, starting from `start`. */
function frames(count, start = 1000) {
  for (let i = 0; i < count; i += 1) fake.paint(start + i * 16);
}

// --- Tools of the inertia ---------------------------------------------------

/**
 * Throws the image with one finger: `steps` moves of (`dx`, `dy`) px, one
 * every `dt` ms, then the lift `dt` ms later.
 *
 * 30 px every 16 ms are 1875 px/s, well above the threshold of the flick.
 */
function flick({ x = 600, y = 450, dx = -30, dy = 0, steps = 5,
                 dt = 16 } = {}) {
  let time = 0;
  touch("touchstart", [finger(x, y, 0)], time);
  for (let i = 1; i <= steps; i += 1) {
    time = i * dt;
    touch("touchmove", [finger(x + dx * i, y + dy * i, 0)], time);
  }
  touch("touchend", [], time + dt);
}

/**
 * Throws the image with TWO fingers, 100 px apart, moving in parallel.
 *
 * The spread does not change, so this is a pan and not a pinch. The fingers
 * lift one after the other, as they do on a real screen.
 */
function flickTwoFingers({ x = 600, y = 450, dx = -30, steps = 5,
                           dt = 16 } = {}) {
  touch("touchstart", [finger(x, y, 0)], 0);
  touch("touchstart", [finger(x, y, 0), finger(x + 100, y, 1)], 0);
  let time = 0;
  for (let i = 1; i <= steps; i += 1) {
    time = i * dt;
    touch("touchmove", [finger(x + dx * i, y, 0),
                        finger(x + dx * i + 100, y, 1)], time);
  }
  touch("touchend", [finger(x + dx * steps, y, 0)], time + dt);
  touch("touchend", [], time + dt);
}

/** Speed of a flick in px/s, from its step in px and its period in ms. */
const flickSpeed = (step, dt = 16) => (step / dt) * 1000;

/**
 * Travel of a whole glide on one axis, in px.
 *
 * The exact integral gives `v0 × tau`. The glide stops under
 * `GLIDE_MIN_SPEED`, so a tail is cut off — and that floor applies to the
 * SPEED, not to each axis: the part cut off on one axis keeps the direction
 * of the flick.
 */
function glideTravel(vx, vy = 0, tau = 0.35) {
  const speed = Math.hypot(vx, vy);
  return (vx - GLIDE_MIN_SPEED * (vx / speed)) * tau;
}

/**
 * Tolerance of the coordinates sent: `app.js` rounds them to the tenth of a
 * pixel, because beyond that the precision has no sense for a pointer.
 */
const TENTH = 0.05 + 1e-9;
/** Tolerance of the values read back in the `transform` string. */
const READ_EPS = 1e-3;
const near = (a, b, tolerance = 1e-6) =>
  assert.ok(Math.abs(a - b) <= tolerance, `${a} ≠ ${b} (within ${tolerance})`);

// --- Setting up -------------------------------------------------------------

test("the view is built from the dimensions of the video", () => {
  assert.equal(video.style.width, DESKTOP_WIDTH + "px");
  assert.equal(video.style.height, DESKTOP_HEIGHT + "px");
  // base = min(900/1920, 900/1080) = 0.46875, vertical letterbox centred.
  assert.equal(video.style.transform,
               "translate(0px, 196.875px) scale(0.46875)");
  assert.ok(video.classes.has("ready"));
});

// --- Pan with one finger ----------------------------------------------------

test("one finger moves the image", (t) => {
  t.after(resetAll);
  zoomTo(3);
  const before = readTransform();

  touch("touchstart", [finger(450, 450, 0)]);
  touch("touchmove", [finger(420, 460, 0)]);
  touch("touchend", []);

  const after = readTransform();
  near(after.tx, before.tx - 30);
  near(after.ty, before.ty + 10);
  near(after.k, before.k);
});

test("at 1×, one finger moves nothing: there is nothing outside the screen", (t) => {
  t.after(resetAll);
  const before = video.style.transform;
  touch("touchstart", [finger(450, 450, 0)]);
  touch("touchmove", [finger(300, 500, 0)]);
  touch("touchend", []);
  assert.equal(video.style.transform, before);
});

// --- Pinch ------------------------------------------------------------------

test("the pinch keeps the desktop point under the middle of the fingers", (t) => {
  t.after(resetAll);
  zoomTo(3);   // both axes exceed the zone: no clamping

  // Middle DELIBERATELY off centre: the centre of the zone would be a fixed
  // point by construction, and would prove nothing.
  const middle = { x: 600, y: 350 };
  const point = desktopUnder(middle.x, middle.y);
  touch("touchstart", [finger(500, 300, 0), finger(700, 400, 1)]);
  touch("touchmove", [finger(480, 290, 0), finger(720, 410, 1)]);

  const back = onScreen(point);
  near(back.x, middle.x, READ_EPS);
  near(back.y, middle.y, READ_EPS);
  near(currentScale(), 3 * 1.2, READ_EPS);
  touch("touchend", []);
});

test("spreading then closing comes back to the same zoom", (t) => {
  t.after(resetAll);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  touch("touchmove", [finger(350, 450, 0), finger(550, 450, 1)]);
  near(currentScale(), 2, READ_EPS);
  touch("touchmove", [finger(400, 450, 0), finger(500, 450, 1)]);
  near(currentScale(), 1, READ_EPS);
  touch("touchend", []);
});

// --- The Firefox scenario ---------------------------------------------------

test("one motionless finger and the other one moving: no aberrant factor", (t) => {
  t.after(resetAll);
  // Exactly what Firefox Android produced with the Pointer Events: one single
  // finger moves during ten events. With the Touch Events, the position of
  // the other one is read again every time, therefore never stale.
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  for (let x = 520; x <= 700; x += 20) {
    touch("touchmove", [finger(400, 450, 0), finger(x, 450, 1)]);
  }
  // Then the finger that stayed motionless finally moves.
  touch("touchmove", [finger(380, 450, 0), finger(700, 450, 1)]);
  touch("touchend", []);

  assert.equal(contains("JUMP"), false, log.entries.join(" | "));
  // The zoom is exactly the ratio of the spreads, start and end: the factors
  // per event telescope, none was lost nor caught up.
  near(currentScale(), 320 / 100, READ_EPS);
});

// --- Finger lifted ----------------------------------------------------------

for (const [name, left, gone] of [["the first", 0, 1],
                                  ["the second", 1, 0]]) {
  test(`lifting ${name} finger then dragging with the other does not jump`, (t) => {
    t.after(resetAll);
    zoomTo(3);
    const fingers = { 0: finger(350, 450, 0), 1: finger(550, 450, 1) };
    touch("touchstart", [fingers[0], fingers[1]]);
    touch("touchmove", [finger(340, 450, 0), finger(560, 450, 1)]);

    // One finger leaves: the reference is taken back on what is left.
    const kept = left === 0 ? finger(340, 450, 0) : finger(560, 450, 1);
    touch("touchend", [kept]);

    const before = readTransform();
    const moved = left === 0 ? finger(345, 450, 0) : finger(565, 450, 1);
    touch("touchmove", [moved]);
    const after = readTransform();

    // 5 px asked for, 5 px applied: not the jump towards the other finger.
    near(after.tx, before.tx + 5);
    near(after.k, before.k);
    assert.equal(contains("JUMP"), false, `gone ${gone}: ${log.entries}`);
    touch("touchend", []);
  });
}

// --- Limit cases ------------------------------------------------------------

test("three fingers do nothing, and the return to two does not jump", (t) => {
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(350, 450, 0), finger(550, 450, 1)]);
  const before = video.style.transform;

  touch("touchstart", [finger(350, 450, 0), finger(550, 450, 1),
                       finger(450, 700, 2)]);
  touch("touchmove", [finger(200, 450, 0), finger(700, 450, 1),
                      finger(450, 800, 2)]);
  assert.equal(video.style.transform, before, "three fingers: nothing moves");

  // Return to two: the first event takes the reference back without applying.
  touch("touchend", [finger(200, 450, 0), finger(700, 450, 1)]);
  touch("touchmove", [finger(190, 450, 0), finger(710, 450, 1)]);
  assert.equal(contains("JUMP"), false, log.entries.join(" | "));
  // 500 → 520 px of spread: 4 % of zoom, not the catching up of 200 → 520.
  near(currentScale(), 3 * (520 / 500), READ_EPS);
  touch("touchend", []);
});

test("a touch pointer is ignored: Chrome emits both families", (t) => {
  t.after(resetAll);
  zoomTo(3);
  const before = video.style.transform;
  zone.emit("pointerdown",
            { pointerId: 5, pointerType: "touch", clientX: 450, clientY: 450 });
  zone.emit("pointermove",
            { pointerId: 5, pointerType: "touch", clientX: 300, clientY: 400 });
  zone.emit("pointerup", { pointerId: 5, pointerType: "touch" });
  assert.equal(video.style.transform, before,
               "the touch goes through Touch Events");
});

// --- Mouse ------------------------------------------------------------------

test("the mouse is captured and moves the image", (t) => {
  t.after(resetAll);
  zoomTo(3);
  zone.captures.length = 0;
  const before = readTransform();

  zone.emit("pointerdown",
            { pointerId: 1, pointerType: "mouse", clientX: 450, clientY: 450 });
  assert.deepEqual(zone.captures, [1], "the mouse can leave the zone");
  zone.emit("pointermove",
            { pointerId: 1, pointerType: "mouse", clientX: 420, clientY: 450 });
  const after = readTransform();
  near(after.tx, before.tx - 30);

  zone.emit("pointerup", { pointerId: 1, pointerType: "mouse" });
  // Button released: the mouse that hovers no longer moves anything.
  const frozen = video.style.transform;
  zone.emit("pointermove",
            { pointerId: 1, pointerType: "mouse", clientX: 100, clientY: 100 });
  assert.equal(video.style.transform, frozen);
});

test("the wheel zooms under the cursor", (t) => {
  t.after(resetAll);
  const point = desktopUnder(450, 450);
  zone.emit("wheel", { deltaY: -100, deltaMode: 0, clientX: 450, clientY: 450 });
  assert.ok(currentScale() > 1);
  const back = onScreen(point);
  near(back.x, 450, READ_EPS);
});

// --- Log --------------------------------------------------------------------

test("a normal gesture writes nothing in the log", (t) => {
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(410, 450, 0)]);
  touch("touchstart", [finger(410, 450, 0), finger(500, 450, 1)]);
  // Spread 90 → 100 px: 11 % of zoom, below the threshold of the jump
  // detector.
  touch("touchmove", [finger(410, 450, 0), finger(510, 450, 1)]);
  touch("touchend", [finger(410, 450, 0)]);
  touch("touchmove", [finger(420, 450, 0)]);
  touch("touchend", []);
  // The log tells the session, not each finger: thirty entries must cover a
  // failure, not two seconds of pinch.
  assert.deepEqual(log.entries, []);
});

test("touchcancel is logged and takes the reference back", (t) => {
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(350, 450, 0), finger(550, 450, 1)]);
  touch("touchcancel", []);
  // The browser or the system has taken the gesture back: that, we must say.
  assert.ok(contains("touchcancel, 0 finger(s) left"),
            log.entries.join(" | "));

  // Nothing is left: an isolated `touchmove` cannot move the image.
  const before = video.style.transform;
  touch("touchmove", [finger(300, 450, 0)]);
  assert.equal(video.style.transform, before);
});

// --- Rebuilding of the view -------------------------------------------------

test("a resize of the video without a change of dimensions rebuilds nothing",
     (t) => {
  t.after(resetAll);
  zoomTo(3);
  const before = video.style.transform;
  video.emit("resize");
  // Neither rebuilding, nor loss of the zoom, nor log line.
  assert.equal(video.style.transform, before);
  assert.deepEqual(log.entries, []);
});

test("a change of resolution rebuilds the view and says it", (t) => {
  t.after(() => {
    video.videoWidth = DESKTOP_WIDTH;
    video.videoHeight = DESKTOP_HEIGHT;
    video.emit("resize");
    resetAll();
  });
  video.videoWidth = 1280;
  video.videoHeight = 720;
  video.emit("resize");
  assert.ok(contains("video resize 1280×720 (zone 900×900)"),
            log.entries.join(" | "));
  assert.equal(video.style.width, "1280px");
});

test("the resize of the window is logged and keeps the zoom", (t) => {
  t.after(() => {
    zone.width = zone.height = ZONE_SIDE;
    fake.window("resize");
    resetAll();
  });
  zoomTo(3);
  const zoomed = currentScale();

  zone.width = zone.height = 600;
  fake.window("resize");
  assert.ok(contains("window resize 600×600"), log.entries.join(" | "));
  // The scale is kept; the visual factor, for its part, follows the new zone.
  // `currentScale()` is worth nothing here: its `BASE` is the one of 900×900.
  const baseAfter = Math.min(600 / DESKTOP_WIDTH, 600 / DESKTOP_HEIGHT);
  near(readTransform().k, baseAfter * zoomed, READ_EPS);
  assert.ok(readTransform().k < zoomed * BASE,
            "the image occupies fewer pixels");
});

// --- Jump detector of the pinch ---------------------------------------------

test('the wheel, "Fit" and a resize write no JUMP', (t) => {
  t.after(resetAll);
  // One wheel notch is worth exp(0.2) = 1.221: the old detector, placed on
  // `apply()`, logged one line at EVERY notch. Thirty notches chased the
  // whole session out of the log.
  for (let i = 0; i < 5; i += 1) {
    zone.emit("wheel", { deltaY: -100, deltaMode: 0,
                         clientX: 450, clientY: 450 });
  }
  fake.elements.get("fit").emit("click");

  zone.width = zone.height = 400;
  fake.window("resize");
  zone.width = zone.height = ZONE_SIDE;
  fake.window("resize");

  assert.equal(contains("JUMP"), false, log.entries.join(" | "));
});

test("a normal pinch writes no JUMP", (t) => {
  t.after(resetAll);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  for (let x = 520; x <= 700; x += 20) {
    touch("touchmove", [finger(400, 450, 0), finger(x, 450, 1)]);
  }
  touch("touchend", []);
  assert.equal(contains("JUMP"), false, log.entries.join(" | "));
});

test("an aberrant pinch writes exactly one line per gesture", (t) => {
  t.after(resetAll);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  // 100 → 250 px in one single event: factor 2.5.
  touch("touchmove", [finger(400, 450, 0), finger(650, 450, 1)]);
  const jumps = () => log.entries.filter((e) => e.includes("JUMP"));
  assert.equal(jumps().length, 1, log.entries.join(" | "));
  assert.ok(jumps()[0].includes("JUMP pinch factor=2.500"), jumps()[0]);

  // A second aberrant event IN THE SAME gesture adds nothing.
  touch("touchmove", [finger(400, 450, 0), finger(1200, 450, 1)]);
  assert.equal(jumps().length, 1, log.entries.join(" | "));
  touch("touchend", []);

  // The NEXT gesture can log its own one again.
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  touch("touchmove", [finger(400, 450, 0), finger(650, 450, 1)]);
  assert.equal(jumps().length, 2, log.entries.join(" | "));
  touch("touchend", []);
});

// --- Mouse mode -------------------------------------------------------------

test("mode off: moving the mouse sends nothing to the PC", (t) => {
  t.after(resetAll);
  sends.length = 0;
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(3);
  assert.deepEqual(moves(), []);
});

test("mode on: the mouse drives the pointer of the PC", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  const target = desktopUnder(300, 400);

  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  assert.deepEqual(moves(), [], "nothing before the first frame");

  frames(1);
  const [m] = moves();
  near(m.x, target.x, TENTH);
  near(m.y, target.y, TENTH);
});

test("the same position is not sent twice", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(1);
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(1);
  assert.equal(moves().length, 1);
});

test("mode on: dragging the mouse no longer moves the image", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(4);
  mouseMode(true);
  const before = video.style.transform;
  zone.emit("pointerdown", { clientX: 400, clientY: 450 });
  zone.emit("pointermove", { clientX: 500, clientY: 450 });
  zone.emit("pointerup", { clientX: 500, clientY: 450 });
  assert.equal(video.style.transform, before);
});

test("a socket that is behind receives nothing", (t) => {
  const socket = globalThis.WebSocket.last;
  t.after(() => {
    socket.bufferedAmount = 0;
    mouseMode(false);
    resetAll();
  });
  mouseMode(true);
  // The network is behind: a hundred stale positions are already waiting.
  // Adding one would help nobody.
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(3);
  assert.deepEqual(moves(), []);

  socket.bufferedAmount = 0;
  zone.emit("pointermove", { clientX: 301, clientY: 400 });
  frames(1);
  assert.equal(moves().length, 1, "the next one leaves again");
});

test("the threshold of the send buffer keeps its decided value", (t) => {
  // One message is about 40 bytes: 4096 are worth a hundred positions already
  // stale and waiting. The other tests saturate the buffer at 100 000, so
  // they would pass for any threshold.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  mouseMode(true);

  socket.bufferedAmount = 4096;               // at the limit: it still passes
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(1);
  assert.equal(moves().length, 1);

  socket.bufferedAmount = 4097;               // one byte more: it blocks
  sends.length = 0;
  zone.emit("pointermove", { clientX: 310, clientY: 400 });
  frames(1);
  assert.deepEqual(moves(), []);
});

test("the skipped position leaves as soon as the buffer empties", (t) => {
  // The finger stops moving while the network catches up its delay. Without
  // the restart, this FINAL position would be lost: the page never sends
  // again a position it believes sent, and the pointer of the PC would stay
  // next to the target.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  mouseMode(true);
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 300, clientY: 400 });
  frames(5);
  assert.deepEqual(moves(), []);
  assert.ok(fake.pendingFrames() > 0, "the loop stays alive");

  // No pointer event any more: only the loop can catch up.
  socket.bufferedAmount = 0;
  frames(1);
  assert.equal(moves().length, 1);
});

test("network behind: the image does not scroll either", (t) => {
  // Without this freeze, the image would slide during the whole congestion
  // while no position leaves, and the pointer of the PC would catch up in one
  // single jump when the buffer empties. The design wants the pointer to
  // FOLLOW the scroll.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  const before = video.style.transform;
  frames(30);
  assert.equal(video.style.transform, before, "the image stays motionless");
  assert.deepEqual(moves(), []);
  assert.ok(fake.pendingFrames() > 0, "the loop waits for the emptying");

  // The buffer empties: the scroll resumes, and the positions leave.
  socket.bufferedAmount = 0;
  frames(30);
  assert.notEqual(video.style.transform, before);
  assert.ok(moves().length > 2);
});

test("a congested frame does not stop the scroll for good", (t) => {
  // The missing case: a position has ALREADY been sent. The freeze then
  // leaves the position unchanged, so nothing waits to be sent, so the loop
  // stopped — and the scroll never resumed, with a motionless mouse.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(10);
  assert.ok(moves().length > 1, "the scroll runs");

  socket.bufferedAmount = 100000;      // ONE single congested frame
  frames(1, 2000);
  socket.bufferedAmount = 0;

  const before = video.style.transform;
  const sent = moves().length;
  frames(20, 3000);                    // no pointer event in between
  assert.notEqual(video.style.transform, before, "the scroll must resume");
  assert.ok(moves().length > sent);
});

test("a closed socket does not maintain the loop, even at the edge", (t) => {
  // AT THE EDGE, not at the centre: that is where the loop has a reason to
  // continue. A test far from the edge would pass without proving anything.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.readyState = 1; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  socket.readyState = 3;              // CLOSED
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  const before = video.style.transform;
  frames(60);
  assert.deepEqual(moves(), []);
  // The image must not slide either: nothing will ever leave again, so the
  // view and the pointer of the PC would go out of sync with no signal at
  // all.
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
});

test("a network silent for too long makes the follow give up", (t) => {
  // A tunnel that drops leaves the socket OPEN and the buffer full for ever.
  // Without a bound, the phone would paint at 60 frames/s for nothing.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(200);
  assert.equal(fake.pendingFrames(), 0, "the loop ends up letting go");
  assert.ok(contains("network silent"));
});

test("neither the wheel nor the resize bypasses the giving up", (t) => {
  // `requestFrame()` has two other callers than the pointer. Without the flag
  // in its guard, one wheel notch restarted 120 frames for nothing and wrote
  // one more log line.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(200);
  const lines = () => log.entries.filter((e) => e.includes("silent")).length;
  assert.equal(lines(), 1);

  // A pointer move BEFORE the wheel: it is the one that places
  // `screenPointer` back. Without that move, the guard of `requestFrame` left
  // on `screenPointer === null`, well before the flag — and the test passed
  // even when `gaveUp` was removed from the guard.
  zone.emit("pointermove", { clientX: 3, clientY: 450 });
  assert.equal(fake.pendingFrames(), 0, "the move alone restarts nothing");

  zone.emit("wheel", { deltaY: -100, deltaMode: 0, clientX: 450, clientY: 450 });
  frames(200, 100000);
  assert.equal(lines(), 1, "the wheel restarts nothing");
  assert.equal(fake.pendingFrames(), 0);

  zone.emit("pointermove", { clientX: 4, clientY: 450 });
  globalThis.window.innerWidth = 1000;
  windowResize();
  frames(200, 200000);
  assert.equal(lines(), 1, "the resize does not restart anything either");
  assert.equal(fake.pendingFrames(), 0);
});

test("the giving up happens even if the position has already been sent", (t) => {
  // The case that motivated the counting. Position ALREADY sent, then buffer
  // full: `lastSent` holds it, so `sendPointer` returns `false`, and counting
  // on `retry` put the counter back to zero at every frame. The giving up
  // then never happened, and the phone painted for nothing.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(10);
  assert.ok(moves().length > 1, "one position did leave");

  socket.bufferedAmount = 100000;
  frames(400, 50000);
  assert.ok(contains("network silent"), "the giving up must end up happening");
  assert.equal(fake.pendingFrames(), 0);
});

test("the giving up holds as long as the network is silent", (t) => {
  // Without that, the giving up lasted ONE frame: the next move restarted
  // everything, and rewrote a log line every two seconds. The log only keeps
  // thirty entries, and it is the only diagnosis we have on the phone.
  const socket = globalThis.WebSocket.last;
  t.after(() => { socket.bufferedAmount = 0; mouseMode(false); resetAll(); });
  prepareLeftEdge();
  socket.bufferedAmount = 100000;
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(200);
  const lines = () => log.entries.filter((e) => e.includes("silent")).length;
  assert.equal(lines(), 1);

  // A thousand frames more, with a move every time: nothing starts again.
  for (let i = 0; i < 1000; i += 1) {
    zone.emit("pointermove", { clientX: 2 + (i % 2), clientY: 450 });
    frames(1, 5000 + i * 16);
  }
  assert.equal(lines(), 1, "one single line, not one per second");
  assert.equal(fake.pendingFrames(), 0);

  // The network comes back: the next move takes the follow back.
  socket.bufferedAmount = 0;
  sends.length = 0;
  zone.emit("pointermove", { clientX: 3, clientY: 450 });
  frames(3);
  assert.ok(contains("network back"));
  assert.ok(moves().length > 0);
});

test("toggling the mode forgets the drag of the finger", (t) => {
  // A finger stays down on the zone; the other hand taps the ↖ icon twice.
  // The bar is a SIBLING of `#zone`, so `zone` sees no `touchstart` and
  // `fingerDragging` would survive `stopPointer`. The mutant that replaces
  // `stopFinger()` by `stopPointer()` in `onMouseMode` passed the whole
  // suite.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(500, 450, 0)]);        // > 4 px: the follow leaves
  frames(1);
  assert.equal(moves().length, 1);

  mouseIcon.emit("click");                          // off
  mouseIcon.emit("click");                          // back on
  sends.length = 0;
  touch("touchmove", [finger(501, 450, 0)]);        // 1 px
  frames(3);
  assert.deepEqual(moves(), [], "the drag must redo its 4 px");
  touch("touchend", []);
});

test("switching the mode on releases the pointer capture", (t) => {
  // As long as the capture holds, `zone` receives the `pointermove` even
  // outside the window, and the `pointerleave` that must stop the follow
  // never leaves. The mode can go on from the keyboard, with the button still
  // pressed.
  t.after(() => { mouseMode(false); resetAll(); });
  zone.captures.length = 0;
  zone.emit("pointerdown", { pointerId: 9, clientX: 450, clientY: 450 });
  assert.deepEqual(zone.captures, [9]);
  mouseMode(true);
  assert.deepEqual(zone.captures, [], "the capture must be given back");
  zone.emit("pointerup", { pointerId: 9 });
});

test("the mode hides the local cursor on the zone", (t) => {
  // Point 16 of the design: two pointers on the screen would contradict each
  // other.
  t.after(() => { mouseMode(false); resetAll(); });
  assert.equal(zone.classes.has("mouse-mode"), false);
  mouseMode(true);
  assert.equal(zone.classes.has("mouse-mode"), true);
  mouseMode(false);
  assert.equal(zone.classes.has("mouse-mode"), false);
});

test("in mouse mode, the wheel scrolls the PC and zooms nothing", (t) => {
  // It used to zoom the image, and a test pinned the `requestFrame()` that
  // restarted the edge scroll after that reframing. The wheel now leaves for
  // the PC, so neither the zoom nor that restart exist in this mode.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const before = video.style.transform;

  zone.emit("wheel", { deltaY: -120, deltaMode: 0,
                       clientX: 450, clientY: 450 });
  assert.equal(video.style.transform, before, "the image did not move");
  assert.equal(scrolls().length, 1);
  assert.ok(scrolls()[0].dy > 0, "a wheel rolled away asks to go up");
});

test("mouse mode off, the wheel still zooms and sends nothing", (t) => {
  t.after(resetAll);
  zoomTo(2);
  const before = currentScale();
  zone.emit("wheel", { deltaY: -120, deltaMode: 0,
                       clientX: 450, clientY: 450 });
  assert.ok(currentScale() > before);
  assert.deepEqual(scrolls(), []);
});

test("a resize restarts the scroll without moving the mouse", (t) => {
  // Rotation of the phone, or URL bar that folds away: the zone shrinks, and
  // a pointer that was FAR from the edge finds itself IN the band. No pointer
  // event will come to signal it.
  t.after(() => {
    zone.width = zone.height = ZONE_SIDE;
    fake.window("resize");
    mouseMode(false);
    resetAll();
  });
  zoomTo(4);
  mouseMode(true);

  // Band of 4 px: at 880 on a zone of 900, we are outside.
  zone.emit("pointermove", { clientX: 880, clientY: 450 });
  frames(5);
  assert.equal(fake.pendingFrames(), 0, "outside the band, the loop stops");

  zone.width = 883;                // the zone shrinks: 880 > 883 − 4
  fake.window("resize");
  assert.ok(fake.pendingFrames() > 0, "the resize must restart the loop");
});

test("lifting one finger of a pinch does not erase the reference of the other", (t) => {
  // The `pointerleave` of the LIFTED finger arrives after `endTouch` has
  // placed the reference back on the REMAINING finger. Without a filter, it
  // erased it, and the remaining finger had to redo its 4 px without having
  // left the screen.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchstart", [finger(400, 450, 0), finger(600, 450, 1)]);
  touch("touchend", [finger(400, 450, 0)]);   // the reference comes back here
  zone.emit("pointerleave", { pointerType: "touch", pointerId: 1 });

  sends.length = 0;
  touch("touchmove", [finger(407, 450, 0)]);  // 7 px from (400, 450)
  frames(1);
  assert.equal(moves().length, 1, "the remaining finger keeps its reference");
  touch("touchend", []);
});

test("the mouse gone out of the zone also forgets the drag of the finger", (t) => {
  // Twin of the test of the `blur`. `pointerleave` calls `stopFinger`, not
  // `stopPointer`: otherwise `fingerDragging` survives, and a finger still
  // down takes back the driving after 1 px.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(500, 450, 0)]);
  frames(1);
  assert.equal(moves().length, 1);

  zone.emit("pointerleave", {});
  sends.length = 0;
  touch("touchmove", [finger(501, 450, 0)]);
  frames(3);
  assert.deepEqual(moves(), [], "1 px is no longer enough");
  touch("touchend", []);
});

test("the blur cuts the gesture, and the next move takes it back", (t) => {
  // A notification takes the focus, `blur` leaves without `touchcancel`. The
  // finger must not stay dead until it is lifted, and it must not click on
  // the way back: nobody saw it land.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(500, 450, 0)]);
  frames(1);
  assert.equal(moves().length, 1);

  fake.window("blur");
  sends.length = 0;
  // The first move only places the reference again, like a landing.
  touch("touchmove", [finger(501, 450, 0)]);
  frames(3);
  assert.deepEqual(moves(), [], "the reference is placed, nothing is sent");

  touch("touchmove", [finger(501 + TAP_SLOP + 1, 450, 0)]);
  frames(1);
  assert.equal(moves().length, 1, "past the slop, the follow starts again");
  touch("touchend", []);
  assert.deepEqual(buttons(), [], "and that lift is no click");
});

// --- Edge scroll ------------------------------------------------------------

/**
 * Zooms to 4× and brings the view to the RIGHT of the desktop, then switches
 * the mode on.
 *
 * Without this move, there is nothing to discover on the left, and a test of
 * the left edge would pass for bad reasons. The mode is switched on last:
 * before it, a drag of the finger still moves the image.
 */
function prepareLeftEdge() {
  zoomTo(4);
  touch("touchstart", [finger(800, 450, 0)]);
  touch("touchmove", [finger(100, 450, 0)]);
  touch("touchend", []);
  mouseMode(true);
}

test("at the left edge, the image shifts and discovers the left", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();

  const before = desktopUnder(2, 450).x;
  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(20);
  assert.ok(desktopUnder(2, 450).x < before,
            "the desktop point under the pointer must move to the left");
});

test("the pointer of the PC follows the shift, without the mouse moving", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();

  zone.emit("pointermove", { clientX: 2, clientY: 450 });
  frames(20);
  const sent = moves().map((m) => m.x);
  assert.ok(sent.length > 2, "several positions along the shift");
  assert.ok(sent[sent.length - 1] < sent[0],
            "the pointer of the PC advances to the left");
});

test("at 20 px from the edge, nothing shifts", (t) => {
  // The band is 16 px on this harness — `ontouchstart` is set there, so the
  // device is a touch one. 20 px is outside.
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();
  const before = video.style.transform;
  zone.emit("pointermove", { clientX: 20, clientY: 450 });
  frames(20);
  assert.equal(video.style.transform, before);
});

test("the edge setting changes the behaviour, at once", (t) => {
  // The complete chain: the slider of the Settings pane, `settings.js`, then
  // `edgeScroll`. The band is no longer tied to the type of pointer but to
  // the DEVICE — one single setting, remembered per browser.
  const field = fake.elements.get("edge-range");
  t.after(() => {
    field.value = "16";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });
  prepareLeftEdge();

  field.value = "4";
  field.emit("input");
  let before = video.style.transform;
  zone.emit("pointermove", { clientX: 10, clientY: 450 });
  frames(20);
  assert.equal(video.style.transform, before,
               "10 px is outside a band of 4");

  field.value = "24";
  field.emit("input");
  before = video.style.transform;
  zone.emit("pointermove", { clientX: 11, clientY: 450 });
  frames(20);
  assert.notEqual(video.style.transform, before,
                  "11 px is inside a band of 24");
});

test("the speed setting changes the distance travelled", (t) => {
  const field = fake.elements.get("speed-range");
  t.after(() => {
    field.value = "0.5";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });

  /** Desktop pixels discovered in 20 frames, at this speed. */
  function travelled(speed) {
    resetAll();
    prepareLeftEdge();
    field.value = String(speed);
    field.emit("input");
    const before = desktopUnder(2, 450).x;
    zone.emit("pointermove", { clientX: 2, clientY: 450 });
    frames(20);
    const after = desktopUnder(2, 450).x;
    zone.emit("pointerleave", {});
    return before - after;
  }

  const slow = travelled(0.25);
  const fast = travelled(1);
  assert.ok(slow > 0 && fast > 0);
  near(fast / slow, 4, 0.05);
});

test("at 10 px from the edge, the FINGER shifts", (t) => {
  // The band of the finger is 16 px: a finger does not land on the pixel, and
  // the edge of the band is also the physical edge of the phone.
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();
  const before = video.style.transform;
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(10, 450, 0)]);
  frames(20);
  touch("touchend", []);
  assert.notEqual(video.style.transform, before);
});

test("far from the edge, nothing shifts", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(4);
  mouseMode(true);
  zone.emit("pointermove", { clientX: 450, clientY: 450 });
  const before = video.style.transform;
  frames(20);
  assert.equal(video.style.transform, before);
});

test("at 1×, the edge shifts nothing, and the loop stops", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  zone.emit("pointermove", { clientX: 1, clientY: 450 });
  const before = video.style.transform;
  frames(20);
  assert.equal(video.style.transform, before);
  // Without this check, the loop would run at the frequency of the screen to
  // do nothing, as long as the mouse stays there.
  assert.equal(fake.pendingFrames(), 0);
});

test("at the edge of the desktop, the shift stops and the loop with it", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();
  zone.emit("pointermove", { clientX: 1, clientY: 450 });
  // Half a zone per second, that is 7.2 screen px per frame of 16 ms.
  // Crossing the desktop zoomed to 4× asks for about 375 of them; we play far
  // more, to be sure that the edge is reached.
  frames(1200);
  assert.equal(desktopUnder(0, 450).x, 0);
  assert.equal(fake.pendingFrames(), 0);
});

test("a second finger stops the shift at once", (t) => {
  // Putting one more finger down is the gesture by which one STOPS. One must
  // not wait for a `touchmove` with two fingers, which may never come.
  t.after(() => { mouseMode(false); resetAll(); });
  prepareLeftEdge();
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(5, 450, 0)]);
  frames(3);
  touch("touchstart", [finger(5, 450, 0), finger(300, 450, 1)]);
  const before = video.style.transform;
  frames(30);
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
  touch("touchend", []);
});

test("the mouse gone out of the zone stops everything", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(4);
  mouseMode(true);
  zone.emit("pointermove", { clientX: 1, clientY: 450 });
  frames(2);
  zone.emit("pointerleave", {});
  const before = video.style.transform;
  frames(20);
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
});

// --- Mouse mode with the finger ---------------------------------------------

test("a motionless press does not move the pointer", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  // Below the threshold of 4 px: this is a press, not a drag. It is reserved
  // for the click, which comes later.
  touch("touchmove", [finger(402, 451, 0)]);
  frames(3);
  touch("touchend", []);
  assert.deepEqual(moves(), []);
});

test("app.js uses the slop of clicks.js, and no threshold of its own", (t) => {
  // The boundary itself is pinned by `clicks.test.mjs`. What this one holds
  // is that the wiring reads THAT constant: a second threshold living here
  // would separate the click from the follow at another distance.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(400 + TAP_SLOP - 1, 450, 0)]);
  frames(3);
  assert.deepEqual(moves(), [], "inside the slop");

  touch("touchmove", [finger(400 + TAP_SLOP + 1, 450, 0)]);
  frames(1);
  assert.equal(moves().length, 1, "past the slop");
  touch("touchend", []);
});

test("a drag of the finger drives the pointer", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  const target = desktopUnder(500, 300);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(500, 300, 0)]);
  frames(1);
  touch("touchend", []);
  const [m] = moves();
  near(m.x, target.x, TENTH);
  near(m.y, target.y, TENTH);
});

test("the mode switched on during a press forgets the gesture in progress", (t) => {
  // The mode can go on from the keyboard while a button is pressed. Without
  // the forgetting, the return to the off mode would apply at once the whole
  // gap accumulated while the mode was active.
  t.after(resetAll);
  zoomTo(4);
  zone.emit("pointerdown", { clientX: 450, clientY: 450 });
  mouseMode(true);
  zone.emit("pointermove", { clientX: 100, clientY: 100 });
  mouseMode(false);
  const before = video.style.transform;
  zone.emit("pointermove", { clientX: 101, clientY: 100 });
  assert.equal(video.style.transform, before, "no catching up");
  zone.emit("pointerup", { clientX: 101, clientY: 100 });
});

test("a drag of the finger no longer moves the image", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(4);
  mouseMode(true);
  const before = video.style.transform;
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(500, 300, 0)]);
  touch("touchend", []);
  assert.equal(video.style.transform, before);
});

test("with two fingers, the pinch still zooms", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  const before = currentScale();
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)]);
  touch("touchmove", [finger(350, 450, 0), finger(550, 450, 1)]);
  touch("touchend", [finger(350, 450, 0)]);
  touch("touchend", []);
  assert.ok(currentScale() > before);
});

test("the lifted finger stops the pointer", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(4);
  mouseMode(true);
  touch("touchstart", [finger(400, 450, 0)]);
  touch("touchmove", [finger(2, 450, 0)]);
  frames(2);
  touch("touchend", []);
  const before = video.style.transform;
  frames(20);
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
});

test("switching the mode off stops the pointer in progress", (t) => {
  t.after(resetAll);
  zoomTo(4);
  mouseMode(true);
  zone.emit("pointermove", { clientX: 1, clientY: 450 });
  frames(2);
  mouseMode(false);
  const before = video.style.transform;
  frames(20);
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
});

test("the toggle of the mode is logged", (t) => {
  t.after(resetAll);
  log.entries.length = 0;
  mouseIcon.emit("click");
  assert.ok(contains("mouse mode enabled"));
  mouseIcon.emit("click");
  assert.ok(contains("mouse mode disabled"));
});

// --- Inertia of the pan -----------------------------------------------------

test("a flick keeps the image going after the finger", (t) => {
  t.after(resetAll);
  zoomTo(3);
  const start = readTransform().tx;

  flick();
  const lift = readTransform().tx;
  // The finger alone moved the image by its own travel, nothing more.
  near(lift, start - 150, READ_EPS);
  assert.equal(fake.pendingFrames(), 1, "a glide is asked for");

  frames(40);
  const end = readTransform().tx;
  assert.ok(end < lift - 100, `${end} is not further than ${lift}`);
});

test("the travel of the glide is the speed of the flick times the inertia", (t) => {
  t.after(resetAll);
  zoomTo(3);
  flick();
  const lift = readTransform().tx;

  // 300 frames are 4.8 s: far more than the glide needs.
  frames(300);
  assert.equal(fake.pendingFrames(), 0, "the glide stopped by itself");
  near(readTransform().tx - lift, glideTravel(-flickSpeed(30)), 1);
});

test("the glide keeps the direction of the flick", (t) => {
  t.after(resetAll);
  zoomTo(4);
  flick({ x: 600, y: 600, dx: -20, dy: -15 });
  const lift = readTransform();

  frames(300);
  const gx = readTransform().tx - lift.tx;
  const gy = readTransform().ty - lift.ty;
  near(gx, glideTravel(-flickSpeed(20), -flickSpeed(15)), 1);
  near(gy, glideTravel(-flickSpeed(15), -flickSpeed(20)), 1);
  // 20 px against 15 px per frame: the glide keeps that ratio to the end.
  // Capping each axis on its own would have turned the direction.
  near(gy / gx, 15 / 20, 1e-3);
});

test("a slow drag does not throw the image", (t) => {
  t.after(resetAll);
  zoomTo(3);
  // 1 px every 16 ms is 62 px/s, under the threshold of the flick.
  flick({ dx: -1 });
  assert.equal(fake.pendingFrames(), 0);
});

test("a finger that stops before the lift does not throw the image", (t) => {
  // The gesture that aims: the finger drags, stops on the target, then lifts.
  // The last move is still inside the measure window; only the delay of the
  // lift says that the gesture placed the image instead of throwing it.
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(600, 450, 0)], 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", [finger(600 - 30 * i, 450, 0)], i * 16);
  }
  const held = readTransform().tx;

  touch("touchend", [], 80 + 70);
  assert.equal(fake.pendingFrames(), 0);
  frames(40);
  near(readTransform().tx, held, READ_EPS);
});

test("a tap throws nothing", (t) => {
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 16);
  assert.equal(fake.pendingFrames(), 0);
});

test("a gesture cancelled by the system does not throw the image", (t) => {
  // `touchcancel` says that the browser or the system took the finger back.
  // The user did not lift it: the image must stay where it is.
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(600, 450, 0)], 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", [finger(600 - 30 * i, 450, 0)], i * 16);
  }
  touch("touchcancel", [], 96);
  assert.equal(fake.pendingFrames(), 0);
});

test("a drag lost to a blur does not throw the gesture that follows", (t) => {
  // `blur` ends a drag without any `touchend`: a notification takes the
  // focus. The samples of that drag stay fresh for 100 ms, and the tap that
  // follows must not inherit them.
  t.after(resetAll);
  zoomTo(3);
  touch("touchstart", [finger(600, 450, 0)], 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", [finger(600 - 30 * i, 450, 0)], i * 16);
  }
  fake.window("blur");

  touch("touchstart", [finger(450, 450, 0)], 90);
  touch("touchend", [], 96);
  assert.equal(fake.pendingFrames(), 0);
});

test("a pinch throws nothing: the spread carries no pan", (t) => {
  t.after(resetAll);
  zoomTo(2);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchstart", [finger(450, 450, 0), finger(550, 450, 1)], 0);
  // The middle stays at 500: the fingers move apart, the image does not
  // travel.
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", [finger(500 - 50 * i, 450, 0),
                        finger(500 + 50 * i, 450, 1)], i * 16);
  }
  touch("touchend", [finger(250, 450, 0)], 96);
  touch("touchend", [], 96);
  assert.equal(fake.pendingFrames(), 0);
});

test("at 1×, a flick throws nothing: there is nothing outside the screen", (t) => {
  t.after(resetAll);
  const before = video.style.transform;
  flick();
  // The glide starts — the gesture really threw something — then gives up as
  // soon as it sees that the image does not move.
  frames(4);
  assert.equal(video.style.transform, before);
  assert.equal(fake.pendingFrames(), 0);
});

test("the glide stops at the edge of the desktop", (t) => {
  t.after(resetAll);
  zoomTo(2);
  // At 2×, the image can only slide by 900 px, and it starts in the middle.
  // The flick asks for more than what is left.
  flick({ x: 300, dx: 30 });
  frames(300);
  near(readTransform().tx, 0, READ_EPS);
  assert.equal(fake.pendingFrames(), 0, "no frame is painted against the edge");
});

test("an inertia of zero throws nothing", (t) => {
  const field = fake.elements.get("inertia-range");
  t.after(() => {
    field.value = "0.35";
    field.emit("input");
    resetAll();
  });
  field.value = "0";
  field.emit("input");

  zoomTo(3);
  flick();
  assert.equal(fake.pendingFrames(), 0);
});

test("the inertia is read at every frame, so the slider stops a glide", (t) => {
  const field = fake.elements.get("inertia-range");
  t.after(() => {
    field.value = "0.35";
    field.emit("input");
    resetAll();
  });
  zoomTo(3);
  flick();
  frames(3);
  const caught = readTransform().tx;
  assert.ok(fake.pendingFrames() > 0, "the glide runs");

  field.value = "0";
  field.emit("input");
  frames(10, 5000);
  near(readTransform().tx, caught, READ_EPS);
  assert.equal(fake.pendingFrames(), 0);
});

test("every new gesture stops the glide", (t) => {
  // Seven ways to take the image back. Each one must cut the glide: an image
  // that goes on sliding under a gesture that says something else is a
  // gesture that was not heard.
  const stoppers = [
    ["a finger landing", () => touch("touchstart", [finger(450, 450, 0)], 500)],
    ["a mouse button", () => zone.emit("pointerdown",
                                       { pointerId: 1, pointerType: "mouse" })],
    ["the Fit button", () => fake.elements.get("fit").emit("click")],
    ["the wheel", () => zone.emit("wheel", { deltaY: -100 })],
    ["a window resize", windowResize],
    ["the loss of focus", () => fake.window("blur")],
    ["the mouse mode", () => mouseIcon.emit("click"), () => mouseMode(false)],
  ];
  t.after(() => { mouseMode(false); resetAll(); });

  for (const [name, act, undo] of stoppers) {
    resetAll();
    zoomTo(3);
    flick();
    frames(3);
    assert.ok(fake.pendingFrames() > 0, `${name}: the glide must run first`);

    act();
    assert.equal(fake.pendingFrames(), 0, name);
    // The position read AFTER the gesture: "Fit" and the wheel move the image
    // themselves, and legitimately.
    const after = readTransform().tx;
    frames(10, 5000);
    near(readTransform().tx, after, READ_EPS);
    if (undo) undo();
  }
});

test("in mouse mode, one finger drives the pointer and throws nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(3);
  mouseMode(true);
  const before = readTransform().tx;

  // One frame painted between the moves, as the browser does: without it
  // nothing is ever sent, and the test would prove nothing.
  touch("touchstart", [finger(600, 450, 0)], 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", [finger(600 - 30 * i, 450, 0)], i * 16);
    fake.paint(1000 + i * 16);
  }
  touch("touchend", [], 96);

  // The finger drove the pointer of the PC. The image did not move — the
  // finger stayed far from the edges — and it must not start now.
  assert.ok(moves().length > 0, "the pointer followed the finger");
  assert.equal(fake.pendingFrames(), 0, "nothing was thrown");
  frames(60, 3000);
  near(readTransform().tx, before, READ_EPS);
});

test("in mouse mode, two fingers still throw the image", (t) => {
  // The pan stays available with two fingers: it therefore keeps its inertia.
  // Otherwise the same gesture would answer differently depending on a mode
  // that has nothing to do with it.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(3);
  mouseMode(true);
  flickTwoFingers();
  const lift = readTransform().tx;

  frames(300);
  near(readTransform().tx - lift, glideTravel(-flickSpeed(30)), 1);
});

test("in mouse mode, the mouse taking the lead stops the glide", (t) => {
  // The pointer of the PC follows the hover. An image that went on sliding
  // under it would drag the cursor along, although the mouse does not move.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(3);
  mouseMode(true);
  flickTwoFingers();
  frames(3);
  assert.ok(fake.pendingFrames() > 0, "the glide runs");

  // Far from the edges: the pointer follow moves the image by nothing.
  zone.emit("pointermove", { clientX: 450, clientY: 450, pointerType: "mouse" });
  const caught = readTransform().tx;
  frames(60, 5000);
  near(readTransform().tx, caught, READ_EPS);
});

// --- The buttons of the mouse ----------------------------------------------

test("in mouse mode, a mouse button closes on the PC", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);

  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  const desktop = desktopUnder(450, 450);
  assert.equal(buttons().length, 1);
  const message = buttons()[0];
  assert.equal(message.button, "left");
  assert.equal(message.press, true);
  near(message.x, desktop.x, TENTH);
  near(message.y, desktop.y, TENTH);
});

test("the three buttons carry their name, and no other does", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);

  for (const button of [0, 1, 2, 3, 4]) {
    zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button }));
  }
  // `event.button`: 0 left, 1 middle, 2 right. Beyond that are the buttons of
  // a gaming mouse, and the portal takes a code of the kernel, not a guess.
  assert.deepEqual(buttons().map((m) => m.button),
                   ["left", "middle", "right"]);
});

test("the release is listened to on the window, not on the zone", (t) => {
  // `#zone` is `position: fixed; inset: 0`: leaving it means passing over the
  // icon bar or the panel, and `panel.js` stops the propagation of
  // `pointerup` on both. A release that only the zone listened to would never
  // arrive, and the PC would keep the button down.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  fake.window("pointerup", mouse({ button: 0 }));
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("the release leaves once, and only for a button that was down", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  fake.window("pointerup", mouse({ button: 2 }), );
  assert.deepEqual(buttons(), [], "a button that was never pressed");
  fake.window("pointerup", mouse({ button: 0 }));
  fake.window("pointerup", mouse({ button: 0 }));
  assert.equal(buttons().length, 1, "and never twice");
});

test("a button released outside the window is seen on the way back", (t) => {
  // No pointer capture, on purpose: it would keep the `pointermove` coming
  // outside the window and kill the `pointerleave` that stops the follow. So
  // no `pointerup` arrives at all, and `event.buttons` is what tells us.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  // The mouse comes back into the zone with nothing pressed any more.
  zone.emit("pointermove", mouse({ clientX: 500, clientY: 450, buttons: 0 }));
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("a move with the button still down releases nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  // Mask 1: the left button is still down. That is a drag.
  zone.emit("pointermove", mouse({ clientX: 500, clientY: 450, buttons: 1 }));
  assert.deepEqual(buttons(), []);
});

test("a press in the letterbox is refused, its release is not", (t) => {
  // At zoom 1 the black bands are the top and the bottom of the zone, and
  // `inject.py` clamps to the border of the desktop — where the panel of
  // Plasma lives.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  assert.equal(currentScale(), 1);

  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 20, button: 0 }));
  assert.deepEqual(buttons(), [], "nothing was pressed");
  fake.window("pointerup", mouse({ button: 0 }));
  assert.deepEqual(buttons(), [], "so nothing is released");

  // Pressed ON the image, then the mouse goes into the band and releases
  // there: the release must leave, whatever its position.
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  zone.emit("pointermove", mouse({ clientX: 450, clientY: 20, buttons: 1 }));
  sends.length = 0;
  fake.window("pointerup", mouse({ button: 0 }));
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
  assert.ok(buttons()[0].y < 0, "outside the image, and sent all the same");
});

test("mouse mode off, a mouse button pans and sends nothing", (t) => {
  t.after(resetAll);
  zoomTo(2);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  zone.emit("pointermove", mouse({ clientX: 400, clientY: 450, buttons: 1 }));
  assert.deepEqual(buttons(), []);
  assert.ok(moves().length === 0);
});

test("the context menu of the browser never opens over the video", (t) => {
  t.after(resetAll);
  assert.equal(zone.emit("contextmenu", {}).defaultPrevented, true);
});

/** The four ways out of the page that carry no lift of their own. */
const WAYS_OUT = [
  ["the loss of focus", () => fake.window("blur")],
  ["a hidden page", () => fake.hide(true)],
  ["the page leaving", () => fake.window("pagehide")],
  ["the mode switched off", () => mouseIcon.emit("click")],
];

test("every way out of the page opens the button of the mouse", (t) => {
  t.after(() => { fake.hide(false); mouseMode(false); resetAll(); });

  for (const [name, act] of WAYS_OUT) {
    mouseMode(true);
    zoomTo(2);
    mouseMode(true);
    zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
    assert.equal(buttons().length, 1, `${name}: the press must leave first`);
    sends.length = 0;

    act();
    assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                     [["left", false]], name);
    fake.hide(false);
    mouseMode(false);
    resetAll();
  }
});

test("every way out of the page opens the button of the FINGER", (t) => {
  // The locked phone is the one that matters, and there it is a finger that
  // holds the button — `mouseHeld` is always empty on a phone. A guard that
  // only walked the buttons of the mouse would release nothing at all.
  t.after(() => { fake.hide(false); mouseMode(false); resetAll(); });

  for (const [name, act] of WAYS_OUT) {
    mouseMode(true);
    zoomTo(2);
    mouseMode(true);
    // Tap, then a tap held and moved: the drag closes the left button.
    touch("touchstart", [finger(450, 450, 0)], 0);
    touch("touchend", [], 80);
    touch("touchstart", [finger(450, 450, 0)], 200);
    touch("touchmove", [finger(450 + TAP_SLOP + 1, 450, 0)], 300);
    assert.deepEqual(buttons().map((m) => [m.button, m.press]).slice(-1),
                     [["left", true]], `${name}: the drag must hold first`);
    sends.length = 0;

    act();
    assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                     [["left", false]], name);
    fake.hide(false);
    mouseMode(false);
    resetAll();
  }
});

test("a pointercancel of the mouse opens the button, with no button field", (t) => {
  // The specification gives `button = -1` when nothing changed, and a
  // cancellation inherits no mask: a mouse unplugged, a Bluetooth link lost,
  // a modal dialog of the browser. Nothing more comes from that pointer, and
  // `pointerleave` deliberately releases nothing.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  fake.window("pointercancel", mouse({ button: -1 }));
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("pointerleave does NOT open a mouse button that is held", (t) => {
  // To drag an object towards a part of the desktop that is not visible, the
  // pointer must be parked in the band at the edge of the zone. One pixel
  // further and a release there would drop the object at the edge.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  sends.length = 0;

  zone.emit("pointerleave", mouse({}));
  assert.deepEqual(buttons(), []);
});

test("a button leaves even when the send buffer is full", (t) => {
  // `sendPointer` drops a position above `MAX_BUFFERED`, and the next one
  // replaces it. A dropped release leaves the button down for good on a
  // socket that stays OPEN, so the server never learns of it.
  t.after(() => { WebSocket.last.bufferedAmount = 0; mouseMode(false);
                  resetAll(); });
  zoomTo(2);
  mouseMode(true);
  WebSocket.last.bufferedAmount = 1e9;

  zone.emit("pointerdown", mouse({ clientX: 450, clientY: 450, button: 0 }));
  fake.window("pointerup", mouse({ button: 0 }));
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", true], ["left", false]]);
  assert.deepEqual(moves(), [], "while a position would have been dropped");
});

test("a touchcancel on a landed finger clicks nothing", (t) => {
  // The system took the finger back — an edge swipe of the launcher, a
  // notification. The user did not lift it, so there is no tap.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchcancel", [], 80);
  assert.deepEqual(buttons(), []);
});

// --- The clicks of the finger ----------------------------------------------
//
// The rule itself lives in `clicks.test.mjs`, which drives the machine
// directly. What these tests hold is the WIRING: the events of the browser
// that reach the machine, and the messages its intents produce.

test("a tap clicks left, where the finger landed", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const desktop = desktopUnder(450, 450);

  touch("touchstart", [finger(450, 450, 0)], 0);
  assert.deepEqual(buttons(), [], "nothing on the landing");
  touch("touchend", [], 80);

  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", true], ["left", false]]);
  near(buttons()[0].x, desktop.x, TENTH);
  near(buttons()[0].y, desktop.y, TENTH);
});

test("two taps send two pairs: KDE makes the double click", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  touch("touchstart", [finger(451, 450, 0)], 200);
  touch("touchend", [], 280);
  assert.equal(buttons().length, 4);
  assert.deepEqual(buttons().map((m) => m.press), [true, false, true, false]);
});

test("a still finger held long right-clicks, and the phone vibrates", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  fake.vibrations().length = 0;

  touch("touchstart", [finger(450, 450, 0)], 0);
  assert.deepEqual(fake.timers(), [LONG_PRESS], "one timer, armed");
  fake.expire();

  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["right", true], ["right", false]]);
  assert.deepEqual(fake.vibrations(), [10]);
  // The lift that follows sends nothing: the right click already left.
  sends.length = 0;
  touch("touchend", [], 800);
  assert.deepEqual(buttons(), []);
});

test("the timer of the long press is cancelled by the lift", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  assert.deepEqual(fake.timers(), [], "nothing is left to fire");
  sends.length = 0;
  fake.expire();
  assert.deepEqual(buttons(), [], "and firing it anyway clicks nothing");
});

test("a tap in the letterbox clicks nothing at all", (t) => {
  // At zoom 1 the black bands are three quarters of a portrait screen, and
  // `inject.py` clamps to the border of the desktop — the panel of Plasma.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  assert.equal(currentScale(), 1);
  touch("touchstart", [finger(450, 20, 0)], 0);
  touch("touchend", [], 80);
  assert.deepEqual(buttons(), []);
});

test("a tap, then a tap held and moved, drags with the left button", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const landing = desktopUnder(450, 450);

  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  sends.length = 0;

  touch("touchstart", [finger(450, 450, 0)], 200);
  touch("touchmove", [finger(450 + TAP_SLOP + 1, 450, 0)], 300);
  const pressed = buttons();
  assert.deepEqual(pressed.map((m) => [m.button, m.press]),
                   [["left", true]], "pressed at the crossing of the slop");
  near(pressed[0].x, landing.x, TENTH, "at the LANDING point");

  frames(2);
  assert.ok(moves().length > 0, "and the cursor follows");
  sends.length = 0;
  touch("touchend", [], 400);
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("a gesture cancelled during a drag opens the button", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  touch("touchstart", [finger(450, 450, 0)], 200);
  touch("touchmove", [finger(450 + TAP_SLOP + 1, 450, 0)], 300);
  sends.length = 0;

  touch("touchcancel", [], 400);
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("the loss of focus during a drag opens the button", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  touch("touchstart", [finger(450, 450, 0)], 200);
  touch("touchmove", [finger(450 + TAP_SLOP + 1, 450, 0)], 300);
  sends.length = 0;

  fake.window("blur");
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", false]]);
});

test("the tap that catches a gliding image clicks nothing", (t) => {
  // In mouse mode the two-finger pan still throws the image, and a finger
  // landing is the gesture that catches it. Clicking there would click the
  // remote desktop every time the user stops the image.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(3);
  mouseMode(true);
  flickTwoFingers();
  frames(3);
  assert.ok(fake.pendingFrames() > 0, "the image glides");
  sends.length = 0;

  touch("touchstart", [finger(450, 450, 0)], 1000);
  touch("touchend", [], 1080);
  assert.deepEqual(buttons(), []);
  assert.equal(fake.pendingFrames(), 0, "and the glide is caught");
});

test("a thumb on the icon bar is not a second finger", (t) => {
  // `event.touches` carries every contact of the SCREEN. Counted, that thumb
  // would make every tap of the other hand do nothing at all, silently.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);

  touch("touchstart", [barFinger(880, 880)], 0);
  touch("touchstart", [barFinger(880, 880), finger(450, 450, 0)], 10);
  touch("touchend", [barFinger(880, 880)], 90);
  assert.deepEqual(buttons().map((m) => [m.button, m.press]),
                   [["left", true], ["left", false]], "the tap still clicks");
});

test("mouse mode off, a tap sends nothing and pans", (t) => {
  t.after(resetAll);
  zoomTo(2);
  touch("touchstart", [finger(450, 450, 0)], 0);
  touch("touchend", [], 80);
  assert.deepEqual(buttons(), []);
  assert.deepEqual(fake.timers(), [], "and no long press is armed");
});

// --- The wheel of three fingers --------------------------------------------

test("three fingers scroll the PC, and the image stays put", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const before = video.style.transform;

  touch("touchstart", threeFingers(450, 450), 0);
  assert.deepEqual(scrolls(), [], "nothing on the landing");
  touch("touchmove", threeFingers(450, 450 - TAP_SLOP - 10), 100);

  assert.equal(scrolls().length, 1);
  assert.ok(scrolls()[0].dy < 0, "the content follows the fingers upwards");
  assert.equal(video.style.transform, before, "and the image did not move");
  touch("touchend", [], 200);
});

test("the cursor is placed once, at the landing of the three fingers", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const landing = desktopUnder(450, 450);

  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 400), 100);
  touch("touchmove", threeFingers(700, 300), 200);

  // Every message carries the SAME position: the one of the landing.
  for (const message of scrolls()) {
    near(message.x, landing.x, TENTH);
    near(message.y, landing.y, TENTH);
  }
  touch("touchend", [], 300);
});

test("inside the slop, three fingers send nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 450 - TAP_SLOP + 1), 100);
  assert.deepEqual(scrolls(), []);
  touch("touchend", [], 200);
});

test("three fingers own the gesture: no pinch, no pan, no click", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const before = video.style.transform;

  // Two of the three fingers move apart: that would be a pinch.
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", [finger(300, 450, 0), finger(450, 450, 1),
                      finger(600, 450, 2)], 100);
  assert.equal(video.style.transform, before, "the image is untouched");

  // Down to two fingers, still nothing: the gesture is spent.
  touch("touchend", [finger(300, 450, 0), finger(600, 450, 1)], 200);
  touch("touchmove", [finger(200, 450, 0), finger(700, 450, 1)], 300);
  assert.equal(video.style.transform, before, "and still untouched");

  touch("touchend", [], 400);
  assert.deepEqual(buttons(), [], "and no click was ever sent");
});

test("the screen emptied gives the pinch back", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 400), 100);
  touch("touchend", [], 200);

  const before = currentScale();
  touch("touchstart", [finger(400, 450, 0)], 300);
  touch("touchstart", [finger(400, 450, 0), finger(500, 450, 1)], 310);
  touch("touchmove", [finger(350, 450, 0), finger(550, 450, 1)], 400);
  assert.ok(currentScale() > before, "the pinch works again");
  touch("touchend", [], 500);
});

test("a fourth finger ends the scroll and throws nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 350), 100);
  sends.length = 0;

  touch("touchstart", [...threeFingers(450, 350), finger(700, 700, 3)], 150);
  assert.equal(fake.pendingFrames(), 0, "no glide was armed");
  touch("touchmove", [...threeFingers(450, 250), finger(700, 700, 3)], 200);
  assert.deepEqual(scrolls(), [], "and nothing scrolls any more");
  touch("touchend", [], 300);
});

test("a lift throws the scroll, and the glide keeps sending", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  // A real flick: 40 px every 16 ms, so 2500 px/s.
  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  // EVERY finger lifts, in one event: the ordinary ending, and the one
  // that broke. The glide is armed at the first change of the count, and
  // the state of the gesture is cleared at the last lift — a glide that
  // read that state would then send nothing at all, silently.
  touch("touchend", [], 96);
  assert.ok(fake.pendingFrames() > 0, "a glide is asked for");
  sends.length = 0;
  const image = video.style.transform;

  frames(20);
  assert.ok(scrolls().length > 5, "the scroll goes on alone");
  assert.ok(scrolls().every((m) => m.dy < 0), "in the same direction");
  // The image must NOT glide as well. The flick is armed at the FIRST
  // change of the count, so the last lift could arm a second glide on the
  // tracker of the pan — two loops decaying the same state, and the image
  // flying off instead of the document.
  assert.equal(video.style.transform, image, "the image did not glide");
  frames(400, 90000);
  assert.equal(fake.pendingFrames(), 0, "and it stops by itself");
});

test("the glide sends at the point of the landing, not at zero", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const landing = desktopUnder(450, 600);

  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  touch("touchend", [], 96);
  sends.length = 0;
  frames(20);

  assert.ok(scrolls().length > 0);
  for (const message of scrolls()) {
    near(message.x, landing.x, TENTH);
    near(message.y, landing.y, TENTH);
  }
});

test("a partial touchcancel keeps the gesture inert", (t) => {
  // `touchcancel` may cancel a SUBSET of the touches. Handing the gesture
  // back there would let the pinch resume in the middle of the hand, and a
  // finger landing again would scroll at the position of the gesture before
  // — even in the letterbox, where nothing may scroll.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 350), 100);
  const scale = currentScale();
  sends.length = 0;

  touch("touchcancel", [finger(300, 450, 0), finger(600, 450, 1)], 200);
  touch("touchmove", [finger(200, 450, 0), finger(700, 450, 1)], 300);
  assert.equal(currentScale(), scale, "the pinch stays out");
  assert.deepEqual(scrolls(), [], "and nothing scrolls");

  touch("touchend", [], 400);
  assert.deepEqual(scrolls(), []);
});

test("the mode switched off frees the gesture at once", (t) => {
  // The opposite of a cancellation: with the mode off, the pinch and the
  // pan are all that is left, and they must not wait for the next lift.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 350), 100);

  mouseIcon.emit("click");            // mode off, fingers still down
  const before = currentScale();
  touch("touchmove", [finger(300, 450, 0), finger(600, 450, 1)], 200);
  touch("touchmove", [finger(200, 450, 0), finger(700, 450, 1)], 300);
  assert.ok(currentScale() > before, "the pinch works again");
  touch("touchend", [], 400);
});

test("the amount of a scroll is the travel divided by factor(), exactly", (t) => {
  // The trap 22.4 names: dividing by `scale` instead of `factor()`. On this
  // zone, `base()` is 0.46875, so at zoom 2 the two differ by more than
  // twice — and no test of the amplitude would have seen it.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const factor = readTransform().k;

  touch("touchstart", threeFingers(450, 600), 0);
  touch("touchmove", threeFingers(450, 600 - TAP_SLOP - 100), 100);
  assert.equal(scrolls().length, 1);
  // `place` then `scroll`: the travel of that first message is the whole
  // distance since the landing.
  near(scrolls()[0].dy, -(TAP_SLOP + 100) / factor, 0.2);
  touch("touchend", [], 200);
});

test("the inertia of the scroll is read at every frame", (t) => {
  const field = fake.elements.get("scroll-inertia-range");
  t.after(() => {
    field.value = "0.35";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  touch("touchend", [], 96);
  frames(3);
  assert.ok(fake.pendingFrames() > 0, "the glide runs");
  sends.length = 0;

  // Its OWN setting, not the one of the pan: moving it to 0 must stop it.
  field.value = "0";
  field.emit("input");
  frames(10, 50000);
  assert.deepEqual(scrolls(), []);
  assert.equal(fake.pendingFrames(), 0);
});

test("a touchcancel of three fingers throws nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  sends.length = 0;

  // On several Android skins a three-finger swipe IS the screenshot gesture.
  touch("touchcancel", [], 96);
  assert.equal(fake.pendingFrames(), 0, "no glide");
  frames(20);
  assert.deepEqual(scrolls(), []);
});

test("a hidden page cancels the glide of the scroll", (t) => {
  // A glide does not die when the frames stop, it RESUMES. Without this,
  // a flick followed by a locked screen would send the rest of its travel
  // to the PC minutes later.
  t.after(() => { fake.hide(false); mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  touch("touchend", [], 96);
  assert.ok(fake.pendingFrames() > 0, "the glide runs");
  sends.length = 0;

  fake.hide(true);
  assert.equal(fake.pendingFrames(), 0, "and it is cancelled, not frozen");
  frames(20, 90000);
  assert.deepEqual(scrolls(), []);
});

test("three fingers landing in the letterbox scroll nothing", (t) => {
  // The clamp of the server would send the point onto the border of the
  // desktop, where the panel of Plasma changes the virtual desktop, the
  // volume or the brightness.
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  assert.equal(currentScale(), 1);

  touch("touchstart", threeFingers(450, 20), 0);
  touch("touchmove", threeFingers(450, 120), 100);
  assert.deepEqual(scrolls(), []);
  touch("touchend", [], 200);
});

test("the scroll of three fingers respects the speed setting", (t) => {
  const field = fake.elements.get("scroll-speed-range");
  t.after(() => {
    field.value = "1";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });
  zoomTo(2);
  mouseMode(true);

  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 350), 100);
  const plain = scrolls()[0].dy;
  touch("touchend", [], 200);

  field.value = "2";
  field.emit("input");
  sends.length = 0;
  touch("touchstart", threeFingers(450, 450), 1000);
  touch("touchmove", threeFingers(450, 350), 1100);
  near(scrolls()[0].dy, plain * 2, 0.2);
  touch("touchend", [], 1200);
});

test("an inertia of zero throws no scroll glide", (t) => {
  const field = fake.elements.get("scroll-inertia-range");
  t.after(() => {
    field.value = "0.35";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });
  zoomTo(2);
  mouseMode(true);
  field.value = "0";
  field.emit("input");

  touch("touchstart", threeFingers(450, 600), 0);
  for (let i = 1; i <= 5; i += 1) {
    touch("touchmove", threeFingers(450, 600 - 40 * i), i * 16);
  }
  touch("touchend", [], 96);
  assert.equal(fake.pendingFrames(), 0);
});

test("the wheel carrying ctrlKey is ignored, and the page never zooms", (t) => {
  // A trackpad pinch arrives as a wheel with that flag. `preventDefault` is
  // called all the same, or Ctrl+wheel would zoom the browser PAGE over the
  // video.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  const before = video.style.transform;

  const event = zone.emit("wheel", { deltaY: -120, deltaMode: 0, ctrlKey: true,
                                     clientX: 450, clientY: 450 });
  assert.equal(event.defaultPrevented, true, "the page zoom is refused");
  assert.deepEqual(scrolls(), [], "and nothing left for the PC");
  assert.equal(video.style.transform, before);
});

test("the wheel counts in LINES under Firefox Linux", (t) => {
  // `deltaMode` 1 means lines, and the table of `app.js` turns one into 16
  // pixels. Without it, one notch would scroll by 3 instead of 48.
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);

  zone.emit("wheel", { deltaY: -3, deltaMode: 1, clientX: 450, clientY: 450 });
  const lines = scrolls()[0].dy;
  sends.length = 0;
  zone.emit("wheel", { deltaY: -48, deltaMode: 0, clientX: 450, clientY: 450 });
  near(scrolls()[0].dy, lines, 0.2);
});

test("the wheel respects the speed setting", (t) => {
  const field = fake.elements.get("scroll-speed-range");
  t.after(() => {
    field.value = "1";
    field.emit("input");
    mouseMode(false);
    resetAll();
  });
  zoomTo(2);
  mouseMode(true);
  zone.emit("wheel", { deltaY: -120, deltaMode: 0,
                       clientX: 450, clientY: 450 });
  const plain = scrolls()[0].dy;

  field.value = "2";
  field.emit("input");
  sends.length = 0;
  zone.emit("wheel", { deltaY: -120, deltaMode: 0,
                       clientX: 450, clientY: 450 });
  near(scrolls()[0].dy, plain * 2, 0.2);
});

test("the horizontal wheel scrolls horizontally", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  zoomTo(2);
  mouseMode(true);
  zone.emit("wheel", { deltaX: 120, deltaY: 0, deltaMode: 0,
                       clientX: 450, clientY: 450 });
  assert.equal(scrolls().length, 1);
  assert.ok(scrolls()[0].dx < 0, "a wheel pushed right asks to go left");
  assert.equal(scrolls()[0].dy, 0);
});

test("a wheel in the letterbox scrolls nothing", (t) => {
  t.after(() => { mouseMode(false); resetAll(); });
  mouseMode(true);
  zone.emit("wheel", { deltaY: -120, deltaMode: 0,
                       clientX: 450, clientY: 20 });
  assert.deepEqual(scrolls(), []);
});

test("a scroll refused by the congestion guard is not lost", (t) => {
  // A delta does not heal itself: the next message carries the next travel,
  // not the sum. What the page refused, it repairs.
  t.after(() => {
    WebSocket.last.bufferedAmount = 0;
    mouseMode(false);
    resetAll();
  });
  zoomTo(2);
  mouseMode(true);
  touch("touchstart", threeFingers(450, 450), 0);
  touch("touchmove", threeFingers(450, 350), 100);
  const first = scrolls()[0].dy;
  sends.length = 0;

  WebSocket.last.bufferedAmount = 1e9;
  touch("touchmove", threeFingers(450, 300), 200);
  assert.deepEqual(scrolls(), [], "nothing left while the buffer is full");

  WebSocket.last.bufferedAmount = 0;
  touch("touchmove", threeFingers(450, 250), 300);
  assert.equal(scrolls().length, 1);
  near(scrolls()[0].dy, first, 0.2, "and it carries BOTH travels");
  touch("touchend", [], 400);
});

// --- Reconnection (27) -------------------------------------------------------

/**
 * Puts the socket back in the state the rest of this file expects: one open
 * socket, no retry armed. Every test of this section ends there, because
 * `app.js` is imported ONCE for the whole file.
 */
function reconnected(t) {
  t.after(() => {
    // Fire whatever retry is armed, then finish the handshake of whichever
    // socket is the last one. A trip through the background puts `attempt`
    // back to zero — `onopen` no longer does, because a handshake is not a
    // success until the stream arrives (27).
    fake.expire();
    WebSocket.last.open();
    fake.hide(true);
    fake.hide(false);
    sends.length = 0;
    log.entries.length = 0;
  });
}

test("a socket that closes arms a retry, and the retry opens a new one", (t) => {
  reconnected(t);
  const before = WebSocket.count;
  WebSocket.last.close();
  // Nothing at once: the delay is what stops a dead server being hammered.
  assert.equal(WebSocket.count, before);
  assert.deepEqual(fake.timers(), [1000]);
  fake.expire();
  assert.equal(WebSocket.count, before + 1);
  assert.equal(WebSocket.last.url, "ws://example/ws");
});

test("the delay grows, and the banner says what is happening", (t) => {
  reconnected(t);
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [1000]);
  assert.match(fake.elements.get("banner").textContent, /reconnecting/i);
  fake.expire();
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [2000]);
  fake.expire();
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [4000]);
});

test("the tab coming back reconnects at once, and forgets the wait", (t) => {
  // **The half of the rule that matters on a phone** (27): the timers of a
  // background tab are throttled, and a phone freezes them outright, so the
  // retry armed before the trip may never fire at all.
  reconnected(t);
  WebSocket.last.close();
  fake.expire();
  WebSocket.last.close();      // the second attempt failed too: delay 2000
  const before = WebSocket.count;
  fake.hide(true);
  fake.hide(false);
  assert.equal(WebSocket.count, before + 1, "no socket was opened");
  // And the wait went back to its shortest: the user is here.
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [1000]);
});

test("a tab coming back on an open socket opens nothing", (t) => {
  reconnected(t);
  const before = WebSocket.count;
  fake.hide(true);
  fake.hide(false);
  assert.equal(WebSocket.count, before);
});

test("one retry at a time, however many closes arrive", (t) => {
  reconnected(t);
  WebSocket.last.close();
  WebSocket.last.close();
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [1000]);
});

test("the zoom and the framing survive the reconnection", (t) => {
  // The whole point: the `View` belongs to the page, not to the connection.
  // The desktop did not change size while the phone was in a pocket, so
  // `createView` keeps what was there.
  reconnected(t);
  zoomTo(3);
  touch("touchstart", [finger(600, 450, 0)], 0);
  touch("touchmove", [finger(400, 450, 0)], 16);
  touch("touchend", [], 32);
  const framing = readTransform();
  WebSocket.last.close();
  fake.expire();
  WebSocket.last.open();
  // The new stream arrives, with the dimensions of the old one.
  video.emit("loadedmetadata");
  assert.deepEqual(readTransform(), framing);
});

/** Gives `app.js` a peer connection, the way the server does. */
function withPeer() {
  WebSocket.last.onmessage({
    data: JSON.stringify({ type: "ice-servers", servers: [] }) });
  return RTCPeerConnection.last;
}

test("a media path that dies restarts the session", (t) => {
  // **The defect of the first version, in one test.** "Video connection
  // impossible." was a FINAL message, and a final message stops every
  // attempt: a phone coming back from another application found that line
  // and nothing ever moved again. The socket can be perfectly open while the
  // video is gone, so a retry alone repairs nothing — the socket has to go
  // first (27).
  reconnected(t);
  const peer = withPeer();
  assert.equal(WebSocket.last.readyState, 1, "the socket is up");
  peer.iceFails();
  // The socket was closed on purpose, and its `onclose` armed the retry.
  assert.equal(WebSocket.last.readyState, 3);
  assert.deepEqual(fake.timers(), [1000]);
  const before = WebSocket.count;
  fake.expire();
  assert.equal(WebSocket.count, before + 1);
  // And the peer connection of before was closed, not left firing.
  assert.equal(peer.closed, true);
});

test("the modern state says the same thing", (t) => {
  reconnected(t);
  const peer = withPeer();
  peer.connectionFails();
  assert.equal(WebSocket.last.readyState, 3);
  assert.deepEqual(fake.timers(), [1000]);
});

test("a connection from before a restart restarts nothing", (t) => {
  // It goes on firing its state changes for a while. One of them saying
  // "failed" would throw away the session that replaced it.
  reconnected(t);
  const old = withPeer();
  old.iceFails();
  fake.expire();
  WebSocket.last.open();
  const fresh = withPeer();
  assert.notEqual(fresh, old);
  const before = WebSocket.count;
  old.iceFails();
  assert.equal(WebSocket.count, before, "the old one threw the new one away");
  assert.equal(WebSocket.last.readyState, 1);
});

test("the delay grows while the stream never arrives", (t) => {
  // A handshake that succeeds and a video that then fails is a loop. Without
  // this the delay would go back to one second at every turn, which is a
  // hammer and not a retry (27).
  reconnected(t);
  withPeer().iceFails();
  assert.deepEqual(fake.timers(), [1000]);
  fake.expire();
  WebSocket.last.open();
  withPeer().iceFails();
  assert.deepEqual(fake.timers(), [2000]);
});

test("the stream arriving puts the delay back to its shortest", (t) => {
  reconnected(t);
  withPeer().iceFails();
  fake.expire();
  WebSocket.last.open();
  // The stream arrives this time, on the connection of the NEW session.
  withPeer().ontrack({ streams: [{}] });
  assert.equal(fake.elements.get("banner").textContent, "");
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [1000]);
});

test("the clipboard button survives a press with no socket", (t) => {
  // **`onClipboard` has to ANSWER** (28). It drops the message when the
  // socket is not open, and the panel needs to hear that: a question nobody
  // heard is a question nobody will answer, and the panel used to wait for
  // it for the life of the page.
  reconnected(t);
  const button = fake.elements.get("clipboard");
  WebSocket.last.close();
  button.emit("click");
  assert.match(fake.elements.get("banner").textContent, /Not connected/);
  // Back up, and the button works again — which is what the defect denied.
  fake.expire();
  WebSocket.last.open();
  sends.length = 0;
  button.emit("click");
  assert.equal(sends.filter((m) => m.type === "clipboard").length, 1);
});

test("a quality message builds the slider and a change sends the profile", (t) => {
  // Both ends of the `quality` message type, through `app.js`: the server's
  // list reaches the panel, and the chosen id leaves on the socket.
  t.after(() => { sends.length = 0; });
  const profiles = [[1000, 10], [2000, 15], [3000, 15], [4000, 15],
                    [6000, 20], [8000, 30], [12000, 30]]
    .map(([kbps, fps]) => ({ id: `${kbps}/${fps}`, kbps, fps }));
  WebSocket.last.onmessage({ data: JSON.stringify(
    { type: "quality", profiles, current: "4000/15" }) });
  const field = fake.elements.get("quality-range");
  assert.equal(field.disabled, false);
  sends.length = 0;
  field.value = "5";
  field.emit("change");
  assert.deepEqual(sends.filter((m) => m.type === "quality"),
                   [{ type: "quality", profile: "8000/30" }]);
});

test("a final error stops every attempt", (t) => {
  // "Another session has taken over" is not a link that broke: retrying
  // would fight the client that took it (27). The page is dead after this,
  // so this test runs LAST and the file ends with it.
  reconnected(t);
  WebSocket.last.onmessage({
    data: JSON.stringify({ type: "error", reason: "replaced" }) });
  const before = WebSocket.count;
  WebSocket.last.close();
  assert.deepEqual(fake.timers(), [], "a retry was armed");
  fake.hide(true);
  fake.hide(false);
  assert.equal(WebSocket.count, before, "a socket was opened");
});

// **BOUNDARY OF THE FILE.** This test loads a SECOND instance of `app.js`,
// which keeps its listeners on the same elements. Everything after this line
// therefore sees each event handled TWICE — except the `touch` pointers,
// which the first instance sets aside (`foreignPointer`).
//
// Rule: no ordinary test after this line. Only the tests that explicitly
// exploit the fallback without Touch Events have their place there, and they
// must say so.
test("without Touch Events, a touch pointer moves the image", async (t) => {
  // The detection happens at import: reloading the module is the only way to
  // test it. The query string forces a second copy.
  delete globalThis.window.ontouchstart;
  const zone2 = fake.elements.get("zone");
  const beforeImport = zone2.listeners.get("pointermove").length;
  await import("../../src/deskrtc/web/app.js?fallback");
  assert.equal(zone2.listeners.get("pointermove").length, beforeImport + 1,
               "the second instance has placed its listeners");

  // It builds its own `View`, then we zoom with the wheel: at 1× a pan would
  // move nothing, and the test would prove nothing.
  video.emit("loadedmetadata");
  for (let i = 0; i < 5; i += 1) {
    zone2.emit("wheel", { deltaY: -100, deltaMode: 0,
                          clientX: 450, clientY: 450 });
  }
  const before = video.style.transform;

  // The FIRST instance sets this pointer aside (it saw `ontouchstart`); the
  // second accepts it. The image must therefore move.
  zone2.emit("pointerdown",
             { pointerId: 3, pointerType: "touch", clientX: 450, clientY: 450 });
  zone2.emit("pointermove",
             { pointerId: 3, pointerType: "touch", clientX: 380, clientY: 450 });
  const after = video.style.transform;
  zone2.emit("pointerup", { pointerId: 3, pointerType: "touch" });

  assert.notEqual(after, before, "the touch pointer must lead the pan");
  const dx = Number(after.match(/translate\((-?[\d.]+)px/)[1])
    - Number(before.match(/translate\((-?[\d.]+)px/)[1]);
  near(dx, -70, READ_EPS);
});

// After the test above, TWO instances of `app.js` listen to the same
// elements. A `touch` pointer only concerns the second one: the first saw
// `ontouchstart` at its import, so it sets it aside (`foreignPointer`). That
// is what makes this last block readable.
test("fallback without Touch Events: the slop applies too", async () => {
  const fingerPointer = (x, y) => ({ pointerId: 4, pointerType: "touch",
                                     clientX: x, clientY: y });
  sends.length = 0;
  mouseIcon.emit("click");          // switches both instances on

  zone.emit("pointerdown", fingerPointer(450, 450));
  zone.emit("pointermove", fingerPointer(452, 451));
  frames(3);
  assert.deepEqual(moves(), [],
                   "inside the slop: the gesture is still a tap, so a click");

  zone.emit("pointermove", fingerPointer(500, 420));
  frames(1);
  assert.equal(moves().length, 1, "beyond the threshold: the pointer follows");

  // Finger lifted: the next press must redo its 4 px.
  zone.emit("pointerup", fingerPointer(500, 420));
  sends.length = 0;
  zone.emit("pointerdown", fingerPointer(300, 300));
  zone.emit("pointermove", fingerPointer(301, 301));
  frames(3);
  assert.deepEqual(moves(), []);

  mouseIcon.emit("click");          // switches both off
});

test("the pane leaves a glide the lift had earned", (t) => {
  // **The two modes live together** (24.6), so the pane freezes nothing. A
  // finger that was panning when the OTHER hand raised the pane keeps its
  // samples — the tap landed on `#bar`, outside the zone — and its lift arms
  // the glide it earned, under a pane that is only an overlay.
  //
  // This test asserts the OPPOSITE of what it asserted until the user asked
  // for the two modes together, and that is the whole point of keeping it:
  // the rule changed, the path did not.
  t.after(resetAll);
  // The panel of this harness lives for the whole file, so aim at the state
  // and not at the tap.
  const toggle = fake.elements.get("keyboard-toggle");
  if (toggle.attributes["aria-pressed"] === "true") toggle.emit("click");
  t.after(() => {
    if (toggle.attributes["aria-pressed"] === "true") toggle.emit("click");
  });
  zoomTo(3);
  let time = 0;
  touch("touchstart", [finger(600, 450, 0)], time);
  for (let i = 1; i <= 5; i += 1) {
    time = i * 16;
    touch("touchmove", [finger(600 - 30 * i, 450, 0)], time);
  }
  // The other hand taps the toggle, which is in `#bar` and not in the zone.
  toggle.emit("click");
  assert.equal(toggle.attributes["aria-pressed"], "true");
  const before = readTransform().tx;
  touch("touchend", [], time + 16);
  assert.ok(fake.pendingFrames() > 0, "no glide was armed");
  frames(40);
  assert.ok(readTransform().tx < before - 100,
            "the image did not go on under the pane");
});

test("the zone stays live under the pane, on every handler", (t) => {
  // 24.6: the pane takes nothing away. Five handlers of the zone read a
  // keyboard flag until the user asked for the two modes together — `wheel`,
  // `touchstart`, `touchmove`, `pointerdown`, `pointermove` — and each one
  // is walked here, with the pane up. A mutant that brings any of them back
  // fails on the line that names it.
  t.after(resetAll);
  const toggle = fake.elements.get("keyboard-toggle");
  if (toggle.attributes["aria-pressed"] === "true") toggle.emit("click");
  t.after(() => {
    if (toggle.attributes["aria-pressed"] === "true") toggle.emit("click");
  });
  zoomTo(3);
  toggle.emit("click");

  // One finger: it pans. `touchstart` and `touchmove`.
  let state = readTransform();
  touch("touchstart", [finger(600, 450, 0)], 0);
  touch("touchmove", [finger(400, 450, 0)], 16);
  touch("touchend", [], 32);
  assert.notDeepEqual(readTransform(), state, "a finger moved nothing");

  // Two fingers: they pinch.
  state = readTransform();
  touch("touchstart", [finger(500, 450, 0), finger(700, 450, 1)], 40);
  touch("touchmove", [finger(400, 450, 0), finger(800, 450, 1)], 56);
  touch("touchend", [], 72);
  assert.notEqual(readTransform().k, state.k, "two fingers zoomed nothing");

  // The wheel: it zooms.
  state = readTransform();
  zone.emit("wheel", { deltaY: -300, clientX: 600, clientY: 450 });
  assert.notEqual(readTransform().k, state.k, "the wheel zoomed nothing");

  // A mouse: it pans. `pointerdown` and `pointermove`.
  state = readTransform();
  zone.emit("pointerdown", { pointerType: "mouse", pointerId: 7, button: 0,
                             clientX: 600, clientY: 450, isPrimary: true });
  zone.emit("pointermove", { pointerType: "mouse", pointerId: 7,
                             clientX: 300, clientY: 450, isPrimary: true });
  zone.emit("pointerup", { pointerType: "mouse", pointerId: 7, button: 0,
                           clientX: 300, clientY: 450, isPrimary: true });
  assert.notDeepEqual(readTransform(), state, "a mouse moved nothing");
});
