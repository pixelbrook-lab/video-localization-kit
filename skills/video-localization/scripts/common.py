"""Small, local-only primitives. Refuse to replace hand-maintained files."""

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = (
    Path(os.environ.get("LOCALAPPDATA", os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")))
    / "video-localization"
)
MODEL = CACHE / "models" / "ggml-small-q5_1.bin"
MODEL_SHA = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def atomic(path, data, replace=False, bom=False):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    b = data if isinstance(data, bytes) else data.encode("utf-8-sig" if bom else "utf-8")
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(b)
        f.flush()
        os.fsync(f.fileno())
    try:
        if replace:
            os.replace(temp, p)
        else:
            # Atomic no-clobber on NTFS and POSIX.
            try:
                os.link(temp, p)
            except FileExistsError:
                raise ValueError(f"目标已存在，换个版本名以保留原件 {p}")
            except OSError:
                with p.open("xb") as out:
                    out.write(b)
    finally:
        temp.unlink(missing_ok=True)


def run(argv, cwd=None, timeout=300):
    if not shutil.which(str(argv[0])):
        raise ValueError(f"缺少命令 {argv[0]}")
    result = sp.run(
        [str(x) for x in argv],
        cwd=cwd,
        stdin=sp.DEVNULL,
        capture_output=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError(f"{argv[0]} 退出码 {result.returncode}\n{result.stderr[-1400:]}")
    return result


def label(name):
    if (
        not re.fullmatch(r"[\w .\-\u3000-\u9fff]{1,100}", name)
        or name.startswith(".")
        or name.rstrip(". ") != name
        or not name.strip()
        or re.fullmatch(r"(?i:con|nul|aux|prn|com\d|lpt\d)(?:\..*)?", name)
    ):
        raise ValueError(f"不安全的集号 {name!r}")
    return name


def ms(s):
    if str(s).replace(".", "", 1).isdigit():
        return round(float(s) * 1000)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})", str(s).strip())
    if not m or int(m[2]) >= 60 or int(m[3]) >= 60:
        raise ValueError(f"无效时间 {s}")
    return ((int(m[1] or 0) * 60 + int(m[2])) * 60 + int(m[3])) * 1000 + int(m[4].ljust(3, "0"))


def stamp(n, ass=False):
    if n < 0:
        raise ValueError("负时间")
    if ass:
        n = (n + 5) // 10 * 10
        return f"{n // 3600000}:{n // 60000 % 60:02d}:{n // 1000 % 60:02d}.{n % 1000 // 10:02d}"
    return f"{n // 3600000:02d}:{n // 60000 % 60:02d}:{n // 1000 % 60:02d},{n % 1000:03d}"
