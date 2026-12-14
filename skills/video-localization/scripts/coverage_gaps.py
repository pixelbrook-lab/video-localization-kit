"""Flag unattended openings, middles and tails against speech, source and optional ASR."""

import re
from bisect import bisect_left

from common import sha, stamp
from cues import parse


def edges(events, cuts, times):
    result = []
    for e in events:
        if e.kind != "line":
            continue
        lo = bisect_left(times, e.start)
        hi = bisect_left(times, e.end)
        if lo >= hi:
            continue
        for i in range(bisect_left(cuts, e.start), bisect_left(cuts, e.end)):
            k = bisect_left(times, cuts[i])
            if not lo < k < hi:
                continue
            before = k - lo
            after = hi - k
            if min(before, after) > 2:
                continue
            side = "starts_before_cut" if before < after else "ends_after_cut"
            first, last = (lo, k - 1) if before < after else (k, hi - 1)
            result.append(
                dict(
                    id=e.i,
                    side=side,
                    cut_ms=cuts[i],
                    frames=last - first + 1,
                    first_ms=times[first],
                    last_ms=times[last],
                    dense_changes=(i > 0 and cuts[i] - cuts[i - 1] < 180)
                    or (i + 1 < len(cuts) and cuts[i + 1] - cuts[i] < 180),
                )
            )
    return result


def voids(events, limit):
    t = 0
    for e in sorted(events, key=lambda x: x.start):
        if e.start > t:
            yield t, min(e.start, limit)
        t = max(t, e.end)
        if t >= limit:
            break
    if t < limit:
        yield t, limit


def voice_ms(spans, a, b):
    return sum(max(0, min(b, y) - max(a, x)) for x, y in spans if y > a and x < b)


def loops(lines):
    out = []
    seq = []

    def flush():
        if len(seq) >= 3:
            out.append(
                dict(
                    start_ms=seq[0][0].start,
                    end_ms=seq[-1][0].end,
                    repeat_count=len(seq),
                    ids=[z.i for z, k in seq],
                    text=seq[0][0].text[:80],
                )
            )

    for e in sorted(lines, key=lambda x: x.start):
        k = re.sub(r"[\W_]+", "", e.text).casefold()
        if seq and (seq[-1][1] != k or e.start - seq[-1][0].end > 1500):
            flush()
            seq = []
        if len(k) >= 3:
            seq.append((e, k))
    flush()
    return out


def audit(target, source, asr, duration, spans, checked):
    def read(path):
        result = parse(path)
        if result.issues or any(e.end <= e.start for e in result.events):
            raise ValueError("原字幕或转写有结构、时间错误 " + str(path))
        return result.events

    original = read(source) if source else []
    recognition = read(asr) if asr else []
    repeats = loops(recognition)
    ignored = {i for x in repeats for i in x["ids"]}
    speech = [e for e in target if e.kind in ("line", "song") and e.text]
    # A typeset title can itself translate the spoken announcement. Keep this separate for review.
    ref = [e for e in original if e.text and e.kind not in ("note", "sign")]

    def blocks(events):
        cases = []
        for a, b in voids(events, duration):
            if b - a < 550:
                continue
            side = "beginning" if a == 0 else "ending" if b == duration else "middle"
            spoken = voice_ms(spans, a, b)
            match = [
                e.i for e in recognition if e.i not in ignored and a <= (e.start + e.end) // 2 < b
            ]
            loops_here = [r["ids"][0] for r in repeats if r["start_ms"] < b and r["end_ms"] > a]
            if side == "middle" and b - a < 5500 and spoken < 300 and not match:
                continue
            if b - a < 1200 and not match and spoken < 300:
                continue
            covered = [e.i for e in speech if min(e.end, b) - max(e.start, a) >= 180]
            signs = [e.i for e in target if e.kind == "sign" and e.start < b and e.end > a]
            cases.append(
                dict(
                    region=side,
                    start=stamp(a),
                    end=stamp(b),
                    start_ms=a,
                    end_ms=b,
                    voice_ms=spoken if checked else None,
                    asr_ids=match,
                    asr_loop_first_ids=loops_here,
                    target_speech_ids=covered,
                    target_sign_ids=signs,
                )
            )
        return cases

    return dict(
        source_sha256=sha(source) if source else None,
        asr_sha256=sha(asr) if asr else None,
        source_gaps=blocks(ref) if source else [],
        target_gaps=blocks(speech),
        asr_loops=repeats,
        scope="分别检查原轨和译稿。字幕外的人声和转写循环只是复核线索。片名可能本就兼作口播，画面字不抵消人声。切勿批量补写、删除或按结果宣称听审完成。",
    )
