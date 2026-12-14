"""Standalone entrypoint backed by the installed video-localization scripts."""

import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
lib = Path(__file__).resolve().parents[2] / "video-localization" / "scripts"
if not (lib / "timing.py").is_file():
    sys.exit("需要同级 video-localization v4 的打轴引擎，请将完整技能包的两个目录一起部署。")
sys.path.insert(0, str(lib))
runpy.run_path(str(lib / "timing.py"), run_name="__main__")
