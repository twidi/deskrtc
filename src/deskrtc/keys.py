"""From a character to keysyms, and from a chord to evdev codes.

**Pure computation.** No D-Bus, no portal, no clock: this module answers
questions about the keyboard of the PC and nothing else. `inject.py` is what
sends the answers.

The design is section 24 of the specification, and its three measured facts
are the reason this module has two halves that never meet:

- the compositor resolves a **keysym** into the right key and presses the
  modifiers that reach it, so text can ignore the remote layout — but a keysym
  **wipes any modifier being held**, so text can never carry one;
- a **keycode** touches no modifier, so a chord goes that way, entirely.

The tables of the layout live in `layout.py` and are **generated**
(`tools/build_layout_table.py`). The table below is the only one written by
hand, because it maps physical positions, which no layout file describes.
"""
from __future__ import annotations

from .layout import COMPOSED, DEAD, DIRECT

#: Longest text accepted in one message, in code points (24.7).
MAX_TEXT = 4096

#: `Return`, written here and not read from `DIRECT`.
#:
#: The generated table holds no control character on purpose (24.3): the
#: layout maps `\n` to `Linefeed` (0xFF0A), which nothing ever measured, and
#: `Return` (0xFF0D) is what was.
RETURN = 0xFF0D

#: The space, used to close a composition a failed base left open (24.4).
SPACE = 0x0020

#: The four modifiers, in the order a chord presses them. The order is fixed
#: so that the same chord always produces the same sequence.
MODIFIERS = ("ctrl", "alt", "shift", "super")

#: Name to **evdev** code, `KEY_A` being 30 and not the 38 of XKB.
#:
#: Written by hand, and checked against `/usr/include/linux/input-event-codes.h`
#: by `tests/test_keys.py`. Eighty names: the four modifiers, the
#: twenty-six letters, the ten digits, fourteen punctuation keys, fourteen named
#: keys and twelve function keys. It is exactly what 24.8 puts on the screen.
EVDEV = {
    'ctrl': 29,  # KEY_LEFTCTRL
    'alt': 56,  # KEY_LEFTALT
    'shift': 42,  # KEY_LEFTSHIFT
    'super': 125,  # KEY_LEFTMETA
    '-': 12,  # KEY_MINUS
    '=': 13,  # KEY_EQUAL
    '[': 26,  # KEY_LEFTBRACE
    ']': 27,  # KEY_RIGHTBRACE
    '\\': 43,  # KEY_BACKSLASH
    ';': 39,  # KEY_SEMICOLON
    "'": 40,  # KEY_APOSTROPHE
    '`': 41,  # KEY_GRAVE
    ',': 51,  # KEY_COMMA
    '.': 52,  # KEY_DOT
    '/': 53,  # KEY_SLASH
    'space': 57,  # KEY_SPACE
    # `+` and `*` are the KEYPAD keys, not `Shift`+`=` and `Shift`+`8`: a
    # chord touches no modifier it was not given, so the shifted way would
    # need a `Shift` the user never armed, and it would move with the layout
    # of the PC. The keypad keys give the same character on every layout,
    # whatever the state of NumLock, and applications read `Ctrl`+`+` and
    # `Ctrl`+`*` from them (zoom).
    '+': 78,  # KEY_KPPLUS
    '*': 55,  # KEY_KPASTERISK
    'escape': 1,  # KEY_ESC
    'tab': 15,  # KEY_TAB
    'enter': 28,  # KEY_ENTER
    'backspace': 14,  # KEY_BACKSPACE
    'delete': 111,  # KEY_DELETE
    'insert': 110,  # KEY_INSERT
    'up': 103,  # KEY_UP
    'down': 108,  # KEY_DOWN
    'left': 105,  # KEY_LEFT
    'right': 106,  # KEY_RIGHT
    'home': 102,  # KEY_HOME
    'end': 107,  # KEY_END
    'pageup': 104,  # KEY_PAGEUP
    'pagedown': 109,  # KEY_PAGEDOWN
    'a': 30,  # KEY_A
    'b': 48,  # KEY_B
    'c': 46,  # KEY_C
    'd': 32,  # KEY_D
    'e': 18,  # KEY_E
    'f': 33,  # KEY_F
    'g': 34,  # KEY_G
    'h': 35,  # KEY_H
    'i': 23,  # KEY_I
    'j': 36,  # KEY_J
    'k': 37,  # KEY_K
    'l': 38,  # KEY_L
    'm': 50,  # KEY_M
    'n': 49,  # KEY_N
    'o': 24,  # KEY_O
    'p': 25,  # KEY_P
    'q': 16,  # KEY_Q
    'r': 19,  # KEY_R
    's': 31,  # KEY_S
    't': 20,  # KEY_T
    'u': 22,  # KEY_U
    'v': 47,  # KEY_V
    'w': 17,  # KEY_W
    'x': 45,  # KEY_X
    'y': 21,  # KEY_Y
    'z': 44,  # KEY_Z
    '0': 11,  # KEY_0
    '1': 2,  # KEY_1
    '2': 3,  # KEY_2
    '3': 4,  # KEY_3
    '4': 5,  # KEY_4
    '5': 6,  # KEY_5
    '6': 7,  # KEY_6
    '7': 8,  # KEY_7
    '8': 9,  # KEY_8
    '9': 10,  # KEY_9
    'f1': 59,  # KEY_F1
    'f2': 60,  # KEY_F2
    'f3': 61,  # KEY_F3
    'f4': 62,  # KEY_F4
    'f5': 63,  # KEY_F5
    'f6': 64,  # KEY_F6
    'f7': 65,  # KEY_F7
    'f8': 66,  # KEY_F8
    'f9': 67,  # KEY_F9
    'f10': 68,  # KEY_F10
    'f11': 87,  # KEY_F11
    'f12': 88,  # KEY_F12
}


