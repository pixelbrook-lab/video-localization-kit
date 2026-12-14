"""Find candidates for independent listening. No sound is emitted to the host."""

import re
import subprocess as sp
import tempfile
from pathlib import Path

from common import CACHE, atomic, encode, run, sha, stamp
from cues import parse
from layout import audit_layout
from media import FF, meta, track

VAD_PATH = CACHE / "models" / "silero-vad-6.3.onnx"
VAD_SHA = "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"


# Use the recorded artifact hash only when selecting the known default model.
def vad_scores(d, audio, model):
    import numpy as np
    import onnxruntime as ort

    opt = ort.SessionOptions()
    opt.inter_op_num_threads = 1
    opt.intra_op_num_threads = 1
    ses = ort.InferenceSession(str(model), sess_options=opt, providers=["CPUExecutionProvider"])
    rate = np.array(16000, dtype=np.int64)
    state = np.zeros((2, 1, 128), dtype=np.float32)
    tail = np.zeros(64, dtype=np.float32)
    scores = []
    args = FF + [
        "-v",
        "error",
        "-xerror",
        "-i",
        d["path"],
        "-map",
        f"0:{audio}",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-af",
        "aresample=16000:async=1:first_pts=0",
        "-f",
        "s16le",
        "pipe:1",
    ]
    with (
        tempfile.TemporaryFile() as log,
        sp.Popen(args, stdin=sp.DEVNULL, stderr=log, stdout=sp.PIPE, bufsize=65536) as p,
    ):
        try:
            while True:
                chunk = p.stdout.read(1024)
                if not chunk:
                    break
                x = np.frombuffer(chunk.ljust(1024, b"\0"), dtype="<i2").astype("float32") / 32768.0
                z = np.concatenate((tail, x))[None, :]
                pred, state = ses.run(None, {"input": z, "state": state, "sr": rate})
                tail = x[-64:]
                scores.append(float(pred[0, 0]))
        except BaseException:
            if p.poll() is None:
                p.kill()
            raise
        if p.wait() != 0 or not scores:
            log.seek(0)
            raise ValueError("解码原声失败 " + log.read(500).decode("utf-8", "replace"))
    return scores


def speech_spans(scores, threshold):
    groups = []
    for i, v in enumerate(scores):
        if v < threshold:
            continue
        if not groups or i - groups[-1][1] > 5:
            groups.append([i, i, 1])
        else:
            groups[-1][1] = i
            groups[-1][2] += 1
    return [(s * 32, (t + 1) * 32) for s, t, n in groups if n >= 3]


def complement(cues, limit):
    prev = 0
    for e in cues:
        if e.start > prev:
            yield prev, e.start
        prev = max(prev, e.end)
    if limit > prev:
        yield prev, limit


def cuts(d, stream):
    with tempfile.TemporaryDirectory() as tmp:
        vf = "scale=200:-2,select='gt(scene,0.22)',settb=expr=1/1000000000,metadata=mode=print:file=cuts.txt"
        run(
            FF
            + [
                "-v",
                "error",
                "-i",
                d["path"],
                "-map",
                f"0:{stream}",
                "-vf",
                vf,
                "-an",
                "-sn",
                "-f",
                "null",
                "-",
            ],
            cwd=tmp,
            timeout=3600,
        )
        f = Path(tmp) / "cuts.txt"
        if not f.is_file():
            raise ValueError("无切镜日志，请检查 metadata 滤镜")
        return [
            int(s) // 1000000
            for s in re.findall(r"\bpts:\s*(-?\d+)", f.read_text(encoding="utf-8"))
        ]


