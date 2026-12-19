import xml.etree.ElementTree as ET

from dolly_core import resolve


def test_fcpxml_timeline_in_order_with_absolute_paths(tmp_path):
    clips = [{"name": "1 · Viktor waits", "path": str(tmp_path / "sh010.mov"), "frames": 571, "has_audio": True},
             {"name": "2 · INSERT - POLAROID", "path": str(tmp_path / "sc01 sh020.mov"), "frames": 48, "has_audio": False}]
    x = ET.fromstring(resolve.fcpxml("Scene 1", 24, 1920, 1080, clips).split("\n", 2)[2])
    assert x.get("version") == "1.8"
    assets = x.findall("./resources/asset")
    assert assets[1].get("src").startswith("file:///") and "sc01%20sh020.mov" in assets[1].get("src")
    spine = x.findall(".//spine/asset-clip")
    assert [c.get("offset") for c in spine] == ["0s", "571/24s"] and spine[1].get("duration") == "2s"
    assert x.find(".//sequence").get("duration") == "619/24s"


def test_ntsc_rates_and_edl():
    from fractions import Fraction
    assert str(resolve.frame_duration(23.976)) == "1001/24000" and resolve.frame_duration(24) == Fraction(1, 24)
    e = resolve.edl("Scene 1", 24, [{"name": "a", "path": "/x/sh010.mov", "frames": 48, "has_audio": True},
                                     {"name": "b", "path": "/x/sh020.mov", "frames": 24}])
    rows = [l for l in e.splitlines() if l[:3].isdigit()]
    assert rows[0].endswith("01:00:00:00 01:00:02:00") and rows[1].endswith("01:00:02:00 01:00:03:00")
    assert "* FROM CLIP NAME: sh020.mov" in e
