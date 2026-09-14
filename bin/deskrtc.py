#!/usr/bin/env -S uv run
"""Starts the server, and installs whatever it needs to.

The shebang is the whole point: `uv run` resolves the dependencies of the
project, installs the ones that are missing, and runs this file with them.
Nothing else has to be typed, and no environment has to be activated.

**One command is still needed, once**, and `uv` has no way to avoid it:

    uv venv --system-site-packages

PyGObject and GStreamer are system packages — the XDG portal and PipeWire are
reached through them, and PyPI has no equivalent that does not have to be
compiled against the same system libraries. The environment must therefore be
allowed to see what `apt` installed, and `--system-site-packages` is the only
option that says so. It lives on `uv venv` alone: neither `uv sync` nor
`uv run` takes it, and no key of `pyproject.toml` carries it. Without it, an
environment `uv` creates on its own cannot `import gi`.

**Run it from the repository.** `uv` looks for the project from the working
directory, not from the location of this file: called by its absolute path
from somewhere else, it finds no project and runs with no dependency at all.
The systemd unit sets `WorkingDirectory`, so it is not concerned.

**This file shadows the package it imports**, and the three lines below are
what stop it. Python puts the directory of a script first on `sys.path`, and
this file is called `deskrtc.py`: `import deskrtc` finds it before the
package, gets a module that is not one, and `deskrtc.__main__` cannot be
reached. Dropping the extension would remove the problem and `uv run` refuses
a file without one, so the directory is what goes.

`python -m deskrtc` still works and does exactly the same thing. This is a
second door, not a replacement.
"""
import pathlib
import sys

# See the note above: our own directory, and the empty string that stands for
# the working directory, are taken out BEFORE the import.
_here = str(pathlib.Path(__file__).resolve().parent)
sys.path[:] = [p for p in sys.path if p not in ("", _here)]

from deskrtc.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
