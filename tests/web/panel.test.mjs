// Tests of `src/deskrtc/web/panel.js`, under `node --test`.
//
// `panel.js` touches the DOM, and there is neither a browser nor jsdom here.
// This file therefore places a tiny DOM, just what the module calls. The goal
// is not to test the rendering — it is to test the rules that break in
// silence: the threshold between tap and drag, and the `getStats` timer,
// which must not run when the list is folded.
import test from "node:test";
import assert from "node:assert/strict";

import { createPanel, formatProfile, log, logText, webVersion }
  from "../../src/deskrtc/web/panel.js";
import { KEYS, MAX_TEXT, MODIFIERS }
  from "../../src/deskrtc/web/keyboard.js";
import { createSettings } from "../../src/deskrtc/web/settings.js";
import { FakeElement, settle, installDom } from "./fake-dom.mjs";

/** The complete markup of the panel, `index.html` being authoritative. */
const PANEL_IDS = [
  "bar", "menu", "mouse-toggle", "panel", "handle", "level", "quality-now",
  "keyboard-toggle", "clipboard", "keyboard-pane", "keyboard-text", "keyboard-report", "keyboard-mods",
  "keyboard-top", "keyboard-cluster", "keyboard-strip", "keyboard-more",
  "keyboard-secret", "keyboard-password", "keyboard-reveal",
  "keyboard-grip",
  "keyboard-board", "keyboard-edit", "keyboard-nav", "keyboard-function",
  "keyboard-pad", "keyboard-send", "keyboard-clear",
  "keyboard-actions",
  "visible", "fit", "toggle-info", "toggle-log", "toggle-settings",
  "info", "log", "log-title", "settings", "quality-range", "quality-value",
  "speed-range",
  "speed-value", "edge-range", "edge-value", "edge-help",
  "inertia-range", "inertia-value", "fullscreen",
  "theme-system", "theme-dark", "theme-light",
  "scroll-speed-range", "scroll-speed-value",
  "scroll-inertia-range", "scroll-inertia-value", "reset",
];

// --- Harness ----------------------------------------------------------------

/** Places the DOM of the panel and returns what is needed to drive it. */
function install({ position = null } = {}) {
  const fake = installDom({
    ids: PANEL_IDS,
    position,
  });
  // The bar carries the size: four icons of 44 px and three gaps of 6 px.
  const bar = fake.elements.get("bar");
  bar.width = 194;
  bar.height = 44;
  const panel = fake.elements.get("panel");
  panel.width = 272;
  panel.height = 200;
  panel.hidden = true;
  fake.elements.get("info").hidden = true;
  fake.elements.get("log").hidden = true;
  fake.elements.get("log-title").hidden = true;
  // The `meta` tag that `signaling.py` fills at every request to `/`.
  const meta = new FakeElement("meta");
  meta.content = "94772937";
  fake.setSelector('meta[name="deskrtc-version"]', meta);
  // The log is a module singleton: without this cleanup, a test would see the
  // entries of the previous one.
  log.entries.length = 0;
  log.listener = null;

  const restoreDom = fake.restore;
  return {
    ...fake,
    restore: () => {
      log.listener = null;
      log.entries.length = 0;
      restoreDom();
    },
  };
}

/** Dummy `View`: the panel only reads `scale` and `visibleArea()`. */
const fakeView = {
  scale: 2.35,
  visibleArea: () => ({ x0: 480, y0: 60, x1: 1440, y1: 1020,
                        width: 960, height: 960 }),
};

function report(entries) {
  return new Map(entries.map((s) => [s.id, s]));
}

function videoStats({ timestamp, bytes, delay = 0, count = 0 }) {
  return report([
    { id: "e", type: "inbound-rtp", kind: "video", timestamp,
      bytesReceived: bytes, framesPerSecond: 15, frameWidth: 1920,
      frameHeight: 1080, framesDecoded: 300, framesDropped: 2,
      jitterBufferDelay: delay, jitterBufferEmittedCount: count,
      codecId: "c" },
    { id: "c", type: "codec", mimeType: "video/H264",
      sdpFmtpLine: "profile-level-id=42c02a" },
    { id: "t", type: "transport", selectedCandidatePairId: "p" },
    { id: "p", type: "candidate-pair", state: "succeeded", nominated: true,
      localCandidateId: "l", remoteCandidateId: "r" },
    { id: "l", type: "local-candidate", candidateType: "srflx" },
    { id: "r", type: "remote-candidate", candidateType: "relay" },
  ]);
}

/** Panel installed, with drivable accessors. */
function mount(options = {}) {
  const fake = install(options);
  const state = { view: fakeView, pc: null, calls: 0, fits: 0,
                  toggles: [], qualities: [] };
  const api = createPanel({
    view: () => state.view,
    pc: () => state.pc,
    codecs: () => "H.264 receivable: 42e01f",
    fit: () => { state.fits += 1; },
    onMouseMode: (active) => { state.toggles.push(active); },
    onQuality: options.onQuality
      ?? ((id) => { state.qualities.push(id); return true; }),
    settings: options.settings === undefined
      ? createSettings({ storage: null, touch: true })
      : options.settings,
  });
  return { ...fake, state, api };
}

/** A real tap: the press, the lift, then the click the browser derives. */
function tap(element) {
  element.emit("pointerdown", { clientX: 100, clientY: 100, target: element });
  element.emit("pointerup", { clientX: 100, clientY: 100, target: element });
  element.emit("click");
}

function drag(element, dx, dy, target = element) {
  element.emit("pointerdown", { clientX: 100, clientY: 100, target });
  element.emit("pointermove", { clientX: 100 + dx, clientY: 100 + dy, target });
  element.emit("pointerup", { clientX: 100 + dx, clientY: 100 + dy, target });
}

// --- Position and anchoring -------------------------------------------------

test("the bar places itself at the bottom right by default", (t) => {
  // 24 px, not 8: the bar stops the events that touch it, and at 8 px from
  // the corner it would eat the press of a finger that aims at the band of
  // 16 px of the edge scroll.
  const m = mount();
  t.after(m.restore);
  const bar = m.elements.get("bar");
  assert.equal(bar.style.left, 1000 - 194 - 24 + "px");
  assert.equal(bar.style.top, 800 - 44 - 24 + "px");
});

test("a saved position outside the screen is brought back inside", (t) => {
  const m = mount({ position: { x: 5000, y: -300 } });
  t.after(m.restore);
  const bar = m.elements.get("bar");
  assert.equal(bar.style.left, 1000 - 194 - 8 + "px");
  assert.equal(bar.style.top, "8px");
});

test("the resize brings the bar back into the new screen", (t) => {
  const m = mount({ position: { x: 900, y: 700 } });
  t.after(m.restore);
  globalThis.window.innerWidth = 400;
  globalThis.window.innerHeight = 300;
  m.window("resize");
  const bar = m.elements.get("bar");
  assert.equal(bar.style.left, 400 - 194 - 8 + "px");
  assert.equal(bar.style.top, 300 - 44 - 8 + "px");
});

test("an unreadable position in localStorage breaks nothing", (t) => {
  const fake = install();
  fake.storage.set("deskrtc.bar", "{not json");
  const api = createPanel({ view: () => null, pc: () => null,
                            codecs: () => "", fit: () => {} });
  fake.restore();
  assert.equal(typeof api.refresh, "function");
  assert.equal(fake.elements.get("bar").style.left, 1000 - 194 - 24 + "px");
});

// --- Mouse mode -------------------------------------------------------------

test("the bar without a layout still places itself inside the screen", (t) => {
  // `offsetWidth` is 0 as long as the layout has not happened. The fallback
  // must be worth the REAL width of the bar: too small, it would place itself
  // outside the screen, and the clamping would catch nothing since it uses
  // the same value.
  const fake = installDom({
    ids: PANEL_IDS,
  });
  const meta = new FakeElement("meta");
  meta.content = "0";
  fake.setSelector('meta[name="deskrtc-version"]', meta);
  fake.elements.get("panel").hidden = true;
  // No dimension set: `offsetWidth` and `offsetHeight` return 0.
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);

  const bar = fake.elements.get("bar");
  const left = parseFloat(bar.style.left);
  // Four icons of 44 px and three gaps of 6: the bar is 194 of them (28).
  assert.equal(left + 194, 1000 - 24, `placed at ${left}`);
});

test("the mouse mode starts off, without warning anybody", (t) => {
  const m = mount();
  t.after(m.restore);
  // Taking control of the pointer of a remote PC always asks for a gesture.
  assert.equal(m.elements.get("mouse-toggle").attributes["aria-pressed"],
               "false");
  // No toggle logged: the load of the page is not one.
  assert.deepEqual(m.state.toggles, []);
});

test("the mouse icon toggles the mode, and says it", (t) => {
  const m = mount();
  t.after(m.restore);
  const icon = m.elements.get("mouse-toggle");

  icon.emit("click");
  assert.equal(icon.attributes["aria-pressed"], "true");
  assert.deepEqual(m.state.toggles, [true]);

  icon.emit("click");
  assert.equal(icon.attributes["aria-pressed"], "false");
  assert.deepEqual(m.state.toggles, [true, false]);
});

test("the mouse icon does not open the panel", (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("mouse-toggle").emit("click");
  assert.equal(m.elements.get("panel").hidden, true);
});

test("the mouse icon does not move the bar", (t) => {
  // Only the icon of the panel is a handle. The others are buttons.
  const m = mount();
  t.after(m.restore);
  const bar = m.elements.get("bar");
  const before = bar.style.left;
  drag(m.elements.get("mouse-toggle"), 120, 90);
  assert.equal(bar.style.left, before);
  assert.equal(bar.style.top, 800 - 44 - 24 + "px");
});

test("a panel without `onMouseMode` does not break on a click", (t) => {
  // The parameter is optional: the default must not throw.
  const fake = install();
  fake.elements.get("bar").width = 144;
  fake.elements.get("bar").height = 44;
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  fake.elements.get("mouse-toggle").emit("click");
  assert.equal(fake.elements.get("mouse-toggle").attributes["aria-pressed"],
               "true");
});

// --- Tap against drag -------------------------------------------------------

test("a tap opens the panel, a drag does not open it", (t) => {
  const m = mount();
  t.after(m.restore);
  const menu = m.elements.get("menu");
  const panel = m.elements.get("panel");

  // Below the threshold of 6 px: this is a tap.
  drag(menu, 3, 2);
  menu.emit("click");
  assert.equal(panel.hidden, false);
  assert.equal(menu.attributes["aria-expanded"], "true");

  // Closed again by a second tap.
  menu.emit("click");
  assert.equal(panel.hidden, true);

  // Beyond the threshold: this is a drag, the `click` that follows does not
  // count.
  drag(menu, 40, -30);
  menu.emit("click");
  assert.equal(panel.hidden, true);
  assert.equal(JSON.parse(m.storage.get("deskrtc.bar")).y, 800 - 44 - 24 - 30);
});

test("a cancelled pointer triggers no tap", (t) => {
  const m = mount();
  t.after(m.restore);
  const menu = m.elements.get("menu");
  menu.emit("pointerdown", { clientX: 100, clientY: 100 });
  menu.emit("pointercancel", { clientX: 100, clientY: 100 });
  // No `click` is emitted by the browser after a `pointercancel`.
  assert.equal(m.elements.get("panel").hidden, true);
});

