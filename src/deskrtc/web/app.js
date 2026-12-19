// Client page: WebSocket signalling, reception of the stream, zoom and pan
// gestures. ES module: it imports `zoom.js` (computation) and `panel.js`
// (DOM).
import { View } from "./zoom.js";
import { createPanel, log, webVersion } from "./panel.js";
import { edgeScroll } from "./mouse.js";
import { LONG_PRESS, createGestures } from "./clicks.js";
import { createScroll, travelFromScreen, travelFromWheel } from "./scroll.js";
import { createFlingTracker, glideStep } from "./momentum.js";
import { createSettings } from "./settings.js";

// Settings of THIS device: speed of the edge scroll, width of the band that
// triggers it, and inertia of the pan. Read at every frame, never cached
// here — the Settings pane of the panel changes them during a gesture, and
// the scroll must follow the slider while it is being set.
const settings = createSettings();

const zone = document.getElementById("zone");
const video = document.getElementById("screen");
const banner = document.getElementById("banner");

// First line of the log: it dates the load and fixes the served version.
// Without it, a copy of the log does not say which code it talks about.
log.add(`version ${webVersion()}`);

/** Maximal zoom factor per wheel event. */
const MAX_WHEEL_FACTOR = 2;
/** Sensitivity of the wheel: `exp(-deltaY * WHEEL_SENSITIVITY)`. */
const WHEEL_SENSITIVITY = 0.002;
/**
 * Conversion of `deltaY` into pixels, according to `deltaMode`.
 * Firefox under Linux counts in LINES (mode 1), not in pixels: without this
 * table, one wheel notch would zoom by 0.6 % there instead of 10 %.
 */
const PIXELS_PER_DELTA = [1, 16, 100];

// The log of the panel (`panel.js`) is **permanent**: the phone is at the
// other end of the house, with no console. It is the only way to tell what
// happened, and it copies itself with one touch.

/**
 * Outside these bounds, the factor of a SINGLE `touchmove` is abnormal: no
 * finger doubles its distance to the other one within one frame. One line per
 * gesture only, otherwise a shaky pinch would fill the log by itself.
 */
const PINCH_JUMP = [0.5, 2];

/** Number readable in the log. */
function num(v) {
  return Number(v.toFixed(3));
}

// Goes to `true` as soon as a definitive message (error) is displayed.
// `onclose`/`onerror` of the WebSocket must no longer overwrite that message:
// the server closes the connection right after having sent those frames.
let finalMessage = false;

/** How long a `showNotice` line stays, in ms. */
const NOTICE_MS = 2500;

/** The pending `showNotice`, or `null`. */
let noticeTimer = null;

/**
 * One line at the top of the page, then gone (28).
 *
 * The buttons of the bar have no report line of their own — the one of the
 * keyboard pane is hidden while that pane is folded — and the banner is the
 * channel the page already speaks through. **A final message is never
 * covered**: it is the one the user has to read.
 */
function showNotice(text) {
  if (finalMessage) return;
  showBanner(text);
  if (noticeTimer !== null) clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    noticeTimer = null;
    if (!finalMessage) showBanner("");
  }, NOTICE_MS);
}

/**
 * Temporary banner, centred at the top. An empty text makes it disappear:
 * that is what happens when the stream starts.
 */
function showBanner(text, final) {
  banner.textContent = text;
  banner.classList.toggle("hidden-banner", text === "");
  if (final) {
    finalMessage = true;
    console.log("[deskrtc]", text);
  }
}

// Diagnosis of spec 4.8: the server announces Constrained Baseline level 4.2
// in 1920x1080. This block says what THIS browser knows how to receive.
function supportedCodecs() {
  if (!window.RTCRtpReceiver || !RTCRtpReceiver.getCapabilities) {
    return "getCapabilities unavailable";
  }
  const h264 = RTCRtpReceiver.getCapabilities("video").codecs
    .filter((c) => c.mimeType.toLowerCase() === "video/h264")
    .map((c) => (c.sdpFmtpLine || "").match(/profile-level-id=([0-9a-f]+)/i)?.[1])
    .filter(Boolean);
  return h264.length ? "H.264 receivable: " + h264.join(", ") : "no H.264 announced";
}

// --- Zoom and pan -----------------------------------------------------------

/** Current geometry. `null` as long as the video has no dimensions. */
let view = null;
let pc = null;

/**
 * Is the mouse mode active? Off at every load; `panel.js` says it through
 * `onMouseMode`.
 *
 * Declared before `createPanel` so that it reads next to the callback that
 * writes it.
 *
 * This is NOT a protection against the TDZ: the callback also touches
 * `gaveUp`, `screenPointer`, the gesture machine and the state of the glide,
 * all declared further down. If it ran during `createPanel`, the page would break
 * anyway. What guarantees that it does not run then is `panel.js`: it paints
 * the start state without warning anybody.
 */
let mouseMode = false;

/**
 * Pan gesture with the mouse, or `null` if no button is pressed. Declared
 * here, and not in the section of the pointers, because the mode toggle must
 * be able to forget it — and it runs before that section.
 */
let panPointer = null;
/** Identifier of the pointer that leads the gesture. One at a time only. */
let panPointerId = null;

// The panel receives FUNCTIONS, not values: `view` and `pc` are replaced
// along the way (new resolution, new negotiation). That is the only thing
// `app.js` exposes; the WebSocket protocol does not change by one byte.
const panel = createPanel({
  view: () => view,
  pc: () => pc,
  codecs: supportedCodecs,
  settings,
  fit: () => {
    if (view === null) return;
    // "Fit" is an order to frame the whole image. A glide that went on would
    // move it right after.
    stopGlide();
    view.fit();
    apply();
  },
  onText: (text) => {
    if (!socketOpen()) return;
    ws.send(JSON.stringify({ type: "text", text }));
  },
  onChord: (mods, key) => {
    if (!socketOpen()) return;
    ws.send(JSON.stringify({ type: "chord", mods, key }));
  },
  onClipboard: () => {
    // **It answers whether the question left** (28). A press that reaches no
    // socket used to leave the panel waiting for an answer that could not
    // come, and the button dead until the page was reloaded.
    if (!socketOpen()) return false;
    ws.send(JSON.stringify({ type: "clipboard" }));
    return true;
  },
  onQuality: (id) => {
    // It answers whether the profile left, like `onClipboard`: a profile that
    // did not leave is not the one the server applies, and the slider goes
    // back to that one.
    if (!socketOpen()) return false;
    ws.send(JSON.stringify({ type: "quality", profile: id }));
    return true;
  },
  notice: showNotice,
  onMouseMode: (active) => {
    mouseMode = active;
    // Two pointers on the screen otherwise: the one of the browser and the
    // one of the PC, visible in the video. We hide the local one, the real
    // one is in the image.
    zone.classList.toggle("mouse-mode", active);
    // The gesture in progress is forgotten in BOTH directions.
    //
    // When switching off: `stopFinger`, not `stopPointer`. It is the one
    // that releases a drag in progress, and a button left down would stay
    // down for ever — no lift of the zone is read any more.
    //
    // When switching on: `panPointer` must be forgotten too. The mode can go
    // on from the keyboard while a button is pressed; `pointermove` no longer
    // updates `panPointer`, and on the return to the off mode the first move
    // would apply the whole accumulated gap at once.
    stopFinger();
    // The glide belongs to the gesture that threw it: switching the mode
    // forgets it like the rest.
    stopGlide();
    // Switching the mode off with a button down would leave it down for
    // ever: no `pointerup` of the zone is read any more. It also clears the
    // ownership of the scroll, which would otherwise smother the pinch and
    // the follow until the next complete lift.
    releaseMouseButtons();
    scroller.forget();
    clearScroll();
    // The capture must be RELEASED, not only forgotten. As long as it holds,
    // `zone` receives the `pointermove` even outside the window, and the
    // `pointerleave` that must stop the follow never leaves.
    if (panPointerId !== null) {
      try {
        zone.releasePointerCapture(panPointerId);
      } catch (err) {
        console.warn("[deskrtc] capture already released", err);
      }
    }
    panPointer = null;
    panPointerId = null;
    // Toggling the mode is an explicit gesture: it counts as a new attempt.
    gaveUp = false;
    log.add(`mouse mode ${active ? "enabled" : "disabled"}`);
  },
});

function apply() {
  if (view === null) return;
  video.style.transform = view.transformCss();
  panel.refresh();
}

// --- Mouse mode -------------------------------------------------------------
//
// Off, the page touches nothing: the gestures zoom and move the image, as
// before. On, the pointer of the page drives the pointer of the PC.
//
// The difference between mouse and finger is deliberate:
//
// - **mouse**: it follows the hover, with no button pressed. That is what one
//   expects from a remote desktop, and its buttons need no machine;
// - **finger**: it has neither hover nor button, so `clicks.js` reads its
//   gesture — a tap clicks, a still press right-clicks, a move drives the
//   cursor, and a second tap held drags.

