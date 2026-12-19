// User settings, remembered per device. **Pure computation, almost.**
//
// This module touches `localStorage`, and nothing else: no `document`, no
// event, no layout. It therefore tests itself under Node with a fake storage,
// and `panel.js` only has to paint what it returns.
//
// **Why `localStorage` and not the server.** The browser storage is already
// specific to each device. The phone keeps its values, the PC keeps its own,
// without either one of them talking to the other. That is exactly what we
// want: an edge band comfortable for the finger is too wide for the mouse,
// and a round trip to the server would bring nothing.
//
// **Why these settings are remembered, and not the mouse mode.** A scroll
// speed commits to nothing. Taking control of the pointer of a remote PC
// does: that gesture stays deliberate at every page load.

import { ZONES_PER_SECOND, MOUSE_EDGE_BAND, TOUCH_EDGE_BAND }
  from "./mouse.js";
import { INERTIA } from "./momentum.js";

/** `localStorage` key of the settings. */
export const KEY = "deskrtc.settings";

/**
 * `localStorage` key of the profile of the Quality slider, a key of its own.
 *
 * The profile is a string id that the SERVER defines (`"4000/15"`), not a
 * number with bounds: `normalise` would refuse it, and `write()` only writes
 * the keys of `SETTINGS`. The page never applies it either — it sends it, and
 * the server refuses an id outside its list.
 */
export const QUALITY_KEY = "deskrtc.quality";

/**
 * Description of each setting: bounds, step, and default.
 *
 * A table, and not scattered code: adding a setting later will ask for no
 * more than one line here, plus its label in the panel.
 *
 * `default` is a FUNCTION, not a value. The edge band depends on the device —
 * a finger does not land on the pixel — and that device is only known at run
 * time.
 */
export const SETTINGS = {
  speed: {
    min: 0.05,
    max: 2,
    step: 0.05,
    default: () => ZONES_PER_SECOND,
  },
  edge: {
    min: 2,
    max: 48,
    step: 2,
    default: (touch) => (touch ? TOUCH_EDGE_BAND : MOUSE_EDGE_BAND),
  },
  // Inertia of the pan, in seconds. 0 is the off position, and the travel of
  // a glide is `speed of the flick × this value`. Above 1 s the image
  // wanders for too long to be aimed.
  //
  // The default does NOT depend on the device, unlike the edge band: the
  // glide only ever comes from the Touch Events, so a PC without a touch
  // screen never sees it. A PC WITH a touch screen deserves the same
  // inertia as the phone.
  inertia: {
    min: 0,
    max: 1,
    step: 0.05,
    default: () => INERTIA,
  },
  // Speed of the scroll, as a MULTIPLIER of the one-to-one rule of 22.4 —
  // one screen pixel of finger for one screen pixel of content, at every
  // zoom. A multiplier reads ("×2"), an absolute value does not ("1.7 px per
  // px"), and ×1 is a real reference since the unit of the axis was measured.
  scrollSpeed: {
    min: 0.25,
    max: 4,
    step: 0.25,
    default: () => 1,
  },
  // Inertia of the scroll, in seconds. Its own value, separate from the one
  // of the pan: the travel of an image and the travel of a document have no
  // reason to slow down at the same rate.
  scrollInertia: {
    min: 0,
    max: 1,
    step: 0.05,
    default: () => INERTIA,
  },
};

/** Clamps `v` into `[min, max]` and aligns it on `step`. */
function normalise(v, { min, max, step }) {
  if (typeof v !== "number" || !Number.isFinite(v)) return null;
  const aligned = Math.round(v / step) * step;
  // `toFixed` then `Number`: without it, 0.05 × 7 returns 0.35000000000000003,
  // and the slider of the panel would not find its position again.
  const rounded = Number((Math.min(max, Math.max(min, aligned))).toFixed(4));
  return rounded;
}

/**
 * Reads, writes and clamps the settings of a device.
 *
 * @param {object} [o]
 * @param {Storage} [o.storage]  `localStorage` by default
 * @param {boolean} [o.touch]    does the device have a touch screen?
 */
export function createSettings({ storage, touch } = {}) {
  const store = storage === undefined ? tryStorage() : storage;
  const isTouch = touch === undefined
    ? typeof window !== "undefined" && "ontouchstart" in window
    : touch;

  /** Values read at start-up, clamped. Never `null`. */
  const values = read();

  /** Id of the remembered profile, or `null`. Read once, like `values`. */
  let quality = readQuality();

  function readQuality() {
    try {
      const text = store?.getItem(QUALITY_KEY);
      return typeof text === "string" && text !== "" ? text : null;
    } catch (err) {
      console.warn("[deskrtc] unreadable quality profile", err);
      return null;
    }
  }

  function writeQuality() {
    try {
      if (quality === null) store?.removeItem?.(QUALITY_KEY);
      else store?.setItem(QUALITY_KEY, quality);
    } catch (err) {
      // Same as `write()`: the choice holds for this page.
      console.warn("[deskrtc] quality profile not saved", err);
    }
  }

  function read() {
    const raw = rawFromStore();
    const output = {};
    for (const [name, rule] of Object.entries(SETTINGS)) {
      const proposed = normalise(raw?.[name], rule);
      output[name] = proposed === null ? rule.default(isTouch) : proposed;
    }
    return output;
  }

  function rawFromStore() {
    // The content comes from an earlier version of the page, or from another
    // tab. Nothing in it is safe: neither the JSON, nor the types, nor the
    // bounds.
    try {
      const text = store?.getItem(KEY);
      if (!text) return null;
      const object = JSON.parse(text);
      return object && typeof object === "object" ? object : null;
    } catch (err) {
      console.warn("[deskrtc] unreadable settings", err);
      return null;
    }
  }

  function write() {
    try {
      store?.setItem(KEY, JSON.stringify(values));
    } catch (err) {
      // Private mode, quota full: the setting holds for this page, and that is
      // already better than bringing the panel down.
      console.warn("[deskrtc] settings not saved", err);
    }
  }

  return {
    /** The rule of a setting: bounds, step, and its default for THIS device. */
    rule(name) {
      const rule = SETTINGS[name];
      return { ...rule, default: rule.default(isTouch) };
    },

    /** Current value, always within the bounds. */
    value(name) {
      return values[name];
    },

    /**
     * Sets a value, clamped and aligned. Returns the one that was kept, which
     * can therefore differ from the one that was asked for.
     */
    set(name, v) {
      const proposed = normalise(v, SETTINGS[name]);
      if (proposed !== null) {
        values[name] = proposed;
        write();
      }
      return values[name];
    },

    /**
     * Puts everything back to the default of this device, and saves it. The
     * profile is forgotten: its default is the server's, not the device's.
     */
    reset() {
      for (const [name, rule] of Object.entries(SETTINGS)) {
        values[name] = rule.default(isTouch);
      }
      write();
      quality = null;
      writeQuality();
      return { ...values };
    },

    /** Id of the remembered profile of the Quality slider, or `null`. */
    quality: () => quality,

    /** Remembers the id of a profile chosen on this device. */
    setQuality(id) {
      quality = id;
      writeQuality();
    },

    /** Forgets the remembered profile. */
    forgetQuality() {
      quality = null;
      writeQuality();
    },

    /** Is the device a touch device? Serves the label of the panel. */
    touch: () => isTouch,
  };
}

/** `localStorage`, or `null` if it is refused. */
function tryStorage() {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch (err) {
    console.warn("[deskrtc] localStorage unavailable", err);
    return null;
  }
}
