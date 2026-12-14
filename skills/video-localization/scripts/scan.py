"""Full-pass ASS occupancy and clipping diagnostics, without exporting frames or audio."""

import re
import shutil
import subprocess as sp
import tempfile
from collections import deque
from fractions import Fraction
from pathlib import Path

from common import atomic, encode, sha
from cues import parse
from media import meta, track


def scan(a):
    d = meta(a.video)
    source = track(d, a.stream, "video")
    doc = parse(a.ass)
    if (
        doc.issues
        or Path(a.ass).suffix.lower() != ".ass"
        or any(c.end <= c.start for c in doc.events)
    ):
        raise ValueError("先处理 QA 中的结构、时长错误")
    if Path(a.out).exists():
        raise ValueError("报告已存在，换个版本名")
    dar = source.get("display_aspect_ratio", "")
    try:
        ratio = Fraction(dar.replace(":", "/"))
        if ratio <= 0:
            raise ValueError()
    except (ValueError, ZeroDivisionError):
        ratio = Fraction(source["width"], source["height"])
    width = (a.width or round(source["height"] * float(ratio) / 2) * 2) // 2 * 2
    height = round(width / float(ratio) / 2) * 2
    if not 32 <= width <= 7680 or not 32 <= height <= 8192:
        raise ValueError("请核实显示比例或指定有效宽度")
    queue = deque(sorted(doc.events, key=lambda e: e.start))
    active = []
    slots = [dict(id=e.i, scheduled=0, screen_nonempty=0, shared=0) for e in doc.events]
    rx = re.compile(r"\[Parsed_bbox_\d+ [^]]+\]\s+n:(\d+)\s+pts:(-?\d+)\s+pts_time:\S+")
    rect = re.compile(r"x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)")
    count = 0
    visible = 0
    prev = None
    bounds = [width, height, 0, 0]
    totals = {"screen_diff": 0, "touches_edge": 0, "nonmonotone": 0}
    samples = []
    fontlog = set()
    alerts = set()
    tail = deque(maxlen=6)

    def flag(what, t):
        totals[what] += 1
        if len(samples) < 60:
            samples.append(dict(issue=what, ms=t, ids=[e.i for e in active]))

    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp)
        shutil.copyfile(a.ass, temp / "sub.ass")
        fonts = temp / "fonts"
        fonts.mkdir()
        for i, path in enumerate(a.font or []):
            p = Path(path).resolve(strict=True)
            if p.suffix.lower() not in (".otf", ".ttf", ".ttc", ".otc"):
                raise ValueError("请传入字体文件")
            shutil.copyfile(p, fonts / (str(i) + p.suffix))
        # Keep source time_base through libass. Rescaling early can underflow an exact ms boundary.
        vf = (
            f"scale={width}:{height}:flags=bilinear,setsar=1,format=yuva420p,lut=a=0,"
            "ass=sub.ass:fontsdir=fonts:alpha=1,alphaextract,settb=AVTB,bbox=min_val=1"
        )
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-nostats",
            "-hide_banner",
            "-xerror",
            "-v",
            "info",
            "-i",
            d["path"],
            "-map",
            f"0:{a.stream}",
            "-an",
            "-sn",
            "-vf",
            vf,
            "-fps_mode",
            "passthrough",
            "-f",
            "null",
            "-",
        ]
        with sp.Popen(
            cmd,
            stdin=sp.DEVNULL,
            stdout=sp.DEVNULL,
            stderr=sp.PIPE,
            cwd=tmp,
            encoding="utf-8",
            errors="replace",
        ) as proc:
            try:
                for line in proc.stderr:
                    tail.append(line)
                    if "fontselect:" in line:
                        fontlog.add(line.split("fontselect:")[-1].strip())
                    if re.search(
                        "glyph .*not found|failed to find|failed to parse|fontselect: failed|error parsing|invalid style|subtitle has a new|ignoring.*tag",
                        line,
                        re.I,
                    ):
                        alerts.add(line.split("]")[-1].strip()[:300])
                    m = rx.search(line)
                    if not m:
                        continue
                    if int(m[1]) != count:
                        raise ValueError("帧号不连续，检查变分辨率或 FFmpeg 日志格式")
                    t = int(m[2]) // 1000
                    count += 1
                    if prev is not None and t <= prev:
                        flag("nonmonotone", t)
                    prev = t
                    while queue and queue[0].start <= t:
                        active.append(queue.popleft())
                    active = [r for r in active if r.end > t]
                    box = rect.search(line)
                    if bool(box) != bool(active):
                        flag("screen_diff", t)
                    if box:
                        visible += 1
                        x, x2, y, y2 = map(int, box.groups())
                        bounds = [
                            min(bounds[0], x),
                            min(bounds[1], y),
                            max(bounds[2], x2),
                            max(bounds[3], y2),
                        ]
                        if x <= 1 or y <= 1 or x2 >= width - 2 or y2 >= height - 2:
                            flag("touches_edge", t)
                    for e in active:
                        rec = slots[e.i - 1]
                        rec["scheduled"] += 1
                        rec["screen_nonempty"] += int(bool(box))
                        rec["shared"] += int(len(active) > 1)
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                raise
            if proc.wait() != 0 or count == 0:
                raise ValueError(
                    "没有完整读出逐帧结果，请检查 alpha 和 bbox 滤镜。" + "".join(tail)[-450:]
                )
    unseen = [r["id"] for r in slots if not r["screen_nonempty"]]
    core = dict(
        frames=count,
        visible_frames=visible,
        events=len(slots),
        never_visible_count=len(unseen),
        bounds=bounds if visible else None,
        font_alerts=len(alerts),
        **totals,
    )
    out = dict(
        **core,
        resolution=[width, height],
        ass_sha256=sha(a.ass),
        video=d["path"],
        stream=a.stream,
        first_issues=samples,
        never_visible=unseen,
        fonts=sorted(fontlog),
        font_messages=sorted(alerts),
        per_event=slots,
        scope="核全屏是否有字幕像素。共时事件需另看分区，透明动效、帧边界和有意出画须结合画面复核。",
    )
    atomic(a.out, encode(out))
    return core