/**
 * Reader of the touch gesture: does it click, right-click, drag, or only
 * drive the cursor? The rule lives in `clicks.js`, which applies nothing.
 */
const gestures = createGestures();

/** `setTimeout` of the long press, or `null`. */
let longPressTimer = null;

/** Forgets the long press. Every lift and every cancellation calls it. */
function cancelLongPress() {
  if (longPressTimer !== null) {
    clearTimeout(longPressTimer);
    longPressTimer = null;
  }
}

/**
 * Arms the long press for the gesture that lands at `t`.
 *
 * The instant handed to `expire` is the one this timer was armed FOR, and
 * not a reading of the clock. A timer that survived its gesture then carries
 * an instant that is too old, and `clicks.js` refuses it: without that, a
 * tap lifted at 80 ms would right-click the NEXT gesture 200 ms too early.
 */
function armLongPress(t) {
  cancelLongPress();
  longPressTimer = setTimeout(() => {
    longPressTimer = null;
    applyIntents(gestures.expire(t + LONG_PRESS));
  }, LONG_PRESS);
}

/**
 * Carries out what the machine decided.
 *
 * A `click` is a press then a release, back to back: the portal has no
 * notion of a double click, so KDE receives the pairs and decides with the
 * interval of the user. The release of a click only leaves if its press did —
 * a press refused in the letterbox has closed nothing.
 */
function applyIntents(intents) {
  for (const intent of intents) {
    if (intent.do === "follow") {
      followPointer(intent.x, intent.y);
    } else if (intent.do === "vibrate") {
      // `?.()`: Safari carries no Vibration API at all, and a plain call
      // would raise a `TypeError` inside the handler — the right click would
      // never leave on those browsers.
      navigator.vibrate?.(intent.ms);
    } else if (intent.do === "click") {
      if (sendButton(intent.button, true, intent.x, intent.y)) {
        sendButton(intent.button, false, intent.x, intent.y);
      }
    } else {
      sendButton(intent.button, intent.do === "press", intent.x, intent.y);
    }
  }
}

/**
 * Point of the zone that drives the pointer, or `null`.
 *
 * The width of the band is no longer carried here: it comes from the
 * settings, and it is read again at every frame. Setting the slider of the
 * Settings pane while a finger is down at the edge therefore changes the
 * scroll at once.
 */
let screenPointer = null;

/** `requestAnimationFrame` identifier of the loop, or `null`. */
let frameId = null;
/** Timestamp of the previous frame, or `null` at the start of a cycle. */
let frameTime = null;
/** Last DESKTOP coordinates sent, so as not to repeat. */
let lastSent = null;
/** Consecutive frames where nothing could leave. */
let silentFrames = 0;
/**
 * Has the follow given up, for lack of network?
 *
 * As long as this flag holds, a pointer move does NOT restart the loop.
 * Without it, the giving up lasted one frame only: the next finger left
 * again, filled 120 frames once more, and rewrote a log line every two
 * seconds. The log only keeps thirty entries, and it is the only diagnosis we
 * have on the phone — it emptied itself exactly in the case where we want to
 * read it.
 */
let gaveUp = false;

/**
 * Beyond this send buffer, the network is behind: we skip the move. One
 * message is about 40 bytes, so that is already a hundred positions waiting,
 * all of them stale.
 */
const MAX_BUFFERED = 4096;

/**
 * Consecutive frames without a single move being able to leave, before giving
 * up.
 *
 * The send buffer can stay full for ever: a tunnel that drops leaves the
 * socket `OPEN`. Without this bound, the loop would paint at the frequency of
 * the screen, for nothing, on the battery of the phone. 120 frames are about
 * two seconds at 60 Hz, one single second at 120 Hz.
 *
 * The giving up then holds through `gaveUp`, until the network comes back:
 * the bound alone would serve nothing as long as the finger moves, since
 * every move would restart the loop.
 */
const MAX_SILENT_FRAMES = 120;

/** Rounded to the tenth of a pixel. Beyond that, the precision has no sense. */
function tenth(v) {
  return Math.round(v * 10) / 10;
}

/** Is the socket open? Closed, nothing will ever leave again. */
function socketOpen() {
  return ws !== null && ws.readyState === WebSocket.OPEN;
}

/** Can a move leave NOW? */
function socketReady() {
  return socketOpen() && ws.bufferedAmount <= MAX_BUFFERED;
}

/**
 * Asks for a frame. The loop runs ONLY when there is something to do: an
 * active pointer, or an edge scroll in progress.
 */
function requestFrame() {
  // `gaveUp` is here, and not only in `followPointer`: the wheel and the
  // window `resize` also call this function. Without this term, one wheel
  // notch restarted 120 frames for nothing and wrote one more log line — the
  // giving up only held against the pointer moves. Only `followPointer`
  // lifts the flag, and only when the socket accepts again.
  if (frameId !== null || screenPointer === null || !mouseMode
      || gaveUp) {
    return;
  }
  frameTime = null;
  frameId = requestAnimationFrame(frame);
}

/** Cuts the follow: pointer gone, mode off, or window lost. */
function stopPointer() {
  screenPointer = null;
  lastSent = null;
  silentFrames = 0;
  if (frameId !== null) {
    cancelAnimationFrame(frameId);
    frameId = null;
  }
}

/**
 * One frame: edge scroll, then sending of the position.
 *
 * The order matters. The scroll moves the IMAGE, so the desktop point under
 * the pointer changes while the pointer, itself, has not moved. That is
 * exactly what we want at the edge: the finger stays stuck, and the pointer
 * of the PC keeps advancing.
 */
function frame(timestamp) {
  frameId = null;
  if (screenPointer === null || view === null || !mouseMode) return;

  // First frame of the cycle: no elapsed time, therefore no scroll. The
  // sentinel is `null`, not 0: a timestamp can be 0.
  const dt = frameTime === null ? 0 : (timestamp - frameTime) / 1000;
  frameTime = timestamp;

  const { dx, dy, atEdge } = edgeScroll({
    x: screenPointer.x, y: screenPointer.y,
    zoneWidth: zoneRect.width, zoneHeight: zoneRect.height,
    band: settings.value("edge"), dt,
    zonesPerSecond: settings.value("speed"),
  });
  // Nothing can leave: the image DOES NOT SCROLL. Without this freeze, it
  // would slide during the whole congestion while no position leaves, and the
  // pointer of the PC would catch up in one single jump when the buffer
  // empties. The design wants the opposite: the pointer FOLLOWS the scroll.
  // As long as we cannot say where it goes, we do not move the image.
  //
  // The case of the CLOSED socket counts as much as the one of the full
  // buffer: nothing will ever leave again, so the image must no longer slide
  // at all.
  const ready = socketReady();
  let moved = false;
  if (ready && (dx !== 0 || dy !== 0)) {
    // `View.panBy` clamps: at the edge of the desktop, or at 1×, nothing
    // happens. The transformation says whether something really moved.
    const before = view.transformCss();
    view.panBy(dx, dy);
    moved = view.transformCss() !== before;
    if (moved) apply();
  }

  const retry = sendPointer();
  // Count the frames where the socket was NOT ready, not only those where
  // something was left to send. A congested frame that freezes the scroll
  // leaves the position unchanged, so `retry` is false while nothing left.
  silentFrames = ready ? 0 : silentFrames + 1;
  if (silentFrames >= MAX_SILENT_FRAMES) {
    log.add("network silent, pointer follow abandoned");
    stopPointer();
    gaveUp = true;
    return;
  }

  // Four reasons to ask for one more frame. One single one is enough.
  //
  // - `retry`: a position is waiting for the buffer to empty. Without this
  //   term, a finger that stops moving while the buffer empties would see its
  //   FINAL position lost: `lastSent` does not hold it, and nothing would
  //   send it again;
  // - `dt <= 0`: first frame of the cycle. The elapsed time is zero, so the
  //   move is zero too. Stopping there would mean never starting;
  // - `moved`: the scroll advances for real. `atEdge` alone would not be
  //   enough: the loop would run endlessly against the edge of the desktop,
  //   or at 1× where there is nothing to discover;
  // - `!ready`: the scroll is FROZEN by the network. Without this term, one
  //   single congested frame would stop the loop for good — the position does
  //   not change, so `retry` is false — and the scroll would never resume,
  //   whereas the design wants it continuous as long as the pointer stays in
  //   the band.
  //
  // `socketOpen()` commands the last three: a closed socket maintains
  // nothing.
  if (retry
      || (socketOpen() && atEdge && (dt <= 0 || moved || !ready))) {
    frameId = requestAnimationFrame(frame);
  }
}

