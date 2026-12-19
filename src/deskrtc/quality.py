"""The profiles of the Quality slider: a bitrate ceiling and a frame rate ceiling.

**The server owns the list.** It sends it to the page, which builds the slider
from it and sends back the id of a profile. A list written twice, in the page
and here, would drift without any test seeing it; free values from the page
would give a hostile client more to play with. Only an id of this list is
ever applied.

**Both values in one profile.** The bitrate ceiling limits the large changes
(4.17), the frame rate ceiling the small ones (4.12). Raising only one of them
gives nothing on the changes the other one limits.

**A frame rate of 0 is the highest one.** It means no ceiling at all, up to
the 60 frames/s of PipeWire (4.11). Sorted as a number, it would be the
leftmost step — the one a user on a mobile network picks to save bitrate.

Pure computation: no GStreamer, no I/O.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

#: The steps of the slider, as `(kbit/s, frames/s)`. No step above 30 frames/s:
#: the tool is for troubleshooting, and x264 costs up to about 0.9 core at 30
#: frames/s on the hardest pattern (4.1).
LADDER = ((1000, 10), (2000, 15), (3000, 15), (4000, 15),
          (6000, 20), (8000, 30), (12000, 30))


def _fps_key(fps: int) -> float:
    return math.inf if fps == 0 else fps


@dataclass(frozen=True)
class Profile:
    """One step. `kbps` is `None` with `va`, which has no bitrate ceiling."""

    kbps: int | None
    fps: int

    @property
    def id(self) -> str:
        return str(self.fps) if self.kbps is None else f"{self.kbps}/{self.fps}"

    def as_json(self) -> dict:
        return {"id": self.id, "kbps": self.kbps, "fps": self.fps}

    def describe(self) -> str:
        """The text of the journal. With `va`, the frame rate alone: a bitrate
        there would make an operator believe the stream is capped."""
        fps = "no fps cap" if self.fps == 0 else f"{self.fps} fps"
        return fps if self.kbps is None else f"{self.kbps} kbit/s, {fps}"


def profiles(config) -> tuple[list[Profile], Profile]:
    """The list of this server, and its default profile.

    The default is `(DESKRTC_BITRATE, DESKRTC_MAX_FPS)`. When that pair is not
    a step of the ladder, it is inserted at its place, so the slider can
    always come back to the starting point of the environment.

    With `va` the bitrate means nothing (`vah264lpenc` has no bucket): the
    list is then the distinct frame rates, plus `DESKRTC_MAX_FPS`.
    """
    if config.encoder != "x264":
        rates = {fps for _kbps, fps in LADDER} | {config.max_fps}
        found = [Profile(None, fps) for fps in sorted(rates, key=_fps_key)]
        return found, Profile(None, config.max_fps)
    pairs = set(LADDER) | {(config.bitrate, config.max_fps)}
    ordered = sorted(pairs, key=lambda pair: (pair[0], _fps_key(pair[1])))
    return ([Profile(kbps, fps) for kbps, fps in ordered],
            Profile(config.bitrate, config.max_fps))
