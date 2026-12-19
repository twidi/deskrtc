"""What the page really LOOKS like, rendered by a real browser.

The JavaScript harness models the DOM; it computes no style. Two defects went
straight through it because of that, and both were invisible to every other
test:

- `display: flex` of the author beats `[hidden]` of the browser, so the
  keyboard pane was painted at every page load, over the video;
- a flex child with `overflow: auto` gets an automatic minimum size of zero,
  so the keypad collapsed to 0 px on a phone with its software keyboard up,
  and the rows that cannot shrink pushed Send and Clear out of the pane.

Neither is expressible in `fake-dom.mjs`. So this file renders `index.html` in
headless Chrome and measures. It is skipped where Chrome is not installed,
which keeps the suite portable — and it is the only place that can catch this
class of defect.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
WEB = pathlib.Path(__file__).resolve().parent.parent / "src" / "deskrtc" / "web"

pytestmark = pytest.mark.skipif(CHROME is None, reason="no Chrome to render in")


def render(script: str, width: int, height: int) -> dict:
    """Runs `script` inside `index.html` and returns what it prints.

    The module scripts are stripped: they would open a WebSocket. Everything
    the measurement needs is built by `script` itself.
    """
    page = re.sub(r"<script[\s\S]*?</script>", "",
                  (WEB / "index.html").read_text())
    page = page.replace("</body>", f"<script>{script}</script></body>")
    with_script = pathlib.Path("/tmp/deskrtc-layout-test.html")
    with_script.write_text(page)
    done = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
         f"--window-size={width},{height}", "--virtual-time-budget=2000",
         "--dump-dom", "--enable-logging=stderr", str(with_script)],
        capture_output=True, text=True, timeout=120)
    for line in done.stderr.splitlines():
        if '"measured"' in line:
            return json.loads(line[line.index("{"):line.rindex("}") + 1])
    raise AssertionError(f"the page printed nothing: {done.stderr[-400:]}")


#: Builds the rows the way `panel.js` does, and names what the tests measure.
#:
#: The labels are the real ones: the widths they take are what decides
#: whether a row wraps, and a row of `xxx` would measure nothing.
BUILD = """
const pane = document.getElementById('keyboard-pane');
const board = document.getElementById('keyboard-board');
const pad = document.getElementById('keyboard-pad');
const add = (id, names) => {
  const row = document.getElementById(id);
  for (const name of names) {
    const button = document.createElement('button');
    button.textContent = name;
    button.dataset.key = name;
    row.appendChild(button);
  }
};
add('keyboard-mods', ['Ctrl', 'Alt', 'Shift', 'Super']);
add('keyboard-edit', ['Esc', 'Tab', '\u23CE']);
add('keyboard-nav', ['home', 'up', 'pageup', 'left', 'right',
                     'end', 'down', 'pagedown',
                     'insert', 'delete', 'backspace']);
add('keyboard-function',
    ['F1','F2','F3','F4','F5','F6','F7','F8','F9','F10','F11','F12']);
add('keyboard-pad', [...'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
                     '-','=','[',']','\\\\',';',"'",'`',',','.','/','Space','+','*']);
