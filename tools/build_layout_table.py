"""Generator: the keyboard of this PC, read from its layout.

**Run by hand, output committed.** The design says it in as many words
(spec 24.3): DeskRTC is written for ONE keyboard, `us(altgr-intl)`. Rather
than maintain that knowledge by hand — which is how `™` was forgotten and how
eight Latin-1 characters were promised and never delivered — the tables are
read straight from the layout of the machine.

It prints **a whole Python module**, docstring included:

    python tools/build_layout_table.py > src/deskrtc/layout.py

Commit what comes out, unchanged. `tests/test_keys.py` runs this generator
again and compares it byte for byte with the committed file, so a hand-written
edit fails the suite — and so does a keyboard changed on the machine without
the file being regenerated. That test is the whole reason the tables are a
module of their own instead of three blocks pasted into `keys.py`.

It reads `/etc/default/keyboard` for the layout, compiles it with
`libxkbcommon` through `ctypes`, walks every key at every level, and reads the
Compose file of the session for the pairs. It needs no portal, no session, no
display: it only reads files. It is NOT a probe.

Re-run it the day the keyboard of the PC changes.
"""
from __future__ import annotations

import ctypes
import pathlib
import re
import sys
import unicodedata

XKB = ctypes.CDLL("libxkbcommon.so.0")

# **Every pointer argument is declared.** Without `argtypes`, `ctypes` passes a
# Python int as a C `int` — thirty-two bits — and truncates the address of the
# keymap. It works on this machine by accident: `/usr/bin/python3.14` is
# non-PIE, so the heap sits below 2 GB. On a PIE Python — Fedora, Arch, most
# recent Ubuntu — the heap is around 0x55…, and the very first call segfaults.
# `MALLOC_MMAP_THRESHOLD_=1` reproduces it here. The generator is meant to be
# re-run on another machine (24.3), so this is not a detail.
KEYMAP = ctypes.c_void_p
KEYCODE = ctypes.c_uint32
KEYSYM = ctypes.c_uint32

XKB.xkb_context_new.restype = ctypes.c_void_p
XKB.xkb_context_new.argtypes = [ctypes.c_int]
XKB.xkb_keymap_new_from_names.restype = KEYMAP
XKB.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.c_int]
XKB.xkb_keymap_min_keycode.restype = KEYCODE
XKB.xkb_keymap_min_keycode.argtypes = [KEYMAP]
XKB.xkb_keymap_max_keycode.restype = KEYCODE
XKB.xkb_keymap_max_keycode.argtypes = [KEYMAP]
XKB.xkb_keymap_num_levels_for_key.restype = ctypes.c_uint32
XKB.xkb_keymap_num_levels_for_key.argtypes = [KEYMAP, KEYCODE, ctypes.c_uint32]
XKB.xkb_keymap_key_get_syms_by_level.restype = ctypes.c_int
XKB.xkb_keymap_key_get_syms_by_level.argtypes = [
    KEYMAP, KEYCODE, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.POINTER(ctypes.POINTER(KEYSYM))]
XKB.xkb_keysym_to_utf32.restype = ctypes.c_uint32
XKB.xkb_keysym_to_utf32.argtypes = [KEYSYM]
XKB.xkb_keysym_get_name.restype = ctypes.c_int
XKB.xkb_keysym_get_name.argtypes = [KEYSYM, ctypes.c_char_p, ctypes.c_size_t]
XKB.xkb_keysym_from_name.restype = KEYSYM
XKB.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]


class Names(ctypes.Structure):
    _fields_ = [("rules", ctypes.c_char_p), ("model", ctypes.c_char_p),
                ("layout", ctypes.c_char_p), ("variant", ctypes.c_char_p),
                ("options", ctypes.c_char_p)]


def configured() -> tuple[str, str, str, str]:
    """Layout, variant, model and OPTIONS, from `/etc/default/keyboard`.

    The options are the fourth, and they are the one a first draft dropped:
    without them a table is silently wrong for anybody using
    `lv3:ralt_switch` or `caps:swapescape`.
    """
    values = {}
    path = pathlib.Path("/etc/default/keyboard")
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip().strip('"')
    return (values.get("XKBLAYOUT", "us"), values.get("XKBVARIANT", ""),
            values.get("XKBMODEL", "pc105"), values.get("XKBOPTIONS", ""))


#: Where the compose sequences of the session live.
COMPOSE = pathlib.Path("/usr/share/X11/locale/en_US.UTF-8/Compose")

#: `<dead_grave> <a>\t\t\t: "à"\tagrave # LATIN SMALL LETTER A WITH GRAVE`
#:
#: Two keys, one character, and then a keysym name and a comment that the
#: pattern has to let go. Anchoring on the end of the line matched nothing at
#: all. A line with THREE keys does not match, and that is wanted: a two-key
#: pair is the only thing rule 2 of 24.4 can send.
PAIR = re.compile(r'^\s*<(dead_\w+)>\s*<(\w+)>\s*:\s*"(.)"')


def compositions(dead: dict[str, int],
                 direct: dict[str, int]) -> dict[str, tuple[str, str]]:
    """Character to the (dead key, base character) pair that produces it.

    Only the pairs this keyboard can actually type: the dead key has to be on
    it, and so has the base. A pair whose base is unreachable is a pair the
    user could never enter by hand either.
    """
    if not COMPOSE.exists():
        print(f"# WARNING: {COMPOSE} missing, COMPOSED is empty.")
        return {}
    by_keysym = {}
    for character, keysym in direct.items():
        by_keysym.setdefault(keysym, character)
    pairs: dict[str, tuple[str, str]] = {}
    for line in COMPOSE.read_text(errors="replace").splitlines():
        found = PAIR.match(line)
        if found is None:
            continue
        name, base_name, result = found.groups()
        if name not in dead:
            continue
        base_keysym = XKB.xkb_keysym_from_name(base_name.encode(), 0)
        base = by_keysym.get(base_keysym)
        if base is None or result in direct:
            # A character `DIRECT` already carries needs no pair: rule 1 wins.
            continue
        pairs.setdefault(result, (name, base))
    return pairs