/**
 * Sends the position, if it has changed and if the socket keeps up.
 *
 * @returns {boolean} `true` if a position is left to send later.
 */
function sendPointer() {
  const p = view.screenToDesktop(screenPointer.x, screenPointer.y);
  const x = tenth(p.x);
  const y = tenth(p.y);
  if (lastSent !== null && lastSent.x === x && lastSent.y === y) {
    return false;
  }
  // Dead socket: nothing to retry, and above all not in a loop.
  if (!socketOpen()) return false;
  // Network behind: a hundred stale positions are already waiting. We do not
  // write it now, but we keep the loop alive to try it again as soon as the
  // buffer empties.
  if (ws.bufferedAmount > MAX_BUFFERED) return true;
  lastSent = { x, y };
  ws.send(JSON.stringify({ type: "pointer", x, y }));
  return false;
}

// --- The buttons towards the PC --------------------------------------------
//
// The worst defect of this feature is a button left DOWN on the PC: the
// desktop becomes a selection tool, in front of nobody. Four guards hold
// against it, and two of them live here — the release that never goes
// through the congestion guard, and the hooks that release on every way out
// of the page. The two others are in `inject.py`.

/** `event.button` of a `pointerdown` → name on the wire. */
const MOUSE_BUTTONS = { 0: "left", 1: "middle", 2: "right" };

/**
 * `event.buttons` mask of each name.
 *
 * That mask says which buttons are down NOW. It is what tells us that a
 * button was released OUTSIDE the window, where no `pointerup` ever reaches
 * the page.
 */
const BUTTON_MASK = { left: 1, right: 2, middle: 4 };

/** Buttons this page believes it has closed with the MOUSE. */
const mouseHeld = new Set();

/** Last point of the mouse in the zone, to release a button where it is. */
let lastMouse = { x: 0, y: 0 };

/**
 * Is that desktop point inside the image?
 *
 * `screenToDesktop` is not clamped on purpose (`zoom.js`): a tap in the
 * letterbox falls outside the image, and that is the useful information. At
 * zoom 1 in portrait, those black bands are three quarters of the screen, and
 * `inject.py` clamps to the border of the desktop — where the panel of Plasma
 * and the armed corner live.
 */
function insideImage(p) {
  return view !== null
    && p.x >= 0 && p.y >= 0
    && p.x <= view.desktopWidth - 1 && p.y <= view.desktopHeight - 1;
}

/**
 * Sends a button, at a point of the ZONE.
 *
 * **A press is refused outside the image, a release never.** A drag that
 * starts on the image and ends in a black band is the ordinary case at zoom
 * 1: refusing its release would leave the button down, and no other hook
 * would fire — the lift IS the release event, and the socket stays open.
 *
 * **No congestion guard here**, unlike `sendPointer`: `ws.bufferedAmount`
 * above `MAX_BUFFERED` drops a position, which the next one replaces, but a
 * dropped release leaves the button down for good on a socket that stays
 * `OPEN`, so the server never learns of it. `ws.send` queues whatever the
 * buffer holds. Nothing is disordered by the skip: every button carries its
 * own position, so the positions that were skipped no longer matter.
 */
function sendButton(button, press, x, y) {
  if (view === null || !socketOpen()) return false;
  const p = view.screenToDesktop(x, y);
  if (press && !insideImage(p)) return false;
  ws.send(JSON.stringify({ type: "button", button, press,
                           x: tenth(p.x), y: tenth(p.y) }));
  return true;
}

/**
 * Opens EVERY button this page believes it has closed, finger and mouse.
 *
 * The two sides are held apart: the buttons of the mouse live in
 * `mouseHeld`, and the left button of a drag lives inside the gesture
 * machine, which only `stopFinger` opens. A way out of the page that called
 * one and not the other would leave the other half down — and on a phone
 * `mouseHeld` is ALWAYS empty, so releasing it alone releases nothing at
 * all.
 */
function releaseEverything() {
  stopFinger();
  releaseMouseButtons();
  // The keyboard holds nothing on the PC, so this only puts out the lights
  // of the modifiers and hides the keypad (24.9).
  panel.forgetKeyboard();
  // **The glide is cancelled, whatever its target.** A comfort for the
  // image, a necessity for the scroll: a glide does not die when the frames
  // stop, it RESUMES (20.3), so a three-finger flick followed by a locked
  // screen would send the rest of its travel to the PC minutes later.
  stopGlide();
  applyScroll(scroller.cancel());
  clearScroll();
}

/** Opens every button this page believes it has closed with the mouse. */
function releaseMouseButtons() {
  for (const name of mouseHeld) {
    sendButton(name, false, lastMouse.x, lastMouse.y);
  }
  mouseHeld.clear();
}

/**
 * Releases what `event.buttons` says is no longer down.
 *
 * Without a pointer capture — which `app.js` refuses, because it would keep
 * the `pointermove` coming outside the window and kill the `pointerleave`
 * that stops the follow — a button released outside the window delivers no
 * `pointerup` at all. The first move that comes back tells us.
 */
function sweepMouseButtons(mask) {
  if (!Number.isFinite(mask)) return;
  for (const name of [...mouseHeld]) {
    if ((mask & BUTTON_MASK[name]) === 0) {
      mouseHeld.delete(name);
      sendButton(name, false, lastMouse.x, lastMouse.y);
    }
  }
}

/** Places the pointer that drives the cursor, and restarts the loop. */
function followPointer(x, y) {
  // The pointer of the PC takes the lead: the image must no longer slide
  // under it. A glide can only come from a two-finger pan in mouse mode.
  stopGlide();
  screenPointer = { x, y };
  if (gaveUp) {
    // Still silent: we restart nothing. Moving the finger must not switch
    // back on a loop that can send nothing.
    if (!socketReady()) return;
    gaveUp = false;
    log.add("network back, pointer follow resumed");
  }
  requestFrame();
}

// --- Inertia of the touch pan ----------------------------------------------
//
// The flick: the finger throws the image, and the image goes on alone. The
// rule lives in `momentum.js`; here we only feed it and paint the result.
//
// **Touch only.** The mouse keeps the image as long as the button is
// pressed, and releases it where it wants. Nothing asks for inertia there, so
// no pointer handler feeds the tracker.

/** Velocity memory of the pan in progress. */
const fling = createFlingTracker();

/**
 * Travel of the image ASKED by the fingers since the load, in screen px.
 *
 * The travel, and not the position of the finger. Lifting one finger of a
 * pinch moves the reference point of the gesture by several hundred pixels
 * without moving the image by one: a tracker fed with the finger would read
 * that jump as a flick. This counter only grows with what the gesture really
 * asked of `View.panBy`.
 */
let panTravel = { x: 0, y: 0 };

/** Velocity of the glide in progress, in px/s, or `null`. */
let glide = null;
/**
 * What the glide moves: `"image"` or `"scroll"`.
 *
 * The loop is shared, the stop condition is not. For the image it gives up
 * when `view.tx`/`view.ty` stop moving — the edge of the desktop, or zoom 1.
 * For the scroll nothing can replace that test: the page receives no answer
 * from the remote application, so it cannot know that a list has reached its
 * end. There, the floor of the velocity is the only stop.
 */
let glideTarget = "image";
/** Point the scroll glide sends at, its own copy. `null` for the image. */
let glidePoint = null;
/** `requestAnimationFrame` identifier of the glide, or `null`. */
let glideId = null;
/** Timestamp of the previous frame of the glide, or `null` at the start. */
let glideTime = null;

/**
 * Instant of an event, in seconds.
 *
 * `event.timeStamp` and not a reading of the clock: the instant is the one of
 * the EVENT, not the one where the handler runs. The browser coalesces the
 * moves, and the two can differ by a whole frame.
 *
 * Only the DIFFERENCE between two of these instants is ever used, so the
 * origin of that clock does not matter. A browser that gives no timestamp
 * gets no inertia — `createFlingTracker` refuses a sample that is not a
 * number — and its pan keeps working.
 */
function eventTime(event) {
  return event.timeStamp / 1000;
}

// --- The wheel towards the PC ---------------------------------------------
//
// Three fingers, or the wheel of the client. `scroll.js` holds the gesture
// and the amount in the space of the page; `inject.py` holds the unit of the
// portal and its two signs.

/** Reader of the three-finger gesture. */
const scroller = createScroll();

/** Velocity memory of the scroll, in SCREEN pixels — see 22.6. */
const scrollFling = createFlingTracker();

/** Travel of the content asked since the load, in screen px. */
let scrollTravel = { x: 0, y: 0 };

