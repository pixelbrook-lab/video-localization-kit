"""libass renders with absolute source timestamps, display aspect correction and font logs."""

import re
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path

from common import atomic, encode, ms, run, sha
from media import FF, meta, track


def render(a):
    d = meta(a.video)
    s = track(d, a.stream, "video")
    audio = getattr(a, "audio_stream", None)
    if audio is not None:
        if not a.seconds:
            raise ValueError("原声回看需指定 --seconds")
        track(d, audio, "audio")
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sub = Path(a.ass).resolve(strict=True)
    enc = sub.read_text(encoding="utf-8-sig")
    if "[Events]" not in enc or "Dialogue:" not in enc:
        raise ValueError("需要有字幕事件的 UTF-8 ASS")
    duration = float(d["format"].get("duration", 0))
    start = [ms(t) for t in a.at]
    if not 0 <= a.seconds <= 120 or any(
        duration and (v / 1000 >= duration or v / 1000 + a.seconds > duration + 0.05) for v in start
    ):
        raise ValueError("请用片内时间，片段长度不超过 120 秒")
    if not 0 <= a.width <= 7680:
        raise ValueError("预览宽度超出范围")
    dar = s.get("display_aspect_ratio", "")
    try:
        ratio = Fraction(dar.replace(":", "/"))
        if ratio <= 0:
            raise ValueError()
    except (ValueError, ZeroDivisionError):
        ratio = Fraction(s["width"], s["height"])
    width = a.width or round(s["height"] * float(ratio) / 2) * 2
    width = max(2, width // 2 * 2)
    height = max(2, round(width / float(ratio) / 2) * 2)
    if height > 8192:
        raise ValueError("显示比例异常，请先核实片源")
    results = []
    fonts = set()
    warnings = set()
    pts = []
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        (temp / "sub.ass").write_text(enc, encoding="utf-8-sig")
        folder = temp / "fonts"
        folder.mkdir()
        for idx, file in enumerate(a.font or []):
            p = Path(file).resolve(strict=True)
            if p.suffix.lower() not in (".ttf", ".ttc", ".otf", ".otc"):
                raise ValueError("请指定字体文件")
            shutil.copyfile(p, folder / f"{idx}{p.suffix.lower()}")
        for t in start:
            name = f"{t:010d}" + (".mp4" if a.seconds else ".png")
            # Seek first, rebuild original PTS before libass and reset only after composition.
            filt = f"scale={width}:{height}:flags=lanczos,setsar=1,setpts=PTS+round({t}/(1000*TB)),ass=sub.ass:fontsdir=fonts,settb=AVTB,showinfo=checksum=0,setpts=PTS-{t * 1000}"
            args = FF + [
                "-loglevel",
                "verbose",
                "-ss",
                f"{t / 1000:.3f}",
                "-i",
                d["path"],
                "-map",
                f"0:{a.stream}",
                "-sn",
                "-vf",
                filt,
            ]
            args += (
                ["-an"] if audio is None else ["-map", f"0:{audio}", "-c:a", "aac", "-b:a", "160k"]
            )
            if a.seconds:
                args += [
                    "-t",
                    str(a.seconds),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "16",
                    "-preset",
                    "veryfast",
                    "-enc_time_base:v",
                    "filter",
                    "-fps_mode",
                    "passthrough",
                    "-movflags",
                    "+faststart",
                ]
            else:
                args += ["-frames:v", "1", "-update", "1"]
            r = run(args + [name], td, timeout=900)
            frame = re.search(r"showinfo[^\n]*?\bn:\s*0\s+pts:\s*(-?\d+)\s+pts_time:", r.stderr)
            pts.append(dict(request_ms=t, first_frame_us=int(frame[1]) if frame else None))
            if not frame:
                warnings.add("未取得实际帧 PTS，请用连续渲染核时")
            for line in r.stderr.splitlines():
                if "fontselect:" in line:
                    fonts.add(line.split("fontselect:")[-1].strip())
                if re.search(
                    "glyph .*not found|failed to find|failed to parse|fontselect: failed|error parsing|invalid style|subtitle has a new|ignoring.*tag",
                    line,
                    re.I,
                ):
                    warnings.add(line.split("]")[-1].strip())
            f = temp / name
            if not f.is_file() or not f.stat().st_size:
                raise ValueError("无画面，检查时间码")
            atomic(out / name, f.read_bytes())
            results.append(name)
    log = dict(
        ass_sha256=sha(sub),
        video=d["path"],
        resolution=[width, height],
        frames=results,
        seconds_per_clip=a.seconds,
        timestamps=pts,
        audio=audio is not None,
        audio_stream=audio,
        fonts=sorted(fonts),
        warnings=sorted(warnings),
    )
    atomic(out / (results[0] + ".render.json"), encode(log))
    return log


def coverage(a, doc):
    from fontTools.ttLib import TTCollection, TTFont

    groups = {}
    for path in a.font:
        p = Path(path)
        fonts = TTCollection(p).fonts if p.suffix.lower() in (".ttc", ".otc") else [TTFont(p)]
        for font in fonts:
            names = set()
            for r in font["name"].names:
                if r.nameID in (1, 4, 6, 16):
                    try:
                        names.add(r.toUnicode().casefold())
                    except UnicodeError:
                        pass
            for n in names:
                groups.setdefault(n, set()).update((font.getBestCmap() or {}).keys())
            font.close()
    used = {}
    for e in doc.events:
        base = doc.styles.get(e.style, {}).get("fontname", "")
        name = base
        drawing = False
        for runpart in re.split(r"(\{[^{}]*\})", e.raw):
            if runpart.startswith("{"):
                for m in re.finditer(r"\\(fn|r|p(?=\d))([^\\}]*)", runpart):
                    arg = m[2].strip()
                    if m[1] == "fn":
                        name = arg or base
                    elif m[1] == "r":
                        name = doc.styles.get(arg, {}).get("fontname", base)
                        drawing = False
                    elif arg.isdigit():
                        drawing = int(arg) > 0
            elif not drawing:
                used.setdefault(name, set()).update(re.sub(r"\\[Nnh]|\s", "", runpart))
    rows = []
    for name, chars in used.items():
        key = name.lstrip("@").casefold()
        glyphs = groups.get(key, set())
        rows.append(
            dict(
                font=name,
                provided=key in groups,
                unique=len(chars),
                missing="".join(sorted(c for c in chars if ord(c) not in glyphs))
                if glyphs
                else None,
            )
        )
    return rows
