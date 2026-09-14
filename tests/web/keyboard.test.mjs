import test from "node:test";
import assert from "node:assert/strict";

import {
  KEYS,
  MAX_TEXT,
  MODIFIERS,
  createKeyboard,
} from "../../src/deskrtc/web/keyboard.js";

// --- The legal set ----------------------------------------------------------

test("the four modifiers are in the order a chord presses them", () => {
  assert.deepEqual(MODIFIERS, ["ctrl", "alt", "shift", "super"]);
});

test("the buttons cover seventy-four keys, and the four modifiers apart", () => {
  // `keys.py` holds seventy-eight names, four of which are the modifiers. A
  // modifier is never a `key` (24.5), so the buttons carry seventy-four.
  const total = KEYS.LETTERS.length + KEYS.DIGITS.length
    + KEYS.PUNCTUATION.length + KEYS.EDIT.length + KEYS.NAV.length
    + KEYS.ERASE.length + KEYS.FUNCTION.length;
  assert.equal(total, 74);
  assert.equal(total + MODIFIERS.length, 78);
  assert.deepEqual(
    [KEYS.LETTERS.length, KEYS.DIGITS.length, KEYS.PUNCTUATION.length,
     KEYS.EDIT.length, KEYS.NAV.length, KEYS.ERASE.length,
     KEYS.FUNCTION.length],
    [26, 10, 12, 3, 8, 3, 12]);
});

test("the square of the caret is read the way it is drawn", () => {
  // The order here is the order of the square: `Home` `Up` `PgUp`, then
  // `Left` `Right` — the middle of a keypad carries no movement — then
  // `End` `Down` `PgDn`, then the row that pushes the text aside (24.8).
  assert.deepEqual(KEYS.NAV,
    ["home", "up", "pageup", "left", "right", "end", "down", "pagedown"]);
  assert.deepEqual(KEYS.ERASE, ["insert", "delete", "backspace"]);
  assert.deepEqual(KEYS.EDIT, ["escape", "tab", "enter"]);
});

test("insert exists nowhere but in the square", () => {
  // It was added for the free row under the arrows, and it has no other
  // reason to be. `keys.py` carries `KEY_INSERT` = 110 for it.
  assert.ok(KEYS.ERASE.includes("insert"));
  for (const group of [KEYS.LETTERS, KEYS.DIGITS, KEYS.PUNCTUATION,
                       KEYS.EDIT, KEYS.NAV, KEYS.FUNCTION]) {
    assert.ok(!group.includes("insert"));
  }
});

test("space is a punctuation key and not a bare character", () => {
  // Its name is `space`, because a single space would be indistinguishable
  // from a missing key in a message.
  assert.ok(KEYS.PUNCTUATION.includes("space"));
  assert.ok(!KEYS.PUNCTUATION.includes(" "));
});

test("no key of the keypad is also a modifier", () => {
  const every = [...KEYS.LETTERS, ...KEYS.DIGITS, ...KEYS.PUNCTUATION,
                 ...KEYS.EDIT, ...KEYS.NAV, ...KEYS.ERASE, ...KEYS.FUNCTION];
  for (const name of MODIFIERS) assert.ok(!every.includes(name), name);
  assert.equal(new Set(every).size, every.length, "a name appears twice");
});

// --- Arming -----------------------------------------------------------------

test("nothing is armed at the start, and the keypad is hidden", () => {
  const keyboard = createKeyboard();
  assert.deepEqual(keyboard.armed(), []);
  assert.equal(keyboard.keypad(), false);
});

test("a second tap disarms, since there is no locked state", () => {
  // A lock that survives a chord is a lock the user forgets.
  const keyboard = createKeyboard();
  assert.equal(keyboard.toggle("ctrl"), true);
  assert.equal(keyboard.toggle("ctrl"), false);
  assert.deepEqual(keyboard.armed(), []);
});

test("the armed modifiers come back in the order of the chord", () => {
  // Whatever order the user tapped them in: the same chord must always
  // produce the same message.
  const keyboard = createKeyboard();
  keyboard.toggle("super");
  keyboard.toggle("shift");
  keyboard.toggle("ctrl");
  assert.deepEqual(keyboard.armed(), ["ctrl", "shift", "super"]);
});