/**
 * Travel that the congestion guard refused, waiting for the next frame.
 *
 * A delta does not heal itself, unlike a position: the next message carries
 * the next travel, not the sum. What the PAGE refused it knows about, so it
 * repairs it.
 */
let pendingScroll = { dx: 0, dy: 0 };

/**
 * Forgets everything the scroll accumulated.
 *
 * `scrollPoint` goes with the rest, and it is the ONLY signal that says
 * whether the scroll may send: it is set when the cursor was really placed,
 * and it stays `null` when the landing fell in the letterbox. A second flag
 * for "refused" would say the same thing twice, and the day the two
 * disagreed one of them would be wrong.
 */
function clearScroll() {
  scrollFling.clear();
  pendingScroll = { dx: 0, dy: 0 };
  scrollPoint = null;
}

/**
 * Sends a travel of the content, at a point of the ZONE.
 *
 * The position travels on every message and costs nothing to repeat: the
 * cursor does not move for the whole gesture (22.3).
 *
 * **The congestion guard applies, and what it refuses is kept.** Above
 * `MAX_BUFFERED` a position can be dropped, because the next one replaces
 * it; a travel cannot, so it waits. The accumulator is bounded to one
 * screenful of content — the same bound the server applies to a single
 * message — so a congested drag of several seconds cannot dump more than
 * that in one frame.
 */
function sendScroll(dx, dy, x, y) {
  const total = { dx: dx + pendingScroll.dx, dy: dy + pendingScroll.dy };
  if (view === null || !socketOpen()) {
    pendingScroll = { dx: 0, dy: 0 };
    return;
  }
  if (ws.bufferedAmount > MAX_BUFFERED) {
    pendingScroll = {
      dx: clampTravel(total.dx, view.desktopWidth),
      dy: clampTravel(total.dy, view.desktopHeight),
    };
    return;
  }
  pendingScroll = { dx: 0, dy: 0 };
  if (total.dx === 0 && total.dy === 0) return;
  const p = view.screenToDesktop(x, y);
  ws.send(JSON.stringify({ type: "scroll", dx: tenth(total.dx),
                           dy: tenth(total.dy),
                           x: tenth(p.x), y: tenth(p.y) }));
}

/** Bounds a waiting travel to one screenful, keeping its sign. */
function clampTravel(value, size) {
  const limit = Number.isFinite(size) && size > 0 ? size : 0;
  if (limit === 0) return 0;
  return Math.min(limit, Math.max(-limit, value));
}

/** Carries out what the three-finger machine decided. */
function applyScroll(intents) {
  for (const intent of intents) {
    if (intent.do === "place") {
      // No scroll outside the image: the clamp of the server would send the
      // point onto the border of the desktop, where the panel of Plasma
      // changes the virtual desktop, the volume or the brightness (22.3).
      const point = view === null ? null : view.screenToDesktop(intent.x,
                                                                intent.y);
      // The gesture stays OWNED even when it is refused — otherwise the
      // pinch would take it over in the middle — and `scrollPoint` left at
      // `null` is what keeps it silent.
      if (point === null || !insideImage(point)) continue;
      scrollPoint = { x: intent.x, y: intent.y };
    } else if (intent.do === "scroll") {
      if (scrollPoint === null) continue;
      scrollTravel = { x: scrollTravel.x + intent.dx,
                       y: scrollTravel.y + intent.dy };
      scrollFling.push(lastTouchTime, scrollTravel.x, scrollTravel.y);
      scrollBy(intent.dx, intent.dy, scrollPoint);
    } else if (intent.do === "flick") {
      startScrollGlide(intent.vx, intent.vy);
    } else if (intent.do === "stop") {
      stopGlide();
    }
  }
}

/**
 * Converts a travel of the SCREEN and sends it.
 *
 * One single place where the zoom and the speed are read, used by the
 * gesture and by the glide alike: two copies would let one of them drift
 * from the other, and the drift would be invisible.
 */
function scrollBy(dx, dy, at) {
  if (view === null || at === null) return;
  const travel = travelFromScreen({
    dx, dy, factor: view.factor(), speed: settings.value("scrollSpeed"),
  });
  sendScroll(travel.dx, travel.dy, at.x, at.y);
}

/** Point of the zone the scroll was placed at, or `null`. */
let scrollPoint = null;

/** Instant of the last touch event, in seconds. Dates the flick samples. */
let lastTouchTime = 0;

/** Stops the glide. The image stays where it is. */
function stopGlide() {
  glide = null;
  glidePoint = null;
  glideTime = null;
  if (glideId !== null) {
    cancelAnimationFrame(glideId);
    glideId = null;
  }
}

/** Notes a move asked by the fingers, for the velocity of the flick. */
function trackPan(event, dx, dy) {
  panTravel = { x: panTravel.x + dx, y: panTravel.y + dy };
  fling.push(eventTime(event), panTravel.x, panTravel.y);
}

/**
 * Last finger lifted: the image goes on alone, if the gesture threw it.
 *
 * The tracker is emptied in every case, glide or not: the samples of this
 * gesture must not serve the next one.
 */
function startGlide(event) {
  const { vx, vy } = fling.velocity(eventTime(event));
  fling.clear();
  // Stop what runs before arming: the scroll arms its flick at the FIRST
  // change of the count, so a glide can be running with no `touchstart` in
  // between to stop it. Two loops would decay the same state, and
  // `stopGlide` would cancel one identifier out of two.
  stopGlide();
  // A glide without a view has nothing to move, and the slider at 0 is the
  // off position of the inertia.
  if (view === null || settings.value("inertia") <= 0) return;
  if (vx === 0 && vy === 0) return;
  glide = { vx, vy };
  glideTarget = "image";
  glideTime = null;
  glideId = requestAnimationFrame(glideFrame);
}

/**
 * The scroll goes on alone, after a flick of three fingers.
 *
 * **The glide takes its own copy of the point.** The gesture is over, so
 * `scrollPoint` is cleared with the rest of its state — and a glide that
 * read it would then send nothing at all, silently, which is exactly what
 * happened here until it was measured. The position is part of the glide,
 * like the velocity.
 */
function startScrollGlide(vx, vy) {
  const at = scrollPoint;
  stopGlide();
  if (view === null || at === null) return;
  if (settings.value("scrollInertia") <= 0) return;
  if (vx === 0 && vy === 0) return;
  glide = { vx, vy };
  glidePoint = { x: at.x, y: at.y };
  glideTarget = "scroll";
  glideTime = null;
  glideId = requestAnimationFrame(glideFrame);
}

/** One frame of glide: the image slides, and the velocity decays. */
function glideFrame(timestamp) {
  glideId = null;
  if (glide === null || view === null) return;
  // First frame of the cycle: no elapsed time, therefore no move. The
  // sentinel is `null`, not 0: a timestamp can be 0.
  const dt = glideTime === null ? 0 : (timestamp - glideTime) / 1000;
  glideTime = timestamp;

  // The inertia is read at every frame, like the speed of the edge scroll:
  // moving the slider of the Settings pane during a glide changes it at once,
  // and bringing it to 0 stops it. Each target reads its own.
  const scrolling = glideTarget === "scroll";
  const step = glideStep({
    vx: glide.vx, vy: glide.vy, dt,
    timeConstant: settings.value(scrolling ? "scrollInertia" : "inertia"),
  });
  glide = { vx: step.vx, vy: step.vy };

  if (scrolling) {
    if (step.dx !== 0 || step.dy !== 0) {
      scrollBy(step.dx, step.dy, glidePoint);
    }
    // The floor of the velocity is the only stop here: nothing tells the
    // page that the remote list has reached its end.
    if (!step.moving) {
      stopGlide();
      return;
    }
    glideId = requestAnimationFrame(glideFrame);
    return;
  }

  // `View.panBy` clamps. The positions are compared as NUMBERS, and not
  // through `transformCss()`: that string rounds to the thousandth of a
  // pixel, and a slow glide would look motionless.
  const beforeX = view.tx;
  const beforeY = view.ty;
  view.panBy(step.dx, step.dy);
  const moved = view.tx !== beforeX || view.ty !== beforeY;
  if (moved) apply();

  // Two reasons to stop: the velocity has fallen under the floor, or the
  // image no longer moves — edge of the desktop reached, or zoom back to 1×.
  // `dt > 0` guards the second one: the first frame of the cycle moves
  // nothing by construction, and reading it would stop the glide before it
  // had started.
  if (!step.moving || (dt > 0 && !moved)) {
    stopGlide();
    return;
  }
  glideId = requestAnimationFrame(glideFrame);
}

/**
 * Rectangle of the zone, remembered.
 *
 * `getBoundingClientRect()` forces the browser to recompute the layout.
 * Reading it for each finger of each `touchmove` would do it hundreds of
 * times per second during a pinch. It only changes on `resize`, and at the
 * construction of the view.
 */
