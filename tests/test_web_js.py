"""The JavaScript tests, launched from pytest.

`zoom.js` and `mouse.js` are pure computation; `panel.js` and `app.js`
touch the DOM, and `tests/web/fake-dom.mjs` gives them a tiny one. Without
this file, you would have to remember to launch two suites; one single
command, `pytest`, covers everything.
"""
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_ROOT = ROOT / "src" / "deskrtc" / "web"

# This Node (22.22.1) does NOT look for the test files in a directory passed
# as an argument: `node --test tests/web` tries to load that path as a module
# and fails. The glob pattern, for its part, is expanded by Node itself,
# without going through a shell.
TEST_GLOB = "tests/web/**/*.test.mjs"

TIMEOUT_S = 120


def _node() -> str:
    path = shutil.which("node")
    if path is None:
        pytest.skip("node not found: JavaScript suite skipped")
    return path


def test_the_javascript_tests_pass():
    result = subprocess.run(
        [_node(), "--test", TEST_GLOB],
        cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT_S)
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_served_javascript_file_is_syntactically_valid():
    """`node --check` on all of `web/`.

    The Node suite runs the four modules, but only through the paths it
    exercises. A syntax error in a branch that is never reached would only
    show up in the browser, by hand. `--check` parses the whole file, and sees
    it here.
    """
    node = _node()
    files = sorted(WEB_ROOT.glob("*.js"))
    assert files, "no JavaScript file in web/"
    for file in files:
        result = subprocess.run(
            [node, "--check", str(file)],
            capture_output=True, text=True, timeout=TIMEOUT_S)
        assert result.returncode == 0, (
            f"{file.name}: {result.stdout + result.stderr}")
