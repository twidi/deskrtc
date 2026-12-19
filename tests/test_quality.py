"""The profile list of the Quality slider (quality slider design, 1)."""
import types

from deskrtc.quality import Profile, profiles


def cfg(encoder, bitrate, max_fps):
    return types.SimpleNamespace(encoder=encoder, bitrate=bitrate, max_fps=max_fps)


def test_the_default_list_is_the_ladder():
    found, default = profiles(cfg("x264", 4000, 15))
    assert [p.id for p in found] == ["1000/10", "2000/15", "3000/15", "4000/15",
                                     "6000/20", "8000/30", "12000/30"]
    assert default.id == "4000/15" and default in found


def test_a_pair_outside_the_ladder_is_inserted_in_order():
    found, default = profiles(cfg("x264", 5000, 20))
    assert [p.id for p in found][4:6] == ["5000/20", "6000/20"]
    assert default.id == "5000/20"


def test_the_same_bitrate_sorts_by_frame_rate():
    found, _ = profiles(cfg("x264", 4000, 10))
    assert [p.id for p in found][3:5] == ["4000/10", "4000/15"]


def test_no_frame_rate_cap_sorts_above_every_rate():
    found, default = profiles(cfg("x264", 4000, 0))
    assert [p.id for p in found][3:5] == ["4000/15", "4000/0"]
    assert default.id == "4000/0"
    found, _ = profiles(cfg("x264", 12000, 0))
    assert found[-1].id == "12000/0"


def test_va_lists_the_distinct_frame_rates():
    found, default = profiles(cfg("va", 4000, 15))
    assert [p.id for p in found] == ["10", "15", "20", "30"]
    assert all(p.kbps is None for p in found)
    assert default.id == "15"


def test_va_adds_its_own_rate_and_puts_no_cap_last():
    assert [p.id for p in profiles(cfg("va", 4000, 25))[0]] == ["10", "15", "20", "25", "30"]
    found, default = profiles(cfg("va", 4000, 0))
    assert [p.id for p in found] == ["10", "15", "20", "30", "0"]
    assert default.id == "0"


def test_the_message_entry_and_the_log_text():
    assert Profile(8000, 30).as_json() == {"id": "8000/30", "kbps": 8000, "fps": 30}
    assert Profile(None, 15).as_json() == {"id": "15", "kbps": None, "fps": 15}
    assert Profile(8000, 30).describe() == "8000 kbit/s, 30 fps"
    assert Profile(None, 30).describe() == "30 fps"
    assert Profile(4000, 0).describe() == "4000 kbit/s, no fps cap"