let zoneRect = { left: 0, top: 0, width: 1, height: 1 };

function measureZone() {
  const rect = zone.getBoundingClientRect();
  zoneRect = { left: rect.left, top: rect.top,
               width: rect.width, height: rect.height };
  return { zoneWidth: zoneRect.width, zoneHeight: zoneRect.height };
}

/**
 * Builds the `View` from the real dimensions of the stream.
 *
 * Called on `loadedmetadata`, and on the `resize` event of the VIDEO: the
 * resolution of the desktop can change during a session. The current zoom is
 * then lost, deliberately — the old framing has no meaning any more.
 */
function createView(cause) {
  if (!video.videoWidth || !video.videoHeight) return;
  if (view !== null && view.desktopWidth === video.videoWidth
      && view.desktopHeight === video.videoHeight) {
    // The common case: `resize` fires, but the dimensions have not moved, so
    // the zoom is kept. Nothing to log.
    return;
  }
  // New dimensions: the framing of before has no meaning any more, and a
  // glide that came from it even less.
  stopGlide();
  // The video carries the native size of the desktop: `transformCss()` takes
  // care of it.
  video.style.width = video.videoWidth + "px";
  video.style.height = video.videoHeight + "px";
  const size = measureZone();
  view = new View({
    desktopWidth: video.videoWidth,
    desktopHeight: video.videoHeight,
    ...size,
  });
  // Rebuilding the view puts the zoom back to 1×: it is visible, one must be
  // able to explain it afterwards.
  log.add(`${cause} ${video.videoWidth}×${video.videoHeight}`
    + ` (zone ${num(size.zoneWidth)}×${num(size.zoneHeight)})`);
  video.classList.add("ready");
  apply();
}

video.addEventListener("loadedmetadata", () => createView("stream started"));
video.addEventListener("resize", () => createView("video resize"));

window.addEventListener("resize", () => {
  const size = measureZone();
  if (view === null) return;
  // The zone changes size, so the clamping bounds change too. The glide was
  // computed against the old ones.
  stopGlide();
  log.add(`window resize ${num(size.zoneWidth)}`
    + `×${num(size.zoneHeight)}`);
  view.resize(size);
  apply();
  // `screenPointer` is NOT recomputed, and it does not have to be: `#zone` is
  // `position: fixed; inset: 0`, so its top-left corner stays at (0, 0). Only
  // the SIZE changes. The remembered point therefore stays the real position
  // of the finger or of the mouse — and if it is no longer in a band, it is
  // because the edge has moved away from it, which is the right behaviour.
  requestFrame();
});

/** Point of an event or of a `Touch`, in coordinates of the zone. */
function zonePoint(point) {
  return { x: point.clientX - zoneRect.left, y: point.clientY - zoneRect.top };
}

zone.addEventListener("wheel", (event) => {
  // Without `preventDefault`, Ctrl+wheel would zoom the PAGE over the video.
  // FIRST, and before any early return: a rule that came back before this
  // line would re-open the very defect this call guards.
  event.preventDefault();
  if (view === null) return;
  // The wheel reframes, or it scrolls: either way the glide of before no
  // longer goes anywhere useful.
  stopGlide();
  if (mouseMode) {
    // A trackpad pinch arrives as a wheel carrying `ctrlKey`. Scrolling the
    // remote desktop on a pinch is not what anybody asked for.
    if (event.ctrlKey) return;
    const pixels = PIXELS_PER_DELTA[event.deltaMode] ?? 1;
    // Each axis on its own: an axis the browser does not give is zero, not a
    // poison. Read together, one missing `deltaX` would refuse the whole
    // travel and the vertical wheel would do nothing at all.
    const travel = travelFromWheel({
      deltaX: Number.isFinite(event.deltaX) ? event.deltaX * pixels : 0,
      deltaY: Number.isFinite(event.deltaY) ? event.deltaY * pixels : 0,
      factor: view.factor(), speed: settings.value("scrollSpeed"),
    });
    const at = zonePoint(event);
    const point = view.screenToDesktop(at.x, at.y);
    // Same rule as the fingers: nothing is scrolled outside the image.
    if (insideImage(point)) sendScroll(travel.dx, travel.dy, at.x, at.y);
    return;
  }
  const step = event.deltaY * (PIXELS_PER_DELTA[event.deltaMode] ?? 1);
  const factor = Math.min(MAX_WHEEL_FACTOR,
    Math.max(1 / MAX_WHEEL_FACTOR, Math.exp(-step * WHEEL_SENSITIVITY)));
  const p = zonePoint(event);
  view.zoomBy(factor, p.x, p.y);
  apply();
  // **No `requestFrame()` here any more.** It used to restart the edge
  // scroll, because zooming reopens some desktop to discover under a pointer
  // that has not moved. That call is now unreachable: this branch only runs
  // when the mouse mode is OFF — in mouse mode the wheel scrolls the PC —
  // and `requestFrame` refuses without the mode. The pinch reaches the zoom
  // in mouse mode, and it stops the pointer follow on its way (two fingers),
  // so it has nothing to restart either.
}, { passive: false });

// --- Touch gestures: Touch Events, not Pointer Events ----------------------
//
// **Measured on 2026-09-11, Firefox Android.** During a pinch, the log
// counted `moves id=0: 76` against `moves id=1: 5`: Firefox delivers almost
// no `pointermove` for the SECOND finger. Its remembered position therefore
// stays stale, the zoom follows one single finger, then one unique event
// catches up the whole gap at once. Chrome Android, for its part, is correct.
//
// The Touch Events do not have that defect by construction: each `touchmove`
// carries `touches`, the **complete and current** list of the fingers down.
// Both positions therefore always come from the SAME event, and none is
// stale. That is the reason for this choice, and it does not depend on any
// browser.

/**
 * Last point where a finger was seen, in the zone.
 *
 * It is what a lift is placed at: `touchend` carries the list of the fingers
 * that REMAIN, so the one that left is no longer in it. A drag therefore
 * releases its button where the finger really was.
 */
let lastTouch = { x: 0, y: 0 };

/**
 * Cuts the gesture: the button opens, the long press is forgotten, the
 * follow stops.
 *
 * `gestures.cancel()` FIRST: a drag that is cut must release its button, and
 * that is the only guard for the ways out that carry no lift at all — a lost
 * focus, a locked screen, the mode switched off.
 */
function stopFinger() {
  applyIntents(gestures.cancel());
  cancelLongPress();
  stopPointer();
}

/**
 * Reference of the touch gesture, read again at every event.
 * `x`, `y`: the single finger, or the middle of the two. `distance`: 0 with
 * one finger, the spread with two.
 */
let touchRef = null;
/** Has a jump already been logged for the gesture in progress? */
let jumpLogged = false;
/**
 * The touches that started ON the image.
 *
 * `event.touches` carries every contact of the SCREEN, not only those of the
 * video: a thumb resting on the icon bar counts as a second finger. Today
 * that makes a phantom pinch; with the clicks it would make the left click
 * do nothing at all, silently, as long as the thumb stays there.
 *
 * `Touch.target` is the element where the touch STARTED, so a finger that
 * slides over the bar keeps counting. `contains` and not an equality: a
 * finger on the video has the VIDEO as its target, not the zone.
 */
function zoneTouches(list) {
  const kept = [];
  for (const touch of list) {
    if (zone.contains(touch.target)) kept.push(touch);
  }
  return kept;
}

/** Point of a `Touch`, in coordinates of the zone. */
function measureTouch(touches) {
  if (touches.length === 1) {
    const p = zonePoint(touches[0]);
    return { count: 1, x: p.x, y: p.y, distance: 0 };
  }
  if (touches.length === 2) {
    const a = zonePoint(touches[0]);
    const b = zonePoint(touches[1]);
    return {
      count: 2,
      x: (a.x + b.x) / 2,
      y: (a.y + b.y) / 2,
      distance: Math.hypot(b.x - a.x, b.y - a.y),
    };
  }
  // No finger, or three and more: nothing to do until the return to two or
  // one.
  return null;
}

