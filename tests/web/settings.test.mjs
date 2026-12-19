import test from "node:test";
import assert from "node:assert/strict";

import { KEY, QUALITY_KEY, SETTINGS, createSettings }
  from "../../src/deskrtc/web/settings.js";
import { ZONES_PER_SECOND, MOUSE_EDGE_BAND, TOUCH_EDGE_BAND }
  from "../../src/deskrtc/web/mouse.js";
import { INERTIA } from "../../src/deskrtc/web/momentum.js";

/** Fake `localStorage`, drivable and inspectable. */
function store(content = null) {
  const memory = new Map();
  if (content !== null) memory.set(KEY, content);
  return {
    memory,
    getItem: (c) => (memory.has(c) ? memory.get(c) : null),
    setItem: (c, v) => memory.set(c, v),
    removeItem: (c) => memory.delete(c),
    read: () => JSON.parse(memory.get(KEY)),
  };
}

// --- Defaults ---------------------------------------------------------------

test("with nothing saved, the defaults of mouse.js apply", () => {
  const r = createSettings({ storage: store(), touch: false });
  assert.equal(r.value("speed"), ZONES_PER_SECOND);
  assert.equal(r.value("edge"), MOUSE_EDGE_BAND);
});

test("the default of the band depends on the device, not the setting", () => {
  // A finger does not land on the pixel. The `localStorage` being specific to
  // the browser, each device starts from ITS value and keeps its own.
  assert.equal(createSettings({ storage: store(), touch: true }).value("edge"),
               TOUCH_EDGE_BAND);
  assert.equal(createSettings({ storage: store(), touch: false }).value("edge"),
               MOUSE_EDGE_BAND);
});

test("the speed and the inertia have the same default everywhere", () => {
  // Only the edge band depends on the device. The glide comes from the Touch
  // Events alone, so a PC with a touch screen deserves the inertia of the
  // phone.
  for (const touch of [true, false]) {
    const r = createSettings({ storage: store(), touch });
    assert.equal(r.value("speed"), ZONES_PER_SECOND);
    assert.equal(r.value("inertia"), INERTIA);
  }
});

// --- Clamping ---------------------------------------------------------------

test("a value out of bounds is brought back inside", () => {
  const r = createSettings({ storage: store(), touch: true });
  assert.equal(r.set("speed", 99), SETTINGS.speed.max);
  assert.equal(r.set("speed", -5), SETTINGS.speed.min);
  assert.equal(r.set("edge", 0), SETTINGS.edge.min);
  assert.equal(r.set("edge", 1000), SETTINGS.edge.max);
  assert.equal(r.set("inertia", 9), SETTINGS.inertia.max);
  assert.equal(r.set("inertia", -1), SETTINGS.inertia.min);
});

test("the inertia goes down to zero, and zero is a real value", () => {
  // 0 is the off position of the glide, and not a value refused as being out
  // of bounds: `normalise` returns it, and `set` keeps it.
  const d = store();
  const r = createSettings({ storage: d, touch: true });
  assert.equal(r.set("inertia", 0), 0);
  assert.equal(d.read().inertia, 0);
  assert.equal(createSettings({ storage: d, touch: true }).value("inertia"), 0);
});

test("a value is aligned on the step", () => {
  const r = createSettings({ storage: store(), touch: true });
  assert.equal(r.set("speed", 0.37), 0.35);
  assert.equal(r.set("speed", 0.38), 0.4);
  assert.equal(r.set("edge", 17), 18);
  assert.equal(r.set("edge", 16.9), 16);
});

test("the alignment leaves no floating point error behind", () => {
  // 0.05 × 7 is 0.35000000000000003 in binary. The slider of the panel would
  // not find its position again on such a value.
  const r = createSettings({ storage: store(), touch: true });
  for (let i = 1; i <= 40; i += 1) {
    const v = r.set("speed", i * SETTINGS.speed.step);
    assert.equal(v, Number(v.toFixed(4)), `step ${i}`);
  }
});

test("a non-conforming value changes nothing", () => {
  const r = createSettings({ storage: store(), touch: true });
  const before = r.value("speed");
  for (const bad of [NaN, Infinity, -Infinity, "0.5", null, undefined, {}]) {
    assert.equal(r.set("speed", bad), before, String(bad));
  }
});

// --- Persistence ------------------------------------------------------------

test("a value that is set is saved and read back", () => {
  const d = store();
  createSettings({ storage: d, touch: true }).set("speed", 1.25);
  assert.equal(d.read().speed, 1.25);
  assert.equal(createSettings({ storage: d, touch: true }).value("speed"),
               1.25);
});

test("a saved setting out of bounds is brought back at read time", () => {
  // The content comes from an earlier version of the page, or from another
  // tab: nothing in it is safe.
  const r = createSettings({ storage: store('{"speed":900,"edge":-3}'),
                             touch: true });
  assert.equal(r.value("speed"), SETTINGS.speed.max);
  assert.equal(r.value("edge"), SETTINGS.edge.min);
});

test("an unreadable content falls back on the defaults", () => {
  for (const raw of ["{not json", "null", "42", '"text"', "[]"]) {
    const r = createSettings({ storage: store(raw), touch: true });
    assert.equal(r.value("speed"), ZONES_PER_SECOND, raw);
    assert.equal(r.value("edge"), TOUCH_EDGE_BAND, raw);
  }
});

test("a setting absent from the file takes its default, the others stay", () => {
  const r = createSettings({ storage: store('{"edge":8}'), touch: true });
  assert.equal(r.value("edge"), 8);
  assert.equal(r.value("speed"), ZONES_PER_SECOND);
});

