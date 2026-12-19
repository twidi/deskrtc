// Floating and draggable icon bar, and the panel attached to it: zoom,
// visible area, WebRTC statistics, logout.
//
// The bar carries several icons side by side. **Only one moves the bar** —
// the one that opens the panel. The others are only buttons: a press on them
// acts, it drags nothing. That is what allows adding more of them without
// touching the drag.
//
// This module touches the DOM. All the geometry computation lives in
// `zoom.js`, which, for its part, is tested under Node. Here, we only read
// the state and paint it.
//
// The markup is in `index.html`, not built here. Two reasons: the logout form
// must exist in the served page, even without JavaScript; and the style stays
// in one single sheet.

/**
 * `localStorage` key of the position of the bar.
 *
 * Renamed when the lone button became a bar: a position saved for an object
 * 44 px wide no longer has the same meaning for an object of 94 px. Losing it
 * once costs nothing, the bar places itself back at the bottom right.
 */
import { KEYS, MODIFIERS, createKeyboard } from "./keyboard.js";

const POSITION_KEY = "deskrtc.bar";

/**
 * `localStorage` key of the position of the keyboard pane.
 *
 * Its own key, and not a field of the one above: the two objects float
 * apart, and a page that only ever opened the bar must not write a pane
 * position it does not have (24.6).
 */
const PANE_KEY = "deskrtc.pane";

/**
 * `localStorage` key of the theme, and the three choices (26).
 *
 * The CHOICE is what is saved, not what it resolves to: "system" must stay
 * "system", so that a phone that turns dark by itself at night takes the
 * page with it.
 */
const THEME_KEY = "deskrtc.theme";

/**
 * `localStorage` key of what the text area holds (28).
 *
 * **A line that was not sent must survive the device.** A reconnection, a
 * reload, a phone that restarts: the page comes back and the line is still
 * there. It is written at every keystroke and erased the moment the text
 * leaves or the box is cleared, so nothing outlives what it is for.
 *
 * It is kept in clear, on the device, like everything in `localStorage`.
 * That is the price of the promise, and 28 says so out loud.
 */
const TEXT_KEY = "deskrtc.text";
const THEMES = ["system", "dark", "light"];

/** The media query that answers for "system". */
const LIGHT_QUERY = "(prefers-color-scheme: light)";

/** Distance in pixels beyond which a press becomes a drag. */
const DRAG_SLOP = 6;

/**
 * Fallback size of the bar, when the layout has not happened yet and
 * `offsetWidth` returns 0.
 *
 * Four icons of 44 px and three gaps of 6: this follows the style sheet of
 * `index.html`, which sets `box-sizing: border-box` and `padding: 0` on the
 * buttons of the bar — without which the default border and padding of the
 * browser would add up, and these 194 px would be wrong. A value too small
 * would place the bar outside the screen, and the clamping that follows would
 * catch nothing: it uses the same one.
 */
const FALLBACK_WIDTH = 194;
const FALLBACK_HEIGHT = 44;

/**
 * Fallback size of the keyboard pane, when the layout has not happened yet.
 *
 * The width follows `index.html`, which sets `min(92vw, 340px)`. The height
 * is the pane without its keypad, which is what it is nearly all the time —
 * and it is only ever used to place a pane that has never been laid out, so
 * being a little wrong costs one clamp that the next `placePane()` redoes.
 */
const PANE_FALLBACK_WIDTH = 340;
const PANE_FALLBACK_HEIGHT = 300;

/**
 * Floor of the height the pane is allowed to take (24.6).
 *
 * A phone in landscape with its software keyboard up leaves about 200 px of
 * visual viewport. Without a floor the pane would be squeezed to nothing and
 * Send with it.
 */
const MIN_PANE_HEIGHT = 160;

/** Minimal margin between the bar, the panel, and the edge of the screen. */
const MARGIN = 8;

/**
 * Margin of the START position of the bar.
 *
 * Wider than `MARGIN`, and wider than the 16 px band of the edge scroll
 * (`mouse.js`). The bar stops the events that touch it: placed at 8 px from
 * the corner, it would eat the press of a finger that aims at that band. The
 * user can always move it where he wants — this is only the starting point,
 * the one he did not choose.
 */
const START_MARGIN = 24;

/** Refresh period of the "Info" list. */
const INFO_PERIOD_MS = 1000;

/** Entries kept in the log. */
const MAX_LOG_ENTRIES = 30;

/** Display duration of the "Copied" feedback in the header of the log. */
const COPY_FEEDBACK_MS = 1500;

/** Caption of the log, at rest. */
const LOG_TITLE = "Tap to copy";

/**
 * Event log of the session, **permanent**.
 *
 * The phone is at the other end of the house, with no console and no
 * developer tools. This is the only account of what happened: opening of the
 * WebSocket, ICE states, offer and answer, server errors, start of the
 * stream. One touch copies it into the clipboard.
 *
 * It lives outside `createPanel`: `app.js` feeds it directly, without having
 * to go through the panel. It keeps its entries in memory even when the
 * "Info" list is folded — a failure arrives before one thinks of opening the
 * panel.
 */
export const log = {
  /** Most recent first. */
  entries: [],
  /** Called after each entry, when the panel is installed. */
  listener: null,

  add(text) {
    const d = new Date();
    const time = [d.getHours(), d.getMinutes(), d.getSeconds()]
      .map((v) => String(v).padStart(2, "0")).join(":")
      + "." + String(d.getMilliseconds()).padStart(3, "0");
    this.entries.unshift(`${time} — ${text}`);
    if (this.entries.length > MAX_LOG_ENTRIES) {
      this.entries.length = MAX_LOG_ENTRIES;
    }
    if (this.listener !== null) this.listener();
  },
};

/**
 * Clamps `v` into `[low, high]`. `low` wins when `high < low`: that is the
 * case of a panel wider than the window, and we then prefer the left edge.
 */
function clamp(v, low, high) {
  return Math.max(low, Math.min(high, v));
}

/**
 * Version of the served files, set by `signaling.py` in a `meta` tag. It does
 * not change without a reload of the page.
 */
export function webVersion() {
  const meta = document.querySelector?.('meta[name="deskrtc-version"]');
  return meta?.content || "unknown";
}

/**
 * Full text of the log, ready to paste into a message.
 *
 * From the OLDEST to the most recent: that is the order of the account. The
 * display, for its part, puts the most recent first, because one looks at the
 * screen to know what has just happened.
 */
export function logText(agent = "") {
  return [`DeskRTC ${webVersion()} — ${agent}`,
          ...[...log.entries].reverse()].join("\n");
}

/** Rounded number, decimal point. */
function decimal(v, decimals = 1) {
  return v.toFixed(decimals);
}

/**
 * A profile of the Quality slider, as the user reads it: `4 Mbit/s · 15 fps`.
 *
 * One decimal when the kbit/s are not whole Mbit/s. A frame rate of 0 is no
 * ceiling at all. Without a bitrate (`va`, which has none), the frame rate
 * alone: the page never shows a ceiling the server does not apply.
 */
export function formatProfile({ kbps, fps }) {
  const rate = fps === 0 ? "no cap" : `${fps} fps`;
  if (kbps === null || kbps === undefined) return rate;
  const mbit = kbps % 1000 === 0 ? String(kbps / 1000) : (kbps / 1000).toFixed(1);
  return `${mbit} Mbit/s · ${rate}`;
}