def keysym_name(keysym: int) -> str:
    buffer = ctypes.create_string_buffer(64)
    if XKB.xkb_keysym_get_name(keysym, buffer, 64) <= 0:
        return ""
    return buffer.value.decode()


def main() -> None:
    layout, variant, model, options = configured()
    context = XKB.xkb_context_new(0)
    # **`XKBOPTIONS` is passed too.** Ignoring it produced a table that was
    # silently wrong for anybody using `lv3:ralt_switch`, `caps:swapescape` or
    # a `compose:` option — and silently right here, where the file holds "".
    names = Names(b"evdev", model.encode(), layout.encode(),
                  variant.encode() or None, options.encode() or None)
    keymap = XKB.xkb_keymap_new_from_names(context, ctypes.byref(names), 0)
    if not keymap:
        sys.exit(f"could not compile {layout}({variant})")

    # Character -> keysym. Two exclusions and one tie-break, and each of them
    # comes from a table that was wrong before it:
    #
    # - **control characters are skipped.** The layout maps `\t` to `Tab`,
    #   `\n` to `Linefeed` (0xFF0A, NOT the `Return` 0xFF0D that was measured)
    #   and `\x7f` to `Delete`. A table that held them would make the text
    #   path send a tab the design says it drops, and a `Linefeed` nothing ever
    #   tried;
    # - **the keypad is skipped.** `KP_Multiply` sits at level 1 of its own key
    #   while `*` sits at level 2 of the `8` key, so the keypad won every
    #   comparison and `*` and `+` — two of the commonest ASCII symbols — left
    #   through the numeric pad;
    # - the lowest level wins, and the lowest keycode breaks a tie, so the
    #   table does not depend on the order the keymap is walked in.
    direct: dict[str, int] = {}
    dead: dict[str, int] = {}
    first_level: dict[str, tuple[int, int]] = {}

    lowest = XKB.xkb_keymap_min_keycode(keymap)
    highest = XKB.xkb_keymap_max_keycode(keymap)
    for keycode in range(lowest, highest + 1):
        for level in range(XKB.xkb_keymap_num_levels_for_key(keymap, keycode, 0)):
            syms = ctypes.POINTER(ctypes.c_uint32)()
            count = XKB.xkb_keymap_key_get_syms_by_level(
                keymap, keycode, 0, level, ctypes.byref(syms))
            for index in range(count):
                keysym = syms[index]
                name = keysym_name(keysym)
                if name.startswith("dead_"):
                    dead.setdefault(name, keysym)
                    continue
                if name.startswith("KP_"):
                    continue
                point = XKB.xkb_keysym_to_utf32(keysym)
                if not point or point < 0x20 or point == 0x7F:
                    continue
                character = chr(point)
                if character in first_level:
                    if first_level[character] < (level, keycode):
                        continue
                direct[character] = keysym
                first_level[character] = (level, keycode)

    print('"""The keyboard of THIS PC, read from its layout. **Generated.**')
    print()
    print("Do not edit. Run `python tools/build_layout_table.py > "
          "src/deskrtc/layout.py`")
    print("and commit what comes out. `tests/test_keys.py` runs the generator "
          "again and")
    print("compares, so a hand-written change fails the suite.")
    print()
    print(f"Source: {layout}({variant}), model {model}, options {options!r}.")
    print(f"{len(direct)} characters, {len(dead)} dead keys, "
          f"{len(compositions(dead, direct))} composed pairs.")
    print()
    print("The rules that USE these tables are in `keys.py`, and the design "
          "is section")
    print('24 of the specification.')
    print('"""')
    print()
    print("#: Character to keysym, one call each.")
    print("DIRECT = {")
    for character in sorted(direct, key=ord):
        keysym = direct[character]
        shown = unicodedata.name(character, "?")
        print(f"    {character!r}: {keysym:#06x},  # {shown}")
    print("}")
    print()
    print("#: Name of a dead key to its keysym.")
    print("DEAD = {")
    for name in sorted(dead):
        print(f"    {name!r}: {dead[name]:#06x},")
    print("}")
    print()

    # **The pairs that really compose.** Reading a combining mark out of the
    # Unicode decomposition is not enough: it says which dead key LOOKS right,
    # not what the client will produce. The angstrom sign U+212B decomposes
    # into `A` plus U+030A, `dead_abovering` is on this keyboard and so is
    # `A` — and `<dead_abovering> <A>` produces U+00C5, a DIFFERENT character
    # that merely looks the same. The decomposition route would type the wrong
    # letter, in silence. The Compose file has no pair for U+212B, so reading
    # it drops the character and counts it, which is the honest answer.
    composed = compositions(dead, direct)
    print("#: Character to the (dead key, base character) pair that types it.")
    print(f"#: Read from {COMPOSE}.")
    print("COMPOSED = {")
    for character in sorted(composed, key=ord):
        name, base = composed[character]
        shown = unicodedata.name(character, "?")
        print(f"    {character!r}: ({name!r}, {base!r}),  # {shown}")
    print("}")


main()
