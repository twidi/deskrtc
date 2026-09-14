// Tiny DOM for the Node tests. This is **not** a test file: `node --test`
// only takes `*.test.mjs`.
//
// There is neither a browser nor jsdom here. This module only places what
// `panel.js` and `app.js` call, and returns what is needed to drive the
// events and the timers. The goal is not to test a rendering: it is to test
// the rules that break in silence.

/**
 * An event as the browser builds it, with the fields the code reads.
 *
 * Shared by the elements and by `window`: a listener placed on `window` reads
 * the same fields as one placed on an element, and a harness that passed
 * nothing there would hide that.
 */
export function fakeEvent(name, fields = {}) {
  return {
    type: name, pointerId: 1, pointerType: "mouse", button: 0, buttons: 0,
    clientX: 0, clientY: 0, deltaX: 0, deltaY: 0, deltaMode: 0,
    timeStamp: 0,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {},
    defaultPrevented: false,
    ...fields,
  };
}

export class FakeElement {
  constructor(id) {
    this.id = id;
    this.hidden = false;
    this.style = {};
    this.attributes = {};
    this.children = [];
    /** `dataset` of the real DOM: `data-key` becomes `dataset.key`. */
    this.dataset = {};
    /** A `<button>` that is switched off. The real DOM defaults to false. */
    this.disabled = false;
    this._text = "";
    this.className = "";
    /** Value of an `<input>`. The real DOM always returns it as a string. */
    this._value = "";
    this.width = 0;
    this.height = 0;
    this.listeners = new Map();
    /** Identifiers passed to `setPointerCapture`. */
    this.captures = [];
    this.classes = new Set();
    this.classList = {
      add: (c) => this.classes.add(c),
      remove: (c) => this.classes.delete(c),
      toggle: (c, on) => (on ? this.classes.add(c) : this.classes.delete(c)),
      contains: (c) => this.classes.has(c),
    };
  }

  // The real DOM converts to a string whatever it is given. A number written
  // here must therefore come back out as a string, otherwise the test would
  // lie about the rendering.
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v); }

  // Like `textContent`: the real DOM converts to a string. A test that sets a
  // number must therefore read back a string, otherwise it would lie about
  // the rendering.
  get value() { return this._value; }
  set value(v) { this._value = String(v); }

  addEventListener(name, fn) {
    if (!this.listeners.has(name)) this.listeners.set(name, []);
    this.listeners.get(name).push(fn);
  }

  setAttribute(name, value) { this.attributes[name] = value; }
  /** Itself, or one of the elements appended to it. No tree deeper than one. */
  contains(node) { return node === this || this.children.includes(node); }
  append(...elements) { this.children.push(...elements); }
  appendChild(node) { this.children.push(node); return node; }
  replaceChildren(...elements) { this.children = elements; }
  /**
   * `focus()` and `blur()`, which the real DOM answers by moving
   * `document.activeElement`. That is what the tests read, so the harness
   * moves it too rather than counting calls.
   */
  focus() { globalThis.document.activeElement = this; }
  /** `select()` of a text area. The tests read `selected`. */
  select() { this.selected = true; }
  blur() {
    if (globalThis.document.activeElement === this) {
      globalThis.document.activeElement = null;
    }
  }

  setPointerCapture(id) { this.captures.push(id); }
  releasePointerCapture(id) {
    const i = this.captures.indexOf(id);
    if (i === -1) throw new Error("no capture for " + id);
    this.captures.splice(i, 1);
  }
  get offsetWidth() { return this.width; }
  get offsetHeight() { return this.height; }
  /**
   * Ordinate of the element, read back from its own style.
   *
   * The real DOM computes it from the layout; here the only thing that ever
   * sets a top is the code under test, so reading it back is the honest
   * answer. Without this getter it was `undefined`, `undefined - 8` was
   * `NaN`, and two tests of `panel.test.mjs` passed on `"NaNpx"` — they
   * asserted a difference, and `NaN` differs from everything.
   */
  get offsetTop() { return parseFloat(this.style.top) || 0; }

  getBoundingClientRect() {
    const x = parseFloat(this.style.left ?? "0");
    const y = parseFloat(this.style.top ?? "0");
    return { left: x, top: y, right: x + this.width, bottom: y + this.height,
             width: this.width, height: this.height };
  }

  /** Fires an event on this element alone: nothing bubbles up. */
  emit(name, fields = {}) {
    const event = fakeEvent(name, fields);
    for (const f of this.listeners.get(name) ?? []) f(event);
    return event;
  }
}