/**
 * Installs the button and the panel.
 *
 * The four parameters are functions, not values: `app.js` replaces its `View`
 * at every `loadedmetadata` and its `RTCPeerConnection` at every
 * negotiation. A value captured here would become stale without warning.
 *
 * @param {object} o
 * @param {() => (object|null)} o.view     the current `View`, or `null`
 * @param {() => (RTCPeerConnection|null)} o.pc  the current connection
 * @param {() => string} o.codecs          H.264 diagnosis of the browser
 * @param {() => void} o.fit               puts the zoom back to the whole image
 * @param {(active: boolean) => void} [o.onMouseMode]  mouse mode toggle
 * @param {(text: string) => void} [o.onText]   a text to send (24.9)
 * @param {(mods: string[], key: string) => void} [o.onChord]  a chord to send
 * @param {() => boolean} [o.onClipboard]  ask the PC for its clipboard, and
 *     say whether the question left (28)
 * @param {(text: string) => void} [o.notice]  one line at the top of the page
 * @param {(id: string) => boolean} [o.onQuality]  send the id of a profile of
 *     the Quality slider, and say whether it left
 * @param {object} [o.settings]            object from `settings.js`, or `null`
 * @returns {{ refresh: () => void, typed: (message: object) => void,
 *             forgetKeyboard: () => void, setLive: (open: boolean) => void,
 *             quality: (message: object) => void }}
 */