test("a name that is not a modifier arms nothing", () => {
  const keyboard = createKeyboard();
  assert.equal(keyboard.toggle("hyper"), false);
  assert.equal(keyboard.toggle("a"), false);
  assert.deepEqual(keyboard.armed(), []);
});

test("the keypad shows while at least one modifier is armed", () => {
  const keyboard = createKeyboard();
  keyboard.toggle("alt");
  assert.equal(keyboard.keypad(), true);
  keyboard.toggle("ctrl");
  assert.equal(keyboard.keypad(), true);
  keyboard.toggle("alt");
  assert.equal(keyboard.keypad(), true);
  keyboard.toggle("ctrl");
  assert.equal(keyboard.keypad(), false);
});

// --- Acting disarms ---------------------------------------------------------

test("a key carries the armed modifiers and clears them", () => {
  const keyboard = createKeyboard();
  keyboard.toggle("ctrl");
  assert.deepEqual(keyboard.press("c"),
                   { do: "chord", mods: ["ctrl"], key: "c" });
  assert.deepEqual(keyboard.armed(), []);
  assert.equal(keyboard.keypad(), false);
});

test("a bare key is a chord with no modifier", () => {
  const keyboard = createKeyboard();
  assert.deepEqual(keyboard.press("escape"),
                   { do: "chord", mods: [], key: "escape" });
});

test("a key that is not on any button produces nothing", () => {
  // Only a bug can send one, since every button carries a legal name.
  const keyboard = createKeyboard();
  assert.equal(keyboard.press("f13"), null);
  assert.equal(keyboard.press("C"), null);
  assert.equal(keyboard.press(""), null);
  assert.equal(keyboard.press(30), null);
});

test("a modifier is never a key", () => {
  const keyboard = createKeyboard();
  for (const name of MODIFIERS) assert.equal(keyboard.press(name), null, name);
});

test("a refused key still leaves the modifiers armed", () => {
  // It did not act, so it disarms nothing: the user tapped nothing real.
  const keyboard = createKeyboard();
  keyboard.toggle("ctrl");
  keyboard.press("f13");
  assert.deepEqual(keyboard.armed(), ["ctrl"]);
});

test("send disarms, because a text carries no modifier", () => {
  // `Ctrl` armed and then Send would leave a light over a text already gone.
  const keyboard = createKeyboard();
  keyboard.toggle("ctrl");
  assert.deepEqual(keyboard.send("ls"), { do: "text", text: "ls" });
  assert.deepEqual(keyboard.armed(), []);
});

test("clear disarms too, and touches only the page", () => {
  const keyboard = createKeyboard();
  keyboard.toggle("shift");
  assert.deepEqual(keyboard.clear(), { do: "clear" });
  assert.deepEqual(keyboard.armed(), []);
});

// --- The cap ----------------------------------------------------------------

test("an empty text does nothing and says nothing", () => {
  // There is no failure to report, so the report line must not change.
  const keyboard = createKeyboard();
  assert.equal(keyboard.send(""), null);
});

test("the page refuses a text over the cap itself", () => {
  // The server would answer the same sentence, one round trip later.
  const keyboard = createKeyboard();
  assert.deepEqual(keyboard.send("x".repeat(MAX_TEXT)),
                   { do: "text", text: "x".repeat(MAX_TEXT) });
  assert.deepEqual(keyboard.send("x".repeat(MAX_TEXT + 1)), { do: "too-long" });
});

test("the cap is four thousand and ninety six", () => {
  assert.equal(MAX_TEXT, 4096);
});

test("a text that is not a string produces nothing", () => {
  const keyboard = createKeyboard();
  assert.equal(keyboard.send(null), null);
  assert.equal(keyboard.send(42), null);
});

// --- Forgetting -------------------------------------------------------------

test("forget clears the modifiers and says whether it had to", () => {
  // The caller repaints on a real change only.
  const keyboard = createKeyboard();
  assert.equal(keyboard.forget(), false);
  keyboard.toggle("alt");
  assert.equal(keyboard.forget(), true);
  assert.deepEqual(keyboard.armed(), []);
  assert.equal(keyboard.keypad(), false);
});

test("two machines do not share their armed modifiers", () => {
  const first = createKeyboard();
  const second = createKeyboard();
  first.toggle("ctrl");
  assert.deepEqual(second.armed(), []);
});