zone.addEventListener("touchstart", (event) => {
  // `passive: false` plus `preventDefault`: without that, Firefox Android
  // keeps the gesture for itself (scroll, zoom of the page).
  event.preventDefault();
  // The finger lands on a moving image: it catches it. That is the gesture
  // by which one stops a glide, and it must act here. Read BEFORE the stop:
  // the machine needs to know, to click nothing.
  const wasGliding = glide !== null;
  stopGlide();
  // The velocity memory belongs to the gesture that starts here, whatever
  // was measured before. Unconditional, and not only at the start of a
  // gesture: `blur` can end a drag without any `touchend`, and the samples of
  // that drag must not throw the tap that follows. The window of
  // `momentum.js` would drop them, but only after 100 ms.
  fling.clear();
  if (touchRef === null) jumpLogged = false;   // start of a gesture
  const fingers = zoneTouches(event.touches);
  touchRef = measureTouch(fingers);
  if (!mouseMode) return;
  lastTouchTime = eventTime(event);
  // The three-finger machine sees every landing: it owns the gesture from
  // the third finger, and a fourth one spends it.
  applyScroll(scroller.fingers(fingers.map(zonePoint)));
  if (fingers.length === 0) clearScroll();
  if (scroller.owns()) {
    cancelLongPress();
    stopPointer();
    return;
  }
  // The point of the finger that lands, and not the middle of the two: the
  // machine only reads it when there is one single finger.
  const point = fingers.length > 0
    ? zonePoint(fingers[0]) : lastTouch;
  lastTouch = point;
  applyIntents(gestures.down({
    t: event.timeStamp, x: point.x, y: point.y, fingers: fingers.length,
    // Was the image gliding? That gesture catches it, and clicks nothing.
    gliding: wasGliding,
  }));
  // One timer per landing, cancelled at the lift. The machine refuses the
  // ones that survive their gesture.
  if (fingers.length === 1) armLongPress(event.timeStamp);
  else cancelLongPress();
  // Anything but one finger: the pointer follow stops. The case that counts
  // is the SECOND finger down — that is the gesture by which one stops an
  // edge scroll, and it must act here, without waiting for a `touchmove`
  // that may never come.
  if (fingers.length !== 1) stopPointer();
}, { passive: false });

zone.addEventListener("touchmove", (event) => {
  event.preventDefault();
  if (view === null) return;

  const fingers = zoneTouches(event.touches);
  // The scroll owns the gesture: neither the pinch nor the pan nor the
  // pointer follow may take it back before the screen is empty.
  if (mouseMode && scroller.owns()) {
    lastTouchTime = eventTime(event);
    applyScroll(scroller.move(fingers.map(zonePoint)));
    touchRef = measureTouch(fingers);
    return;
  }
  const now = measureTouch(fingers);
  // The number of fingers has just changed (third finger down, or lifted):
  // we take the reference back, without applying anything. One more finger
  // must never translate into a jump.
  if (now === null || touchRef === null
      || now.count !== touchRef.count) {
    touchRef = now;
    return;
  }

  // Mouse mode, one single finger: the machine reads the gesture, and the
  // image no longer moves. The pan stays available with two fingers.
  if (mouseMode && now.count === 1) {
    lastTouch = { x: now.x, y: now.y };
    applyIntents(gestures.move({ t: event.timeStamp, x: now.x, y: now.y,
                                 fingers: fingers.length }));
    touchRef = now;
    return;
  }
  // Two fingers: this is a pinch, not a pointing. The pointer stops — the
  // machine already knows, the second `touchstart` told it.
  if (mouseMode) stopPointer();

  if (touchRef.distance > 0) {
    const factor = now.distance / touchRef.distance;
    // The only detector left. It watches ONLY the pinch: the wheel, "Fit", a
    // rotation of the phone and a change of resolution change the visual
    // factor for good reasons, and would fill the log with noise.
    if (!jumpLogged
        && (factor < PINCH_JUMP[0] || factor > PINCH_JUMP[1])) {
      jumpLogged = true;
      log.add(`JUMP pinch factor=${factor.toFixed(3)}`
        + ` d=${num(touchRef.distance)}→${num(now.distance)}`);
    }
    // Zoom around the OLD middle, then move of the middle. The order matters:
    // the zoom takes the old middle as the fixed point.
    view.zoomBy(factor, touchRef.x, touchRef.y);
  }
  // With one finger, `distance` is 0 and only this move applies: that is the
  // pan, without separate code.
  const dx = now.x - touchRef.x;
  const dy = now.y - touchRef.y;
  view.panBy(dx, dy);
  // The velocity of the flick is measured HERE, and nowhere else: the pan of
  // the fingers is the only gesture that carries inertia.
  trackPan(event, dx, dy);
  touchRef = now;
  apply();
}, { passive: false });

/**
 * End of a finger, or gesture cancelled by the system.
 *
 * The reference is taken back on what is LEFT, read in the same event.
 * Lifting one or the other of the two fingers therefore cannot make the pan
 * that follows jump: the position of the remaining finger has just been read
 * again.
 */
function endTouch(event) {
  event.preventDefault();
  const fingers = zoneTouches(event.touches);
  touchRef = measureTouch(fingers);
  if (mouseMode && scroller.owns()) {
    lastTouchTime = eventTime(event);
    if (event.type === "touchcancel") {
      // The system took the hand: the scroll ends and throws nothing.
      applyScroll(scroller.cancel());
    } else {
      // Only a LIFT throws a flick, and only from a scroll in progress.
      if (scroller.scrolling()) {
        applyScroll(scroller.lift(scrollFling.velocity(lastTouchTime)));
      }
      applyScroll(scroller.fingers(fingers.map(zonePoint)));
    }
    if (fingers.length === 0) {
      jumpLogged = false;
      clearScroll();
      // No glide of the IMAGE after a scroll: the tracker of the pan saw
      // nothing, and the one of the scroll has already thrown its flick.
      fling.clear();
    }
    return;
  }
  if (mouseMode) {
    cancelLongPress();
    // A cancellation is not a lift: the system took the finger back, so the
    // gesture decides nothing — but a drag still has to release its button.
    applyIntents(event.type === "touchcancel"
      ? gestures.cancel()
      : gestures.up({ t: event.timeStamp, x: lastTouch.x, y: lastTouch.y,
                      fingers: fingers.length }));
  }
  // Only the cancellation is logged: it says that the browser or the system
  // has taken the gesture back. A normal `touchend` teaches nothing.
  if (event.type === "touchcancel") {
    log.add(`touchcancel, ${event.touches.length} finger(s) left`);
  }
  // All the fingers gone: the next gesture can log its own jump, and the
  // pointer stops where it is.
  if (fingers.length === 0) {
    jumpLogged = false;
    stopPointer();
    // A cancelled gesture must not throw the image: the system took the
    // finger back, the user did not lift it.
    if (event.type === "touchcancel") fling.clear();
    else startGlide(event);
  } else if (touchRef !== null && touchRef.count === 1) {
    // Return to one single finger after a pinch: the machine has already
    // made it a candidate for the follow and for nothing else, so there is
    // nothing to re-arm here.
    lastTouch = { x: touchRef.x, y: touchRef.y };
  }
}

zone.addEventListener("touchend", endTouch, { passive: false });
zone.addEventListener("touchcancel", endTouch, { passive: false });

// --- Pointer gesture: mouse, and fallback without Touch Events -------------
//
// The touch is handled above. Chrome emits BOTH families of events for a
// finger: without this sharing, each gesture would be applied twice.
//
// But if the browser does NOT have the Touch Events, this sharing would leave
// a touch screen without any gesture. We then accept every pointer, one at a
// time only: the pan works, the pinch does not — that is better than nothing,
// and it concerns no current browser of 2026.
const TOUCH_AVAILABLE = "ontouchstart" in window;

/** Must the pointer that leads the gesture be set aside? */
function foreignPointer(event) {
  return event.pointerType !== "mouse" && TOUCH_AVAILABLE;
}

zone.addEventListener("pointerdown", (event) => {
  if (foreignPointer(event)) return;
  // The hand catches the image, mouse mode or not.
  stopGlide();
  // Mouse mode: the drag no longer moves the image. The move of the view goes
  // through the edges. `preventDefault` stays necessary, otherwise the
  // browser starts its own drag and drop of the video.
  if (mouseMode) {
    event.preventDefault();
    // Fallback without Touch Events: this pointer IS a finger, and it goes
    // through the same machine — so it clicks, right-clicks and drags like
    // the Touch Events do.
    if (event.pointerType !== "mouse") {
      const point = zonePoint(event);
      lastTouch = point;
      applyIntents(gestures.down({ t: event.timeStamp, x: point.x,
                                   y: point.y, fingers: 1,
                                   gliding: glide !== null }));
      stopGlide();
      armLongPress(event.timeStamp);
      return;
    }
    // A mouse: the button closes on the PC. The hover has already placed the
    // cursor, but the message carries its position all the same — a motion
    // can be dropped by the rate cap, and the click would then land on the
    // widget of before.
    const name = MOUSE_BUTTONS[event.button];
    if (name === undefined) return;
    lastMouse = zonePoint(event);
    if (sendButton(name, true, lastMouse.x, lastMouse.y)) {
      mouseHeld.add(name);
    }
    return;
  }
  // A gesture is already in progress: a second pointer does not add itself to
  // it. Without the Touch Events, two fingers therefore do nothing more than
  // one single one.
  if (panPointer !== null) return;
  panPointerId = event.pointerId;
  // The capture keeps the `pointermove` on the zone even if the mouse leaves
  // it.
  try {
    zone.setPointerCapture(event.pointerId);
  } catch (err) {
    console.warn("[deskrtc] pointer capture refused", err);
  }
  panPointer = zonePoint(event);
  // Prevents the drag and drop of the image.
  event.preventDefault();
});