test("dragging the handle moves the bar, without opening or closing", (t) => {
  const m = mount();
  t.after(m.restore);
  const bar = m.elements.get("bar");
  m.elements.get("menu").emit("click");          // opens
  assert.equal(m.elements.get("panel").hidden, false);

  drag(m.elements.get("handle"), -100, -50);
  assert.equal(m.elements.get("panel").hidden, false);
  assert.equal(bar.style.left, 1000 - 194 - 24 - 100 + "px");
  // The panel follows: it is anchored on the right edge of the BAR.
  const rect = bar.getBoundingClientRect();
  assert.equal(m.elements.get("panel").style.left, rect.right - 272 + "px");
});

test("the keyboard opens the panel: a click without a pointer is a tap", (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");
  assert.equal(m.elements.get("panel").hidden, false);
});

// --- Zoom rows --------------------------------------------------------------

test("the open panel displays the zoom and the visible area", (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");
  assert.equal(m.elements.get("level").textContent, "2.4×");
  assert.equal(m.elements.get("visible").textContent,
               "Visible: 480,60 → 1440,1020 · 960 × 960");
});

test("without a View, the rows stay neutral", (t) => {
  const m = mount();
  t.after(m.restore);
  m.state.view = null;
  m.elements.get("menu").emit("click");
  assert.equal(m.elements.get("level").textContent, "—");
  assert.equal(m.elements.get("visible").textContent, "Visible: —");
});

test('"Fit" calls the callback then repaints', (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");
  m.elements.get("fit").emit("click");
  assert.equal(m.state.fits, 1);
});

// --- Timer of the "Info" list -----------------------------------------------

test('no getStats as long as the "Info" list is folded', async (t) => {
  const m = mount();
  t.after(m.restore);
  let calls = 0;
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: async () => { calls += 1; return videoStats({ timestamp: 0, bytes: 0 }); },
  };

  // Panel open, list folded: nothing.
  m.elements.get("menu").emit("click");
  assert.equal(m.timerRunning(), false);
  assert.equal(calls, 0);

  // Unfolded: one call at once, then one per tick.
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), true);
  await Promise.resolve();
  assert.equal(calls, 1);
  m.tick();
  await Promise.resolve();
  assert.equal(calls, 2);

  // Folded: the timer stops.
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), false);
  assert.equal(calls, 2);
});

test("closing the panel stops the timer, reopening it restarts it", async (t) => {
  const m = mount();
  t.after(m.restore);
  m.state.pc = { connectionState: "connected", iceConnectionState: "connected",
                 getStats: async () => videoStats({ timestamp: 0, bytes: 0 }) };
  const menu = m.elements.get("menu");
  menu.emit("click");
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), true);

  menu.emit("click");                            // closes
  assert.equal(m.timerRunning(), false);
  menu.emit("click");                            // reopens
  assert.equal(m.timerRunning(), true);
});

// --- Content of the "Info" list ---------------------------------------------

/** Reads the "Info" list as it is painted. */
function read(m) {
  return new Map(m.elements.get("info").children
    .map((li) => li.children.map((s) => s.textContent)));
}

async function infoRows(m) {
  // Open only if it is closed: one more `click` would close everything again.
  if (m.elements.get("panel").hidden) {
    m.elements.get("menu").emit("click");
  }
  if (m.elements.get("info").hidden) {
    m.elements.get("toggle-info").emit("click");
  } else {
    m.tick();
  }
  await settle();
  return read(m);
}

test('the "Info" list reads the expected statistics', async (t) => {
  const m = mount();
  t.after(m.restore);
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "completed",
    getStats: async () => videoStats({ timestamp: 1000, bytes: 0 }),
  };
  const rows = await infoRows(m);
  assert.equal(rows.get("Connection"), "connected");
  assert.equal(rows.get("ICE"), "completed");
  assert.equal(rows.get("Frames/s"), "15");
  assert.equal(rows.get("Resolution"), "1920×1080");
  assert.equal(rows.get("Frames decoded"), "300 · dropped: 2");
  assert.equal(rows.get("Codec"), "video/H264 profile-level-id=42c02a");
  assert.equal(rows.get("Path"), "srflx → relay");
  assert.equal(rows.get("Browser"), "H.264 receivable: 42e01f");
  // First sample: no delta, therefore no bitrate.
  assert.equal(rows.get("Bitrate"), "—");
  assert.equal(rows.get("Buffer"), "—");
});

test("the bitrate and the buffer come from the deltas", async (t) => {
  const m = mount();
  t.after(m.restore);
  let sample = { timestamp: 1000, bytes: 0, delay: 0, count: 0 };
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: async () => videoStats(sample),
  };
  await infoRows(m);
  // One second later: 125 000 bytes more = 1000 kbit/s.
  sample = { timestamp: 2000, bytes: 125000, delay: 0.6, count: 15 };
  const rows = await infoRows(m);
  assert.equal(rows.get("Bitrate"), "1000 kbit/s");
  assert.equal(rows.get("Buffer"), "40.0 ms");
});

test("the sample is forgotten when the list folds", async (t) => {
  const m = mount();
  t.after(m.restore);
  let sample = { timestamp: 1000, bytes: 0 };
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: async () => videoStats(sample),
  };
  await infoRows(m);
  m.elements.get("toggle-info").emit("click");   // folds
  // One minute of absence: without the forgetting, the bitrate would be
  // computed over it.
  sample = { timestamp: 61000, bytes: 7500000 };
  const rows = await infoRows(m);
  assert.equal(rows.get("Bitrate"), "—");
});

test("a missing connection or a failing getStats do not break the list",
     async (t) => {
  const m = mount();
  t.after(m.restore);
  let rows = await infoRows(m);
  assert.equal(rows.get("Connection"), "not established yet");

  m.state.pc = {
    connectionState: "failed", iceConnectionState: "failed",
    getStats: async () => { throw new Error("boom"); },
  };
  rows = await infoRows(m);
  assert.equal(rows.get("Connection"), "failed");
  assert.equal(rows.get("Statistics"), "unavailable");
});

// --- Late answers, background, overlap --------------------------------------

/** `pc` whose every `getStats()` stays pending until `resolve()`. */
function drivablePc(read) {
  const state = { resolve: null, calls: 0 };
  state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: () => {
      state.calls += 1;
      return new Promise((r) => { state.resolve = () => r(videoStats(read())); });
    },
  };
  return state;
}

test("a sample arrived after the folding is not kept", async (t) => {
  const m = mount();
  t.after(m.restore);
  let sample = { timestamp: 1000, bytes: 0 };
  const driver = drivablePc(() => sample);
  m.state.pc = driver.pc;

  m.elements.get("menu").emit("click");
  m.elements.get("toggle-info").emit("click");   // unfolds: getStats in flight
  assert.equal(m.timerRunning(), true);
  assert.equal(driver.calls, 1);

  // Folded DURING the wait: the previous sample is erased.
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), false);
  driver.resolve();                              // the answer arrives too late
  await settle();
  assert.equal(read(m).size, 0, "nothing must be painted");

  // One minute later. If the late answer had been kept, the bitrate would be
  // computed over the whole absence.
  sample = { timestamp: 61000, bytes: 7500000 };
  m.elements.get("toggle-info").emit("click");
  driver.resolve();
  await settle();
  assert.equal(read(m).get("Bitrate"), "—");
});

test("the background cuts the timer, the return to the foreground restarts it",
     async (t) => {
  const m = mount();
  t.after(m.restore);
  const driver = drivablePc(() => ({ timestamp: 1000, bytes: 0 }));
  m.state.pc = driver.pc;

  m.elements.get("menu").emit("click");
  m.elements.get("toggle-info").emit("click");
  driver.resolve();
  await settle();
  assert.equal(m.timerRunning(), true);
  const callsBefore = driver.calls;

  m.hide(true);
  assert.equal(m.timerRunning(), false);
  m.tick();                                    // nothing left to trigger
  await settle();
  assert.equal(driver.calls, callsBefore, "no getStats in the background");

  m.hide(false);
  assert.equal(m.timerRunning(), true);
  assert.equal(driver.calls, callsBefore + 1);
});

test("`pagehide` cuts the timer even without visibilitychange", async (t) => {
  const m = mount();
  t.after(m.restore);
  m.state.pc = drivablePc(() => ({ timestamp: 1000, bytes: 0 })).pc;
  m.elements.get("menu").emit("click");
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), true);
  m.window("pagehide");
  assert.equal(m.timerRunning(), false);
  m.window("pageshow");
  assert.equal(m.timerRunning(), true);
});

test("no getStats overlaps when it exceeds the second", async (t) => {
  const m = mount();
  t.after(m.restore);
  const driver = drivablePc(() => ({ timestamp: 1000, bytes: 0 }));
  m.state.pc = driver.pc;

  m.elements.get("menu").emit("click");
  m.elements.get("toggle-info").emit("click");
  assert.equal(driver.calls, 1);
  // Three ticks while the first call drags on: no second call.
  m.tick();
  m.tick();
  m.tick();
  assert.equal(driver.calls, 1);
  driver.resolve();
  await settle();
  m.tick();
  assert.equal(driver.calls, 2);
});

test("the diagnosis of the browser is computed only once", async (t) => {
  const fake = install();
  t.after(fake.restore);
  let calls = 0;
  createPanel({
    view: () => fakeView,
    pc: () => null,
    codecs: () => { calls += 1; return "H.264 receivable: 42e01f"; },
    fit: () => {},
  });
  fake.elements.get("menu").emit("click");
  fake.elements.get("toggle-info").emit("click");
  await settle();
  fake.tick();
  await settle();
  fake.tick();
  await settle();
  assert.equal(calls, 1);
});

// --- Log of the session -----------------------------------------------------

const logTexts = (m) =>
  m.elements.get("log").children.map((li) => li.textContent);

test('the log keeps its entries even when "Info" is folded', (t) => {
  const m = mount();
  t.after(m.restore);
  log.add("before opening");
  assert.deepEqual(logTexts(m), [], "nothing is painted as long as it is folded");
  assert.equal(log.entries.length, 1, "but the entry is kept");

  m.elements.get("menu").emit("click");
  m.elements.get("toggle-log").emit("click");
  assert.equal(m.elements.get("log").hidden, false);
  assert.equal(logTexts(m).length, 1);
  assert.match(logTexts(m)[0], /^\d\d:\d\d:\d\d\.\d\d\d — before opening$/);
});

test("the log keeps the last 30 entries, the most recent first", (t) => {
  const m = mount();
  t.after(m.restore);
  openLog(m);
  for (let i = 1; i <= 40; i += 1) log.add("note " + i);

  const texts = logTexts(m);
  assert.equal(texts.length, 30);
  assert.ok(texts[0].endsWith("— note 40"), texts[0]);
  assert.ok(texts[29].endsWith("— note 11"), texts[29]);
  assert.equal(log.entries.length, 30);
});

test('folding "Log" hides it without emptying it', (t) => {
  const m = mount();
  t.after(m.restore);
  openLog(m);
  log.add("during");
  assert.equal(logTexts(m).length, 1);

  m.elements.get("toggle-log").emit("click");
  assert.equal(m.elements.get("log").hidden, true);
  log.add("after the folding");
  assert.equal(log.entries.length, 2);
  // Nothing has been repainted: the list keeps its content from before.
  assert.equal(logTexts(m).length, 1);
});

