"""Timeline files DaVinci Resolve imports (File > Import > Timeline): FCPXML 1.8 and a CMX 3600 EDL.

A scene's shots go on one timeline in script order, each pointing at its ProRes .mov (video + audio) by absolute
file:// path, so Resolve finds the media without relinking. Dolly makes the shots; Resolve is the editor.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr


def frame_duration(fps: float) -> Fraction:
    """1/24, or 1001/24000 for 23.976 (NTSC rates)."""
    for nominal in (24, 25, 30, 48, 50, 60):
        if abs(fps - nominal * 1000 / 1001) < 0.01:
            return Fraction(1001, nominal * 1000)
    return Fraction(1, round(fps))


def t(frames: int, fd: Fraction) -> str:
    v = fd * frames
    return f"{v.numerator}/{v.denominator}s" if v.denominator != 1 else f"{v.numerator}s"


def fcpxml(name: str, fps: float, width: int, height: int, clips: list[dict]) -> str:
    """clips: [{"name", "path" (absolute), "frames", "has_audio"}] in timeline order."""
    fd = frame_duration(fps)
    res, spine, offset = [], [], 0
    res.append(f'<format id="r0" frameDuration="{t(1, fd)}" width="{width}" height="{height}"/>')
    for i, c in enumerate(clips, 1):
        src = "file://" + quote(str(Path(c["path"]).resolve()))
        audio = ' hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000"' if c.get("has_audio") else ""
        res.append(f'<asset id="a{i}" name={quoteattr(c["name"])} src={quoteattr(src)} start="0s" '
                   f'duration="{t(c["frames"], fd)}" hasVideo="1" format="r0"{audio}/>')
        spine.append(f'<asset-clip ref="a{i}" name={quoteattr(c["name"])} offset="{t(offset, fd)}" start="0s" '
                     f'duration="{t(c["frames"], fd)}" format="r0" tcFormat="NDF"/>')
        offset += c["frames"]
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE fcpxml>\n<fcpxml version=\"1.8\">\n"
            f"  <resources>\n    " + "\n    ".join(res) + "\n  </resources>\n"
            f"  <library>\n    <event name={quoteattr(name)}>\n      <project name={quoteattr(name)}>\n"
            f"        <sequence format=\"r0\" duration=\"{t(offset, fd)}\" tcStart=\"0s\" tcFormat=\"NDF\" audioLayout=\"stereo\" audioRate=\"48k\">\n"
            "          <spine>\n            " + "\n            ".join(spine) + "\n          </spine>\n"
            "        </sequence>\n      </project>\n    </event>\n  </library>\n</fcpxml>\n")


def timecode(frame: int, fps: float) -> str:
    n = round(fps)
    h, rem = divmod(frame, n * 3600)
    m, rem = divmod(rem, n * 60)
    s, f = divmod(rem, n)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


def edl(name: str, fps: float, clips: list[dict]) -> str:
    """CMX 3600, record timecode from 01:00:00:00. Each event's clip name is its file name (Resolve matches on it)."""
    n = round(fps)
    lines = [f"TITLE: {name[:70]}", "FCM: NON-DROP FRAME", ""]
    rec = n * 3600
    for i, c in enumerate(clips, 1):
        reel = Path(c["path"]).stem[:32].upper().replace(" ", "_")
        lines.append(f"{i:03d}  {reel:<8} {'AA/V' if c.get('has_audio') else 'V':<5} C        "
                     f"{timecode(0, fps)} {timecode(c['frames'], fps)} {timecode(rec, fps)} {timecode(rec + c['frames'], fps)}")
        lines.append(f"* FROM CLIP NAME: {Path(c['path']).name}")
        lines.append("")
        rec += c["frames"]
    return "\n".join(lines)