zone.addEventListener("pointermove", (event) => {
  if (mouseMode) {
    if (foreignPointer(event)) return;
    const p = zonePoint(event);
    // A pointer that is not a mouse passes here only when the browser does
    // not have the Touch Events. It is a finger: same machine, same rules.
    if (event.pointerType !== "mouse") {
      lastTouch = p;
      applyIntents(gestures.move({ t: event.timeStamp, x: p.x, y: p.y,
                                   fingers: 1 }));
      return;
    }
    lastMouse = p;
    // The mask FIRST: a button released outside the window is only visible
    // here, and the release must leave before the follow sends a position
    // that belongs to after it.
    sweepMouseButtons(event.buttons);
    followPointer(p.x, p.y);
    return;
  }
  if (panPointer === null || event.pointerId !== panPointerId) return;
  const after = zonePoint(event);
  const before = panPointer;
  panPointer = after;
  if (view === null) return;
  view.panBy(after.x - before.x, after.y - before.y);
  apply();
});

function endPan(event) {
  // Same filter as `pointerdown` and `pointermove`. Without it, Chrome
  // Android called `stopFinger()` once on the `pointerup` and once on the
  // `touchend`. Without consequence today — the function is idempotent — but
  // the asymmetry would become a trap the day it does something else.
  if (foreignPointer(event)) return;
  // Fallback without Touch Events: the finger lifts, so the gesture ends.
  if (mouseMode) {
    if (event.pointerType !== "mouse") {
      cancelLongPress();
      applyIntents(event.type === "pointercancel"
        ? gestures.cancel()
        : gestures.up({ t: event.timeStamp, x: lastTouch.x, y: lastTouch.y,
                        fingers: 0 }));
      stopPointer();
    }
    return;
  }
  if (panPointer === null || event.pointerId !== panPointerId) return;
  panPointer = null;
  panPointerId = null;
  // As for the touch: only the cancellation teaches something.
  if (event.type === "pointercancel") log.add("pointercancel pointer");
}

zone.addEventListener("pointerup", endPan);
zone.addEventListener("pointercancel", endPan);

// The release of a mouse button is listened to on `window`, in the CAPTURE
// phase, and nowhere else. Two reasons, and both are needed:
//
// - `#zone` is `position: fixed; inset: 0`, so leaving it means passing over
//   `#bar` or `#panel` — and `panel.js` stops the propagation of `pointerup`
//   on both. A listener of the bubble phase would never see that release,
//   and the PC would keep the button down;
// - the capture phase runs BEFORE the target, so nothing inside the page can
//   hide the release from it.
for (const name of ["pointerup", "pointercancel"]) {
  window.addEventListener(name, (event) => {
    if (event.pointerType !== "mouse") return;
    const button = MOUSE_BUTTONS[event.button];
    // **`pointercancel` carries no button.** The specification gives
    // `button = -1` when no button changed, and a cancellation does not
    // inherit the mask of the event before it. Reading the name would find
    // nothing, and this listener — half of the guard of 21.3 — would be
    // inert.
    //
    // The pointer stream is being abandoned: a mouse unplugged, its
    // Bluetooth link lost, a modal dialog of the browser. Nothing more will
    // come from it, and `pointerleave` deliberately releases nothing. So
    // everything that is held must open here.
    if (button === undefined) {
      releaseMouseButtons();
      return;
    }
    if (!mouseHeld.has(button)) return;
    mouseHeld.delete(button);
    sendButton(button, false, lastMouse.x, lastMouse.y);
  }, true);
}

// Without this, a right click opens the context menu of the BROWSER over the
// video. Always refused on the zone, mouse mode or not: the video is a remote
// desktop, and a menu of the browser over it has never been wanted.
zone.addEventListener("contextmenu", (event) => event.preventDefault());
// The middle click of some browsers starts an autoscroll, and opens a link in
// a new tab. `preventDefault` on `pointerdown` covers the first one, this
// covers the second.
zone.addEventListener("auxclick", (event) => {
  if (mouseMode) event.preventDefault();
});

// The mouse leaves the zone: it goes onto the icon bar, onto the panel, or
// outside the window. The pointer of the PC stops where it is.
// `blur` covers the change of application, where no `pointerleave` comes.
// `stopFinger`, not `stopPointer`: it is the one that releases a drag. A
// notification that takes the focus leaves in `blur` without `touchcancel`,
// and the button would stay down on the desktop.
//
// `pointerleave` carries the SAME filter as the other pointer handlers, and
// it does NOT release a mouse button that is held: to drag an object towards
// a part of the desktop that is not visible, the pointer must be parked in
// the band at the edge of the zone, and one pixel further would drop the
// object at the edge of the desktop.
zone.addEventListener("pointerleave", (event) => {
  if (foreignPointer(event)) return;
  stopFinger();
});
window.addEventListener("blur", () => {
  releaseEverything();
  // Coming back to a page where the image still slides would be a surprise.
  stopGlide();
});

// The ways out that carry no `pointerup` and no `touchcancel` at all. The
// locked phone is the one that matters, and it is a FINGER that holds the
// button there: the page freezes mid-drag, and the desktop of the PC stays a
// selection tool until the session ends.
//
// `pagehide` and not `unload`: the latter is deprecated, and a mobile browser
// does not always fire it.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    releaseEverything();
    return;
  }
  // **Back in the foreground, and this is the half that matters** (27). The
  // timers of a background tab are throttled, and a phone that puts the page
  // aside freezes them outright: the retry armed before the trip may never
  // have fired. The counter goes back to zero too — the user is here, and
  // the wait he is served must not be the one the machine had reached alone.
  attempt = 0;
  connect("tab visible");
});
// The link came back. `connect` refuses if one is already open, so this costs
// nothing when the browser is only being optimistic.
window.addEventListener("online", () => {
  attempt = 0;
  connect("network back");
});
window.addEventListener("pagehide", releaseEverything);

// --- Signalling -------------------------------------------------------------

const WS_URL = (location.protocol === "https:" ? "wss://" : "ws://")
  + location.host + "/ws";

/**
 * Delays between two automatic attempts, in ms. The last one repeats (27).
 *
 * Short at first, because the common cause is a blink of the network and the
 * answer is one second away. Long afterwards, because the causes that last
 * are the ones a phone in a lift or a server that is restarting bring, and
 * hammering them helps nobody.
 */
const RETRY_DELAYS = [1000, 2000, 4000, 8000, 15000];

/** The current socket, or `null` before the first attempt. */
let ws = null;

// ICE candidates received before the remote description is set.
// The server sends the offer then empties its own queue of candidates right
// after (session.py): the order of arrival is not guaranteed on the browser
// side.
let pendingCandidates = [];

/**
 * Has ANY handshake succeeded since the page was loaded?
 *
 * An expired cookie makes the server answer 401: the browser does not expose
 * that code, it only gives an `onerror` then an `onclose` before any
 * `onopen`. A page that never opened a socket must therefore say so and
 * stop. One that opened one and lost it is in a different situation
 * entirely — the cookie was good, so what broke is the link (27).
 */
let everOpened = false;

/** Attempts since the last success. It chooses the delay. */
let attempt = 0;
/** The pending retry, or `null`. */
let retryTimer = null;

function clearRetry() {
  if (retryTimer === null) return;
  clearTimeout(retryTimer);
  retryTimer = null;
}

function failedBeforeOpen() {
  // **No network at all is not an expired session.** The browser will not
  // say which of the two it is, but it does say whether it has a link, and
  // that is enough to stop blaming the cookie for a lift.
  if (navigator.onLine === false) {
    showBanner("No network, waiting…");
    scheduleRetry();
    return;
  }
  // The page was indeed served, so the cookie was valid at load: a refusal
  // right after comes from its expiry, or from a restart of the server, which
  // draws a new signing secret.
  showBanner("Session expired, reload the page.", true);
}

/**
 * Arms the next attempt, unless one is already armed.
 *
 * A background tab has its timers throttled, and a phone freezes them
 * outright — which is why this is only half of the rule. The other half is
 * `visibilitychange`, and it is the half that matters on a phone.
 */