// --- Version of the served files --------------------------------------------

test('the "Info" list opens on the version, read in the meta tag',
     async (t) => {
  const m = mount();
  t.after(m.restore);
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: async () => videoStats({ timestamp: 1000, bytes: 0 }),
  };
  await infoRows(m);
  const first = m.elements.get("info").children[0];
  assert.equal(first.children[0].textContent, "Version");
  assert.equal(first.children[1].textContent, "94772937");
});

test("without a meta tag, the version stays readable", async (t) => {
  const m = mount();
  t.after(m.restore);
  m.setSelector('meta[name="deskrtc-version"]', null);
  const rows = await infoRows(m);
  assert.equal(rows.get("Version"), "unknown");
});

// --- Copy of the log --------------------------------------------------------

/** Opens the panel, unfolds "Log", and returns the block. */
function openLog(m) {
  m.elements.get("menu").emit("click");
  m.elements.get("toggle-log").emit("click");
  return m.elements.get("log");
}

test("logText: header, then from the oldest to the most recent", (t) => {
  const m = mount();
  t.after(m.restore);
  log.add("one");
  log.add("two");
  const rows = logText("FakeBrowser/1.0").split("\n");
  assert.equal(rows[0], `DeskRTC ${webVersion()} — FakeBrowser/1.0`);
  assert.ok(rows[1].endsWith("— one"), rows[1]);
  assert.ok(rows[2].endsWith("— two"), rows[2]);
  assert.equal(rows.length, 3);
});

test('touching the log copies it and announces "Copied"', async (t) => {
  const m = mount();
  t.after(m.restore);
  const copies = [];
  m.userAgent({ userAgent: "FakeBrowser/1.0",
                clipboard: { writeText: async (t2) => { copies.push(t2); } } });
  log.add("one");
  log.add("two");

  openLog(m).emit("click");
  await settle();

  assert.equal(copies.length, 1);
  const rows = copies[0].split("\n");
  assert.equal(rows[0], `DeskRTC ${webVersion()} — FakeBrowser/1.0`);
  assert.ok(rows[1].endsWith("— one"));
  assert.ok(rows[2].endsWith("— two"));
  assert.equal(m.elements.get("log-title").textContent, "Copied");

  // The feedback fades, and the caption comes back.
  m.expire();
  assert.equal(m.elements.get("log-title").textContent,
               "Tap to copy");
});

test("the caption of the log is also a copy button", async (t) => {
  const m = mount();
  t.after(m.restore);
  const copies = [];
  m.userAgent({ userAgent: "x",
                clipboard: { writeText: async (t2) => { copies.push(t2); } } });
  openLog(m);
  m.elements.get("log-title").emit("click");
  await settle();
  assert.equal(copies.length, 1);
});

test("without a clipboard, the block is selected", async (t) => {
  const m = mount();
  t.after(m.restore);
  // `navigator.clipboard` does not exist outside a secure context: that is
  // the case in `http://` on the local network.
  m.userAgent({ userAgent: "FakeBrowser/1.0" });
  log.add("one");

  const block = openLog(m);
  block.emit("click");
  await settle();

  assert.equal(m.selection(), block, "the block must be selected");
  assert.equal(m.elements.get("log-title").textContent,
               "Selected — copy manually");
});

test("a clipboard that refuses falls back on the selection", async (t) => {
  const m = mount();
  t.after(m.restore);
  m.userAgent({
    userAgent: "x",
    clipboard: { writeText: async () => { throw new Error("refused"); } },
  });
  const block = openLog(m);
  block.emit("click");
  await settle();
  assert.equal(m.selection(), block);
  assert.equal(m.elements.get("log-title").textContent,
               "Selected — copy manually");
});

test("neither clipboard nor selection: the panel says it", async (t) => {
  const m = mount();
  t.after(m.restore);
  m.userAgent({ userAgent: "x" });
  globalThis.window.getSelection = () => { throw new Error("unavailable"); };
  openLog(m).emit("click");
  await settle();
  assert.equal(m.elements.get("log-title").textContent, "Cannot copy");
});

test("the caption follows the unfolding of the log", (t) => {
  const m = mount();
  t.after(m.restore);
  const title = m.elements.get("log-title");
  assert.equal(title.hidden, true);
  openLog(m);
  assert.equal(title.hidden, false);
  m.elements.get("toggle-log").emit("click");
  assert.equal(title.hidden, true);
});

test("the keyboard copies the log: Enter and Space", async (t) => {
  const m = mount();
  t.after(m.restore);
  const copies = [];
  m.userAgent({ userAgent: "x",
                clipboard: { writeText: async (v) => { copies.push(v); } } });
  const block = openLog(m);

  block.emit("keydown", { key: "Enter" });
  await settle();
  assert.equal(copies.length, 1);

  block.emit("keydown", { key: " " });
  await settle();
  assert.equal(copies.length, 2);

  // Another key does not copy.
  block.emit("keydown", { key: "a" });
  await settle();
  assert.equal(copies.length, 2);
});

// --- "Info" and "Log": exclusive --------------------------------------------

/** State of the two folding panes and of their buttons. */
function state(m) {
  const get = (id) => m.elements.get(id);
  return {
    info: !get("info").hidden,
    log: !get("log").hidden,
    pressedInfo: get("toggle-info").attributes["aria-pressed"],
    pressedLog: get("toggle-log").attributes["aria-pressed"],
    expandedInfo: get("toggle-info").attributes["aria-expanded"],
    expandedLog: get("toggle-log").attributes["aria-expanded"],
  };
}

test('opening "Info" closes "Log", and the other way round', (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");
  assert.deepEqual(state(m), {
    info: false, log: false,
    pressedInfo: "false", pressedLog: "false",
    expandedInfo: "false", expandedLog: "false",
  });

  m.elements.get("toggle-info").emit("click");
  assert.deepEqual(state(m), {
    info: true, log: false,
    pressedInfo: "true", pressedLog: "false",
    expandedInfo: "true", expandedLog: "false",
  });

  m.elements.get("toggle-log").emit("click");
  assert.deepEqual(state(m), {
    info: false, log: true,
    pressedInfo: "false", pressedLog: "true",
    expandedInfo: "false", expandedLog: "true",
  });

  m.elements.get("toggle-info").emit("click");
  assert.deepEqual(state(m), {
    info: true, log: false,
    pressedInfo: "true", pressedLog: "false",
    expandedInfo: "true", expandedLog: "false",
  });
});

test("touching the open pane closes it again: nothing is open", (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");

  m.elements.get("toggle-info").emit("click");
  m.elements.get("toggle-info").emit("click");
  assert.deepEqual(state(m), {
    info: false, log: false,
    pressedInfo: "false", pressedLog: "false",
    expandedInfo: "false", expandedLog: "false",
  });

  m.elements.get("toggle-log").emit("click");
  m.elements.get("toggle-log").emit("click");
  assert.equal(state(m).log, false);
  assert.equal(state(m).pressedLog, "false");
});

test('the getStats timer follows "Info" alone', async (t) => {
  const m = mount();
  t.after(m.restore);
  let calls = 0;
  m.state.pc = {
    connectionState: "connected", iceConnectionState: "connected",
    getStats: async () => { calls += 1; return videoStats({ timestamp: 0, bytes: 0 }); },
  };
  m.elements.get("menu").emit("click");

  // Log alone: the log asks nothing of WebRTC.
  m.elements.get("toggle-log").emit("click");
  assert.equal(m.timerRunning(), false);
  await settle();
  assert.equal(calls, 0);

  // "Info" takes the place: the timer starts.
  m.elements.get("toggle-info").emit("click");
  assert.equal(m.timerRunning(), true);
  await settle();
  assert.equal(calls, 1);

  // "Log" takes the place back: the timer stops.
  m.elements.get("toggle-log").emit("click");
  assert.equal(m.timerRunning(), false);
  m.tick();
  await settle();
  assert.equal(calls, 1);
});

test("the log feeds itself even when closed", (t) => {
  const m = mount();
  t.after(m.restore);
  m.elements.get("menu").emit("click");
  log.add("while everything is closed");
  assert.equal(log.entries.length, 1);
  assert.deepEqual(logTexts(m), [], "nothing is painted");

  m.elements.get("toggle-log").emit("click");
  assert.equal(logTexts(m).length, 1);
});


// --- Settings pane ----------------------------------------------------------

test("the three panes are exclusive", (t) => {
  const m = mount();
  t.after(m.restore);
  const [info, logBlock, settingsPane] =
    ["info", "log", "settings"].map((id) => m.elements.get(id));

  m.elements.get("toggle-settings").emit("click");
  assert.deepEqual([info.hidden, logBlock.hidden, settingsPane.hidden],
                   [true, true, false]);

  m.elements.get("toggle-info").emit("click");
  assert.deepEqual([info.hidden, logBlock.hidden, settingsPane.hidden],
                   [false, true, true]);

  m.elements.get("toggle-settings").emit("click");
  m.elements.get("toggle-settings").emit("click");   // click again: closes
  assert.equal(settingsPane.hidden, true);
  assert.equal(m.elements.get("toggle-settings").attributes["aria-pressed"],
               "false");
});

test("the sliders carry the bounds and the step of their setting", (t) => {
  const m = mount();
  t.after(m.restore);
  const speed = m.elements.get("speed-range");
  assert.deepEqual([speed.min, speed.max, speed.step],
                   ["0.05", "2", "0.05"]);
  const edge = m.elements.get("edge-range");
  assert.deepEqual([edge.min, edge.max, edge.step], ["2", "48", "2"]);
  const inertia = m.elements.get("inertia-range");
  assert.deepEqual([inertia.min, inertia.max, inertia.step],
                   ["0", "1", "0.05"]);
  const scrollSpeed = m.elements.get("scroll-speed-range");
  assert.deepEqual([scrollSpeed.min, scrollSpeed.max, scrollSpeed.step],
                   ["0.25", "4", "0.25"]);
  const scrollInertia = m.elements.get("scroll-inertia-range");
  assert.deepEqual([scrollInertia.min, scrollInertia.max, scrollInertia.step],
                   ["0", "1", "0.05"]);
});

test("the values are painted with their unit", (t) => {
  const m = mount();
  t.after(m.restore);
  assert.equal(m.elements.get("speed-value").textContent, "0.5 screens/s");
  assert.equal(m.elements.get("edge-value").textContent, "16 px");
  assert.equal(m.elements.get("inertia-value").textContent, "0.35 s");
  // A multiplier is written as one: "×1" reads, "1" alone does not.
  assert.equal(m.elements.get("scroll-speed-value").textContent, "×1");
  assert.equal(m.elements.get("scroll-inertia-value").textContent, "0.35 s");
});

test("an inertia of zero reads as off, and not as a duration", (t) => {
  const settings = createSettings({ storage: null, touch: true });
  const m = mount({ settings });
  t.after(m.restore);

  const field = m.elements.get("inertia-range");
  field.value = "0";
  field.emit("input");
  assert.equal(settings.value("inertia"), 0);
  assert.equal(m.elements.get("inertia-value").textContent, "off");
});

test("moving a slider saves and repaints", (t) => {
  const settings = createSettings({ storage: null, touch: true });
  const m = mount({ settings });
  t.after(m.restore);

  const field = m.elements.get("edge-range");
  field.value = "24";
  field.emit("input");
  assert.equal(settings.value("edge"), 24);
  assert.equal(m.elements.get("edge-value").textContent, "24 px");
});

