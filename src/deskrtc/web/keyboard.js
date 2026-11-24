// Sticky modifiers and the legal keys, in keyboard mode. **Pure computation.**
//
// Like `zoom.js`, `mouse.js`, `momentum.js`, `clicks.js` and `scroll.js`, this
// module touches neither `document`, nor `window`, nor any browser API — not
// even the clock. It tests itself under Node.
//
// **What it decides.** Which modifiers are armed, whether the keypad shows,
// and what each button of the pane produces. It answers with INTENTS and
// applies nothing:
//
// | Intent | What the caller does |
// |---|---|
// | `{do: "chord", mods, key}` | sends a `chord` message |
// | `{do: "text", text}`       | sends a `text` message |
// | `{do: "too-long"}`         | writes the line, sends nothing |
// | `{do: "clear"}`            | empties the text area |
//
// **The modifiers are armed HERE and nowhere else** (24.8). Nothing is
// pressed on the PC until a chord leaves, so nothing can stay down on the PC
// because of a tap on the page. That is the failure mode that matters, and
// this design removes it rather than guarding it.
//
// The design is section 24 of the specification.

/** The four, in the order a chord presses them. */
export const MODIFIERS = ["ctrl", "alt", "shift", "super"];

/** Longest text the page sends, in UTF-16 units (24.7). */
export const MAX_TEXT = 4096;

const LETTERS = [..."abcdefghijklmnopqrstuvwxyz"];
const DIGITS = [..."0123456789"];

/** The fourteen, `space` included. `+` and `*` are the keypad ones. */
const PUNCTUATION = ["-", "=", "[", "]", "\\", ";", "'", "`", ",", ".", "/",
                     "space", "+", "*"];

/** The column on the right of the cluster (24.8). */
const EDIT = ["escape", "tab", "enter"];

/**
 * What moves the caret, in the **reading** order of the square it is drawn
 * in.
 *
 * The screen puts them back where a numeric keypad puts them, which is the
 * arrangement every hand knows: `Home` `↑` `PgUp` over `←` · `→` over `End`
 * `↓` `PgDn`, with the middle of the square empty — the `5` of a keypad
 * carries no movement. That placement is the style sheet's, one `grid-area`
 * per key.
 */
const NAV = ["home", "up", "pageup", "left", "right", "end", "down",
             "pagedown"];

/**
 * The fourth row of the same square: what pushes the text aside or takes it
 * away.
 *
 * `Insert` exists only here. It has no other reason to be, and the cluster
 * had a free row under it. The order is the user's: what pushes the text
 * aside on the left, what takes it away on the right.
 */
const ERASE = ["insert", "delete", "backspace"];

const FUNCTION = Array.from({ length: 12 }, (_, i) => `f${i + 1}`);

/**
 * What the pane puts on the screen, and the ONLY legal `key`.
 *
 * Eighty names live in `keys.py`, four of which are the modifiers: a
 * modifier is never a `key` (24.5), so seventy-six are here. Every legal
 * key has a button and every button is a legal key — which is what leaves no
 * silent refusal to explain.
 *
 * **Six groups, six places, four looks.** They are separated so that a finger
 * finds what it wants without reading: the four modifiers in a column, the
 * square of the caret and its fourth row, the three keys of the column on the
 * right, the twelve function keys, and the characters.
 */
export const KEYS = { LETTERS, DIGITS, PUNCTUATION, EDIT, NAV, ERASE,
                     FUNCTION };

const LEGAL = new Set([...LETTERS, ...DIGITS, ...PUNCTUATION, ...EDIT,
                       ...NAV, ...ERASE, ...FUNCTION]);

/** Is the name one of the four? */
function isModifier(name) {
  return MODIFIERS.includes(name);
}

/**
 * The machine of the pane.
 *
 * **One rule for every button, without exception: acting disarms.** A named
 * key, a keypad key, Send and Clear all clear the four modifiers and hide the
 * keypad once they have acted. A `text` carries no modifier, so `Ctrl` armed
 * and then Send would leave a modifier lit over a text already gone — a light
 * that means nothing, in front of a user who would then wonder what the next
 * key is going to do.
 */
export function createKeyboard() {
  /** Names of the armed modifiers. Nothing is pressed on the PC. */
  const armed = new Set();

  /** The armed ones, always in the order of `MODIFIERS`. */
  function mods() {
    return MODIFIERS.filter((name) => armed.has(name));
  }

  return {
    /**
     * A modifier was tapped. Returns its new state.
     *
     * A second tap disarms it. There is no locked third state, because a lock
     * that survives a chord is a lock the user forgets.
     */
    toggle(name) {
      if (!isModifier(name)) return false;
      if (armed.has(name)) armed.delete(name);
      else armed.add(name);
      return armed.has(name);
    },

    /** The armed modifiers, for the lights of the bar. */
    armed: mods,

    /** Does the keypad show? It shows while at least one modifier is armed. */
    keypad() {
      return armed.size > 0;
    },

    /**
     * A key of the bar or of the keypad was tapped.
     *
     * Returns the chord to send, or `null` when the name is not legal — which
     * only a bug can produce, since every button carries a legal name.
     */
    press(key) {
      if (!LEGAL.has(key)) return null;
      const intent = { do: "chord", mods: mods(), key };
      armed.clear();
      return intent;
    },

    /**
     * Send was tapped, with what the text area holds.
     *
     * An empty text does nothing at all, and says nothing: there is no
     * failure to report. Over the cap, the page refuses it itself rather than
     * making the server say so — the answer would be the same sentence, one
     * round trip later.
     */
    send(text) {
      armed.clear();
      if (typeof text !== "string" || text.length === 0) return null;
      if (text.length > MAX_TEXT) return { do: "too-long" };
      return { do: "text", text };
    },

    /** Clear was tapped. It touches only the page, so it works offline. */
    clear() {
      armed.clear();
      return { do: "clear" };
    },

    /**
     * The mode was left, the focus was lost, the page was hidden, the socket
     * closed. Returns whether anything WAS armed, so the caller only repaints
     * on a real change.
     */
    forget() {
      const was = armed.size > 0;
      armed.clear();
      return was;
    },
  };
}
