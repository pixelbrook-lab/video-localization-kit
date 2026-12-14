"""Classify speech by its role; compare ASS anchors with the project's reading line."""

import math
import re
from collections import Counter


def geometry(doc, e):
    w = int(doc.info.get("playresx", "0") or 0)
    h = int(doc.info.get("playresy", "0") or 0)
    if not w or not h or e.style not in doc.styles:
        return None
    style = doc.styles[e.style]
    overrides = " ".join(re.findall(r"\{([^{}]*)\}", e.raw))
    alignment = int(style.get("alignment", "2") or 2)
    a = re.findall(r"\\an(\d)", overrides)
    if a:
        alignment = int(a[0])
    pos = re.search(r"\\(pos|move)\(([^)]+)\)", overrides)

    def margin(k):
        return e.margins.get(k, 0) or int(style.get(k, 0))

    anchor = alignment
    x = (
        (w + margin("marginl") - margin("marginr")) / 2
        if alignment in (2, 5, 8)
        else margin("marginl")
        if alignment in (1, 4, 7)
        else w - margin("marginr")
    )
    y = margin("marginv") if alignment > 6 else h - margin("marginv") if alignment <= 3 else h / 2
    if pos:
        x, y = map(float, pos[2].split(",")[:2])
    if not math.isfinite(x + y):
        raise ValueError("无效位置")
    return dict(
        x=round(x, 3),
        y=round(y, 3),
        anchor=anchor,
        motion=bool(pos and pos[1] == "move"),
        override=bool(pos or a),
    )


def audit_layout(doc, report):
    """Never edit. Explicit Secondary is opt-in; unknown speech defaults to primary."""
    lanes = Counter()
    main = doc.styles.get("Default", {})
    try:
        w = int(doc.info.get("playresx", "0"))
        h = int(doc.info.get("playresy", "0"))
        base = int(main.get("marginv", 0))
    except ValueError:
        return {}
    if not w or not h or not any("alignment" in s for s in doc.styles.values()):
        return {}
    speaker_lines = sorted([e for e in doc.events if e.kind == "line"], key=lambda e: e.start)
    previous = {}
    pending = {}

    def overlaps(x, y):
        return x.start < y.end and y.start < x.end

    def secondary(c):
        return c.style.casefold() in ("secondary", "aside", "插话", "次对白")

    primary = [c for c in speaker_lines if not secondary(c)]
    for e in speaker_lines:
        try:
            g = geometry(doc, e)
        except (ValueError, TypeError, KeyError):
            report("anchor_parse", e, hard=True)
            continue
        if not g:
            continue
        aux = secondary(e)
        lane = "secondary" if aux else "primary"
        x, y = g["x"], g["y"]
        top = g["anchor"] == 8 and 0 <= y <= h * 0.13 and abs(x - w / 2) <= w * 0.04
        bottom = g["anchor"] == 2 and h * 0.84 <= y <= h and abs(x - w / 2) <= w * 0.04
        mode = "top" if top else "bottom" if bottom else "other"
        lanes[lane + "_" + mode] += 1
        if g["motion"] or (not aux and not bottom) or (aux and not (top or bottom)):
            report("floating_dialogue", e, dict(role=lane, **g))
        elif bottom and not aux and base and abs(y - (h - base)) > max(3, h * 0.012):
            report("baseline_drift", e, g)
        if aux and top:
            simultaneous = any(overlaps(c, e) for c in primary)
            continuing = bool(
                e.name and e.name in pending and 0 <= e.start - pending[e.name] <= 1800
            )
            if not simultaneous and not continuing:
                report(
                    "unpaired_secondary",
                    e,
                    "未见与主对白同时出现的依据。先核对是否是顺次接话，避免无故跳顶",
                )
            if simultaneous or continuing:
                pending[e.name] = e.end
        if e.name and e.name.casefold() not in ("unknown", "default"):
            prev = previous.get((lane, e.name))
            if (
                prev
                and 0 <= e.start - prev[0].end < 1800
                and (abs(x - prev[1]["x"]) > w * 0.04 or abs(y - prev[1]["y"]) > h * 0.04)
            ):
                report("speaker_moves", e, dict(previous=prev[0].i, **g))
            previous[lane, e.name] = (e, g)
    return dict(lanes)