// `Show more` is what opens the board, and the pane starts folded (24.6).
board.hidden = false;
// The navigation cluster carries its real labels, placed by `data-key`.
for (const [key, label] of [['home','Home'],['pageup','PgUp'],['end','End'],
                            ['pagedown','PgDn'],['up','\u2191'],
                            ['left','\u2190'],['down','\u2193'],
                            ['right','\u2192'],['insert','Ins'],
                            ['delete','Del'],['backspace','\u232B']]) {
  document.querySelector(`#keyboard-nav [data-key="${key}"]`)
    .textContent = label;
}
"""


def test_the_pane_and_the_keypad_are_invisible_until_they_are_shown():
    # `[hidden]` of the user agent is a NORMAL declaration: any author rule
    # with a `display` beats it. Without the two `[hidden]` rules the pane was
    # an opaque strip at the top of the video, over `#zone`, from the first
    # paint — and it swallowed every touch there.
    measured = render(BUILD + """
      console.log(JSON.stringify({measured: true,
        pane: getComputedStyle(pane).display,
        pad: getComputedStyle(pad).display,
        panel: getComputedStyle(document.getElementById('panel')).display}));
    """, 412, 915)
    assert measured["pane"] == "none"
    assert measured["pad"] == "none"
    # The reference: an element that was already hidden correctly.
    assert measured["panel"] == "none"


def test_send_stays_reachable_with_the_software_keyboard_up():
    # 412 x 550 is a phone in portrait with its software keyboard open: the
    # visual viewport the pane is clamped into (24.6). Its content — the
    # keypad included — is far taller than that, so something has to give.
    #
    # It must not be the keypad, which a flex child with `overflow: auto`
    # collapses to zero, and it must not be Send, which used to end up 24 px
    # below the visible area with nothing able to touch it.
    #
    # The placement is the one `placePane()` computes, written out here: cap
    # the height at the band less the margins, then put the pane at the
    # bottom of the band.
    measured = render(BUILD + """
      pane.hidden = false; pad.hidden = false;
      pane.style.maxHeight = Math.max(160, 550 - 16) + 'px';
      pane.style.left = '8px';
      pane.style.top = (550 - pane.offsetHeight - 8) + 'px';
      const send = document.getElementById('keyboard-send');
      const box = send.getBoundingClientRect();
      const under = document.elementFromPoint(box.left + 10, box.top + 10);
      console.log(JSON.stringify({measured: true,
        padHeight: Math.round(pad.getBoundingClientRect().height),
        paneHeight: Math.round(pane.getBoundingClientRect().height),
        paneWidth: Math.round(pane.getBoundingClientRect().width),
        paneBottom: Math.round(pane.getBoundingClientRect().bottom),
        sendBottom: Math.round(box.bottom),
        under: under ? under.id : null}));
    """, 412, 550)
    # The keypad exists: a keypad of zero height is a keypad with no shortcut.
    assert measured["padHeight"] > 0
    # The cap held, and the pane is inside the band it was given.
    assert measured["paneHeight"] <= 550 - 16
    assert measured["paneBottom"] <= 550 - 8
    # A fixed width, which is what makes it a window and not a strip.
    assert measured["paneWidth"] == 340
    # Send is inside the visible area, and it is what a finger would touch.
    assert measured["sendBottom"] <= 550
    assert measured["under"] == "keyboard-send"


def test_the_pane_takes_the_height_of_its_content_when_it_fits():
    # **The cap is a cap, not a height** (24.6). The pane only reaches it when
    # the content cannot fit, and that is what lets a finger on its background
    # mean one thing — move the window — instead of two.
    #
    # 412 x 915 is the phone with its software keyboard closed, which is the
    # state the keypad is normally read in: touching a key of the pane takes
    # the focus off the text area and closes the software keyboard.
    measured = render(BUILD + """
      pane.hidden = false; pad.hidden = false;
      pane.style.maxHeight = Math.max(160, 915 - 16) + 'px';
      pane.style.left = '8px';
      pane.style.top = '8px';
      console.log(JSON.stringify({measured: true,
        paneHeight: Math.round(pane.getBoundingClientRect().height),
        boardScroll: board.scrollHeight,
        boardClient: board.clientHeight}));
    """, 412, 915)
    # Nothing is cut off and nothing has to be scrolled to.
    assert measured["boardScroll"] <= measured["boardClient"]
    # And the pane is shorter than its cap, so it took its content's height.
    assert measured["paneHeight"] < 915 - 16


def test_the_report_line_takes_its_place_back_when_it_speaks():
    # It is out of the column while it says nothing, and that must not be a
    # one-way trip: a sentence nobody can read is worse than a gap.
    measured = render(BUILD + """
      pane.hidden = false;
      const report = document.getElementById('keyboard-report');
      report.textContent = '3 characters not sent';
      const r = report.getBoundingClientRect();
      console.log(JSON.stringify({measured: true,
        height: Math.round(r.height),
        display: getComputedStyle(report).display}));
    """, 412, 915)
    assert measured["display"] != "none"
    assert measured["height"] >= 12


def test_every_key_is_in_the_part_that_scrolls():
    # The text area and its two icons keep their place, and nothing else
    # does: the cluster alone is 148 px that a phone in landscape has not
    # got (24.8).
    measured = render(BUILD + """
      pane.hidden = false; pad.hidden = false;
      const inBoard = (id) => board.contains(document.getElementById(id));
      console.log(JSON.stringify({measured: true,
        cluster: inBoard('keyboard-cluster'),
        nav: inBoard('keyboard-nav'),
        mods: inBoard('keyboard-mods'),
        fn: inBoard('keyboard-function'),
        pad: inBoard('keyboard-pad'),
        text: inBoard('keyboard-text'),
        send: inBoard('keyboard-send')}));
    """, 412, 915)
    for key in ["cluster", "nav", "mods", "fn", "pad"]:
        assert measured[key] is True, key
    for fixed in ["text", "send"]:
        assert measured[fixed] is False, fixed


def test_only_the_board_gives_way_when_the_band_shrinks():
    # 412 x 300 is a phone in landscape with its software keyboard up. The
    # text area and its two icons keep their place; the board takes what is
    # left and scrolls the rest, the cluster included.
    #
    # This is the defect of the docked pane turned around: what collapsed
    # then is what must give way now, and what was pushed out of the box then
    # is what must not move now.
    measured = render(BUILD + """
      pane.hidden = false; pad.hidden = false;
      pane.style.maxHeight = Math.max(160, 300 - 16) + 'px';
      pane.style.left = '8px';
      pane.style.top = (300 - pane.offsetHeight - 8) + 'px';
      const send = document.getElementById('keyboard-send');
      const box = send.getBoundingClientRect();
      const under = document.elementFromPoint(box.left + 10, box.top + 10);
      const mods = document.getElementById('keyboard-mods')
        .getBoundingClientRect();
      console.log(JSON.stringify({measured: true,
        paneHeight: Math.round(pane.getBoundingClientRect().height),
        boardClient: board.clientHeight,
        boardScroll: board.scrollHeight,
        sendBottom: Math.round(box.bottom),
        modsTop: Math.round(mods.top),
        under: under ? under.id : null}));
    """, 412, 300)
    # The cap held.
    assert measured["paneHeight"] <= 300 - 16
    # The board is the one that gave way, and it scrolls what it cannot show.
    assert measured["boardScroll"] > measured["boardClient"]
    # Send stayed on the screen, which is the whole point of keeping it out
    # of the board.
    assert measured["sendBottom"] <= 300
    assert measured["under"] == "keyboard-send"
    # And the cluster is inside what scrolls, so it starts at the top of the
    # board and the rest is reached by scrolling.
    assert measured["modsTop"] <= 300


def test_the_drag_surfaces_and_the_scroller_do_not_overlap():
    # The browser keeps the strictest `touch-action` it finds between the
    # finger and the box that scrolls, and it stops AT that box. So the pane
    # can refuse every native gesture — it is dragged — as long as the box
    # that scrolls is BELOW it and allows the vertical pan itself.
    #
    # `#keyboard-board` is that box. A `none` on it, or a drag surface placed
    # inside it, and the keys can no longer be scrolled to.
    measured = render(BUILD + """
      pane.hidden = false;
      const key = document.getElementById('keyboard-edit').firstElementChild;
      console.log(JSON.stringify({measured: true,
        pane: getComputedStyle(pane).touchAction,
        board: getComputedStyle(board).touchAction,
        key: getComputedStyle(key).touchAction,
        paneOverflow: getComputedStyle(pane).overflowY,
        boardOverflow: getComputedStyle(board).overflowY,
        text: getComputedStyle(
          document.getElementById('keyboard-text')).touchAction}));
    """, 412, 915)
    assert measured["pane"] == "none"
    assert measured["board"] == "pan-y"
    assert measured["key"] == "manipulation"
    assert measured["text"] == "auto"
    # And only one of the two scrolls, or a finger would not know which.
    assert measured["paneOverflow"] == "hidden"
    assert measured["boardOverflow"] == "auto"


def test_the_square_of_the_caret_is_the_square_of_a_keypad():
    # The arrangement of a numeric keypad, which is what the user asked for:
    # `Home` `Up` `PgUp` / `Left` · `Right` / `End` `Down` `PgDn`, the middle
    # EMPTY, and a fourth row of `Backspace` `Del` `Ins` under it. Eleven
    # `grid-area` rules, and a style sheet is the only thing that can be
    # asked whether they hold.
    measured = render(BUILD + """
      pane.hidden = false;
      const nav = document.getElementById('keyboard-nav');
      const box = (key) => {
        const r = document.querySelector(
          `#keyboard-nav [data-key="${key}"]`).getBoundingClientRect();
        return [Math.round(r.left), Math.round(r.top),
                Math.round(r.width), Math.round(r.height)];
      };
      const b = nav.getBoundingClientRect();
      // What sits at the middle of the square: nothing but the grid itself.
      const middle = document.elementFromPoint(
        Math.round(b.left + b.width / 2), Math.round(b.top + b.height * 3 / 8));
      const out = {measured: true, middle: middle ? middle.id : null};
      for (const key of ['home', 'up', 'pageup', 'left', 'right', 'end',
                         'down', 'pagedown', 'insert', 'delete',
                         'backspace']) out[key] = box(key);
      console.log(JSON.stringify(out));
    """, 412, 915)
    m = measured
    columns = [[m[k][0] for k in row] for row in
               (["home", "left", "end", "insert"],
                ["up", "down", "delete"],
                ["pageup", "right", "pagedown", "backspace"])]
    # Three columns, each one aligned with itself, left to right.
    for column in columns:
        assert len(set(column)) == 1, column
    assert columns[0][0] < columns[1][0] < columns[2][0]
    # Four rows, each one aligned with itself, top to bottom.
    rows = [[m[k][1] for k in row] for row in
            (["home", "up", "pageup"], ["left", "right"],
             ["end", "down", "pagedown"], ["insert", "delete", "backspace"])]
    for row in rows:
        assert len(set(row)) == 1, row
    assert rows[0][0] < rows[1][0] < rows[2][0] < rows[3][0]
    # **The middle is empty**, and it is the widest drag surface of the pane.
    assert m["middle"] == "keyboard-nav"


def test_send_and_clear_stand_in_a_column_beside_the_text():
    # Asked for after using it: two icons, one over the other, on the right
    # of the box — and the box takes the height they make. The wide gap that
    # used to separate them from the text goes with the change: they are no
    # longer under it, so there is nothing to separate.
    measured = render(BUILD + """
      pane.hidden = false;
      const r = (id) => {
        const b = document.getElementById(id).getBoundingClientRect();
        return {left: Math.round(b.left), top: Math.round(b.top),
                right: Math.round(b.right), bottom: Math.round(b.bottom),
                height: Math.round(b.height)};
      };
      console.log(JSON.stringify({measured: true,
        text: r('keyboard-text'), send: r('keyboard-send'),
        clear: r('keyboard-clear'), actions: r('keyboard-actions'),
        report: r('keyboard-report'), strip: r('keyboard-strip'),
        more: r('keyboard-more'), grip: r('keyboard-grip'),
        cluster: r('keyboard-cluster')}));
    """, 412, 915)
    m = measured
    # The two buttons are on the right of the box, and in a column.
    assert m["send"]["left"] >= m["text"]["right"]
    assert m["send"]["left"] == m["clear"]["left"]
    assert m["clear"]["top"] >= m["send"]["bottom"]
    # The box takes the height of the column, which is what `stretch` does.
    assert m["text"]["height"] == m["actions"]["height"]
    assert m["text"]["height"] >= 2 * 34
    # **And what follows the box starts one padding below it**, not one
    # padding plus an empty report line plus two gaps. The report says
    # nothing here, so it is not in the column at all.
    assert m["report"]["height"] == 0
    assert m["strip"]["top"] - m["text"]["bottom"] == 8
    assert m["cluster"]["top"] - m["strip"]["bottom"] == 8
    # The strip: what opens the keys on the left, what drags on the right.
    assert m["more"]["left"] < m["grip"]["left"]
    assert m["grip"]["right"] <= m["strip"]["right"]
    # And a wide empty middle between them, which drags too.
    assert m["grip"]["left"] - m["more"]["right"] >= 80


def test_the_eye_is_drawn_and_its_bar_follows_the_state():
    # The only icon of this page that is drawn rather than written: no glyph
    # of Unicode has the shape of an eye but the emoji, which stays in
    # colour (29). Its bar is the STATE, and the style sheet is what takes it
    # off — which no unit test can see, because `fake-dom.mjs` computes no
    # style and holds no SVG.
    measured = render("""
      const pane = document.getElementById('keyboard-pane');
      pane.hidden = false;
      const eye = document.getElementById('keyboard-reveal');
      eye.hidden = false;
      const svg = eye.querySelector('svg');
      const slash = eye.querySelector('.slash');
      const read = () => ({
        slash: getComputedStyle(slash).display,
        stroke: getComputedStyle(svg).stroke,
        colour: getComputedStyle(eye).color,
        background: getComputedStyle(eye).backgroundColor,
        width: Math.round(svg.getBoundingClientRect().width)});
      const both = () => {
        eye.setAttribute('aria-pressed', 'false');
        const hidden = read();
        eye.setAttribute('aria-pressed', 'true');
        const shown = read();
        return {hidden, shown};
      };
      document.documentElement.dataset.theme = 'dark';
      const dark = both();
      document.documentElement.dataset.theme = 'light';
      const light = both();
      const dim = getComputedStyle(
        document.getElementById('keyboard-more')).color;
      console.log(JSON.stringify({measured: true, dark, light, dim,
        hidden: dark.hidden, shown: dark.shown}));
    """, 412, 915)
    # Hidden: the bar is there. Shown: it is gone.
    assert measured["hidden"]["slash"] != "none"
    assert measured["shown"]["slash"] == "none"
    # **It must be SEEN, in both themes and in both states.** Comparing the
    # stroke to the colour of the button was not enough: a rule of two ids
    # outranked the inversion of `aria-pressed`, so the background inverted
    # and the colour did not — light on light in the dark theme, dark on dark
    # in the light one. The icon vanished and this test passed.
    for theme in ("dark", "light"):
        for state in ("hidden", "shown"):
            read = measured[theme][state]
            assert read["stroke"] == read["colour"], (theme, state)
            assert read["stroke"] != read["background"], (theme, state)
    # And it is FULL colour, not the dim one of the labels beside it: it is
    # an action, not a word, and at their colour it was barely visible.
    assert measured["hidden"]["colour"] != measured["dim"]
    # Bigger than them too.
    assert measured["hidden"]["width"] >= 18


def test_the_cursor_says_what_drags_and_what_does_not():
    # On a PC the pointer is fine enough to aim at a gap, so the cursor is
    # what tells a gap from a key. `#keyboard-pane button` carries
    # `cursor: pointer` with one id and one element, so the grip needs TWO
    # ids to beat it — the class of defect only a browser can report (24.6).
    measured = render(BUILD + """
      pane.hidden = false;
      const cursor = (id) => getComputedStyle(
        document.getElementById(id)).cursor;
      console.log(JSON.stringify({measured: true,
        pane: cursor('keyboard-pane'), grip: cursor('keyboard-grip'),
        more: cursor('keyboard-more'), send: cursor('keyboard-send'),
        text: cursor('keyboard-text'), report: cursor('keyboard-report'),
        cluster: cursor('keyboard-cluster'), menu: cursor('menu'),
        handle: cursor('handle'), mouseToggle: cursor('mouse-toggle'),
        key: getComputedStyle(document.getElementById('keyboard-nav')
          .firstElementChild).cursor}));
    """, 412, 915)
    # What drags shows the open hand.
    assert measured["pane"] == "grab"
    assert measured["grip"] == "grab"
    assert measured["report"] == "grab"
    assert measured["cluster"] == "grab"
    # What does not takes its own cursor back.
    assert measured["more"] == "pointer"
    assert measured["send"] == "pointer"
    assert measured["key"] == "pointer"
    assert measured["text"] in ("auto", "text")
    # The same rule everywhere something can be dragged: the icon that opens
    # the panel drags the bar, and the header of the panel drags it too.
    assert measured["menu"] == "grab"
    assert measured["handle"] == "grab"
    assert measured["mouseToggle"] == "pointer"


def test_the_folded_pane_is_the_text_and_the_strip():
    # The default (24.6): one types a line and sends it. Folded, the pane is
    # a quarter of what it was, and the grip is what a finger presses to move
    # it — there is almost no empty surface left.
    measured = render("""
      const pane = document.getElementById('keyboard-pane');
      pane.hidden = false;
      const h = (id) => Math.round(
        document.getElementById(id).getBoundingClientRect().height);
      console.log(JSON.stringify({measured: true,
        pane: Math.round(pane.getBoundingClientRect().height),
        board: document.getElementById('keyboard-board').hidden,
        boardBox: h('keyboard-board'),
        top: h('keyboard-top'), strip: h('keyboard-strip')}));
    """, 412, 915)
    # The board is out of the layout, and not merely empty.
    assert measured["board"] is True
    assert measured["boardBox"] == 0
    # 1 border + 8 padding + top + 8 gap + strip + 8 padding + 1 border, and
    # nothing else at all.
    assert measured["pane"] == (1 + 8 + measured["top"] + 8
                                + measured["strip"] + 8 + 1)


def test_the_panel_reads_in_three_blocks():
    # The order, and the two rules that cut it (26). Each block acts on
    # something else: how the tool is shown, what the panel opens, and the
    # end of the session. Nothing in `fake-dom.mjs` can see either one —
    # it holds no order and computes no border.
    measured = render("""
      const panel = document.getElementById('panel');
      panel.hidden = false;
      const above = (id) => Math.round(
        document.getElementById(id).getBoundingClientRect().top);
      const rule = (sel) => getComputedStyle(
        document.querySelector(sel)).borderTopWidth;
      console.log(JSON.stringify({measured: true,
        theme: above('theme'), display: above('display'),
        toggles: above('toggles-row'), logout: above('logout'),
        toggleRule: rule('.toggles'), logoutRule: rule('#logout'),
        themeRule: rule('#theme'), displayRule: rule('#display')}));
    """.replace("toggles-row", "toggle-info"), 412, 915)
    m = measured
    # Theme, then full screen, then the three panes, then Log out.
    assert m["theme"] < m["display"] < m["toggles"] < m["logout"]
    # Two rules, and only two: one over the panes, one over Log out.
    assert m["toggleRule"] == "1px"
    assert m["logoutRule"] == "1px"
    assert m["themeRule"] == "0px"
    assert m["displayRule"] == "0px"


def test_the_light_theme_really_repaints_the_page():
    # Every colour of the page is a custom property now (26), and a name that
    # no palette defines resolves to nothing at all — a rule silently
    # dropped, which no unit test can see. So the browser is asked what it
    # computed, in both themes, for one element of each family.
    script = """
      pane.hidden = false;
      const read = () => {
        const s = (id, prop) => getComputedStyle(
          document.getElementById(id))[prop];
        return {body: s('zone', 'backgroundColor'),
                panelText: getComputedStyle(document.body).color,
                pane: s('keyboard-pane', 'backgroundColor'),
                border: s('keyboard-pane', 'borderTopColor'),
                text: s('keyboard-text', 'backgroundColor'),
                report: s('keyboard-report', 'color'),
                scheme: getComputedStyle(
                  document.documentElement).colorScheme};
      };
      document.documentElement.dataset.theme = 'dark';
      const dark = read();
      document.documentElement.dataset.theme = 'light';
      const light = read();
      console.log(JSON.stringify({measured: true, dark, light}));
    """
    measured = render(BUILD + script, 412, 915)
    dark, light = measured["dark"], measured["light"]
    # Nothing resolved to nothing: an undefined custom property leaves the
    # property at its initial value, and `rgba(0, 0, 0, 0)` is what that
    # looks like for a background.
    for state in (dark, light):
        for key, value in state.items():
            assert value not in ("", "rgba(0, 0, 0, 0)"), (key, state)
    # And the two palettes really differ, family by family.
    for key in dark:
        assert dark[key] != light[key], key
    assert dark["scheme"] == "dark"
    assert light["scheme"] == "light"


def test_each_group_of_keys_has_a_colour_of_its_own():
    # One look per group, so a finger finds what it wants without reading
    # (24.8). And a real trap under it: `#keyboard-mods button` and
    # `#keyboard-pane button` carry the SAME specificity — one id, one
    # element — so the later one in the sheet wins. Written above it, every
    # colour here was overridden and every key stayed grey. Only a browser
    # can say which rule won.
    measured = render(BUILD + """
      pane.hidden = false; pad.hidden = false;
      const colour = (id) => getComputedStyle(
        document.getElementById(id).firstElementChild).color;
      console.log(JSON.stringify({measured: true,
        mods: colour('keyboard-mods'), edit: colour('keyboard-edit'),
        nav: colour('keyboard-nav'), fn: colour('keyboard-function'),
        pad: colour('keyboard-pad')}));
    """, 412, 915)
    colours = [measured[k] for k in ["mods", "edit", "nav", "fn", "pad"]]
    assert len(set(colours)) == 5, colours


def test_the_function_keys_take_two_rows_of_six():
    # Twelve in one line would give buttons 23 px wide on this window, well
    # under what a finger hits. Six columns read as the two halves of the
    # function row of a real keyboard.
    measured = render(BUILD + """
      pane.hidden = false;
      const row = document.getElementById('keyboard-function');
      const tops = [...row.children].map(
        (b) => Math.round(b.getBoundingClientRect().top));
      const widths = [...row.children].map(
        (b) => Math.round(b.getBoundingClientRect().width));
      console.log(JSON.stringify({measured: true,
        lines: [...new Set(tops)].length,
        first: tops.filter((t) => t === tops[0]).length,
        width: Math.min(...widths)}));
    """, 412, 915)
    assert measured["lines"] == 2
    assert measured["first"] == 6
    # Wide enough for a finger, which is the reason there are two lines.
    assert measured["width"] >= 34


def test_the_zoom_row_holds_the_widest_profile_on_one_line():
    # The recap of the profile sits between the zoom and Fit. The widest
    # texts must not wrap nor push Fit out of the panel, on a phone.
    measured = render("""
      document.getElementById('panel').hidden = false;
      document.getElementById('level').textContent = '8.0\u00d7';
      document.getElementById('quality-now').textContent =
        '12 Mbit/s \u00b7 30 fps';
      const box = (id) => document.getElementById(id).getBoundingClientRect();
      const row = document.getElementById('fit').parentElement
        .getBoundingClientRect();
      const now = box('quality-now'), fit = box('fit'), level = box('level');
      const element = document.getElementById('quality-now');
      console.log(JSON.stringify({measured: true,
        nowCut: element.scrollWidth > element.clientWidth,
        rowRight: row.right, fitRight: fit.right, fitLeft: fit.left,
        nowRight: now.right, nowHeight: now.height, levelHeight: level.height,
        nowTop: now.top, levelTop: level.top}));
    """, 360, 800)
    m = measured
    assert m["fitRight"] <= m["rowRight"]
    assert m["nowRight"] <= m["fitLeft"]
    # One line: the recap is as tall as the zoom value, and level with it.
    assert m["nowHeight"] <= m["levelHeight"] * 1.5
    assert abs(m["nowTop"] - m["levelTop"]) < 4
    # Whole with the font of this Chrome: the ellipsis is only a safety net.
    assert not m["nowCut"]