test("a value out of bounds is brought back, and the slider follows", (t) => {
  const settings = createSettings({ storage: null, touch: true });
  const m = mount({ settings });
  t.after(m.restore);

  const field = m.elements.get("speed-range");
  field.value = "99";
  field.emit("input");
  assert.equal(settings.value("speed"), 2);
  assert.equal(field.value, "2", "the slider comes back to the bound");
  assert.equal(m.elements.get("speed-value").textContent, "2 screens/s");
});

test("reset returns the defaults and repaints every slider", (t) => {
  const settings = createSettings({ storage: null, touch: true });
  const m = mount({ settings });
  t.after(m.restore);

  for (const [id, v] of [["speed-range", "1.5"], ["edge-range", "40"],
                         ["inertia-range", "0"],
                         ["scroll-speed-range", "4"],
                         ["scroll-inertia-range", "0"]]) {
    const field = m.elements.get(id);
    field.value = v;
    field.emit("input");
  }
  m.elements.get("reset").emit("click");

  assert.equal(m.elements.get("speed-range").value, "0.5");
  assert.equal(m.elements.get("edge-range").value, "16");
  assert.equal(m.elements.get("edge-value").textContent, "16 px");
  assert.equal(m.elements.get("inertia-range").value, "0.35");
  assert.equal(m.elements.get("inertia-value").textContent, "0.35 s");
  assert.equal(m.elements.get("scroll-speed-range").value, "1");
  assert.equal(m.elements.get("scroll-speed-value").textContent, "×1");
  assert.equal(m.elements.get("scroll-inertia-range").value, "0.35");
});

test("the help says which device is set", (t) => {
  // The `localStorage` is specific to the browser: the phone and the PC each
  // keep their own value, and the label must say it.
  const touch = mount({ settings: createSettings({ storage: null, touch: true }) });
  assert.match(touch.elements.get("edge-help").textContent, /finger/);
  touch.restore();

  const mouse = mount({ settings: createSettings({ storage: null, touch: false }) });
  t.after(mouse.restore);
  assert.match(mouse.elements.get("edge-help").textContent, /mouse/);
  assert.equal(mouse.elements.get("edge-range").value, "4", "default of the PC");
});

// --- Quality slider -----------------------------------------------------------

/** The x264 profiles, as the server sends them. */
const LIST = [[1000, 10], [2000, 15], [3000, 15], [4000, 15], [6000, 20],
              [8000, 30], [12000, 30]]
  .map(([kbps, fps]) => ({ id: `${kbps}/${fps}`, kbps, fps }));

function qualityMessage(current) {
  return { type: "quality", profiles: LIST, current };
}

/** Settings on a memory storage, with a profile already remembered or not. */
function remembering(id = null) {
  const memory = new Map();
  const storage = {
    getItem: (k) => (memory.has(k) ? memory.get(k) : null),
    setItem: (k, v) => memory.set(k, v),
    removeItem: (k) => memory.delete(k),
  };
  const settings = createSettings({ storage, touch: true });
  if (id !== null) settings.setQuality(id);
  return settings;
}

test("formatProfile writes the profile as the user reads it", () => {
  assert.equal(formatProfile({ kbps: 4000, fps: 15 }), "4 Mbit/s · 15 fps");
  assert.equal(formatProfile({ kbps: 1000, fps: 10 }), "1 Mbit/s · 10 fps");
  assert.equal(formatProfile({ kbps: 2500, fps: 15 }), "2.5 Mbit/s · 15 fps");
  assert.equal(formatProfile({ kbps: 4000, fps: 0 }), "4 Mbit/s · no cap");
  assert.equal(formatProfile({ kbps: null, fps: 15 }), "15 fps");
  assert.equal(formatProfile({ kbps: null, fps: 0 }), "no cap");
});

test("the quality slider waits for the server", (t) => {
  const m = mount();
  t.after(m.restore);
  assert.equal(m.elements.get("quality-range").disabled, true);
  assert.equal(m.elements.get("quality-value").textContent, "—");
});

test("the first quality message builds the slider", (t) => {
  const m = mount();
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  const field = m.elements.get("quality-range");
  assert.deepEqual([field.min, field.max, field.step, field.value],
                   ["0", "6", "1", "3"]);
  assert.equal(field.disabled, false);
  assert.equal(m.elements.get("quality-value").textContent, "4 Mbit/s · 15 fps");
  assert.deepEqual(m.state.qualities, []);
});

test("the value follows the finger and the profile leaves when it lifts", (t) => {
  const settings = remembering();
  const m = mount({ settings });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  const field = m.elements.get("quality-range");
  field.value = "5";
  field.emit("input");
  assert.equal(m.elements.get("quality-value").textContent, "8 Mbit/s · 30 fps");
  assert.deepEqual(m.state.qualities, [], "nothing leaves while it slides");
  field.emit("change");
  assert.deepEqual(m.state.qualities, ["8000/30"]);
  assert.equal(settings.quality(), "8000/30");
});

test("the slider shows what the server applies", (t) => {
  const m = mount();
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  const field = m.elements.get("quality-range");
  field.value = "5";
  field.emit("change");
  m.api.quality(qualityMessage("8000/30"));
  assert.equal(field.value, "5");
  assert.equal(m.elements.get("quality-value").textContent, "8 Mbit/s · 30 fps");
});

test("a remembered profile is sent on the first message only", (t) => {
  const m = mount({ settings: remembering("8000/30") });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  assert.deepEqual(m.state.qualities, ["8000/30"]);
  m.api.quality(qualityMessage("8000/30"));
  assert.deepEqual(m.state.qualities, ["8000/30"]);
  assert.equal(m.elements.get("quality-range").value, "5");
});

test("a remembered profile equal to the current one is not sent", (t) => {
  const m = mount({ settings: remembering("4000/15") });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  assert.deepEqual(m.state.qualities, []);
});

test("a remembered profile unknown to the server is forgotten", (t) => {
  // A profile chosen under x264, read by a server on `va`, for one.
  const settings = remembering("99/99");
  const m = mount({ settings });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  assert.deepEqual(m.state.qualities, []);
  assert.equal(settings.quality(), null);
});

test("reset forgets the profile and sends the default of the connection", (t) => {
  const settings = remembering();
  const m = mount({ settings });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  const field = m.elements.get("quality-range");
  field.value = "5";
  field.emit("change");
  m.api.quality(qualityMessage("8000/30"));
  m.elements.get("reset").emit("click");
  assert.equal(m.state.qualities.at(-1), "4000/15");
  assert.equal(settings.quality(), null);
});

test("reset before any quality message sends nothing", (t) => {
  const settings = remembering("8000/30");
  const m = mount({ settings });
  t.after(m.restore);
  m.elements.get("reset").emit("click");
  assert.deepEqual(m.state.qualities, []);
  assert.equal(settings.quality(), null);
});

test("a profile that cannot leave puts the slider back", (t) => {
  const m = mount({ onQuality: () => false });
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  const field = m.elements.get("quality-range");
  field.value = "5";
  field.emit("change");
  assert.equal(field.value, "3");
  assert.equal(m.elements.get("quality-value").textContent, "4 Mbit/s · 15 fps");
});

test("a closed socket puts the slider back to waiting, and the next connection starts over", (t) => {
  const settings = remembering("8000/30");
  const m = mount({ settings });
  t.after(m.restore);
  m.api.setLive(true);
  m.api.quality(qualityMessage("4000/15"));
  m.api.quality(qualityMessage("8000/30"));
  m.api.setLive(false);
  assert.equal(m.elements.get("quality-range").disabled, true);
  assert.equal(m.elements.get("quality-value").textContent, "—");

  m.api.setLive(true);
  m.api.quality(qualityMessage("4000/15"));
  assert.deepEqual(m.state.qualities, ["8000/30", "8000/30"]);
  m.elements.get("reset").emit("click");
  assert.equal(m.state.qualities.at(-1), "4000/15");
});

test("a quality message whose current is not in its list changes nothing", (t) => {
  const m = mount();
  t.after(m.restore);
  m.api.quality(qualityMessage("4000/15"));
  m.api.quality(qualityMessage("5/5"));
  assert.equal(m.elements.get("quality-range").value, "3");
  assert.equal(m.elements.get("quality-value").textContent, "4 Mbit/s · 15 fps");
});

test("the zoom row shows the profile the server applies", (t) => {
  // A recap at a glance, without opening Settings: what RUNS, so neither the
  // position under the finger nor a profile sent and not yet applied.
  const m = mount();
  t.after(m.restore);
  const now = m.elements.get("quality-now");
  assert.equal(now.textContent, "");
  m.api.quality(qualityMessage("4000/15"));
  assert.equal(now.textContent, "4 Mbit/s · 15 fps");
  const field = m.elements.get("quality-range");
  field.value = "5";
  field.emit("input");
  field.emit("change");
  assert.equal(now.textContent, "4 Mbit/s · 15 fps", "not applied yet");
  m.api.quality(qualityMessage("8000/30"));
  assert.equal(now.textContent, "8 Mbit/s · 30 fps");
  m.api.setLive(false);
  assert.equal(now.textContent, "", "no session, nothing runs");
});

test("without settings, the Settings button disappears", (t) => {
  // The pane would have nothing to show. Better no button than a button that
  // opens an empty page.
  const m = mount({ settings: null });
  t.after(m.restore);
  assert.equal(m.elements.get("toggle-settings").hidden, true);
});


// --- The secret mode (29) ----------------------------------------------------

/** The three ids of the mode, read often. */
const SECRET = { button: "keyboard-password", box: "keyboard-secret",
                 eye: "keyboard-reveal", text: "keyboard-text" };

test("the mode is off at load, and the secret box is out of the way", (t) => {
  const { fake } = keyboardPanel(t);
  assert.equal(idOf(fake, SECRET.box).hidden, true);
  assert.equal(idOf(fake, SECRET.eye).hidden, true);
  assert.equal(idOf(fake, SECRET.text).hidden, false);
  assert.equal(idOf(fake, SECRET.button).attributes["aria-pressed"], "false");
});

test("the button swaps the two boxes, and the eye comes with it", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.text).hidden, true);
  assert.equal(idOf(fake, SECRET.box).hidden, false);
  assert.equal(idOf(fake, SECRET.eye).hidden, false);
  assert.equal(idOf(fake, SECRET.button).attributes["aria-pressed"], "true");
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.text).hidden, false);
  assert.equal(idOf(fake, SECRET.box).hidden, true);
  assert.equal(idOf(fake, SECRET.eye).hidden, true);
});

test("going in carries the line, coming out drops it", (t) => {
  // **In is harmless, out is not.** A secret moved into a box that PERSISTS
  // would be written to the device by the very next keystroke, which is
  // exactly what this mode exists to prevent (29).
  const { fake } = keyboardPanel(t);
  idOf(fake, SECRET.text).value = "sudo -i";
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.box).value, "sudo -i");
  assert.equal(idOf(fake, SECRET.text).value, "");
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.box).value, "");
  assert.equal(idOf(fake, SECRET.text).value, "");
});