/**
 * Places `document`, `window`, `localStorage` and drivable timers.
 *
 * The original globals are captured **before** being replaced, otherwise
 * `restore()` would put the fake scenery back in place of the real one.
 */
export function installDom({ ids = [], position = null } = {}) {
  const old = {
    setInterval: globalThis.setInterval,
    clearInterval: globalThis.clearInterval,
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    document: globalThis.document,
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    matchMedia: globalThis.matchMedia,
    ClipboardItem: globalThis.ClipboardItem,
  };
  // `navigator` is an accessor without a setter on `globalThis`: an
  // assignment would throw, in an ES module (strict mode). It is
  // configurable.
  const navigatorDescriptor =
    Object.getOwnPropertyDescriptor(globalThis, "navigator");

  const elements = new Map();
  for (const id of ids) elements.set(id, new FakeElement(id));

  const storage = new Map();
  if (position !== null) storage.set("deskrtc.bar", JSON.stringify(position));

  const windowListeners = new Map();
  const documentListeners = new Map();
  // Recognised selectors: a small dictionary is enough. No CSS engine here.
  const selectors = new Map();
  /**
   * The root the page asks to go full screen (25).
   *
   * The harness plays the whole API, state and event: `requestFullscreen`
   * and `exitFullscreen` move `document.fullscreenElement` and then fire
   * `fullscreenchange`, which is the order a browser uses. A page that
   * painted its button on the CLICK rather than on the event would pass
   * here and fail on the first `Esc` — so `fake.leaveFullscreen()` exists
   * to fire the event without any click at all.
   */
  const root = new FakeElement("html");
  const fireFullscreen = () => {
    for (const f of documentListeners.get("fullscreenchange") ?? []) f();
  };
  root.requestFullscreen = () => {
    globalThis.document.fullscreenElement = root;
    fireFullscreen();
    return Promise.resolve();
  };

  globalThis.document = {
    activeElement: null,
    documentElement: root,
    fullscreenElement: null,
    exitFullscreen: () => {
      globalThis.document.fullscreenElement = null;
      fireFullscreen();
      return Promise.resolve();
    },
    getElementById: (id) => elements.get(id) ?? null,
    querySelector: (sel) => selectors.get(sel) ?? null,
    createElement: (name) => new FakeElement(name),
    visibilityState: "visible",
    addEventListener: (name, f) => {
      if (!documentListeners.has(name)) documentListeners.set(name, []);
      documentListeners.get(name).push(f);
    },
  };
  globalThis.localStorage = {
    getItem: (c) => (storage.has(c) ? storage.get(c) : null),
    setItem: (c, v) => storage.set(c, v),
    removeItem: (c) => storage.delete(c),
  };
  /** Last element passed to `getSelection().selectAllChildren`. */
  let selection = null;
  globalThis.window = {
    innerWidth: 1000,
    innerHeight: 800,
    // In a browser these are the same function. Here `window` is a stand-in
    // object, so it has to be given what the page reads on it.
    matchMedia: (query) => globalThis.matchMedia(query),
    addEventListener: (name, f) => {
      if (!windowListeners.has(name)) windowListeners.set(name, []);
      windowListeners.get(name).push(f);
    },
    getSelection: () => ({
      selectAllChildren: (element) => { selection = element; },
    }),
  };
  /**
   * `matchMedia`, for the theme that follows the system (26).
   *
   * One query is played, `(prefers-color-scheme: light)`, and the harness can
   * change its answer AND warn the listeners — which is the only way to test
   * a phone that turns dark at nightfall.
   */
  let prefersLight = false;
  const mediaListeners = [];
  globalThis.matchMedia = (query) => ({
    media: query,
    get matches() { return query.includes("light") && prefersLight; },
    addEventListener: (name, f) => {
      if (name === "change") mediaListeners.push(f);
    },
    removeEventListener: () => {},
  });

  /**
   * `ClipboardItem`, which Node does not have (28).
   *
   * The real one takes a value that may be a **promise** of a `Blob`, and
   * that is the whole reason `panel.js` uses it: the text is a round trip
   * away when the finger lifts. `getType()` is what a browser exposes, so
   * that is what the harness exposes too.
   */
  globalThis.ClipboardItem = class {
    constructor(items) {
      this._items = items;
      this.types = Object.keys(items);
    }
    async getType(type) { return this._items[type]; }
  };

  /** Durations passed to `navigator.vibrate`, in order. */
  const vibrations = [];
  Object.defineProperty(globalThis, "navigator", {
    value: {
      userAgent: "FakeBrowser/1.0",
      vibrate: (ms) => { vibrations.push(ms); return true; },
    },
    configurable: true, writable: true,
  });

  // Drivable timer: a real `setInterval` would make us wait one second.
  let callback = null;
  globalThis.setInterval = (f) => { callback = f; return 42; };
  globalThis.clearInterval = () => { callback = null; };
  // `setTimeout` is driven too: a real delay would hold the test process for
  // one second and a half. A MAP, and no longer a single slot: the long press
  // of the clicks and the "Copied" of the panel can be pending at the same
  // time, and the second one would have erased the first.
  const deferred = new Map();
  let nextTimer = 1;
  globalThis.setTimeout = (f, delay) => {
    const id = nextTimer;
    nextTimer += 1;
    deferred.set(id, { f, delay });
    return id;
  };
  globalThis.clearTimeout = (id) => { deferred.delete(id); };

  // Driven animation frames: without that, the loop of the mouse mode would
  // never run under Node, and nothing would be testable.
  const frames = new Map();
  let nextFrame = 1;
  globalThis.requestAnimationFrame = (f) => {
    const id = nextFrame;
    nextFrame += 1;
    frames.set(id, f);
    return id;
  };
  globalThis.cancelAnimationFrame = (id) => { frames.delete(id); };

  return {
    elements, storage,
    /** Associates a selector with an element, for `document.querySelector`. */
    setSelector: (sel, element) => selectors.set(sel, element),
    tick: () => { if (callback !== null) callback(); },
    timerRunning: () => callback !== null,
    /**
     * Plays the pending frames, as the browser would: the list is emptied
     * BEFORE the call, otherwise a frame that asks for another one would loop
     * endlessly.
     */
    paint: (timestamp) => {
      const toPlay = [...frames.values()];
      frames.clear();
      for (const f of toPlay) f(timestamp);
    },
    pendingFrames: () => frames.size,
    /**
     * Fires every pending `setTimeout`, oldest first.
     *
     * Emptied BEFORE the calls, like `paint`: a timer that arms another one
     * would otherwise loop for ever.
     */
    expire: () => {
      const pending = [...deferred.values()];
      deferred.clear();
      for (const { f } of pending) f();
    },
    /** Number of timers waiting, and the delay of each one. */
    timers: () => [...deferred.values()].map((t) => t.delay),
    selection: () => selection,
    /** What the page asked the phone to vibrate, in ms. */
    vibrations: () => vibrations,
    userAgent: (value) => Object.defineProperty(globalThis, "navigator", {
      value, configurable: true, writable: true,
    }),
    /**
     * Fires a listener of `window`, with a real event.
     *
     * The capture phase is not reproduced: there is no tree here, so a
     * listener placed on `window` with `{capture: true}` is called like any
     * other. What the harness does prove is that the listener EXISTS on
     * `window` and not on the zone — which is what carries a release that
     * happens over the panel.
     */
    window: (name, fields = {}) => {
      const event = fakeEvent(name, fields);
      for (const f of windowListeners.get(name) ?? []) f(event);
      return event;
    },
    /** The system turned light, or dark, and warns whoever listens. */
    prefersLight: (value) => {
      prefersLight = value;
      for (const f of mediaListeners) f({ matches: value });
    },
    /** The state left full screen without the page asking: `Esc`, a gesture. */
    leaveFullscreen: () => {
      globalThis.document.fullscreenElement = null;
      fireFullscreen();
    },
    /** Takes the API away, as an iPhone does: no element goes full screen. */
    withoutFullscreen: () => {
      delete root.requestFullscreen;
      delete globalThis.document.exitFullscreen;
    },
    hide: (hidden) => {
      globalThis.document.visibilityState = hidden ? "hidden" : "visible";
      for (const f of documentListeners.get("visibilitychange") ?? []) f();
    },
    restore: () => {
      for (const [name, value] of Object.entries(old)) {
        if (value === undefined) delete globalThis[name];
        else globalThis[name] = value;
      }
      if (navigatorDescriptor === undefined) delete globalThis.navigator;
      else Object.defineProperty(globalThis, "navigator", navigatorDescriptor);
    },
  };
}

// Captured before any replacement of a timer.
const realSetTimeout = globalThis.setTimeout;

/** Yields to the pending promises. */
export const settle = () => new Promise((r) => realSetTimeout(r, 0));