export function createPanel({ view, pc, codecs, fit,
                              onMouseMode = () => {},
                              onText = () => {},
                              onChord = () => {},
                              onClipboard = () => {},
                              notice = () => {},
                              onQuality = () => false,
                              settings = null }) {
  const bar = document.getElementById("bar");
  const menu = document.getElementById("menu");
  const mouseToggle = document.getElementById("mouse-toggle");
  const keyboardToggle = document.getElementById("keyboard-toggle");
  const clipboardButton = document.getElementById("clipboard");
  const pane = document.getElementById("keyboard-pane");
  const paneText = document.getElementById("keyboard-text");
  const paneSecret = document.getElementById("keyboard-secret");
  const panePassword = document.getElementById("keyboard-password");
  const paneReveal = document.getElementById("keyboard-reveal");
  const paneReport = document.getElementById("keyboard-report");
  const paneTop = document.getElementById("keyboard-top");
  const paneMods = document.getElementById("keyboard-mods");
  const paneCluster = document.getElementById("keyboard-cluster");
  const paneStrip = document.getElementById("keyboard-strip");
  const paneMore = document.getElementById("keyboard-more");
  const paneGrip = document.getElementById("keyboard-grip");
  const paneBoard = document.getElementById("keyboard-board");
  const paneEdit = document.getElementById("keyboard-edit");
  const paneNav = document.getElementById("keyboard-nav");
  const paneFunction = document.getElementById("keyboard-function");
  const panePad = document.getElementById("keyboard-pad");
  const paneActions = document.getElementById("keyboard-actions");
  const paneSend = document.getElementById("keyboard-send");
  const paneClear = document.getElementById("keyboard-clear");
  const panel = document.getElementById("panel");
  const handle = document.getElementById("handle");
  const level = document.getElementById("level");
  const visible = document.getElementById("visible");
  const fitButton = document.getElementById("fit");
  const toggleInfo = document.getElementById("toggle-info");
  const toggleLog = document.getElementById("toggle-log");
  const toggleSettings = document.getElementById("toggle-settings");
  const settingsPane = document.getElementById("settings");
  const info = document.getElementById("info");
  const logBlock = document.getElementById("log");
  const logTitle = document.getElementById("log-title");
  const edgeHelp = document.getElementById("edge-help");
  const resetButton = document.getElementById("reset");
  const fullscreenButton = document.getElementById("fullscreen");

  /** Position of the bar, in pixels from the top-left corner of the screen. */
  let position = readPoint(POSITION_KEY);
  /**
   * Position of the keyboard pane, or `null` until it is first placed.
   *
   * It floats on its own (24.6): the bar does not move for it and it does
   * not move for the bar. Both are clamped into the visible band, both are
   * remembered, and the user decides which one covers which.
   */
  let panePosition = readPoint(PANE_KEY);

  // --- Position and anchoring ---------------------------------------------

  /** A `{x, y}` written by an earlier session, or `null`. */
  function readPoint(key) {
    // `localStorage` throws in some private modes, and its content comes from
    // an earlier version of this page: nothing in it is safe.
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return null;
      const p = JSON.parse(raw);
      if (Number.isFinite(p?.x) && Number.isFinite(p?.y)) {
        return { x: p.x, y: p.y };
      }
    } catch (err) {
      console.warn("[deskrtc] unreadable position", key, err);
    }
    return null;
  }

  function writePoint(key, point) {
    try {
      localStorage.setItem(key, JSON.stringify(point));
    } catch (err) {
      console.warn("[deskrtc] position not saved", key, err);
    }
  }

  /**
   * Places the bar, always inside the screen, then re-anchors the panel.
   *
   * Also called on `resize`: a position saved in landscape falls outside the
   * screen in portrait, and the bar would become unreachable.
   */
  /**
   * The visible band, in the coordinates of the LAYOUT viewport.
   *
   * Everything this file places is `position: fixed`, so it is placed
   * against the layout viewport — while what the user can see is the VISUAL
   * one. The offsets of the visual viewport are the difference between the
   * two, and forgetting them puts an object back under the software keyboard
   * of a phone that has scrolled (24.6).
   */
  function band() {
    const seen = window.visualViewport;
    return {
      left: seen ? seen.offsetLeft : 0,
      top: seen ? seen.offsetTop : 0,
      across: seen ? seen.width : window.innerWidth,
      down: seen ? seen.height : window.innerHeight,
    };
  }

  /**
   * Puts `point` where the user can see it, whole.
   *
   * `clamp` prefers the low bound when the object is larger than the band,
   * which is the right corner to lose: the top left of a thing too big is
   * what carries its first row.
   */
  function insideBand(point, width, height) {
    const b = band();
    return {
      x: clamp(point.x, b.left + MARGIN, b.left + b.across - width - MARGIN),
      y: clamp(point.y, b.top + MARGIN, b.top + b.down - height - MARGIN),
    };
  }

  function placeBar() {
    const width = bar.offsetWidth || FALLBACK_WIDTH;
    const height = bar.offsetHeight || FALLBACK_HEIGHT;
    if (position === null) {
      position = { x: window.innerWidth - width - START_MARGIN,
                   y: window.innerHeight - height - START_MARGIN };
    }
    // Clamping the top against zero left a bar the user had dragged high
    // ABOVE the visible band on a phone whose visual viewport had scrolled —
    // the nominal case when the software keyboard opens, since the browser
    // scrolls to bring the text area into view. Both toggles then disappear,
    // and the modes can no longer be left.
    //
    // **The keyboard pane is not a bound.** It floats on its own, the bar is
    // drawn over it (`z-index` 5 against 3), and the user moves whichever of
    // the two is in his way. The bar used to be pushed above the pane and
    // put back on the way out; a pane that can be anywhere turns that rule
    // into a bar that jumps for no reason the user can see (24.6).
    position = insideBand(position, width, height);
    bar.style.left = position.x + "px";
    bar.style.top = position.y + "px";
    anchorPanel();
  }

  /**
   * Sticks the panel to the bar: above by default, below if there is not the
   * room, aligned right on the bar, and always inside the screen.
   */
  function anchorPanel() {
    if (panel.hidden) return;
    const width = panel.offsetWidth;
    const height = panel.offsetHeight;
    const rect = bar.getBoundingClientRect();
    let y = rect.top - height - MARGIN;
    if (y < MARGIN) y = rect.bottom + MARGIN;
    let x = rect.right - width;
    x = clamp(x, MARGIN, window.innerWidth - width - MARGIN);
    y = clamp(y, MARGIN, window.innerHeight - height - MARGIN);
    panel.style.left = x + "px";
    panel.style.top = y + "px";
  }

  /**
   * Makes an element drag **something**: the bar, or the keyboard pane.
   *
   * The `moved` descriptor is the whole difference between the two. It says
   * where the thing is, how to put it somewhere else, and what to do once
   * the finger lifts — so that the pane does not inherit `justDragged`,
   * which belongs to the tap of `#menu` alone.
   *
   * @param {HTMLElement} element    what the finger presses
   * @param {boolean} blockDefault   `preventDefault` on `pointerdown`
   * @param {object} moved
   * @param {() => {x: number, y: number}} moved.read   where it is now
   * @param {(p: {x: number, y: number}) => void} moved.write  put it there
   * @param {(dragged: boolean) => void} moved.end      the finger lifted
   * @param {(event: PointerEvent) => boolean} [moved.takes]  press accepted?
   */
  function makeDraggable(element, blockDefault, moved) {
    let gesture = null;
    element.addEventListener("pointerdown", (event) => {
      // Right button and middle button move nothing.
      if (event.button !== 0) return;
      if (moved.takes && !moved.takes(event)) return;
      const from = moved.read();
      gesture = { id: event.pointerId, x: event.clientX,
                  y: event.clientY, ox: from.x, oy: from.y,
                  dragging: false };
      moved.end(false);
      try {
        element.setPointerCapture(event.pointerId);
      } catch (err) {
        // Pointer already released: the drag will follow anyway, through the
        // uncaptured events.
        console.warn("[deskrtc] pointer capture refused", err);
      }
      if (blockDefault) event.preventDefault();
    });
    element.addEventListener("pointermove", (event) => {
      if (gesture === null || event.pointerId !== gesture.id) return;
      const dx = event.clientX - gesture.x;
      const dy = event.clientY - gesture.y;
      // The threshold tells the tap from the drag: without it, a finger that
      // shakes by one pixel would never open the panel.
      if (!gesture.dragging && Math.hypot(dx, dy) < DRAG_SLOP) return;
      gesture.dragging = true;
      moved.write({ x: gesture.ox + dx, y: gesture.oy + dy });
    });
    const finish = (event) => {
      if (gesture === null || event.pointerId !== gesture.id) return;
      // `pointercancel` passes here too: the gesture stops, the position
      // already applied is saved, and no tap is triggered.
      if (gesture.dragging) moved.end(true);
      gesture = null;
    };
    element.addEventListener("pointerup", finish);
    element.addEventListener("pointercancel", finish);
  }

  /** What `#menu` and the handle of the panel drag: the bar. */
  const movedBar = {
    read: () => position,
    write: (p) => { position = p; placeBar(); },
    end: (dragged) => {
      if (dragged) writePoint(POSITION_KEY, position);
      justDragged = dragged;
    },
  };

  // --- Opening and closing ------------------------------------------------

  /** A drag has just finished: the `click` that follows is not a tap. */
  let justDragged = false;

  function togglePanel(open) {
    panel.hidden = !open;
    menu.setAttribute("aria-expanded", String(open));
    if (open) {
      anchorPanel();
      refresh();
      paintLog();
    }
    // Panel closed: the "Info" list must no longer query `getStats`.
    setTimer();
  }

  // --- "Info" list --------------------------------------------------------

  let timer = null;
  /** Previous sample, for the bitrates and the averages per second. */
  let previous = null;
  /**
   * Current generation. `getStats()` is asynchronous: an answer can arrive
   * after the list has been folded. Without this counter, it would repaint a
   * list that the user no longer looks at, and it would save its sample.
   */
  let generation = 0;
  /** Is the page in the foreground? */
  let pageVisible = true;
  /** Is a `getStats()` already in progress? */
  let inFlight = false;
  /**
   * H.264 diagnosis of the browser, computed once only: its capabilities do
   * not change during the life of the page.
   */
  let codecsText = null;


  function infoOpen() {
    return !panel.hidden && !info.hidden;
  }

  /**
   * Must the timer run?
   *
   * No when the list is folded, and no when the tab goes into the
   * background: querying `getStats()` every second on a page that nobody
   * looks at costs processor time to the phone, therefore battery.
   */
  function shouldRun() {
    return infoOpen() && pageVisible;
  }

  function setTimer() {
    if (shouldRun() && timer === null) {
      // At once, not in one second: the list must not stay empty when it is
      // unfolded.
      updateInfo();
      timer = setInterval(updateInfo, INFO_PERIOD_MS);
    } else if (!shouldRun() && timer !== null) {
      clearInterval(timer);
      timer = null;
      // A delta computed between two openings one minute apart would give a
      // wrong bitrate.
      previous = null;
      generation += 1;
    }
  }

  /** Repaints the log, if it is visible. */
  function paintLog() {
    if (panel.hidden || logBlock.hidden) return;
    logBlock.replaceChildren(...log.entries.map((text) => {
      const li = document.createElement("li");
      li.textContent = text;
      return li;
    }));
  }

  /** Reminder of the title, erased after a delay. */
  let copyFeedback = null;

  function announce(text) {
    logTitle.textContent = text;
    if (copyFeedback !== null) clearTimeout(copyFeedback);
    copyFeedback = setTimeout(() => {
      logTitle.textContent = LOG_TITLE;
      copyFeedback = null;
    }, COPY_FEEDBACK_MS);
  }

  /**
   * Copies the whole log into the clipboard.
   *
   * `navigator.clipboard` requires a secure context: it does not exist in
   * `http://` on the local network, and the user can refuse it. The fallback
   * selects the block, so that a long press offers "Copy" — that is the
   * gesture everybody knows on a phone.
   */
  async function copyLog() {
    const text = logText(navigator?.userAgent ?? "");
    try {
      await navigator.clipboard.writeText(text);
      announce("Copied");
      return;
    } catch (err) {
      console.warn("[deskrtc] copy refused", err);
    }
    try {
      window.getSelection().selectAllChildren(logBlock);
      announce("Selected — copy manually");
    } catch (err) {
      console.warn("[deskrtc] selection impossible", err);
      announce("Cannot copy");
    }
  }

  function paint(rows) {
    info.replaceChildren(...rows.map(([key, value]) => {
      const li = document.createElement("li");
      const c = document.createElement("span");
      c.className = "key";
      c.textContent = key;
      const v = document.createElement("span");
      v.className = "value";
      v.textContent = value;
      li.append(c, v);
      return li;
    }));
  }

  /**
   * Extracts the useful rows of an `RTCStatsReport`.
   *
   * It does NOT write `previous`: it returns the sample, and it is
   * `updateInfo` that decides to keep it, after its generation guard.
   * Otherwise an answer arrived after the folding would rewrite the sample
   * that the folding has just erased, and the re-unfolding would compute a
   * bitrate over the whole absence.
   */
  function readStats(report) {
    let inbound = null;
    let pair = null;
    let transport = null;
    report.forEach((s) => {
      if (s.type === "inbound-rtp" && (s.kind || s.mediaType) === "video") {
        inbound = s;
      } else if (s.type === "transport") {
        transport = s;
      } else if (s.type === "candidate-pair"
                 && (s.nominated || s.state === "succeeded")) {
        if (pair === null || (s.nominated && !pair.nominated)) pair = s;
      }
    });
    // The pair designated by the transport is authoritative when it exists:
    // several pairs can be `succeeded` at the same time.
    if (transport?.selectedCandidatePairId) {
      const chosen = report.get(transport.selectedCandidatePairId);
      if (chosen) pair = chosen;
    }

    const rows = [];
    let sample = null;
    if (inbound === null) {
      rows.push(["Video", "no statistics"]);
    } else {
      // Firefox returns a float: "14.87 frames/s" teaches nothing more.
      rows.push(["Frames/s", inbound.framesPerSecond === undefined
        ? "—" : Math.round(inbound.framesPerSecond)]);
      rows.push(["Bitrate", bitrate(inbound)]);
      rows.push(["Resolution", inbound.frameWidth
        ? `${inbound.frameWidth}×${inbound.frameHeight}` : "—"]);
      rows.push(["Frames decoded",
        `${inbound.framesDecoded ?? "—"} · dropped: ${inbound.framesDropped ?? "—"}`]);
      rows.push(["Buffer", buffer(inbound)]);
      const codec = inbound.codecId ? report.get(inbound.codecId) : null;
      rows.push(["Codec", codec
        ? [codec.mimeType, codec.sdpFmtpLine].filter(Boolean).join(" ") : "—"]);
      sample = takeSample(inbound);
    }
    if (pair !== null) {
      const local = report.get(pair.localCandidateId);
      const remote = report.get(pair.remoteCandidateId);
      rows.push(["Path",
        `${local?.candidateType ?? "?"} → ${remote?.candidateType ?? "?"}`]);
    } else {
      rows.push(["Path", "no pair selected"]);
    }
    return { rows, sample };
  }

  /**
   * Received bitrate, in kbit/s, over the elapsed interval.
   *
   * `bytesReceived` is a cumulative counter: only its delta has a meaning.
   * bytes × 8 ÷ milliseconds = kbit/s, with no factor of a thousand to write.
   */
  function bitrate(inbound) {
    if (previous === null || !(inbound.timestamp > previous.timestamp)) {
      return "—";
    }
    const dbytes = (inbound.bytesReceived ?? 0) - previous.bytes;
    const dt = inbound.timestamp - previous.timestamp;
    return Math.max(0, Math.round(dbytes * 8 / dt)) + " kbit/s";
  }

  /**
   * Average delay of the jitter buffer over the elapsed interval, in ms.
   *
   * Both counters are cumulative: `jitterBufferDelay` in seconds,
   * `jitterBufferEmittedCount` in frames. The ratio of their deltas is the
   * average of the last second, not the one since the start of the call.
   */
  function buffer(inbound) {
    if (previous === null) return "—";
    const ddelay = (inbound.jitterBufferDelay ?? 0) - previous.delay;
    const dcount = (inbound.jitterBufferEmittedCount ?? 0) - previous.count;
    if (!(dcount > 0)) return "—";
    return decimal(ddelay / dcount * 1000) + " ms";
  }

  function takeSample(inbound) {
    return {
      timestamp: inbound.timestamp,
      bytes: inbound.bytesReceived ?? 0,
      delay: inbound.jitterBufferDelay ?? 0,
      count: inbound.jitterBufferEmittedCount ?? 0,
    };
  }

  async function updateInfo() {
    // `getStats()` can exceed the second on a loaded phone. Two calls that
    // overlap would read the same `previous` and would display two wrong
    // bitrates.
    if (inFlight) return;
    inFlight = true;
    try {
      const mine = generation;
      // First: it is the first thing to compare with the log of the server
      // when a fix "does not look like it went through".
      const rows = [["Version", webVersion()]];
      let sample = null;
      const connection = pc();
      if (connection === null) {
        rows.push(["Connection", "not established yet"]);
      } else {
        rows.push(["Connection", connection.connectionState ?? "?"]);
        rows.push(["ICE", connection.iceConnectionState ?? "?"]);
        try {
          const read = readStats(await connection.getStats());
          rows.push(...read.rows);
          sample = read.sample;
        } catch (err) {
          console.warn("[deskrtc] getStats failed", err);
          rows.push(["Statistics", "unavailable"]);
        }
      }
      rows.push(["Browser", codecsText ??= codecs()]);
      // The list may have been folded, or the page may have gone into the
      // background, while waiting for `getStats`. This answer is stale:
      // neither paint, nor sample kept.
      if (mine !== generation || !shouldRun()) return;
      if (sample !== null) previous = sample;
      paint(rows);
      // The height of the panel has just changed: the first filling goes from
      // an empty list to nine rows, and the panel would leave the screen.
      anchorPanel();
    } finally {
      inFlight = false;
    }
  }

  // --- Always visible rows ------------------------------------------------

  /** Repaints the zoom and the visible area. Called at every gesture. */
  function refresh() {
    if (panel.hidden) return;   // nothing to paint, and nothing to compute
    const v = view();
    if (v === null) {
      level.textContent = "—";
      visible.textContent = "Visible: —";
      return;
    }
    level.textContent = decimal(v.scale) + "×";
    const z = v.visibleArea();
    visible.textContent = `Visible: ${z.x0},${z.y0} → ${z.x1},${z.y1}`
      + ` · ${z.width} × ${z.height}`;
  }

  // --- Settings pane ------------------------------------------------------
  //
  // The settings live in `settings.js`, which clamps and remembers them.
  // Here we only place the sliders and paint the values.

  /** Number for a slider: no trailing zero. */
  function readable(v) {
    return String(v);
  }

  /** Describes each slider: its element, its display, its unit. */
  const SLIDERS = [
    {
      name: "speed",
      field: document.getElementById("speed-range"),
      value: document.getElementById("speed-value"),
      // "0.5 screens/s" says more than a fraction without a unit.
      format: (v) => readable(v) + " screens/s",
    },
    {
      name: "edge",
      field: document.getElementById("edge-range"),
      value: document.getElementById("edge-value"),
      format: (v) => v + " px",
    },
    {
      name: "inertia",
      field: document.getElementById("inertia-range"),
      value: document.getElementById("inertia-value"),
      // 0 is the off position. "0 s" would read as a duration, so as a
      // setting that does something.
      format: (v) => (v === 0 ? "off" : readable(v) + " s"),
    },
    {
      name: "scrollSpeed",
      field: document.getElementById("scroll-speed-range"),
      value: document.getElementById("scroll-speed-value"),
      // A multiplier, so it is written as one.
      format: (v) => "×" + readable(v),
    },
    {
      name: "scrollInertia",
      field: document.getElementById("scroll-inertia-range"),
      value: document.getElementById("scroll-inertia-value"),
      format: (v) => (v === 0 ? "off" : readable(v) + " s"),
    },
  ];

  // --- Quality slider ---
  //
  // Its steps are the profiles of the SERVER, received in a `quality`
  // message: the server applies only an id of its own list, so the page never
  // holds a list of its own. The slider shows what the server applies — the
  // `current` of its last message — except under the finger.

  const qualityField = document.getElementById("quality-range");
  const qualityValue = document.getElementById("quality-value");
  // The recap on the zoom row: what RUNS, never the position under the finger.
  const qualityNow = document.getElementById("quality-now");
  /** Profiles of the connection, and the id the server applies. */
  let profiles = [];
  let currentQuality = null;
  /** The `current` of the FIRST message of the connection: what Reset sends. */
  let defaultQuality = null;

  function qualityIndex(id) {
    return profiles.findIndex((p) => p.id === id);
  }

  function paintQuality(index) {
    qualityField.value = String(index);
    qualityValue.textContent = formatProfile(profiles[index]);
  }

  /** Before the first message of a connection: nothing to choose from. */
  function qualityWaiting() {
    profiles = [];
    currentQuality = defaultQuality = null;
    qualityField.disabled = true;
    qualityValue.textContent = "—";
    qualityNow.textContent = "";
  }

  /** A `quality` message of the server. */
  function quality(message) {
    if (settings === null) return;
    const list = Array.isArray(message?.profiles) ? message.profiles : [];
    if (!list.some((p) => p?.id === message.current)) return;
    const first = defaultQuality === null;
    profiles = list;
    currentQuality = message.current;
    if (first) {
      defaultQuality = message.current;
      // The choice of this device, sent once per connection: a new session
      // starts on the default profile of the server.
      const remembered = settings.quality();
      if (remembered !== null) {
        if (qualityIndex(remembered) < 0) settings.forgetQuality();
        else if (remembered !== currentQuality) onQuality(remembered);
      }
    }
    qualityField.min = "0";
    qualityField.max = String(profiles.length - 1);
    qualityField.step = "1";
    qualityField.disabled = false;
    paintQuality(qualityIndex(currentQuality));
    qualityNow.textContent = formatProfile(profiles[qualityIndex(currentQuality)]);
  }

  function installQuality() {
    qualityWaiting();
    // The value follows the finger; the profile leaves only when it lifts:
    // every message reconfigures the pipeline of the PC.
    qualityField.addEventListener("input", () => {
      if (profiles.length) paintQuality(Number(qualityField.value));
    });
    qualityField.addEventListener("change", () => {
      const profile = profiles[Number(qualityField.value)];
      if (profile === undefined) return;
      settings.setQuality(profile.id);
      // A profile that did not leave is not the one the server applies.
      if (!onQuality(profile.id)) paintQuality(qualityIndex(currentQuality));
    });
  }

  function paintSetting(slider) {
    const v = settings.value(slider.name);
    slider.field.value = String(v);
    slider.value.textContent = slider.format(v);
  }

  function installSettings() {
    if (settings === null) {
      // No setting given: the pane has nothing to show. The button
      // disappears rather than opening an empty page.
      toggleSettings.hidden = true;
      return;
    }
    installQuality();
    for (const slider of SLIDERS) {
      const rule = settings.rule(slider.name);
      slider.field.min = String(rule.min);
      slider.field.max = String(rule.max);
      slider.field.step = String(rule.step);
      paintSetting(slider);
      // `input` and not `change`: the value follows the finger while it
      // slides, so the edge scroll is set by trial, without releasing.
      slider.field.addEventListener("input", () => {
        settings.set(slider.name, Number(slider.field.value));
        paintSetting(slider);
      });
    }
    // The label says which device is set: the `localStorage` is specific to
    // the browser, so the phone and the PC each keep their own value.
    edgeHelp.textContent = settings.touch()
      ? "Setting of THIS device, by finger. The PC keeps its own."
      : "Setting of THIS device, by mouse. The phone keeps its own.";
    resetButton.addEventListener("click", () => {
      // Forgets the remembered profile too.
      settings.reset();
      for (const slider of SLIDERS) paintSetting(slider);
      // The default of the profile is the server's: the one it applied first.
      if (defaultQuality !== null && !onQuality(defaultQuality)) {
        paintQuality(qualityIndex(currentQuality));
      }
    });
  }

  installSettings();

  // --- Full screen (25) -------------------------------------------------
  //
  // The only button of the panel that acts on the BROWSER and not on the
  // image, which is why it sits apart, under a rule of its own.

  /** Says which state we are in, and nothing else. */
  function paintFullscreen() {
    const on = Boolean(document.fullscreenElement);
    fullscreenButton.setAttribute("aria-pressed", String(on));
    fullscreenButton.textContent = on ? "\u26F6 Leave full screen"
                                      : "\u26F6 Full screen";
  }

  function installFullscreen() {
    const root = document.documentElement;
    // **iPhone puts no element full screen**, video apart: the API is simply
    // absent there. A button that can do nothing is worse than no button, so
    // it goes rather than staying to fail.
    if (typeof root?.requestFullscreen !== "function"
        || typeof document.exitFullscreen !== "function") {
      fullscreenButton.hidden = true;
      return;
    }
    fullscreenButton.addEventListener("click", () => {
      // **The state is not painted here.** The page can leave full screen
      // without this button — `Esc`, a gesture of the system, a video that
      // takes it — so the only honest source is the event below.
      const done = document.fullscreenElement
        ? document.exitFullscreen() : root.requestFullscreen();
      // A refusal is a rejected promise, and an unhandled one is a red line
      // in a console the phone does not have. The log is what it has.
      Promise.resolve(done).catch((err) => {
        console.warn("[deskrtc] full screen refused", err);
        log.add("full screen refused");
      });
    });
    document.addEventListener("fullscreenchange", paintFullscreen);
    paintFullscreen();
  }

  installFullscreen();

  // --- Theme (26) ----------------------------------------------------------
  //
  // Three choices, not a switch: "system" is a real answer, and the only one
  // that follows the phone when it turns dark by itself at night.

  const themeButtons = THEMES.map(
    (name) => [name, document.getElementById("theme-" + name)]);

  /** The saved choice, or "system" when there is none, or none is legal. */
  function readTheme() {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (THEMES.includes(saved)) return saved;
    } catch (err) {
      console.warn("[deskrtc] theme not read", err);
    }
    return "system";
  }

  /**
   * Puts a choice on the page: `data-theme` carries what it RESOLVES to.
   *
   * The style sheet therefore holds two palettes and asks the system
   * nothing. The same three lines run in `<head>` before the first paint,
   * and that is the one place they are written twice — a module runs after
   * the page is parsed, and a light theme applied there would come after a
   * dark flash.
   */
  function applyTheme(choice) {
    const light = choice === "light"
      || (choice === "system" && window.matchMedia?.(LIGHT_QUERY).matches);
    document.documentElement.dataset.theme = light ? "light" : "dark";
    for (const [name, button] of themeButtons) {
      button.setAttribute("aria-pressed", String(name === choice));
    }
  }

  function installTheme() {
    let choice = readTheme();
    applyTheme(choice);
    for (const [name, button] of themeButtons) {
      button.addEventListener("click", () => {
        choice = name;
        try {
          localStorage.setItem(THEME_KEY, name);
        } catch (err) {
          console.warn("[deskrtc] theme not saved", err);
        }
        applyTheme(choice);
      });
    }
    // The system changed its mind — a phone that turns dark at nightfall.
    // `applyTheme` re-reads `choice`, and it only asks the system when that
    // choice is "system": this line is therefore the whole point for
    // "system" and a no-op for the other two. A guard here would say the
    // same thing twice, and no test could tell it from nothing.
    window.matchMedia?.(LIGHT_QUERY)
      .addEventListener?.("change", () => applyTheme(choice));
  }

  installTheme();

  // --- The clipboard of the PC (28) ----------------------------------------
  //
  // **One direction.** The page can already put its own clipboard into the
  // box and send it (24.7); what was missing is the way back.

  /**
   * Resolved with the text when the answer comes, rejected when it refuses.
   *
   * It exists because of the browser and not because of the protocol:
   * `navigator.clipboard.write()` accepts a PROMISE as the value of a
   * `ClipboardItem`, and that is the only way to write something that is
   * still travelling when the finger lifts. A `writeText()` after an `await`
   * is a write without a gesture, and Safari refuses it outright.
   */
  let asking = null;

  function clipboardSentence(reason) {
    if (reason === "unavailable") return "The PC has no clipboard to read";
    if (reason === "too-long") return "Clipboard too large, nothing was read";
    if (reason === "too-fast") return "Too fast, ask again";
    if (reason === "empty") return "The clipboard of the PC is empty";
    return "";
  }

  /**
   * Gives up the question in flight, if there is one (28).
   *
   * **Without this the button dies for the life of the page.** `asking` is
   * what stops a second press, and only an answer used to clear it — so a
   * press that reached no socket, or a session that ended between the
   * question and the answer, left it standing for ever. No banner, no log
   * line, and the reconnection of 27 repaired everything except this.
   */
  function abandon(why) {
    if (asking === null) return;
    const waiting = asking;
    asking = null;
    log.add(`clipboard question abandoned: ${why}`);
    notice(why);
    waiting.reject(new Error("abandoned"));
  }

  /**
   * The PC answered (28). Settles the promise the write is waiting on, and
   * says what happened.
   */
  function pasted(message) {
    const waiting = asking;
    asking = null;
    const line = clipboardSentence(message?.reason);
    if (line !== "") {
      log.add(`clipboard refused: ${message?.reason}`);
      notice(line);
      waiting?.reject(new Error(message?.reason || "refused"));
      return;
    }
    const text = String(message?.text ?? "");
    log.add(`clipboard read: ${text.length} characters`);
    waiting?.resolve(text);
    // **The box shows it, and the text is selected in it.** The write into
    // the clipboard of the phone is invisible by nature, and it can be
    // refused by a browser without either of us learning which happened. The
    // box is the version one can SEE, and a selection is what puts the copy
    // tools of the phone one long press away (28).
    if (box().value !== "" && box().value !== text) {
      // A line was being composed. It is worth more than the convenience it
      // would buy, so nothing is destroyed and the page says why.
      notice(`Read, ${text.length} characters — the box is not empty`);
      return;
    }
    box().value = text;
    rememberText();
    // The mode opens if it was closed, and never closes: this is a button
    // that shows something.
    if (!keyboardMode) toggleKeyboardMode(true);
    box().focus();
    box().select?.();
    notice(`Read, ${text.length} characters`);
  }

  /** Puts back the line the last visit left behind (28). */
  function restoreText() {
    try {
      const saved = localStorage.getItem(TEXT_KEY);
      if (typeof saved === "string" && saved !== "") paneText.value = saved;
    } catch (err) {
      console.warn("[deskrtc] text not read", err);
    }
  }

  function installClipboard() {
    clipboardButton.addEventListener("click", () => {
      if (asking !== null) return;   // one question at a time
      let resolve;
      let reject;
      const arriving = new Promise((ok, no) => { resolve = ok; reject = no; });
      // Nobody may be listening when it rejects, and an unhandled rejection
      // is a red line in a console the phone does not have.
      arriving.catch(() => {});
      asking = { resolve, reject };
      notice("Asking the PC…");
      write(arriving);
      // **The answer decides whether the question left.** `app.js` drops the
      // message when the socket is not open, and a question nobody heard is
      // a question nobody will answer.
      if (onClipboard() === false) abandon("Not connected to the PC");
    });
  }

  /**
   * Puts the travelling text into the clipboard of THIS device.
   *
   * `ClipboardItem` takes the promise, so the write belongs to the gesture
   * that started it even though the text is a round trip away. Everything
   * here can be absent — an insecure context has no `navigator.clipboard`,
   * and a browser may simply refuse — and none of it is fatal: `pasted()`
   * has already put the text in the box.
   */
  function write(arriving) {
    if (typeof ClipboardItem !== "function"
        || typeof navigator?.clipboard?.write !== "function") {
      log.add("no clipboard API on this browser");
      arriving.then(() => notice("Copy it by hand from the keyboard box"),
                    () => {});
      return;
    }
    try {
      const item = new ClipboardItem({
        "text/plain": arriving.then((text) => new Blob([text],
                                                       { type: "text/plain" })),
      });
      navigator.clipboard.write([item]).then(() => {
        // **Say which of the two happened.** The write is invisible, and
        // without this line the box showing the text means either "it also
        // went to the clipboard" or "it did not" — and a user cannot tell.
        log.add("clipboard written to the device");
        arriving.then((text) => notice(
          `Copied to the clipboard, ${text.length} characters`), () => {});
      }, (err) => {
        console.warn("[deskrtc] clipboard refused", err);
        log.add(`device clipboard refused: ${err?.name || err}`);
        arriving.then(() => notice("The browser refused: copy it by hand"),
                      () => {});
      });
    } catch (err) {
      console.warn("[deskrtc] clipboard refused", err);
      log.add(`device clipboard refused: ${err?.name || err}`);
      arriving.then(() => notice("Copy it by hand from the keyboard box"),
                    () => {});
    }
  }

  installClipboard();

  // --- Wiring -------------------------------------------------------------

  makeDraggable(menu, false, movedBar);
  makeDraggable(handle, true, movedBar);

  // --- Mouse mode ----------------------------------------------------------
  //
  // **Off at every page load.** No memory at all: taking control of the
  // pointer of a remote PC must always ask for a gesture.
  let mouseMode = false;

  /** Reports the state on the button. Warns nobody. */
  function paintMouseToggle() {
    mouseToggle.setAttribute("aria-pressed", String(mouseMode));
  }

  function toggleMouseMode(active) {
    mouseMode = active;
    paintMouseToggle();
    onMouseMode(active);
  }

  // **The two modes are independent** (24.6): this toggle drives the pointer
  // and nothing else. The keyboard pane stays where it is, text included.
  mouseToggle.addEventListener("click", () => {
    toggleMouseMode(!mouseMode);
  });

  // --- Keyboard mode -------------------------------------------------------
  //
  // **Off at every page load**, like the mouse mode: a mode that types on a
  // remote machine does not come back by itself.
  //
  // It raises the pane, and that is all it does (24.6). It excludes nothing:
  // one types, one moves the pointer to see what one typed, one types again,
  // and the box keeps its text the whole time.
  let keyboardMode = false;
  let socketLive = false;
  const keyboard = createKeyboard();

  /** Label of a key on its button. The name travels, the label is read. */
  const LABELS = { escape: "Esc", tab: "Tab", enter: "\u23CE",
                   backspace: "\u232B", delete: "Del", up: "\u2191",
                   down: "\u2193", left: "\u2190", right: "\u2192",
                   home: "Home", end: "End", pageup: "PgUp",
                   pagedown: "PgDn", insert: "Ins", space: "Space",
                   ctrl: "Ctrl", alt: "Alt", shift: "Shift",
                   super: "Super" };

  /**
   * What is written on the button, which is never what is sent.
   *
   * **The letters and the function keys are shown in capitals**, because a
   * keyboard writes them that way and the eye looks for what it knows. The
   * name stays lowercase all the way to the PC: `chord_codes` refuses a
   * capital rather than folding it (24.5), and a `"C"` on the wire would be
   * a broken client, not a `Shift`.
   */
  function labelOf(name) {
    if (LABELS[name]) return LABELS[name];
    if (/^(f[0-9]+|[a-z])$/.test(name)) return name.toUpperCase();
    return name;
  }

  /** One button of the pane, with the name it sends kept on the element. */
  function keyButton(name, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = labelOf(name);
    button.dataset.key = name;
    button.addEventListener("click", onClick);
    return button;
  }

  /** Every row that holds keys, in the order they are read. */
  const ROWS = [paneMods, paneEdit, paneNav, paneFunction, panePad];

  /** Repaints the lights of the modifiers and the keypad. */
  function paintKeyboard() {
    const armed = new Set(keyboard.armed());
    for (const button of paneMods.children) {
      button.setAttribute("aria-pressed", String(armed.has(button.dataset.key)));
    }
    panePad.hidden = !keyboard.keypad();
    placePane();
  }

  /** Sends a chord, then repaints: acting disarms (24.8). */
  function pressKey(name) {
    const intent = keyboard.press(name);
    if (intent !== null) onChord(intent.mods, intent.key);
    paintKeyboard();
  }

  for (const name of MODIFIERS) {
    paneMods.appendChild(keyButton(name, () => {
      keyboard.toggle(name);
      paintKeyboard();
    }));
  }
  // `#keyboard-nav` holds two groups and one square: the eight keys that
  // move the caret, and the three that push the text aside under them. The
  // style sheet places each one by its `data-key`, so this order is only the
  // order they are read in (24.8).
  for (const [row, names] of [[paneEdit, KEYS.EDIT],
                              [paneNav, [...KEYS.NAV, ...KEYS.ERASE]],
                              [paneFunction, KEYS.FUNCTION]]) {
    for (const name of names) {
      row.appendChild(keyButton(name, () => pressKey(name)));
    }
  }
  for (const name of [...KEYS.LETTERS, ...KEYS.DIGITS, ...KEYS.PUNCTUATION]) {
    panePad.appendChild(keyButton(name, () => pressKey(name)));
  }

  paneSend.addEventListener("click", () => {
    const intent = keyboard.send(box().value);
    paintKeyboard();
    if (intent === null) return;
    if (intent.do === "too-long") {
      // The page refuses it itself: the server would answer the same
      // sentence one round trip later (24.7).
      paneReport.textContent = "Too long, nothing was sent";
      return;
    }
    paneReport.textContent = "";
    onText(intent.text);
  });

  // --- The secret mode (29) -------------------------------------------------
  //
  // **Off at every page load**, like every other mode of this page: a box
  // that hides what it holds is not a state one wants to find by surprise.
  let secretMode = false;

  /** The box the user is typing in. The other one is out of the layout. */
  function box() {
    return secretMode ? paneSecret : paneText;
  }

  /**
   * Turns the secret mode on or off (29).
   *
   * **Going in carries the text, coming out drops it.** In is harmless: a
   * line already visible becomes hidden, and the saved copy is erased. Out
   * is not: a secret moved into a box that PERSISTS would be written to the
   * device by the very next keystroke, which is exactly what this mode
   * exists to prevent. So it is dropped, and the eye is what saves the trip.
   */
  function togglePassword(on) {
    if (on === secretMode) return;
    if (on) {
      paneSecret.value = paneText.value;
      paneText.value = "";
    } else {
      paneSecret.value = "";
    }
    secretMode = on;
    paintPassword();
    // `rememberText` reads `secretMode`, so it now erases the key when the
    // mode is on and writes the (empty) text area when it is off.
    rememberText();
    box().focus();
    placePane();
  }

  /**
   * Puts the state of the mode on the screen, and nothing else.
   *
   * Called by the toggle AND at the start, because the start state of this
   * page comes from the code and never from the markup: a harness that
   * builds no HTML must land where the page lands.
   */
  function paintPassword() {
    paneText.hidden = secretMode;
    paneSecret.hidden = !secretMode;
    paneReveal.hidden = !secretMode;
    panePassword.setAttribute("aria-pressed", String(secretMode));
    // The eye never survives the mode: coming back in must show dots again.
    showSecret(false);
  }

  /** Shows or hides what the secret box holds (29). */
  function showSecret(shown) {
    paneSecret.type = shown ? "text" : "password";
    // **The drawing is not rewritten**, and that is deliberate: the eye is
    // an inline SVG, and `textContent` would destroy it. `aria-pressed` is
    // the state, and the style sheet takes the bar off it (29).
    paneReveal.setAttribute("aria-pressed", String(shown));
    const label = shown ? "Hide what is typed" : "Show what is typed";
    paneReveal.setAttribute("title", label);
    paneReveal.setAttribute("aria-label", label);
  }

  panePassword.addEventListener("click", () => togglePassword(!secretMode));
  paneReveal.addEventListener("click",
    () => showSecret(paneSecret.type === "password"));

  /**
   * Remembers what the box holds, or forgets it when it is empty (28).
   *
   * Called from the three places the text changes: a keystroke, a send that
   * went through whole, and Clear. Anything that writes `paneText.value`
   * without calling this leaves the two out of step.
   */
  function rememberText() {
    try {
      // **It reads the text area, and only ever the text area** (29). That
      // is the whole rule that keeps a secret off the device: nothing here
      // can write what it never looks at. And the text area is EMPTY while
      // the secret mode is on, because entering it moves the line across —
      // so turning the mode on also erases what was already written down.
      if (paneText.value === "") localStorage.removeItem(TEXT_KEY);
      else localStorage.setItem(TEXT_KEY, paneText.value);
    } catch (err) {
      console.warn("[deskrtc] text not saved", err);
    }
  }

  paneText.addEventListener("input", rememberText);

  paneClear.addEventListener("click", () => {
    keyboard.clear();
    box().value = "";
    rememberText();
    paneReport.textContent = "";
    paintKeyboard();
  });

  /**
   * Folds the keys away, or brings them back (24.6).
   *
   * **Folded at every page load**, because the text is what the pane is for:
   * one types a line and sends it, and the keys are the exception. After
   * that the choice holds for the session — re-folding at every opening
   * would undo it four times an hour.
   *
   * Folding disarms, like leaving the mode does: a modifier armed under a
   * hidden cluster is a light nobody can see and nobody can put out.
   */
  function showBoard(open) {
    paneBoard.hidden = !open;
    paneMore.setAttribute("aria-expanded", String(open));
    paneMore.textContent = open ? "\u25B4 Show less" : "\u25BE Show more";
    if (!open) forgetKeyboard();
    placePane();
  }

  /**
   * Disarms and hides the keypad. **It lives here**, and the three callers —
   * `toggleKeyboardMode()` on both its edges, `releaseEverything()` and
   * `ws.onclose` — all reach this one function (24.9).
   */
  function forgetKeyboard() {
    if (keyboard.forget()) paintKeyboard();
  }

  /**
   * The socket opened or closed. Everything that SENDS goes dead with it, the
   * modifiers included: arming one would raise a keypad whose every button is
   * disabled (24.7). The text area and Clear stay live, they touch only the
   * page.
   */
  function setLive(open) {
    socketLive = Boolean(open);
    // The session went with the socket, and with it any answer it owed.
    if (!socketLive) abandon("The link went, ask again");
    if (!socketLive) forgetKeyboard();
    // The next session starts on its own default, and gets the remembered
    // profile again.
    if (!socketLive && settings !== null) qualityWaiting();
    for (const row of ROWS) {
      for (const button of row.children) button.disabled = !socketLive;
    }
    paneSend.disabled = !socketLive;
  }

  /**
   * What `#keyboard-report` says, one sentence per outcome (24.7).
   *
   * **It closes nothing**, however well the send went (24.6): the pointer is
   * available beside the pane, so there is nothing to give back, and the
   * pane stays ready for the next line — empty, when the whole text landed.
   */
  function typed(message) {
    // **A text that went through WHOLE empties the box** — the user asked
    // for it, and only that case: a report line means there is something to
    // read and something to correct, and 24.7 keeps the text for a second
    // try. Nothing is cleared before the answer, because nothing is known
    // before it.
    if (message.kind === "text" && message.reason === null
        && !message.dropped) {
      box().value = "";
      // It left: there is nothing left to survive anything (28).
      rememberText();
    }
    const chord = message.kind === "chord";
    const dropped = message.dropped || 0;
    let line = "";
    if (message.reason === "too-long") line = "Too long, nothing was sent";
    else if (message.reason === "off") line = "Injection is switched off on the PC";
    else if (message.reason === "too-fast") {
      line = chord ? "Too fast, the key was dropped"
                   : "Too fast, nothing was sent";
    } else if (message.reason === "unavailable") {
      line = chord ? "The PC refused the key"
                   : `The PC refused, ${dropped} characters not sent`;
    } else if (dropped > 0) {
      line = chord ? "The key did not go through"
                   : `${dropped} characters not sent`;
    }
    paneReport.textContent = line;
  }

  /**
   * The place the pane takes the first time it is opened: **just above the
   * bar**, right edges aligned, like the panel.
   *
   * The two objects are the only things this page floats, and at the first
   * load the bar sits in the bottom right corner. Anywhere else, the pane
   * would open under it. After that the user decides, and this is never read
   * again: `panePosition` is remembered.
   */
  function startingPanePlace(width, height) {
    const rect = bar.getBoundingClientRect();
    return { x: rect.right - width, y: rect.top - height - MARGIN };
  }

  /**
   * Places the floating pane, whole, inside the visible band.
   *
   * **Its height is its content's**, capped by what the user can see. The
   * cap is what makes the drag possible: the pane scrolls only when it
   * cannot fit, so a finger on its background means one thing and not two
   * (24.6).
   *
   * The software keyboard of a phone does not shrink the layout viewport —
   * the `meta viewport` of the page carries no `interactive-widget` — so a
   * pane placed against that one slides behind the software keyboard,
   * taking the send button and the keypad with it. Hence the visual
   * viewport, offsets included, on every open and every move of it.
   */
  function placePane() {
    if (pane.hidden) return;
    const b = band();
    pane.style.maxHeight =
      Math.max(MIN_PANE_HEIGHT, b.down - 2 * MARGIN) + "px";
    const width = pane.offsetWidth || PANE_FALLBACK_WIDTH;
    const height = pane.offsetHeight || PANE_FALLBACK_HEIGHT;
    if (panePosition === null) panePosition = startingPanePlace(width, height);
    panePosition = insideBand(panePosition, width, height);
    pane.style.left = Math.round(panePosition.x) + "px";
    pane.style.top = Math.round(panePosition.y) + "px";
  }

  /**
   * Every surface a drag may start on, and nothing else (24.6).
   *
   * An allow list and not a deny list: a widget added to the pane tomorrow
   * is inert until somebody names it here. Forgotten in a deny list, it
   * would become a drag handle instead — and a key that moves the window
   * rather than typing is a key that does not work.
   *
   * **`#keyboard-grip` is a button, and it is in the list.** It is the only
   * button of the pane that sends nothing: folded, the pane keeps almost no
   * empty surface, and a finger needs something to press. The rest of the
   * list is background — gaps, padding, the empty middle of the square.
   */
  const DRAG_SURFACES = [pane, paneTop, paneActions, paneReport, paneStrip,
                         paneGrip, paneCluster, paneMods, paneNav, paneEdit];

  /** What a finger on the background of the pane drags: the pane. */
  const movedPane = {
    read: () => panePosition,
    write: (p) => { panePosition = p; placePane(); },
    end: (dragged) => { if (dragged) writePoint(PANE_KEY, panePosition); },
    // **An allow list, not a deny list.** Only the surfaces that carry
    // nothing start a drag: the pane itself, the row of the text area, the
    // column of its two buttons, the report line, and the three parts of
    // the cluster — whose own gaps are theirs and not their buttons'. A
    // widget added here tomorrow is inert until it is named, which is the
    // safe way round (24.6).
    //
    // **`#keyboard-board` is NOT in the list**, nor its two rows of keys: it
    // is what scrolls (24.8), and a surface that both drags and scrolls does
    // neither. The cluster lives INSIDE it and is in the list all the same —
    // see `refuseScroll` below, which is what pays for that.
    takes: (event) => DRAG_SURFACES.includes(event.target),
  };

  // `true`: the press must not select the text of the pane, and must not
  // start a native scroll of it either. The buttons and the text area never
  // reach here — `takes` refused them — so their own gestures are intact.
  makeDraggable(pane, true, movedPane);

  /**
   * Takes the scroll away from a touch that is going to drag the window.
   *
   * **`touch-action` cannot express this**, and that is the whole reason
   * this exists. The cluster is inside `#keyboard-board`, which scrolls, and
   * the browser keeps the strictest `touch-action` it meets between the
   * finger and the scrolling box: a `none` on the cluster would take the
   * scroll away from every key in it too.
   *
   * `preventDefault()` on `touchstart` is decided per TARGET, so the gaps
   * drag and the keys scroll. It must be non-passive, and it must be on the
   * press: once the browser has committed to a scroll, the `touchmove` that
   * follows is no longer cancelable.
   */
  function refuseScroll(event) {
    if (DRAG_SURFACES.includes(event.target)) event.preventDefault();
  }

  pane.addEventListener("touchstart", refuseScroll, { passive: false });

  function paintKeyboardToggle() {
    keyboardToggle.setAttribute("aria-pressed", String(keyboardMode));
  }

  function toggleKeyboardMode(active) {
    keyboardMode = active;
    paintKeyboardToggle();
    pane.hidden = !active;
    forgetKeyboard();
    if (active) {
      placePane();
      // **The caret lands in the box.** The mode is entered to type, and on
      // a phone this is also what raises the software keyboard — one tap
      // instead of two. The `visualViewport` that then shrinks re-places
      // the window and the bar by itself (24.6).
      box().focus();
    } else {
      // Hiding the pane with the focus inside it would leave the software
      // keyboard of a phone up, over a pane that is no longer there.
      box().blur();
    }
  }

  paneMore.addEventListener("click", () => showBoard(paneBoard.hidden));

  keyboardToggle.addEventListener("click", () => {
    toggleKeyboardMode(!keyboardMode);
  });

  /** The visible band changed: both floating objects follow it back in. */
  function placeAll() {
    placeBar();
    placePane();
  }

  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", placeAll);
    window.visualViewport.addEventListener("scroll", placeAll);
  }

  // The tap goes through `click`, not through `pointerup`: the keyboard
  // (Enter, Space) emits a `click` without any pointer event, and the button
  // must answer it too.
  menu.addEventListener("click", () => {
    if (justDragged) {
      justDragged = false;
      return;
    }
    togglePanel(panel.hidden);
  });

  // `fit` repaints by itself: it changes the `View`, so it applies the
  // transformation, so it calls `refresh`. A second call here would add
  // nothing.
  fitButton.addEventListener("click", fit);

  logBlock.addEventListener("click", copyLog);
  logTitle.addEventListener("click", copyLog);
  // The block is announced as a button: it must answer the keyboard like a
  // button. `preventDefault` on Space, otherwise the page would scroll.
  logBlock.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    copyLog();
  });

  /**
   * Opens at most ONE of the three folding panes, or none.
   *
   * They are exclusive: unfolded together, they would fill the screen of a
   * phone, and the panel would become larger than the video.
   *
   * @param {"info"|"log"|"settings"|null} open
   */
  function show(open) {
    info.hidden = open !== "info";
    logBlock.hidden = open !== "log";
    logTitle.hidden = logBlock.hidden;
    settingsPane.hidden = open !== "settings";
    for (const [button, name] of [[toggleInfo, "info"],
                                  [toggleLog, "log"],
                                  [toggleSettings, "settings"]]) {
      button.setAttribute("aria-expanded", String(open === name));
      button.setAttribute("aria-pressed", String(open === name));
    }
    // The `getStats` timer follows "Info" ALONE: the log feeds itself, it
    // queries nothing.
    setTimer();
    paintLog();
    anchorPanel();   // the height of the panel has just changed
  }

  // Touching the already open pane closes it again: nothing is open.
  toggleInfo.addEventListener("click",
    () => show(info.hidden ? "info" : null));
  toggleLog.addEventListener("click",
    () => show(logBlock.hidden ? "log" : null));
  toggleSettings.addEventListener("click",
    () => show(settingsPane.hidden ? "settings" : null));

  // Belt and braces: `#bar`, `#panel` and `#keyboard-pane` are siblings of
  // `#zone`, so their events never bubble up to it. If the markup changed,
  // these dams would stay. They are placed on the BAR, so they cover all its
  // icons, present and future. The wheel is NOT cancelled: the "Info" list
  // must be able to scroll.
  //
  // The pane is in the list because the zone is now LIVE under it (24.6): a
  // leak would move the image, or click on the PC, under the finger that
  // aimed at a key.
  logTitle.textContent = LOG_TITLE;
  // Start state set by the code, not by the markup: `show` is the only source
  // of truth for `hidden`, `aria-expanded` and `aria-pressed`.
  show(null);

  for (const element of [bar, panel, pane]) {
    for (const name of ["pointerdown", "pointermove", "pointerup", "wheel",
                        "touchstart", "touchmove", "touchend", "touchcancel"]) {
      element.addEventListener(name, (e) => e.stopPropagation());
    }
  }

  log.listener = paintLog;

  window.addEventListener("resize", placeAll);

  // Tab hidden, screen off, application put aside: the timer stops.
  // `pagehide` covers the back-forward cache of Safari, where
  // `visibilitychange` does not always arrive.
  document.addEventListener("visibilitychange", () => {
    pageVisible = document.visibilityState !== "hidden";
    setTimer();
  });
  window.addEventListener("pagehide", () => {
    pageVisible = false;
    setTimer();
  });
  window.addEventListener("pageshow", () => {
    pageVisible = true;
    setTimer();
  });

  // The start state comes from the code, not from the markup. We paint
  // without warning anybody: `onMouseMode` must only be called on a real
  // change, otherwise every page load would log a toggle that did not happen.
  paintMouseToggle();
  paintKeyboardToggle();
  // The pane and the keypad start hidden from the CODE, not from the markup,
  // exactly as the toggles take their start state from the code: a harness
  // that builds no HTML must land in the same place as the page.
  pane.hidden = true;
  paintPassword();
  // **What was not sent comes back** (28). Before `showBoard`, so that the
  // pane is measured with the text it really holds.
  restoreText();
  showBoard(false);
  paintKeyboard();
  setLive(false);
  placeBar();

  return { refresh, typed, pasted, forgetKeyboard, setLive, quality };
}