test("a secret is never written to the device", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, SECRET.button).emit("click");
  idOf(fake, SECRET.box).value = "hunter2";
  idOf(fake, SECRET.box).emit("input");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("the text area is empty while the secret mode is on", (t) => {
  // **This is what keeps a secret off the device**, and it is worth its own
  // test: `rememberText()` reads the text area and only the text area, so an
  // empty text area is the whole guarantee. Any path that filled it while
  // the mode is on would write to `localStorage` at the next keystroke (29).
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, SECRET.text).value = "ls -la";
  idOf(fake, SECRET.button).emit("click");
  const empty = () => assert.equal(idOf(fake, SECRET.text).value, "",
                                   "the text area took something");
  empty();
  idOf(fake, SECRET.box).value = "hunter2";
  idOf(fake, "keyboard-send").emit("click");
  empty();
  panel.typed({ kind: "text", sent: 7, dropped: 0, reason: null });
  empty();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  empty();
  idOf(fake, "keyboard-clear").emit("click");
  empty();
});

test("turning the mode on erases what was already written down", (t) => {
  // A line typed, then the mode turned on: the old line is still on the
  // device until something erases it. Turning it on is that something.
  const { fake } = keyboardPanel(t);
  idOf(fake, SECRET.text).value = "ls -la";
  idOf(fake, SECRET.text).emit("input");
  assert.equal(localStorage.getItem("deskrtc.text"), "ls -la");
  idOf(fake, SECRET.button).emit("click");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("the eye shows and hides, and never survives the mode", (t) => {
  // A box one cannot read is a box one types a wrong character into and
  // never knows. And coming back in must show dots again (29).
  const { fake } = keyboardPanel(t);
  const eye = idOf(fake, SECRET.eye);
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.box).type, "password");
  eye.emit("click");
  assert.equal(idOf(fake, SECRET.box).type, "text");
  assert.equal(eye.attributes["aria-pressed"], "true");
  assert.match(eye.attributes["title"], /Hide/);
  idOf(fake, SECRET.button).emit("click");
  idOf(fake, SECRET.button).emit("click");
  assert.equal(idOf(fake, SECRET.box).type, "password");
  assert.equal(eye.attributes["aria-pressed"], "false");
});

test("a secret is sent like any other text", (t) => {
  // The wire does not change: it is a display and a storage rule, nothing
  // else (29).
  const { fake, seen, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, SECRET.button).emit("click");
  idOf(fake, SECRET.box).value = "hunter2";
  idOf(fake, "keyboard-send").emit("click");
  assert.deepEqual(seen.texts, ["hunter2"]);
});

test("a secret that went through whole empties its own box", (t) => {
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, SECRET.button).emit("click");
  idOf(fake, SECRET.box).value = "hunter2";
  idOf(fake, "keyboard-send").emit("click");
  panel.typed({ kind: "text", sent: 7, dropped: 0, reason: null });
  assert.equal(idOf(fake, SECRET.box).value, "");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("Clear empties the box that is live", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, SECRET.button).emit("click");
  idOf(fake, SECRET.box).value = "hunter2";
  idOf(fake, "keyboard-clear").emit("click");
  assert.equal(idOf(fake, SECRET.box).value, "");
});

