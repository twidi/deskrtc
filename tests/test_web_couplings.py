"""Couplings of the Quality slider that break in silence (`CLAUDE.md` §3).

The message type travels between `session.py` and `app.js`; the DOM ids live
in `index.html`, `panel.js` and the two harnesses of the JavaScript tests. No
behaviour test spans both sides, so these read the files as text.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deskrtc"
WEB = SRC / "web"
WEB_TESTS = ROOT / "tests" / "web"


def text(path):
    return path.read_text(encoding="utf-8")


def test_the_quality_message_type_is_the_same_on_both_sides():
    session = text(SRC / "session.py")
    assert 'kind == "quality"' in session
    assert '"type": "quality"' in session
    app = text(WEB / "app.js")
    assert 'message.type === "quality"' in app
    assert 'type: "quality"' in app


def test_the_quality_ids_are_in_the_page_the_panel_and_both_harnesses():
    page = text(WEB / "index.html")
    panel = text(WEB / "panel.js")
    harnesses = [text(WEB_TESTS / "panel.test.mjs"),
                 text(WEB_TESTS / "gestures.test.mjs")]
    for name in ("quality-range", "quality-value", "quality-now"):
        assert f'id="{name}"' in page
        assert f'getElementById("{name}")' in panel
        for harness in harnesses:
            assert f'"{name}"' in harness


def test_the_quality_slider_comes_first_in_the_settings():
    page = text(WEB / "index.html")
    settings = page.index('id="settings"')
    assert settings < page.index('id="quality-range"') < page.index('id="speed-range"')
