import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DOLLY_BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