test("the clipboard lands in the box that is live", (t) => {
  // Consistent: the secret mode means hidden and not saved, and the eye is
  // there precisely to look at what arrived.
  const { fake, panel } = keyboardPanel(t);
  idOf(fake, SECRET.button).emit("click");
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(idOf(fake, SECRET.box).value, "uptime -p");
  assert.equal(idOf(fake, SECRET.text).value, "");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("a line saved by an earlier visit never lands in the secret box", (t) => {
  const fake = install();
  localStorage.setItem("deskrtc.text", "half a command");
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  fake.elements.get(SECRET.button).emit("click");
  assert.equal(fake.elements.get(SECRET.box).value, "half a command");
  // It moved, it was not copied, and the device no longer holds it.
  assert.equal(fake.elements.get(SECRET.text).value, "");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("the socket going down leaves both boxes alive", (t) => {
  // They touch only the page, like Clear (24.7).
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  panel.setLive(false);
  assert.equal(idOf(fake, SECRET.button).disabled, false);
  assert.equal(idOf(fake, SECRET.eye).disabled, false);
});

// --- What was not sent survives the device (28) ------------------------------

test("a keystroke is remembered, and an empty box is forgotten", (t) => {
  const { fake } = keyboardPanel(t);
  const box = idOf(fake, "keyboard-text");
  box.value = "sudo reboot";
  box.emit("input");
  assert.equal(localStorage.getItem("deskrtc.text"), "sudo reboot");
  box.value = "";
  box.emit("input");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("the line comes back at the next load", (t) => {
  // A reconnection, a reload, a phone that restarts: the page comes back and
  // the line is still there.
  const fake = install();
  localStorage.setItem("deskrtc.text", "half a command");
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  assert.equal(fake.elements.get("keyboard-text").value, "half a command");
});

test("a text that went through whole is forgotten", (t) => {
  // It left: there is nothing left to survive anything.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "ls -la";
  idOf(fake, "keyboard-text").emit("input");
  panel.typed({ kind: "text", sent: 6, dropped: 0, reason: null });
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("a text that dropped something is kept", (t) => {
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "caf\u00e9 \u{1F600}";
  idOf(fake, "keyboard-text").emit("input");
  panel.typed({ kind: "text", sent: 5, dropped: 1, reason: null });
  assert.equal(localStorage.getItem("deskrtc.text"), "caf\u00e9 \u{1F600}");
});

test("Clear forgets it too", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-text").value = "ls";
  idOf(fake, "keyboard-text").emit("input");
  idOf(fake, "keyboard-clear").emit("click");
  assert.equal(localStorage.getItem("deskrtc.text"), null);
});

test("a clipboard that lands in the box is remembered with it", (t) => {
  // Every path that writes the box goes through the same function, or the
  // two fall out of step.
  const { fake, panel } = keyboardPanel(t);
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(localStorage.getItem("deskrtc.text"), "uptime -p");
});

// --- The clipboard of the PC (28) --------------------------------------------

/** A panel with the clipboard button wired, and what it said. */
function boarded(t, { clipboard = null, connected = true } = {}) {
  const fake = install();
  const seen = { asked: 0, notices: [], connected };
  if (clipboard !== null) globalThis.navigator.clipboard = clipboard;
  const panel = createPanel({
    view: () => null, pc: () => null, codecs: () => "", fit: () => {},
    // The same answer `app.js` gives: `false` when the socket is not open.
    onClipboard: () => { seen.asked += 1; return seen.connected; },
    notice: (text) => seen.notices.push(text),
  });
  t.after(() => {
    delete globalThis.navigator.clipboard;
    fake.restore();
  });
  return { fake, seen, panel,
           press: () => fake.elements.get("clipboard").emit("click") };
}

test("the button asks the PC, and says it is asking", (t) => {
  const { seen, press } = boarded(t);
  press();
  assert.equal(seen.asked, 1);
  assert.match(seen.notices.at(-1), /Asking the PC/);
});

test("one question at a time", (t) => {
  // A second press before the answer would leave the first promise waiting
  // for ever, and the clipboard write with it.
  const { seen, press } = boarded(t);
  press();
  press();
  press();
  assert.equal(seen.asked, 1);
});

test("the answer shows the text, opens the pane, and selects it", (t) => {
  // **The write into the clipboard of the phone is invisible**, and a
  // browser can refuse it without either side learning which happened. The
  // box is the version one can SEE, and the selection is what puts the copy
  // tools of the phone one long press away (28).
  const { fake, seen, panel, press } = boarded(t);
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.match(seen.notices.at(-1), /Read, 9 characters/);
  const box = fake.elements.get("keyboard-text");
  assert.equal(box.value, "uptime -p");
  assert.equal(fake.elements.get("keyboard-pane").hidden, false);
  assert.equal(document.activeElement, box);
  assert.equal(box.selected, true);
});

test("an open pane stays open, and is not toggled shut", (t) => {
  const { fake, panel, press } = boarded(t);
  fake.elements.get("keyboard-toggle").emit("click");
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(fake.elements.get("keyboard-pane").hidden, false);
});

test("a box that holds something is not overwritten", (t) => {
  // A line being composed is worth more than the convenience it would buy,
  // so nothing is destroyed and the page says why (28).
  const { fake, seen, panel, press } = boarded(t);
  fake.elements.get("keyboard-text").value = "half a command";
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(fake.elements.get("keyboard-text").value, "half a command");
  assert.match(seen.notices.at(-1), /the box is not empty/);
  // And nothing was opened for a text it does not show.
  assert.equal(fake.elements.get("keyboard-pane").hidden, true);
});

test("pressing twice on the same text is not a full box", (t) => {
  // The box already holds exactly what the PC is offering: there is nothing
  // to lose, so it opens and selects like the first time.
  const { fake, panel, press } = boarded(t);
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(fake.elements.get("keyboard-text").selected, true);
});

test("the write and the box are told apart", (t) => {
  // Without this a box showing the text means either "it also went to the
  // clipboard" or "it did not", and a user cannot tell (28).
  const { seen, panel, press } = boarded(t, {
    clipboard: { write: () => Promise.resolve() },
  });
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  return Promise.resolve().then(() => Promise.resolve()).then(() => {
    assert.match(seen.notices.at(-1), /Copied to the clipboard, 9/);
    assert.ok(log.entries.some((e) => e.includes("written to the device")),
              log.entries.join("\n"));
  });
});

test("each refusal has its own sentence, and leaves the box alone", (t) => {
  const { fake, seen, panel, press } = boarded(t);
  for (const [reason, pattern] of [["unavailable", /no clipboard/],
                                   ["too-long", /too large/],
                                   ["empty", /empty/]]) {
    press();
    panel.pasted({ type: "clipboard", text: "", reason });
    assert.match(seen.notices.at(-1), pattern, reason);
    assert.equal(fake.elements.get("keyboard-text").value, "");
  }
});

test("a press that reaches no socket does not kill the button", (t) => {
  // **The defect a review found.** `asking` stopped a second press, and only
  // an ANSWER cleared it — so a press while the socket was down left it
  // standing for ever: no banner, no log line, and the reconnection of 27
  // repaired everything except this one button (28).
  const { seen, press } = boarded(t, { connected: false });
  press();
  assert.match(seen.notices.at(-1), /Not connected/);
  press();
  press();
  assert.equal(seen.asked, 3, "the button was dead after the first press");
});

test("the link going takes the question with it", (t) => {
  // The session went with the socket, and with it any answer it owed. The
  // page must not wait for one that cannot come.
  const { seen, panel, press } = boarded(t);
  panel.setLive(true);
  press();
  assert.equal(seen.asked, 1);
  panel.setLive(false);
  assert.match(seen.notices.at(-1), /link went/);
  panel.setLive(true);
  press();
  assert.equal(seen.asked, 2);
});

test("too fast has its own sentence", (t) => {
  // The server refuses a second read under half a second (28), and a
  // sentence of its own is what tells it from a PC with no clipboard.
  const { seen, panel, press } = boarded(t);
  press();
  panel.pasted({ type: "clipboard", text: "", reason: "too-fast" });
  assert.match(seen.notices.at(-1), /Too fast/);
});

test("a refusal lets the next press through", (t) => {
  const { seen, panel, press } = boarded(t);
  press();
  panel.pasted({ type: "clipboard", text: "", reason: "empty" });
  press();
  assert.equal(seen.asked, 2);
});

test("the write carries a PROMISE, not a text", (t) => {
  // `navigator.clipboard.write()` accepts a promise as the value of a
  // `ClipboardItem`, and that is the only way to write something still
  // travelling when the finger lifts. A `writeText()` after an `await` is a
  // write without a gesture, which Safari refuses outright (28).
  const written = [];
  const { panel, press } = boarded(t, {
    clipboard: { write: (items) => { written.push(items); return Promise.resolve(); } },
  });
  press();
  assert.equal(written.length, 1, "the write did not wait for the answer");
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  return written[0][0].getType("text/plain").then((blob) => {
    assert.equal(blob.type, "text/plain");
    return blob.text().then((text) => assert.equal(text, "uptime -p"));
  });
});

test("a browser that refuses the write says to copy by hand", (t) => {
  const { seen, panel, press } = boarded(t, {
    clipboard: { write: () => Promise.reject(new Error("denied")) },
  });
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  return Promise.resolve().then(() => Promise.resolve()).then(() => {
    assert.match(seen.notices.at(-1), /by hand/);
  });
});

test("a browser without the API says the same, and breaks nothing", (t) => {
  // An insecure context has no `navigator.clipboard` at all. The text is
  // still in the box, which is what makes this survivable.
  const { fake, seen, panel, press } = boarded(t);
  press();
  panel.pasted({ type: "clipboard", text: "uptime -p", reason: null });
  assert.equal(fake.elements.get("keyboard-text").value, "uptime -p");
  return Promise.resolve().then(() => {
    assert.match(seen.notices.at(-1), /by hand/);
  });
});

// --- Theme (26) --------------------------------------------------------------

/** A panel, and the three buttons of the theme. */
function themed(t, { saved = null, light = false } = {}) {
  const fake = install();
  if (saved !== null) localStorage.setItem("deskrtc.theme", saved);
  fake.prefersLight(light);
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  const of = (name) => fake.elements.get("theme-" + name);
  return { fake, of, theme: () => document.documentElement.dataset.theme,
           pressed: () => ["system", "dark", "light"]
             .filter((n) => of(n).attributes["aria-pressed"] === "true") };
}

test("without a choice, the page follows the system", (t) => {
  const dark = themed(t);
  assert.equal(dark.theme(), "dark");
  assert.deepEqual(dark.pressed(), ["system"]);
});

test("the system says light, and the page is light", (t) => {
  const page = themed(t, { light: true });
  assert.equal(page.theme(), "light");
  assert.deepEqual(page.pressed(), ["system"]);
});

test("a choice wins over the system, both ways", (t) => {
  const page = themed(t, { light: true });
  page.of("dark").emit("click");
  assert.equal(page.theme(), "dark");
  assert.deepEqual(page.pressed(), ["dark"]);
  page.of("light").emit("click");
  assert.equal(page.theme(), "light");
  assert.deepEqual(page.pressed(), ["light"]);
});

test("the choice is saved on the device, and read back", (t) => {
  // **The CHOICE is saved, not what it resolves to.** Saving "dark" for a
  // user who asked for "system" would freeze a phone that turns dark by
  // itself at night.
  const page = themed(t);
  page.of("light").emit("click");
  assert.equal(localStorage.getItem("deskrtc.theme"), "light");
  page.of("system").emit("click");
  assert.equal(localStorage.getItem("deskrtc.theme"), "system");
});

test("a saved choice is applied at the next load", (t) => {
  const page = themed(t, { saved: "light" });
  assert.equal(page.theme(), "light");
  assert.deepEqual(page.pressed(), ["light"]);
});

test("an unreadable choice falls back on the system", (t) => {
  // `localStorage` holds what an earlier version of this page wrote, and
  // what a hand typed into a console. Nothing in it is safe.
  const page = themed(t, { saved: "solarized", light: true });
  assert.equal(page.theme(), "light");
  assert.deepEqual(page.pressed(), ["system"]);
});

test("the phone turns dark at night, and the page follows", (t) => {
  const page = themed(t, { light: true });
  assert.equal(page.theme(), "light");
  page.fake.prefersLight(false);
  assert.equal(page.theme(), "dark");
});

test("a chosen theme ignores the system turning", (t) => {
  // That is the whole difference between a choice and a default.
  const page = themed(t, { saved: "light" });
  page.fake.prefersLight(true);
  page.fake.prefersLight(false);
  assert.equal(page.theme(), "light");
});

// --- Full screen (25) -----------------------------------------------------

test("the button asks for full screen, then gives it back", (t) => {
  const fake = install();
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  const button = fake.elements.get("fullscreen");
  assert.equal(button.hidden, false);
  assert.equal(button.attributes["aria-pressed"], "false");
  assert.match(button.textContent, /^\u26F6 Full screen$/);
  button.emit("click");
  assert.equal(document.fullscreenElement, document.documentElement);
  assert.equal(button.attributes["aria-pressed"], "true");
  assert.match(button.textContent, /Leave full screen$/);
  button.emit("click");
  assert.equal(document.fullscreenElement, null);
  assert.equal(button.attributes["aria-pressed"], "false");
});

test("Esc leaves full screen, and the button says so", (t) => {
  // The page can leave without the button — `Esc`, a gesture of the system.
  // A label painted on the CLICK would then lie until the next click, and
  // that click would ask to LEAVE a state already left.
  const fake = install();
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  const button = fake.elements.get("fullscreen");
  button.emit("click");
  assert.equal(button.attributes["aria-pressed"], "true");
  fake.leaveFullscreen();
  assert.equal(button.attributes["aria-pressed"], "false");
  assert.match(button.textContent, /^\u26F6 Full screen$/);
});

test("without the API, the button goes rather than fails", (t) => {
  // An iPhone puts no element full screen, video apart. A button that can
  // do nothing is worse than no button.
  const fake = install();
  fake.withoutFullscreen();
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  assert.equal(fake.elements.get("fullscreen").hidden, true);
});

test("a refused full screen is written in the log", (t) => {
  // The phone has no console. A rejected promise nobody catches is a red
  // line nobody reads.
  const fake = install();
  document.documentElement.requestFullscreen =
    () => Promise.reject(new Error("not allowed"));
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  log.entries.length = 0;
  fake.elements.get("fullscreen").emit("click");
  return Promise.resolve().then(() => {
    assert.ok(log.entries.some((e) => e.includes("full screen refused")),
              log.entries.join("\n"));
  });
});

// --- Keyboard mode (24.6) ----------------------------------------------------

/**
 * A panel with the keyboard callbacks recorded, and the mouse one with them.
 *
 * `seen.modes` holds what `onMouseMode` received. The keyboard has no
 * callback of its own any more: it raises a pane, and `app.js` has nothing
 * to do about it (24.6). What these tests watch is that it stays that way —
 * a keyboard tap that warns the mouse side is the defect.
 */
function keyboardPanel(t) {
  const fake = install();
  const seen = { modes: [], texts: [], chords: [] };
  const panel = createPanel({
    view: () => null, pc: () => null, codecs: () => "", fit: () => {},
    onMouseMode: (active) => seen.modes.push(active),
    onText: (text) => seen.texts.push(text),
    onChord: (mods, key) => seen.chords.push([mods, key]),
  });
  t.after(fake.restore);
  return { fake, seen, panel };
}

const idOf = (fake, name) => fake.elements.get(name);

test("the keyboard mode is off at every load", (t) => {
  // A mode that types on a remote machine does not come back by itself.
  const { fake } = keyboardPanel(t);
  assert.equal(idOf(fake, "keyboard-toggle").attributes["aria-pressed"],
               "false");
  assert.equal(idOf(fake, "keyboard-pane").hidden, true);
});

test("the toggle shows the pane, and shows it again", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-toggle").emit("click");
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
  assert.equal(idOf(fake, "keyboard-toggle").attributes["aria-pressed"],
               "true");
  idOf(fake, "keyboard-toggle").emit("click");
  assert.equal(idOf(fake, "keyboard-pane").hidden, true);
  assert.equal(idOf(fake, "keyboard-toggle").attributes["aria-pressed"],
               "false");
});

test("the keyboard toggle takes nothing from the mouse mode", (t) => {
  // **The two modes live together** (24.6). One types, one moves the pointer
  // to see what one typed, one types again — and the pointer never has to be
  // asked for twice.
  const { fake, seen } = keyboardPanel(t);
  idOf(fake, "mouse-toggle").emit("click");
  assert.deepEqual(seen.modes, [true]);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-toggle").emit("click");
  // Not one call more: the keyboard warns the mouse side of nothing at all.
  assert.deepEqual(seen.modes, [true]);
  assert.equal(idOf(fake, "mouse-toggle").attributes["aria-pressed"], "true");
});

test("the mouse toggle takes nothing from the pane", (t) => {
  // The mirror case, and the one that carries the text: closing the pane
  // under the user would lose the line he is writing.
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "sudo reboot";
  idOf(fake, "mouse-toggle").emit("click");
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
  assert.equal(idOf(fake, "keyboard-toggle").attributes["aria-pressed"],
               "true");
  assert.equal(idOf(fake, "keyboard-text").value, "sudo reboot");
  idOf(fake, "mouse-toggle").emit("click");
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
});

test("the four places carry every legal key, each in its own", (t) => {
  // One group, one place, one look (24.8). A key in the wrong one is a key
  // the eye looks for where it is not. `#keyboard-nav` carries two groups
  // and one square: what moves the caret, then what pushes the text aside.
  const { fake } = keyboardPanel(t);
  const names = (id) => idOf(fake, id).children.map((b) => b.dataset.key);
  assert.deepEqual(names("keyboard-mods"), [...MODIFIERS]);
  assert.deepEqual(names("keyboard-edit"), KEYS.EDIT);
  assert.deepEqual(names("keyboard-nav"), [...KEYS.NAV, ...KEYS.ERASE]);
  assert.deepEqual(names("keyboard-function"), KEYS.FUNCTION);
  assert.deepEqual(names("keyboard-pad"),
                   [...KEYS.LETTERS, ...KEYS.DIGITS, ...KEYS.PUNCTUATION]);
});

test("the letters and the function keys are written in capitals", (t) => {
  // A keyboard writes them that way. What travels stays lowercase all the
  // same: `chord_codes` refuses a capital rather than folding it (24.5).
  const { fake } = keyboardPanel(t);
  const pad = idOf(fake, "keyboard-pad").children;
  const a = pad.find((b) => b.dataset.key === "a");
  assert.equal(a.textContent, "A");
  assert.equal(pad.find((b) => b.dataset.key === "0").textContent, "0");
  assert.equal(pad.find((b) => b.dataset.key === "space").textContent,
               "Space");
  const f = idOf(fake, "keyboard-function").children;
  assert.equal(f[0].textContent, "F1");
  assert.equal(f[11].textContent, "F12");
  // The modifiers keep the words they had.
  assert.equal(idOf(fake, "keyboard-mods").children[0].textContent, "Ctrl");
});

test("an armed modifier lights up and raises the keypad", (t) => {
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  const ctrl = idOf(fake, "keyboard-mods").children[0];
  assert.equal(idOf(fake, "keyboard-pad").hidden, true);
  ctrl.emit("click");
  assert.equal(ctrl.attributes["aria-pressed"], "true");
  assert.equal(idOf(fake, "keyboard-pad").hidden, false);
});

test("a key of the keypad sends the chord and disarms", (t) => {
  const { fake, seen, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-mods").children[0].emit("click");
  const letterA = idOf(fake, "keyboard-pad").children[0];
  letterA.emit("click");
  assert.deepEqual(seen.chords, [[["ctrl"], "a"]]);
  assert.equal(idOf(fake, "keyboard-pad").hidden, true);
});

test("send passes the text and leaves it in the box", (t) => {
  // A command that failed is usually a command to correct and send again.
  const { fake, seen, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-text").value = "sudo reboot";
  idOf(fake, "keyboard-send").emit("click");
  assert.deepEqual(seen.texts, ["sudo reboot"]);
  assert.equal(idOf(fake, "keyboard-text").value, "sudo reboot");
});

test("the page refuses a text over the cap itself", (t) => {
  // The server would answer the same sentence one round trip later.
  const { fake, seen, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-text").value = "x".repeat(MAX_TEXT + 1);
  idOf(fake, "keyboard-send").emit("click");
  assert.deepEqual(seen.texts, []);
  assert.match(idOf(fake, "keyboard-report").textContent, /Too long/);
});

test("clear empties the box and the report, and sends nothing", (t) => {
  const { fake, seen, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-text").value = "ls";
  idOf(fake, "keyboard-clear").emit("click");
  assert.equal(idOf(fake, "keyboard-text").value, "");
  assert.deepEqual(seen.texts, []);
});

test("the pane starts dead and setLive wakes it", (t) => {
  // Between the load and `ws.onopen` the socket is CONNECTING, which is
  // neither open nor closed, and a send on it raises.
  const { fake, panel } = keyboardPanel(t);
  assert.equal(idOf(fake, "keyboard-send").disabled, true);
  assert.equal(idOf(fake, "keyboard-mods").children[0].disabled, true);
  panel.setLive(true);
  assert.equal(idOf(fake, "keyboard-send").disabled, false);
});

test("a closed socket kills every button that sends, and disarms", (t) => {
  // Arming a modifier would raise a keypad whose every button is disabled.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-mods").children[0].emit("click");
  panel.setLive(false);
  assert.equal(idOf(fake, "keyboard-pad").hidden, true);
  for (const id of ["keyboard-mods", "keyboard-edit", "keyboard-nav",
                    "keyboard-function", "keyboard-pad"]) {
    assert.equal(idOf(fake, id).children[0].disabled, true, id);
  }
});

test("forgetKeyboard puts the lights out from the outside", (t) => {
  // `releaseEverything()` and `ws.onclose` reach this one function.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-mods").children[0].emit("click");
  panel.forgetKeyboard();
  assert.equal(idOf(fake, "keyboard-mods").children[0]
               .attributes["aria-pressed"], "false");
  assert.equal(idOf(fake, "keyboard-pad").hidden, true);
});

test("typed writes one sentence per outcome, and nothing when all went", (t) => {
  const { fake, panel } = keyboardPanel(t);
  const line = () => idOf(fake, "keyboard-report").textContent;
  panel.typed({ kind: "text", sent: 3, dropped: 0, reason: null });
  assert.equal(line(), "");
  panel.typed({ kind: "text", sent: 1, dropped: 3, reason: null });
  assert.equal(line(), "3 characters not sent");
  panel.typed({ kind: "text", sent: 0, dropped: 5, reason: "unavailable" });
  assert.match(line(), /refused, 5 characters/);
  panel.typed({ kind: "chord", sent: 0, dropped: 1, reason: "unavailable" });
  assert.equal(line(), "The PC refused the key");
  panel.typed({ kind: "chord", sent: 0, dropped: 1, reason: null });
  assert.equal(line(), "The key did not go through");
  panel.typed({ kind: "text", sent: 0, dropped: 2, reason: "off" });
  assert.match(line(), /switched off/);
  panel.typed({ kind: "chord", sent: 0, dropped: 1, reason: "too-fast" });
  assert.match(line(), /Too fast, the key/);
});

/** A panel whose pane has a size, so that the placement can be read. */
function floatingPanel(t, { paneWidth = 340, paneHeight = 300,
                            seen = null, at = null } = {}) {
  const fake = install();
  const pane = fake.elements.get("keyboard-pane");
  pane.width = paneWidth;
  pane.height = paneHeight;
  if (at !== null) localStorage.setItem("deskrtc.pane", JSON.stringify(at));
  if (seen !== null) {
    // A property of `window`, not an event: `fake.window(name)` EMITS one.
    globalThis.window.visualViewport = { addEventListener: () => {}, ...seen };
    t.after(() => { delete globalThis.window.visualViewport; });
  }
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  t.after(fake.restore);
  fake.elements.get("keyboard-toggle").emit("click");
  return { fake, pane };
}

test("the pane opens just above the bar, right edges aligned", (t) => {
  // The only two things this page floats, and at the first load the bar is
  // in the bottom right corner. A pane that opened anywhere else would open
  // under it (24.6).
  const { fake, pane } = floatingPanel(t);
  // The bar is 144 x 44 at (832, 732), so its right edge is 976 and its top
  // is 732. A pane 340 wide hangs from that edge; 300 high, it clears it by
  // the usual margin.
  assert.equal(pane.style.left, "636px");
  assert.equal(pane.style.top, "424px");
  assert.equal(fake.elements.get("bar").style.top, "732px");
});

test("the height of the pane is capped by what the user can see", (t) => {
  // **A cap, not a height** (24.6): the content decides, the visible band
  // sets the limit. It is the cap that makes the drag possible — the pane
  // only scrolls when it cannot fit, so a finger on its background means one
  // thing and not two.
  const { pane } = floatingPanel(t);
  assert.equal(pane.style.maxHeight, 800 - 16 + "px");
});

test("the floor of the cap holds when the band is tiny", (t) => {
  // A phone in LANDSCAPE with its software keyboard up leaves about 200 px
  // of visual viewport. Measured in Chrome without a floor: Send falls below
  // the visible band and a finger aimed at it touches the video instead —
  // the exact failure `test_send_stays_reachable_with_the_software_keyboard_up`
  // forbids.
  const { pane } = floatingPanel(t, { paneHeight: 160,
                                      seen: { height: 100, width: 412,
                                              offsetTop: 0, offsetLeft: 0 } });
  assert.equal(pane.style.maxHeight, "160px");
});

test("the pane and the bar ignore each other", (t) => {
  // The bar used to be pushed above the pane and put back on the way out. A
  // pane that can be anywhere turns that into a bar that jumps for no reason
  // the user can see, so both now float on their own (24.6). The bar is
  // drawn over the pane, `z-index` 5 against 3, so it stays reachable.
  const { fake } = floatingPanel(t, { paneHeight: 360 });
  const bar = fake.elements.get("bar");
  assert.equal(bar.style.top, "732px");
  fake.elements.get("keyboard-toggle").emit("click");
  assert.equal(bar.style.top, "732px");
});

test("a finger on the background moves the pane, and it is remembered", (t) => {
  const { fake, pane } = floatingPanel(t);
  drag(pane, -200, -300);
  assert.equal(pane.style.left, 636 - 200 + "px");
  assert.equal(pane.style.top, 424 - 300 + "px");
  assert.deepEqual(JSON.parse(localStorage.getItem("deskrtc.pane")),
                   { x: 436, y: 124 });
});

test("a press on a key or on the text area drags nothing", (t) => {
  // **An allow list** (24.6): only the surfaces that carry nothing start a
  // drag. A key that moved the window instead of typing would be unusable,
  // and a text area you cannot put a caret in even more so.
  const { fake, pane } = floatingPanel(t);
  const before = [pane.style.left, pane.style.top];
  for (const target of [fake.elements.get("keyboard-edit").children[0],
                        fake.elements.get("keyboard-send"),
                        fake.elements.get("keyboard-text"),
                        // The board and what is in it scroll (24.8). A
                        // surface that both drags and scrolls does neither.
                        fake.elements.get("keyboard-board"),
                        fake.elements.get("keyboard-function"),
                        fake.elements.get("keyboard-pad")]) {
    drag(pane, -200, -300, target);
    assert.deepEqual([pane.style.left, pane.style.top], before);
  }
  // The three parts of the cluster ARE background: their gaps belong to
  // them, not to their buttons, and they sit above the board. The empty
  // middle of the square is the widest handle the pane has.
  let x = 636;
  for (const id of ["keyboard-cluster", "keyboard-mods", "keyboard-nav",
                    "keyboard-edit", "keyboard-top", "keyboard-actions"]) {
    drag(pane, -10, 0, fake.elements.get(id));
    x -= 10;
    assert.equal(pane.style.left, x + "px", id);
  }
});

test("a drag of the panel handle does not swallow the next tap", (t) => {
  // `justDragged` is cleared on every PRESS, not only by the tap that reads
  // it. The handle drags the bar but emits no click of its own, so the flag
  // it raises would sit there until the next tap on `#menu` — which would
  // then do nothing, once, for no reason the user can see.
  const { fake } = floatingPanel(t);
  const menu = fake.elements.get("menu");
  tap(menu);
  assert.equal(fake.elements.get("panel").hidden, false);
  drag(fake.elements.get("handle"), 40, 40);
  tap(menu);
  assert.equal(fake.elements.get("panel").hidden, true);
});

test("dragging the pane does not swallow the next tap on the menu", (t) => {
  // `justDragged` belongs to the tap of `#menu` alone. Shared with the pane,
  // a drag of the pane would eat the tap that opens the panel — the defect
  // that made the descriptor of `makeDraggable` necessary.
  const { fake, pane } = floatingPanel(t);
  drag(pane, -50, -50);
  fake.elements.get("menu").emit("click");
  assert.equal(fake.elements.get("panel").hidden, false);
});

test("a saved pane position is clamped into the visible band", (t) => {
  // The same trap as the bar: `#keyboard-pane` is `position: fixed`, so it
  // is placed against the LAYOUT viewport, and a phone whose visual viewport
  // has scrolled needs the offsets added.
  const { pane } = floatingPanel(t, {
    paneHeight: 180, at: { x: 0, y: 0 },
    seen: { height: 400, width: 412, offsetTop: 150, offsetLeft: 0 } });
  // The band runs from 150 to 550. A pane 180 high asked for the top of the
  // layout viewport lands on the near edge of what the user can see.
  assert.equal(pane.style.top, "158px");
  assert.equal(pane.style.left, "8px");
});

test("the bar is clamped into the visible band, offsets included", (t) => {
  // `#bar` is `position: fixed`, so it is placed against the LAYOUT viewport.
  // A phone whose visual viewport has scrolled — the nominal case when the
  // software keyboard opens, since the browser scrolls to bring the text area
  // into view — needs the offsets added, or a bar the user dragged high stays
  // ABOVE the visible band and takes both toggles with it.
  const fake = install({ position: { x: 10, y: 20 } });
  globalThis.window.visualViewport = { height: 400, width: 300, offsetTop: 150,
                                       offsetLeft: 60,
                                       addEventListener: () => {} };
  t.after(() => { delete globalThis.window.visualViewport; });
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  const bar = fake.elements.get("bar");
  // The band runs from 150 to 550 and from 60 to 360. A bar asked for (10,20)
  // lands on the near corner of the band, not on the corner of the screen.
  assert.equal(bar.style.top, "158px");
  assert.equal(bar.style.left, "68px");
});

test("the software keyboard pulls the pane back into view", (t) => {
  // The band shrinks and scrolls when the software keyboard of a phone
  // rises, and `#keyboard-pane` is `position: fixed` — placed against the
  // LAYOUT viewport, which does not shrink. Without the offsets the pane
  // stays where the keyboard now is, with Send and the keypad behind it.
  const { fake, pane } = floatingPanel(t, { paneHeight: 180 });
  // Opened with the whole screen visible, it hangs above the bar.
  assert.equal(pane.style.top, "544px");
  globalThis.window.visualViewport = { height: 400, width: 412, offsetTop: 150,
                                       offsetLeft: 0,
                                       addEventListener: () => {} };
  t.after(() => { delete globalThis.window.visualViewport; });
  fake.window("resize");
  // The band now runs from 150 to 550: the lowest a pane 180 high can sit is
  // 550 - 180 - 8.
  assert.equal(pane.style.top, "362px");
});

test("the bottom bound is the visible band too, keyboard mode or not", (t) => {
  // Outside the keyboard mode the floor is the bottom of what the user can
  // SEE, not the bottom of the layout viewport. On a phone whose visual
  // viewport has scrolled, the second is lower: a bar asked for a large
  // ordinate would sit under the visible band and be just as unreachable as
  // one above it.
  const fake = install({ position: { x: 10, y: 5000 } });
  globalThis.window.visualViewport = { height: 400, width: 300, offsetTop: 150,
                                       offsetLeft: 0,
                                       addEventListener: () => {} };
  t.after(() => { delete globalThis.window.visualViewport; });
  createPanel({ view: () => null, pc: () => null, codecs: () => "",
                fit: () => {} });
  // The band ends at 550, the margin takes 8, the bar is 44 high.
  assert.equal(fake.elements.get("bar").style.top, "498px");
});

// --- The two modes together (24.6) ------------------------------------------

test("a text that went through whole empties the box", (t) => {
  // Asked for after using it: a line that landed is a line one does not
  // retype, and a box that keeps it is a box one has to clear by hand.
  // **Only when the whole text landed** — a report line means there is
  // something to correct, and the text is what one corrects.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "ls -la";
  idOf(fake, "keyboard-send").emit("click");
  // Nothing before the answer: nothing is known before it.
  assert.equal(idOf(fake, "keyboard-text").value, "ls -la");
  panel.typed({ kind: "text", sent: 6, dropped: 0, reason: null });
  assert.equal(idOf(fake, "keyboard-text").value, "");
});

test("a text that dropped something keeps what was typed", (t) => {
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "caf\u00e9 \u{1F600}";
  panel.typed({ kind: "text", sent: 5, dropped: 1, reason: null });
  assert.equal(idOf(fake, "keyboard-text").value, "caf\u00e9 \u{1F600}");
  panel.typed({ kind: "text", sent: 0, dropped: 6, reason: "unavailable" });
  assert.equal(idOf(fake, "keyboard-text").value, "caf\u00e9 \u{1F600}");
});

test("a chord empties nothing, however well it went", (t) => {
  // One arms Ctrl, taps `a`, then sends the text that was waiting.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "rm -rf /tmp/x";
  panel.typed({ kind: "chord", sent: 1, dropped: 0, reason: null });
  assert.equal(idOf(fake, "keyboard-text").value, "rm -rf /tmp/x");
});

test("a text that went through whole closes nothing", (t) => {
  // The pointer is available under the pane, so there is nothing to give
  // back, and the next line is typed without a tap. This asserts the
  // OPPOSITE of the rule of the morning, which closed the pane on a clean
  // send to hand the mouse back — a trade the coexistence makes pointless.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "mouse-toggle").emit("click");
  idOf(fake, "keyboard-toggle").emit("click");
  panel.typed({ kind: "text", sent: 11, dropped: 0, reason: null });
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
  assert.equal(idOf(fake, "mouse-toggle").attributes["aria-pressed"], "true");
});

test("a text that dropped something keeps the pane open too", (t) => {
  // There is a line to read and a text to correct, and the box still holds
  // it. Same outcome, other reason.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  panel.typed({ kind: "text", sent: 8, dropped: 3, reason: null });
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
  panel.typed({ kind: "text", sent: 0, dropped: 8, reason: "unavailable" });
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
});

test("a chord closes nothing either, however well it went", (t) => {
  // Shortcuts come in runs: Ctrl+c then Ctrl+v.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  panel.typed({ kind: "chord", sent: 1, dropped: 0, reason: null });
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
});

test("clear empties the text and closes nothing", (t) => {
  // Clearing is an edit, not a departure: one erases to type again.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-text").value = "ls";
  idOf(fake, "keyboard-clear").emit("click");
  assert.equal(idOf(fake, "keyboard-text").value, "");
  assert.equal(idOf(fake, "keyboard-pane").hidden, false);
});

test("entering the mode puts the caret in the box", (t) => {
  // The mode is entered to type. On a phone this is also what raises the
  // software keyboard, so it is one tap instead of two.
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-toggle").emit("click");
  assert.equal(document.activeElement, idOf(fake, "keyboard-text"));
  // And leaving gives it back, or the software keyboard would stay up over
  // a pane that is no longer there.
  idOf(fake, "keyboard-toggle").emit("click");
  assert.equal(document.activeElement, null);
});

// --- Folding the keys away (24.6) --------------------------------------------

test("the keys start folded, and the strip says so", (t) => {
  // The text is what the pane is for: one types a line and sends it. The
  // keys are the exception, and 148 px of cluster is what one pays for them.
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-toggle").emit("click");
  assert.equal(idOf(fake, "keyboard-board").hidden, true);
  assert.equal(idOf(fake, "keyboard-more").attributes["aria-expanded"],
               "false");
  assert.match(idOf(fake, "keyboard-more").textContent, /Show more$/);
  // The line of the text and its two icons never fold.
  assert.equal(idOf(fake, "keyboard-top").hidden, false);
});

test("Show more opens the keys, and opens them again", (t) => {
  const { fake } = keyboardPanel(t);
  idOf(fake, "keyboard-toggle").emit("click");
  const more = idOf(fake, "keyboard-more");
  more.emit("click");
  assert.equal(idOf(fake, "keyboard-board").hidden, false);
  assert.equal(more.attributes["aria-expanded"], "true");
  assert.match(more.textContent, /Show less$/);
  more.emit("click");
  assert.equal(idOf(fake, "keyboard-board").hidden, true);
  assert.match(more.textContent, /Show more$/);
});

test("folding the keys disarms what was armed", (t) => {
  // A modifier armed under a hidden cluster is a light nobody can see and
  // nobody can put out.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  idOf(fake, "keyboard-toggle").emit("click");
  idOf(fake, "keyboard-more").emit("click");
  idOf(fake, "keyboard-mods").children[0].emit("click");
  assert.equal(idOf(fake, "keyboard-pad").hidden, false);
  idOf(fake, "keyboard-more").emit("click");
  assert.equal(idOf(fake, "keyboard-mods").children[0]
               .attributes["aria-pressed"], "false");
  assert.equal(idOf(fake, "keyboard-pad").hidden, true);
});

test("the choice of the keys holds across two openings of the pane", (t) => {
  // Re-folding at every opening would undo it four times an hour.
  const { fake } = keyboardPanel(t);
  const toggle = idOf(fake, "keyboard-toggle");
  toggle.emit("click");
  idOf(fake, "keyboard-more").emit("click");
  toggle.emit("click");
  toggle.emit("click");
  assert.equal(idOf(fake, "keyboard-board").hidden, false);
});

test("opening the keys pulls the window back into the visible band", (t) => {
  // Folded, the pane is about 120 px; open, it is five times that. Opened
  // from the bottom of the screen it would hang out of the band, keys first.
  const { fake, pane } = floatingPanel(t, { paneHeight: 120 });
  assert.equal(pane.style.top, "604px");
  // `Show more` grows it, and the harness reports the new height.
  pane.height = 620;
  idOf(fake, "keyboard-more").emit("click");
  // The band is 800 high, so the lowest a pane of 620 can sit is 172.
  assert.equal(pane.style.top, "172px");
});

test("the grip and Show more stay alive when the socket is down", (t) => {
  // They touch only the page. Killing them would leave a folded pane with
  // no way to open it and no way to move it.
  const { fake, panel } = keyboardPanel(t);
  panel.setLive(true);
  panel.setLive(false);
  assert.equal(idOf(fake, "keyboard-more").disabled, false);
  assert.equal(idOf(fake, "keyboard-grip").disabled, false);
  assert.equal(idOf(fake, "keyboard-send").disabled, true);
});

test("the grip drags the window, and it is the only button that does", (t) => {
  // Folded, the pane keeps almost no empty surface: a finger needs
  // something to press (24.6).
  const { fake, pane } = floatingPanel(t);
  drag(pane, -70, -40, fake.elements.get("keyboard-grip"));
  assert.equal(pane.style.left, 636 - 70 + "px");
  const after = [pane.style.left, pane.style.top];
  drag(pane, -70, -40, fake.elements.get("keyboard-more"));
  assert.deepEqual([pane.style.left, pane.style.top], after);
});

test("a touch on a drag surface loses its scroll, a touch on a key keeps it", (t) => {
  // The cluster is INSIDE the board, which scrolls, so `touch-action` cannot
  // say this: a `none` on the cluster would take the scroll away from every
  // key in it, since the browser keeps the strictest value it meets on the
  // way up to the scrolling box. `panel.js` decides per target instead, on
  // the press — a `touchmove` comes too late, the scroll is committed (24.6).
  const { fake } = keyboardPanel(t);
  const pane = idOf(fake, "keyboard-pane");
  for (const id of ["keyboard-pane", "keyboard-cluster", "keyboard-nav",
                    "keyboard-mods", "keyboard-edit", "keyboard-report",
                    "keyboard-top", "keyboard-actions", "keyboard-strip",
                    "keyboard-grip"]) {
    const event = pane.emit("touchstart", { target: idOf(fake, id) });
    assert.equal(event.defaultPrevented, true, id);
  }
  // A key, the board itself and its two rows of keys all keep the scroll.
  const keys = idOf(fake, "keyboard-nav").children[0];
  for (const target of [keys, idOf(fake, "keyboard-board"),
                        idOf(fake, "keyboard-function"),
                        idOf(fake, "keyboard-pad"),
                        idOf(fake, "keyboard-more"),
                        idOf(fake, "keyboard-text")]) {
    const event = pane.emit("touchstart", { target });
    assert.equal(event.defaultPrevented, false, target.id || "a key");
  }
});

test("the pane stops the events that touch it", (t) => {
  // The zone is LIVE under the pane now. `#keyboard-pane` is a sibling of
  // `#zone`, so nothing bubbles today — this is the dam that holds if the
  // markup ever changes, and the finger that aims at a key must not pan the
  // image or click on the PC.
  const { fake } = keyboardPanel(t);
  const pane = idOf(fake, "keyboard-pane");
  for (const name of ["pointerdown", "pointermove", "pointerup",
                      "touchstart", "touchmove", "touchend", "touchcancel"]) {
    let stopped = false;
    pane.emit(name, { stopPropagation: () => { stopped = true; } });
    assert.ok(stopped, `${name} was not stopped`);
  }
});