def unit_for(character: str) -> tuple[int, ...]:
    """The keysyms that type one character, or `()` when none can.

    The three rules of 24.4, in order. A **unit** is what the injector sends
    whole: one keysym, or a dead key and its base. Splitting a pair would
    leave the client composing and eating the next thing typed.
    """
    if character == "\n":
        return (RETURN,)
    keysym = DIRECT.get(character)
    if keysym is not None:
        return (keysym,)
    pair = COMPOSED.get(character)
    if pair is not None:
        name, base = pair
        return (DEAD[name], DIRECT[base])
    return ()


def units_for_text(text: str) -> tuple[list[tuple[int, ...]], int]:
    """Every unit of a text, and how many characters no rule carries.

    `\\t` is dropped like anything else: a tab in a text area is a formatting
    accident far more often than an intention, and the bar has a real `Tab`.
    """
    units: list[tuple[int, ...]] = []
    dropped = 0
    for character in text:
        unit = unit_for(character)
        if unit:
            units.append(unit)
        else:
            dropped += 1
    return units, dropped


def closing_unit(unit: tuple[int, ...]) -> tuple[int, ...] | None:
    """How to shut the composition a half-sent pair left open (24.4).

    **A space, and nothing else.** The dead key already went through, so the
    client is composing: the space completes `<dead_X> <space>`, which all
    seventeen dead keys of this layout have, and one visible character lands
    in the field. Fourteen give a spacing accent; `dead_belowdot`,
    `dead_hook` and `dead_horn` give a combining mark, visible all the same.

    Sending the dead key AGAIN first would close the composition too —
    `<dead_X> <dead_X>` is also a pair — and the space would then be a plain
    space. Two characters to delete where one is enough.
    """
    if len(unit) != 2:
        return None
    return (SPACE,)


def chord_codes(mods, key) -> tuple[list[int], int] | None:
    """Evdev codes of a chord, or `None` when the message is refused.

    Returns the modifiers **in the order they are pressed** and the code of
    the key. The caller presses the modifiers, presses the key, releases the
    key, then releases the modifiers in reverse (24.5).

    A modifier is never a `key`: it would be a modifier with nothing to
    modify, no button produces it, and it would give `shift` two meanings in
    one message. The case is refused, not folded.

    Case is refused too, for the same reason: `Shift` is a modifier, so `"C"`
    is a broken client and guessing would hide the bug.
    """
    if mods is None:
        mods = []
    if isinstance(mods, str) or not isinstance(mods, (list, tuple)):
        return None
    wanted = set()
    for name in mods:
        if not isinstance(name, str) or name not in MODIFIERS:
            return None
        wanted.add(name)
    if not isinstance(key, str) or key in MODIFIERS:
        return None
    code = EVDEV.get(key)
    if code is None:
        return None
    return [EVDEV[name] for name in MODIFIERS if name in wanted], code
