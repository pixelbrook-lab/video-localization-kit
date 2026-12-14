"""Resumable local ASR. Relative segment times are never written as episode times."""

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path

from common import MODEL, MODEL_SHA, atomic, encode, load, ms, run, sha, stamp
from media import FF, limits, pcm


def parse_srt(s):
    rows = []
    for portion in re.split(r"\n\s*\n", s.replace("\r", "").strip()):
        if not portion.strip():
            continue
        t = portion.splitlines()
        if t[0].strip().isdigit():
            t = t[1:]
        if len(t) < 2 or "-->" not in t[0]:
            raise ValueError("SRT 格式错误 " + portion[:100])
        a, b = t[0].strip().split("-->", 1)
        rows.append((ms(a.strip()), ms(b.strip().split()[0]), "\n".join(t[1:]).strip()))
    return rows


def local_model(t, model):
    p = Path(t) / "model.bin"
    try:
        os.link(model, p)
    except OSError:
        shutil.copyfile(model, p)


def asr(a):
    d, lo, hi = limits(a)
    if (
        not 10 <= a.chunk <= 600
        or not 2 <= a.queue <= 30
        or not re.fullmatch("[a-z]{2,3}|auto", a.language)
    ):
        raise ValueError("chunk 用 10～600 秒，queue 用 2～30 秒，语言用 ja、en 等或 auto")
    model = Path(a.model or MODEL).resolve(strict=True)
    mh = sha(model)
    if not a.model and mh != MODEL_SHA:
        raise ValueError("缓存中的默认模型未通过校验")
    key = dict(
        input_sha256=sha(d["path"]),
        model_sha256=mh,
        stream=a.stream,
        language=a.language,
        chunk=a.chunk,
        queue=a.queue,
        start_ms=lo,
        end_ms=hi,
        schema=1,
        origin=d["path"],
        ffmpeg=run(["ffmpeg", "-version"]).stdout.splitlines()[0],
    )
    root = Path(a.out).resolve()
    root.mkdir(exist_ok=True, parents=True)
    config = root / "asr.json"
    if config.is_file() and key != load(config):
        raise ValueError("模型、片源或设置不同，用新目录以免串集")
    if not config.exists():
        if any(root.iterdir()):
            raise ValueError("ASR 目录已有其他文件，请使用新子目录")
        atomic(config, encode(key))
    events = []
    reused = 0
    empty = 0
    count = 0
    warnings = []
    with tempfile.TemporaryDirectory() as tmp:
        for start in range(lo, hi, a.chunk * 1000):
            end = min(hi, start + a.chunk * 1000)
            part = root / f"{start:010d}-{end:010d}.json"
            prev = None
            if part.exists():
                prev = load(part)
                if (
                    [prev.get("lo"), prev.get("hi")] != [start, end]
                    or prev.get("key") != sha(config)
                    or prev.get("hash")
                    != hashlib.sha256(encode(prev["events"]).encode()).hexdigest()
                ):
                    raise ValueError("转写片段有变化，保留后另开目录核对 " + part.name)
                reused += 1
            else:
                if not (Path(tmp) / "model.bin").exists():
                    local_model(tmp, model)
                wav = Path(tmp) / (str(start) + ".wav")
                srt = wav.with_suffix(".srt")
                dur, digest = pcm(d, a.stream, start, end, wav)
                filt = f"whisper=model=model.bin:language={a.language}:use_gpu=false:queue={a.queue}:destination={srt.name}:format=srt"
                res = run(
                    FF + ["-loglevel", "error", "-i", wav.name, "-af", filt, "-f", "null", "-"],
                    tmp,
                    timeout=3600,
                )
                if res.stderr.strip() or not srt.exists():
                    raise ValueError(
                        "Whisper 未正常写入，请检查 ffmpeg 支持情况和模型 " + res.stderr[-500:]
                    )
                rows = []
                flags = []
                for x, y, text in parse_srt(srt.read_text(encoding="utf-8-sig")):
                    if x >= dur or x >= y or not text:
                        flags.append(f"异常候选 {x}-{y} {text[:60]}")
                        continue
                    if y > dur + 200:
                        flags.append(f"超出端点 {x}-{y}")
                    rows.append(dict(start=start + x, end=min(end, start + y), text=text))
                prev = dict(
                    lo=start,
                    hi=end,
                    key=sha(config),
                    pcm_sha256=digest,
                    events=rows,
                    flags=flags,
                    hash=hashlib.sha256(encode(rows).encode()).hexdigest(),
                )
                atomic(part, encode(prev))
                wav.unlink()
            count += 1
            if not prev["events"]:
                empty += 1
                warnings.append(f"{stamp(start)} 空片段，须核对静音、音乐或识别失败")
            warnings.extend(prev["flags"])
            events.extend(prev["events"])
    for i, r in enumerate(events):
        if i and events[i - 1]["end"] - r["start"] > 100:
            warnings.append(stamp(r["start"]) + " 候选重叠，复核时轴")
        if i >= 2 and events[i - 2]["text"] == events[i - 1]["text"] == r["text"]:
            warnings.append(stamp(r["start"]) + " 连续重复，复核是否为转写幻觉")
        if re.search(
            "ご視聴ありがとうございました|チャンネル登録|感谢观看|Thank you for watching",
            r["text"],
            re.I,
        ):
            warnings.append(stamp(r["start"]) + " 常见误识别，须核原声")
        if r["end"] - r["start"] > 12000:
            warnings.append(stamp(r["start"]) + " 候选段偏长，检查静音或配乐")
    text = "".join(
        f"{i}\n{stamp(r['start'])} --> {stamp(r['end'])}\n{r['text']}\n\n"
        for i, r in enumerate(events, 1)
    )
    target = root / "candidate.srt"
    if target.exists() and target.read_bytes() != text.encode("utf-8"):
        raise ValueError("candidate.srt 已改动，请保留人工修订后另存")
    if not target.exists():
        atomic(target, text)
    return dict(
        file=str(target),
        candidates=len(events),
        chunks=count,
        reused=reused,
        empty=empty,
        attention=warnings[:10],
        warning_count=len(warnings),
        status="转写候选，片段边界、音乐、专名与空白段须对原声复核",
    )