def audience(a):
    d = meta(a.video)
    track(d, a.stream, "video")
    track(d, a.audio_stream, "audio")
    if getattr(a, "check_edges", False) and a.skip_cuts:
        raise ValueError("检查切镜边界不能同时跳过切镜")
    if Path(a.out).exists():
        raise ValueError("请使用新报告路径")
    if not 0 < a.threshold < 1:
        raise ValueError("概率阈值应在 0 与 1 之间")
    doc = parse(a.ass)
    if doc.issues:
        raise ValueError(str(doc.issues[:2]))
    duration = round(float(d["format"]["duration"]) * 1000)
    if duration < 1:
        raise ValueError("需要有时长的本地视频")
    items = sorted(doc.events, key=lambda e: e.start)
    lines = [c for c in items if c.kind == "line"]
    audio = [c for c in items if c.kind in ("line", "song")]
    issues = []

    def flag(kind, e, why, at=None):
        t = e.start if at is None else at
        issues.append(dict(type=kind, id=e.i if e else None, at=stamp(t), ms=t, why=why))

    def audit(code, e=None, detail="", hard=False):
        flag(code, e, detail)

    lanes = audit_layout(doc, audit)
    changepoints = cuts(d, a.stream) if not a.skip_cuts else []
    model = Path(a.model or VAD_PATH)
    spans = []
    vad = "disabled"
    if not a.skip_speech:
        if model.is_file():
            digest = sha(model)
            if not a.model and digest != VAD_SHA:
                raise ValueError("Silero 模型校验失败，请验证来源或另选可信模型")
            try:
                scores = vad_scores(d, a.audio_stream, model)
            except ImportError as exc:
                if a.model:
                    raise
                vad = "missing_dependency: " + str(exc)
            else:
                spans = speech_spans(scores, a.threshold)
                vad = "checked" if spans else "no_speech_detected"
        elif a.model:
            raise ValueError("找不到指定模型")
        else:
            vad = "missing_model"
    if spans:
        for s, t in complement(audio, duration):
            if t - s < 300:
                continue
            for x, y in spans:
                if y <= s:
                    continue
                if x >= t:
                    break
                left = max(s, x)
                right = min(t, y)
                if right - left >= 300:
                    flag(
                        "voice_outside_cues",
                        None,
                        dict(
                            start=stamp(left),
                            end=stamp(right),
                            seconds=round((right - left) / 1000, 3),
                            context="字幕空白内有人声候选，核尾音、短应答和音效",
                        ),
                        left,
                    )
    for e in lines:
        text = e.text
        length = e.end - e.start
        if len(re.findall(r"(?m)^\s*[-–—]", text)) >= 2:
            flag("turns_together", e, "双人同条。先问后答时分别出字，同时说话才考虑主次分区")
        if re.search(r"(?:…+|\.{3,})\s*[\w\u3040-\u9fff]", text) and length >= 1500:
            flag("possible_reveal", e, "有停顿和后半句，核对关键词是否提前出现")
        if re.search(r"(?:这[本个张条]|那[本个张条]|一个|一位|不|没有)\s*\n", text):
            flag("broken_phrase", e, "换行可能拆开意群")
        if e.style.lower() in ("media", "telephone", "broadcast"):
            flag("sound_source", e, "核实现场与听筒切换、近声与远声")
        if length <= 1400:
            near = [t for t in changepoints if e.start - 130 <= t <= e.end + 65]
            if near:
                flag("short_at_cut", e, dict(cuts_ms=near[:6], context="短答是否留给了下一镜"))
        if e.style.casefold() == "secondary":
            flag("secondary", e, "核次要声是否真的插话，检查上下两行在整段内保持稳定")
    for e in items:
        if e.kind == "song" and e.end - e.start >= 5200 and len(e.text.strip()) <= 8:
            flag("lyric_hold", e, "短歌词长时间悬停，核演唱顺序和句意")
        if e.kind == "note":
            flag("note_focus", e, "核对首次揭晓、同屏负担和退场")
    active = []
    for f in lines:
        active = [e for e in active if e.end > f.start]
        for e in active:
            flag(
                "speech_simultaneous",
                f,
                dict(
                    previous=e.i,
                    ms=min(e.end, f.end) - f.start,
                    context="对听后定主次，不自动消除重叠",
                ),
            )
        active.append(f)
    for e, f in zip(lines, lines[1:]):
        if (
            f.style != e.style
            and 0 <= f.start - e.end < 250
            and f.style.casefold() in ("media", "thought", "narration", "imagine")
        ):
            flag("role_change", f, "声音变了还是仅切镜？核说话人、口型、音质")
    issues.sort(key=lambda r: r["ms"])
    from collections import Counter

    summary = dict(
        events=len(items),
        candidates=len(issues),
        by_kind=dict(Counter(i["type"] for i in issues)),
        speech_check=vad,
        cut_check="skipped" if a.skip_cuts else "checked",
        reading_lanes=lanes,
    )
    from coverage_gaps import audit as find_gaps

    gaps = find_gaps(
        items,
        getattr(a, "source", None),
        getattr(a, "transcript", None),
        duration,
        spans,
        vad in ("checked", "no_speech_detected"),
    )
    if getattr(a, "check_edges", False):
        from coverage_gaps import edges
        from sheets import frame_times

        gaps["frame_edges"] = edges(items, changepoints, frame_times(d, a.stream))
        summary["edges_for_review"] = len(gaps["frame_edges"])
    summary["asr_loops"] = len(gaps["asr_loops"])
    summary["source_edges"] = [z for z in gaps["source_gaps"] if z["region"] != "middle"]
    atomic(
        a.out,
        encode(
            dict(
                **summary,
                coverage_gaps=gaps,
                ass_sha256=sha(a.ass),
                path=d["path"],
                stream=a.stream,
                audio_stream=a.audio_stream,
                candidates_by_time=issues,
                voice_intervals_ms=spans,
                cuts_ms=changepoints,
                vad_threshold=a.threshold,
                scope="候选不等于错误。模型只估计有声区间，不能认人、判漏译或自动改轴。音乐、噪声、耳语、叠声、动画闪白都需回看。",
            )
        ),
    )
    return summary