test("a missing storage breaks nothing", () => {
  // Private mode, or `localStorage` refused by the browser.
  const r = createSettings({ storage: null, touch: true });
  assert.equal(r.value("edge"), TOUCH_EDGE_BAND);
  assert.equal(r.set("edge", 24), 24, "the setting holds for this page");
});

test("a storage that throws on write breaks nothing", () => {
  const r = createSettings({
    storage: { getItem: () => null, setItem: () => { throw new Error("quota"); } },
    touch: true,
  });
  assert.equal(r.set("edge", 24), 24);
});

// --- Reset ------------------------------------------------------------------

test("reset comes back to the defaults of the device, and saves them", () => {
  const d = store();
  const r = createSettings({ storage: d, touch: true });
  r.set("speed", 2);
  r.set("edge", 48);
  r.set("inertia", 0);
  r.set("scrollSpeed", 4);
  r.set("scrollInertia", 0);
  assert.deepEqual(r.reset(), {
    speed: ZONES_PER_SECOND, edge: TOUCH_EDGE_BAND, inertia: INERTIA,
    scrollSpeed: 1, scrollInertia: INERTIA,
  });
  assert.equal(d.read().edge, TOUCH_EDGE_BAND);
  assert.equal(d.read().inertia, INERTIA);
  assert.equal(d.read().scrollSpeed, 1);
});

// --- The profile of the Quality slider ----------------------------------------

test("the quality key keeps its decided value", () => {
  // Phones already remember a profile under it: renaming it loses them all.
  assert.equal(QUALITY_KEY, "deskrtc.quality");
});

test("a chosen profile is saved under its own key and read back", () => {
  const d = store();
  const r = createSettings({ storage: d, touch: true });
  r.setQuality("8000/30");
  assert.equal(d.memory.get(QUALITY_KEY), "8000/30");
  assert.equal(createSettings({ storage: d, touch: true }).quality(), "8000/30");
  r.set("edge", 24);
  assert.equal("quality" in d.read(), false, "not a field of the settings");
});

test("with nothing saved, no profile is remembered", () => {
  assert.equal(createSettings({ storage: store(), touch: true }).quality(), null);
});

test("forgetting the profile removes it from the storage", () => {
  const d = store();
  const r = createSettings({ storage: d, touch: true });
  r.setQuality("8000/30");
  r.forgetQuality();
  assert.equal(r.quality(), null);
  assert.equal(d.memory.has(QUALITY_KEY), false);
});

test("reset forgets the profile too", () => {
  const d = store();
  const r = createSettings({ storage: d, touch: true });
  r.setQuality("8000/30");
  r.reset();
  assert.equal(r.quality(), null);
  assert.equal(d.memory.has(QUALITY_KEY), false);
});

test("a storage that throws breaks nothing for the profile", () => {
  const fail = () => { throw new Error("refused"); };
  const r = createSettings({
    storage: { getItem: fail, setItem: fail, removeItem: fail },
    touch: true,
  });
  assert.equal(r.quality(), null);
  r.setQuality("8000/30");
  assert.equal(r.quality(), "8000/30", "the choice holds for this page");
  r.forgetQuality();
  assert.equal(r.quality(), null);
});

// --- The rule exposed to the panel ------------------------------------------

test("the rule carries the bounds, the step and the default of the device", () => {
  const r = createSettings({ storage: store(), touch: false });
  assert.deepEqual(r.rule("edge"), { min: 2, max: 48, step: 2, default: 4 });
  assert.deepEqual(r.rule("speed"),
                   { min: 0.05, max: 2, step: 0.05, default: ZONES_PER_SECOND });
  assert.deepEqual(r.rule("inertia"),
                   { min: 0, max: 1, step: 0.05, default: INERTIA });
});

test("the two settings of the scroll keep their decided values", () => {
  const r = createSettings({ storage: store(), touch: true });
  // The speed is a MULTIPLIER of the one-to-one rule, and ×1 is a real
  // reference since the unit of the axis was measured on 2026-09-12.
  assert.deepEqual(r.rule("scrollSpeed"),
                   { min: 0.25, max: 4, step: 0.25, default: 1 });
  assert.deepEqual(r.rule("scrollInertia"),
                   { min: 0, max: 1, step: 0.05, default: INERTIA });
  assert.equal(r.set("scrollSpeed", 99), 4);
  assert.equal(r.set("scrollSpeed", 0), 0.25, "never zero: it would stop it");
  assert.equal(r.set("scrollInertia", 0), 0, "but the inertia can be off");
});

test("the bounds keep the decided values", () => {
  // The step of the speed is 0.05: the owner asked for finer than 0.25 after the
  // trial of 2026-09-12.
  assert.deepEqual(SETTINGS.speed, { ...SETTINGS.speed, min: 0.05, max: 2,
                                     step: 0.05 });
  assert.deepEqual(SETTINGS.edge, { ...SETTINGS.edge, min: 2, max: 48, step: 2 });
  // The inertia starts at 0 — the off position — and stops at 1 s: beyond
  // that, the image wanders for too long to be aimed.
  assert.deepEqual(SETTINGS.inertia, { ...SETTINGS.inertia, min: 0, max: 1,
                                       step: 0.05 });
});

test("touch() says what it was given", () => {
  assert.equal(createSettings({ storage: store(), touch: true }).touch(), true);
  assert.equal(createSettings({ storage: store(), touch: false }).touch(), false);
});