function scheduleRetry() {
  if (retryTimer !== null || finalMessage) return;
  const delay = RETRY_DELAYS[Math.min(attempt, RETRY_DELAYS.length - 1)];
  attempt += 1;
  log.add(`retry in ${delay} ms (attempt ${attempt})`);
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect("retry");
  }, delay);
}

/**
 * Throws the session away and builds a new one (27).
 *
 * **For what a retry alone cannot repair**: a media path that died while the
 * socket stayed up. `connect()` would refuse — it sees an open socket and
 * nothing to do — so the socket has to go first, and its `onclose` then does
 * the whole job: release what the page holds, say so, and arm the retry.
 */
function restart(cause) {
  if (finalMessage) return;
  log.add(`restart: ${cause}`);
  if (ws !== null && (ws.readyState === WebSocket.OPEN
                      || ws.readyState === WebSocket.CONNECTING)) {
    ws.close();
    return;
  }
  // The socket was already gone: nothing will call `onclose` for us.
  scheduleRetry();
}

/**
 * Opens a socket, unless one is open or opening.
 *
 * **The `View` is not touched**, and that is the whole point of 27: the zoom
 * and the framing belong to the page, not to the connection. `createView()`
 * keeps them when the new stream has the dimensions of the old one, which is
 * the nominal case — the desktop did not change size while the phone was in
 * a pocket.
 */
function connect(cause) {
  if (finalMessage) return;
  if (ws !== null && (ws.readyState === WebSocket.CONNECTING
                      || ws.readyState === WebSocket.OPEN)) return;
  clearRetry();
  pendingCandidates = [];
  // The old peer connection has nothing left to carry, and a stale one would
  // go on firing its state changes into the log.
  if (pc !== null) {
    try {
      pc.close();
    } catch (err) {
      console.warn("[deskrtc] peer connection not closed", err);
    }
    pc = null;
  }
  log.add(`ws connecting (${cause})`);
  ws = new WebSocket(WS_URL);
  ws.onopen = onSocketOpen;
  ws.onclose = onSocketClose;
  ws.onerror = onSocketError;
  ws.onmessage = onSocketMessage;
}

function onSocketOpen() {
  everOpened = true;
  clearRetry();
  // **`attempt` is NOT reset here** (27). A handshake that succeeds and a
  // video that then fails is a loop, and a loop whose delay goes back to one
  // second at every turn is a hammer. What counts as a success is the stream
  // arriving, and `ontrack` is where the counter goes back to zero.
  log.add("ws open");
  showBanner("Signalling open…");
  // The pane starts dead and only this wakes it: between the load and here
  // the socket is CONNECTING, which is neither open nor closed (24.7).
  panel.setLive(true);
}

function onSocketClose(event) {
  log.add(`ws closed (${event?.code ?? "?"},`
    + ` ${event?.reason || "no reason"})`);
  // `setLive(false)` forgets the armed modifiers on its way (24.7).
  panel.setLive(false);
  // Nothing is held on the PC any more — the session went with the socket —
  // but this page still believes it holds things.
  releaseEverything();
  if (finalMessage) return;
  if (!everOpened) return failedBeforeOpen();
  showBanner("Connection lost, reconnecting…");
  scheduleRetry();
}

function onSocketError() {
  log.add("ws error");
  if (finalMessage) return;
  if (!everOpened) return failedBeforeOpen();
  // A `close` always follows an `error`, and it is the one that retries.
  showBanner("Connection lost, reconnecting…");
}

/**
 * The four handlers are installed by `connect()`, at every attempt.
 *
 * This one is a `const`, so it is NOT hoisted: the first `connect()` is at
 * the bottom of this file, after the line below has run. Anything that calls
 * `connect()` earlier would install `undefined` and lose every message.
 */
const onSocketMessage = async (event) => {
  const message = JSON.parse(event.data);

  if (message.type === "clipboard") {
    // The answer to the only message this page sends about the clipboard
    // (28). `panel.js` owns the promise the write is waiting on.
    panel.pasted(message);
    return;
  }

  if (message.type === "quality") {
    // The profiles of the server and the one it applies. The panel builds the
    // Quality slider from them, and sends back the remembered choice.
    panel.quality(message);
    return;
  }

  if (message.type === "typed") {
    // The only answer to an input message, and the only thing that writes
    // `#keyboard-report` (24.9).
    panel.typed(message);
    return;
  }

  if (message.type === "error") {
    const texts = {
      "permission-denied": "Authorisation refused on the PC.",
      "portal-timeout": "The PC did not answer the authorisation request.",
      "stream-ended": "The screen sharing was stopped on the PC.",
      "no-stream": "The PC provided no screen.",
      "capture-failed": "The PC could not start the capture.",
      "pipeline-error": "The video stream of the PC was interrupted.",
      "portal-error": "The PC could not open the screen sharing.",
      "portal-unavailable": "No graphical session on the PC.",
      "connection-failed": "Video connection lost.",
      "internal-error": "Internal error of the server.",
      "replaced": "Another session has taken over.",
    };
    log.add(message.reason === "replaced"
      ? "session replaced by another client"
      : `server error: ${message.reason}`);
    // **One of them is worth another try** (27): the video path died, and
    // everything else — the cookie, the portal session of the PC, its saved
    // token — is still standing. Every other reason is the end: a refused
    // authorisation, a sharing stopped by hand, another client that took
    // over. Retrying those would ask the PC the same question for ever.
    showBanner(texts[message.reason] || ("Error: " + message.reason),
               message.reason !== "connection-failed");
    return;
  }

  if (message.type === "ice-servers") {
    const servers = message.servers || [];
    // The presence of a TURN relay decides the connection from a mobile
    // network: it is the first thing to check when nothing arrives.
    const relay = servers.some((s) => String(s.urls ?? "").includes("turn"));
    log.add(`ice-servers received (${servers.length} servers,`
      + ` relay: ${relay ? "yes" : "no"})`);
    // **Captured, and compared at every call.** A connection from before a
    // restart goes on firing its state changes for a while, and one of them
    // saying "failed" would restart the session that replaced it (27).
    const mine = new RTCPeerConnection({ iceServers: servers });
    pc = mine;
    const stale = () => pc !== mine;
    pc.onconnectionstatechange = () => {
      if (stale()) return;
      log.add(`connection: ${mine.connectionState}`);
      if (mine.connectionState === "failed") restart("connection failed");
    };
    pc.ontrack = (e) => {
      if (stale()) return;
      video.srcObject = e.streams[0];
      showBanner("");
      // **The real success is the stream**, not the handshake: this is what
      // the growing delay of 27 measures itself against.
      attempt = 0;
    };
    pc.onicecandidate = (e) => {
      if (stale()) return;
      // The socket can have gone between the candidate and here: a
      // reconnection closes it and this handler belongs to the connection
      // before it (27).
      if (e.candidate && socketOpen()) {
        ws.send(JSON.stringify({
          type: "ice",
          candidate: e.candidate.candidate,
          mline: e.candidate.sdpMLineIndex,
        }));
      }
    };
    pc.oniceconnectionstatechange = () => {
      if (stale()) return;
      log.add(`ICE: ${mine.iceConnectionState}`);
      // **Not the end, a restart** (27). This used to be a final message,
      // and a final message stops every attempt: a phone that came back from
      // another application found this line, and nothing ever moved again.
      // The media path is the one thing a new session rebuilds from nothing.
      //
      // `disconnected` is NOT here on purpose: a phone that changes network
      // passes through it and comes back by itself. The browser waits, then
      // says `failed`, and that is the one to act on.
      if (mine.iceConnectionState === "failed") restart("ICE failed");
    };
    showBanner("Waiting for the stream…");
    return;
  }

  if (message.type === "offer") {
    log.add("offer received");
    await pc.setRemoteDescription({ type: "offer", sdp: message.sdp });
    for (const candidate of pendingCandidates) {
      try {
        await pc.addIceCandidate(candidate);
      } catch (err) {
        console.warn("[deskrtc] candidate refused", err);
      }
    }
    pendingCandidates = [];
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    if (!socketOpen()) return;
    ws.send(JSON.stringify({ type: "answer", sdp: answer.sdp }));
    log.add("answer sent");
    return;
  }

  if (message.type === "ice") {
    const candidate = {
      candidate: message.candidate,
      sdpMLineIndex: message.mline,
    };
    // The remote description is not set yet: we put it aside,
    // `addIceCandidate` would fail otherwise.
    if (!pc.remoteDescription) {
      pendingCandidates.push(candidate);
      return;
    }
    try {
      await pc.addIceCandidate(candidate);
    } catch (err) {
      console.warn("[deskrtc] candidate refused", err);
    }
  }
};

// **The first attempt, and the last line of this file** (27): `connect()`
// installs `onSocketMessage`, which is a `const` defined just above and
// therefore not hoisted. Everything else is only listeners waiting.
connect("page load");
