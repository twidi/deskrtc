"""The two halves of `keys.py`: the generated tables, and the hand-written one.

The design is section 24. The tests that matter most are the two that compare
the module against something OUTSIDE it: the generator, and the header of the
kernel. A table nobody checks against its source is a table that drifts.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest

from deskrtc import keys
from deskrtc.layout import COMPOSED, DEAD, DIRECT

ROOT = pathlib.Path(__file__).resolve().parent.parent
GENERATOR = ROOT / "tools" / "build_layout_table.py"
LAYOUT = ROOT / "src" / "deskrtc" / "layout.py"
EVENT_CODES = pathlib.Path("/usr/include/linux/input-event-codes.h")

#: The letters of French, and the three that surprise: `œ`, `Œ` and `æ` are
#: DIRECT on this layout, where every eye expects a dead key.
FRENCH = "àâäéèêëîïôöùûüçÿœæñÀÉÇŸŒ"

#: What the layout holds above Latin-1, with the keysym that reaches it. The
#: Unicode form of the same character — `0x01000000 + code point` — arrives
#: nowhere, measured. `€` is the one whose legacy value equals its code point.
ABOVE_LATIN1 = {"Œ": 0x13BC, "œ": 0x13BD, "‘": 0x0AD0, "’": 0x0AD1,
                "“": 0x0AD2, "”": 0x0AD3, "€": 0x20AC, "™": 0x0AC9}


# --- The generated half ------------------------------------------------------

@pytest.mark.skipif(not GENERATOR.exists(), reason="no generator")
def test_layout_is_exactly_what_the_generator_prints():
    # `layout.py` says "do not edit" in its own docstring. This is what makes
    # the sentence true: a hand-written change, however small, fails here.
    # It also catches a layout changed on the machine without the file being
    # regenerated, which would make every table silently wrong.
    try:
        done = subprocess.run([sys.executable, str(GENERATOR)],
                              capture_output=True, text=True, timeout=60)
    except OSError as exc:  # pragma: no cover - depends on the machine
        pytest.skip(f"the generator cannot run: {exc}")
    if done.returncode != 0:  # pragma: no cover - depends on the machine
        pytest.skip(f"the generator failed: {done.stderr[:200]}")
    assert done.stdout == LAYOUT.read_text(), (
        "src/deskrtc/layout.py is not what tools/build_layout_table.py prints")


def test_the_three_tables_have_the_measured_sizes():
    # 164, 17 and 439 are quoted in section 24.3 and in the docstring of
    # `layout.py`. A number that moves is a keyboard that changed.
    assert (len(DIRECT), len(DEAD), len(COMPOSED)) == (164, 17, 439)


def test_direct_and_composed_never_hold_the_same_character():
    # Rule 1 wins (24.4), so the generator drops a pair whose result `DIRECT`
    # already carries. Without that, the two tables could disagree about which
    # rule applies and the split of the test below would depend on the order.
    assert not set(DIRECT) & set(COMPOSED)


def test_every_pair_is_typable_on_this_keyboard():
    # A pair whose dead key or whose base is not on the keyboard is a pair
    # that would send a keysym the layout does not hold — measured to arrive
    # nowhere.
    for character, (name, base) in COMPOSED.items():
        assert name in DEAD, character
        assert base in DIRECT, character


def test_the_table_holds_no_control_character():
    # The layout maps `\t` to Tab, `\n` to Linefeed and `\x7f` to Delete
    # (24.3). Holding them would make the text path send a tab the design
    # drops, and a Linefeed nothing ever measured.
    assert not [c for c in DIRECT if ord(c) < 0x20 or ord(c) == 0x7F]


def test_every_printable_ascii_is_one_call():
    # The whole point of the text path: a command line, a path, a password.
    for point in range(0x20, 0x7F):
        assert len(keys.unit_for(chr(point))) == 1, hex(point)


def test_the_eight_symbols_above_latin1_use_their_legacy_keysym():
    # The rule every VNC client uses, `0x01000000 + code point`, is wrong for
    # all eight. Measured both ways: the legacy value arrives, the Unicode one
    # does not.
    for character, keysym in ABOVE_LATIN1.items():
        assert keys.unit_for(character) == (keysym,), character
    above = [c for c in DIRECT if ord(c) > 0xFF]
    assert sorted(above) == sorted(ABOVE_LATIN1)


# --- The three rules ---------------------------------------------------------

def test_the_letters_of_french_split_thirteen_and_eleven():
    # Measured on 2026-09-13: the twenty-four sent in one run arrived exactly,
    # in order. Thirteen took rule 1 and eleven took rule 2, and the split is
    # the acceptance test of the whole design.
    direct = [c for c in FRENCH if len(keys.unit_for(c)) == 1]
    composed = [c for c in FRENCH if len(keys.unit_for(c)) == 2]
    assert "".join(direct) == "äéëïöüçœæñÉÇŒ"
    assert "".join(composed) == "àâèêîôùûÿÀŸ"
    assert len(direct) + len(composed) == len(FRENCH)


def test_a_dead_key_pair_carries_the_dead_key_first():
    # `dead_grave` then `a`, and never the other way round: the dead key opens
    # the composition that the base closes.
    assert keys.unit_for("à") == (DEAD["dead_grave"], DIRECT["a"])


def test_what_the_layout_does_not_hold_is_dropped():
    # These four look like ordinary Latin-1 and are absent from this keyboard.
    # A keysym the layout does not hold arrives nowhere, whatever its value.
    for character in "¨ªº ":
        assert keys.unit_for(character) == (), hex(ord(character))


def test_an_emoji_is_dropped():
    assert keys.unit_for("\U0001F600") == ()


def test_a_newline_is_return_and_not_linefeed():
    # 0xFF0A is what the layout maps `\n` to, and nothing ever measured it.
    # 0xFF0D is what was.
    assert keys.unit_for("\n") == (0xFF0D,)


def test_a_tab_is_dropped_and_counted():
    units, dropped = keys.units_for_text("a\tb")
    assert dropped == 1
    assert units == [(DIRECT["a"],), (DIRECT["b"],)]


def test_a_text_counts_every_character_it_cannot_carry():
    units, dropped = keys.units_for_text("aà\U0001F600¨")
    assert dropped == 2
    assert units == [(DIRECT["a"],), (DEAD["dead_grave"], DIRECT["a"])]


def test_an_empty_text_carries_nothing_and_drops_nothing():
    assert keys.units_for_text("") == ([], 0)


# --- Closing a composition ---------------------------------------------------

def test_a_half_sent_pair_is_closed_by_a_space_alone():
    # A dead key delivered without its base leaves the client composing, and
    # it swallows the next thing the user types. The dead key is already in,
    # so a space completes `<dead_X> <space>` and one character lands. Sending
    # the dead key again would close it too and make the space a second
    # character.
    assert keys.closing_unit(keys.unit_for("à")) == (keys.SPACE,)


def test_a_single_keysym_has_nothing_to_close():
    assert keys.closing_unit(keys.unit_for("a")) is None
    assert keys.closing_unit(()) is None


# --- The hand-written half ---------------------------------------------------

@pytest.mark.skipif(not EVENT_CODES.exists(), reason="no kernel header")
def test_every_evdev_code_matches_the_kernel_header():
    # The only table of this module written by hand, because it maps physical
    # positions that no layout file describes. This is what keeps it honest.
    text = EVENT_CODES.read_text()
    codes = {m.group(1): int(m.group(2)) for m in
             re.finditer(r"^#define\s+(KEY_\w+)\s+(\d+)\s*$", text, re.M)}
    expected = {"ctrl": "KEY_LEFTCTRL", "alt": "KEY_LEFTALT",
                "shift": "KEY_LEFTSHIFT", "super": "KEY_LEFTMETA",
                "-": "KEY_MINUS", "=": "KEY_EQUAL", "[": "KEY_LEFTBRACE",
                "]": "KEY_RIGHTBRACE", "\\": "KEY_BACKSLASH",
                ";": "KEY_SEMICOLON", "'": "KEY_APOSTROPHE", "`": "KEY_GRAVE",
                ",": "KEY_COMMA", ".": "KEY_DOT", "/": "KEY_SLASH",
                "space": "KEY_SPACE", "+": "KEY_KPPLUS", "*": "KEY_KPASTERISK", "escape": "KEY_ESC", "tab": "KEY_TAB",
                "enter": "KEY_ENTER", "backspace": "KEY_BACKSPACE",
                "delete": "KEY_DELETE", "insert": "KEY_INSERT",
                "up": "KEY_UP", "down": "KEY_DOWN",
                "left": "KEY_LEFT", "right": "KEY_RIGHT", "home": "KEY_HOME",
                "end": "KEY_END", "pageup": "KEY_PAGEUP",
                "pagedown": "KEY_PAGEDOWN"}
    for letter in "abcdefghijklmnopqrstuvwxyz":
        expected[letter] = "KEY_" + letter.upper()
    for digit in "0123456789":
        expected[digit] = "KEY_" + digit
    for number in range(1, 13):
        expected[f"f{number}"] = f"KEY_F{number}"
    assert set(keys.EVDEV) == set(expected)
    for name, macro in expected.items():
        assert keys.EVDEV[name] == codes[macro], name


def test_the_legal_set_has_eighty_names():
    # Four modifiers, twenty-six letters, ten digits, fourteen punctuation keys,
    # fourteen named keys, twelve function keys. It is exactly what 24.8 puts
    # on the screen: every legal key has a button, every button is legal.
    assert len(keys.EVDEV) == 4 + 26 + 10 + 14 + 14 + 12 == 80


def test_insert_is_one_hundred_and_ten_and_delete_one_hundred_and_eleven():
    # They sit side by side in the table and in the cluster of a keyboard,
    # and one typed for the other destroys instead of pushing aside.
    assert keys.EVDEV["insert"] == 110
    assert keys.EVDEV["delete"] == 111


def test_the_letter_a_is_thirty_and_not_thirty_eight():
    # 38 is the XKB keycode, eight higher. Sending it would type a `k`.
    assert keys.EVDEV["a"] == 30
    assert keys.EVDEV["c"] == 46


# --- Chords ------------------------------------------------------------------

def test_a_chord_presses_its_modifiers_in_a_fixed_order():
    # The same chord must always produce the same sequence, whatever order the
    # page listed its modifiers in.
    first = keys.chord_codes(["super", "shift", "ctrl", "alt"], "a")
    second = keys.chord_codes(["ctrl", "alt", "shift", "super"], "a")
    assert first == second
    assert first == ([keys.EVDEV[name] for name in keys.MODIFIERS],
                     keys.EVDEV["a"])


def test_a_repeated_modifier_is_pressed_once():
    assert keys.chord_codes(["ctrl", "ctrl"], "c") == ([keys.EVDEV["ctrl"]],
                                                       keys.EVDEV["c"])


def test_no_modifier_at_all_is_a_bare_key():
    assert keys.chord_codes([], "escape") == ([], keys.EVDEV["escape"])
    assert keys.chord_codes(None, "escape") == ([], keys.EVDEV["escape"])


def test_an_upper_case_key_is_refused_and_not_folded():
    # `Shift` is a modifier. Folding `"C"` to `"c"` would hide a broken client
    # and give `shift` two meanings in the same message.
    assert keys.chord_codes([], "C") is None


def test_a_modifier_is_never_the_key():
    # It would be a modifier with nothing to modify, and no button produces it.
    for name in keys.MODIFIERS:
        assert keys.chord_codes([], name) is None


def test_an_unknown_name_is_refused_on_both_sides():
    assert keys.chord_codes(["hyper"], "a") is None
    assert keys.chord_codes([], "f13") is None
    assert keys.chord_codes([], "") is None


def test_a_mods_that_is_not_a_list_is_refused():
    # A string is iterable, so `"ctrl"` would loop over four letters and the
    # refusal would come from the wrong place — or not at all.
    assert keys.chord_codes("ctrl", "a") is None
    assert keys.chord_codes(42, "a") is None
    assert keys.chord_codes([7], "a") is None


def test_a_key_that_is_not_a_string_is_refused():
    assert keys.chord_codes([], 30) is None
    assert keys.chord_codes([], None) is None


def test_the_cap_of_a_text_is_four_thousand_and_ninety_six():
    assert keys.MAX_TEXT == 4096
