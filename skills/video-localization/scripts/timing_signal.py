"""Offline evidence in media time. No audio leaves the local FFmpeg process tree."""

import hashlib
import math
import os
import subprocess as sp
import tempfile
from pathlib import Path

from audience import VAD_PATH, VAD_SHA, cuts, speech_spans
from common import CACHE, atomic, encode, load, sha
from media import FF, meta, track
from sheets import frame_times

JA_DIR = CACHE / "models" / "ja-phoneme-v4-q4"
JA_MODEL = "0151f5bd899a86aab0d34c06dba74689e60a95e6dce0a6642b6c005b74aef630"
JA_VOCAB = "9c5c09049b351bf19479c84c646c69dd3f6fa12c2030b4318215ba4458211b05"
SYNC = CACHE / "timing-tools" / ("Scripts/ffsubsync.exe" if os.name == "nt" else "bin/ffsubsync")


def model_file(path, digest):
    if not path.is_file() or sha(path) != digest:
        raise ValueError("未找到校验通过的离线模型文件 " + str(path))
    return path


def session(path, threads):
    import onnxruntime as rt

    opt = rt.SessionOptions()
    opt.intra_op_num_threads = threads
    opt.inter_op_num_threads = 1
    return rt.InferenceSession(path.read_bytes(), opt, providers=["CPUExecutionProvider"])


def pcm(video, idx):
    import numpy as np

    with tempfile.TemporaryFile() as out:
        p = sp.run(
            FF
            + [
                "-v",
                "error",
                "-xerror",
                "-i",
                video,
                "-map",
                f"0:{idx}",
                "-vn",
                "-sn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-af",
                "aresample=16000:async=1:first_pts=0",
                "-f",
                "s16le",
                "pipe:1",
            ],
            stdout=out,
            stderr=sp.PIPE,
            stdin=sp.DEVNULL,
            timeout=3600,
        )
        if p.returncode or out.tell() < 3200:
            raise ValueError("音轨解码失败 " + p.stderr.decode("utf8", "replace")[-400:])
        out.seek(0)
        return np.fromfile(out, dtype="<i2")


def silero(x):
    import numpy as np

    rt = session(model_file(VAD_PATH, VAD_SHA), 1)
    sr = np.array(16000, dtype=np.int64)
    state = np.zeros((2, 1, 128), dtype=np.float32)
    frames = np.pad(x, (64, (-len(x)) % 512))
    values = []
    for i in range(0, len(x), 512):
        signal = frames[i : i + 576].astype("float32")[None, :] / 32768.0
        prob, state = rt.run(None, dict(input=signal, state=state, sr=sr))
        values.append(float(prob[0][0]))
    return np.asarray(values, dtype=np.float32)


def phones(x, threads):
    import numpy as np

    model = model_file(JA_DIR / "model_q4.onnx", JA_MODEL)
    tokens = load(model_file(JA_DIR / "vocab.json", JA_VOCAB))
    inv = [k for k in sorted(tokens, key=tokens.get)]
    rt = session(model, threads)
    # 400-sample receptive field, 320-sample stride. Context is overlapped, retained bins are disjoint.
    count = (len(x) + 319) // 320
    data = np.empty((count, len(inv)), np.float32)
    for i in range(0, count, 600):
        n = min(600, count - i)
        l = (i - 50) * 320
        r = (i + n + 50) * 320 + 80
        raw = x[max(0, l) : r].astype(np.float32) / 32768.0
        raw = np.pad(raw, (max(0, -l), max(0, r - len(x))))
        z = rt.run(None, {"input_values": raw[None, :]})[0][0]
        if z.shape != (n + 100, len(inv)):
            raise ValueError("音素输出维度不符")
        z = z[50 : 50 + n]
        z = z - np.max(z, axis=-1, keepdims=True)
        data[i : i + n] = z - np.log(np.exp(z).sum(axis=-1, keepdims=True))
    if not np.isfinite(data).all():
        raise ValueError("音素打分出现异常")
    return data, inv


def peaks(logp, tokens):
    import numpy as np

    ids = logp.argmax(axis=1)
    beg = np.nonzero(np.r_[True, ids[1:] != ids[:-1]])[0]
    rows = []
    for i, j in zip(beg, np.r_[beg[1:], len(ids)]):
        token = tokens[ids[i]]
        if token in ("PAD", "sil", "pau", "UNK", "SOS", "EOS"):
            continue
        k = int(i + np.argmax(logp[i:j, ids[i]]))
        rows.append([k * 20 + 12, token, round(float(np.exp(logp[k, ids[k]])), 3)])
    return rows


def extract(a):
    from io import BytesIO

    import numpy as np

    src = meta(a.video)
    au = track(src, a.audio_stream, "audio")
    if abs(float(src["format"].get("start_time", 0))) > 0.002:
        raise ValueError("请先校正非零容器起点")
    if not 1 <= a.threads <= 32 or not 0.01 < a.threshold < 0.99:
        raise ValueError("线程或 VAD 阈值不合理")
    if a.stream is not None:
        track(src, a.stream, "video")
    out = Path(a.out)
    if out.exists():
        raise ValueError("请选择新的特征目录")
    at = round(float(au.get("start_time", 0)) * 1000)
    if abs(at) > 120000:
        raise ValueError("请核对选定音轨的时间基")
    x = pcm(src["path"], a.audio_stream)
    end = round(len(x) / 16)
    duration = round(float(src["format"].get("duration") or end / 1000) * 1000)
    scored = silero(x)
    spans = [[s, min(t, end)] for s, t in speech_spans(scored, a.threshold)]
    power = np.pad(x, (0, (-len(x)) % 160)).astype("float32").reshape(-1, 160) / 32768.0
    wave = np.maximum(-96, 10 * np.log10(1e-10 + (power**2).mean(axis=1)))
    del power
    details = dict(
        version=1,
        video_sha256=sha(src["path"]),
        audio_stream=a.audio_stream,
        video_stream=a.stream,
        sample_rate=16000,
        duration_ms=duration,
        decoded_end_ms=end,
        audio_start_ms=at,
        vad_sha256=VAD_SHA,
        threshold=a.threshold,
        spans_ms=spans,
        voice_ms=sum(y - x for x, y in spans),
        pcm_sha256=hashlib.sha256(x.tobytes()).hexdigest(),
        audio_tail_warning=duration - end > 250,
        frame_ms=[],
        cut_ms=[],
        phones=[],
        tokens=[],
        phoneme_model=None,
    )
    features = {"rms_db": wave.round(2), "vad": scored}
    if a.ja:
        p, t = phones(x, a.threads)
        features["ja_logp"] = p.astype("float16")
        details.update(phones=peaks(p, t), tokens=t, phoneme_model=JA_MODEL)
    if a.stream is not None:
        details["cut_ms"] = cuts(src, a.stream)
        details["frame_ms"] = frame_times(src, a.stream)
    buf = BytesIO()
    np.savez_compressed(buf, **features)
    data = buf.getvalue()
    details["arrays_sha256"] = hashlib.sha256(data).hexdigest()
    out.mkdir(parents=True, exist_ok=False)
    atomic(out / "measurements.npz", data)
    atomic(out / "evidence.json", encode(details))
    return dict(
        audio_stream=a.audio_stream,
        duration_ms=duration,
        audio_end_ms=end,
        spans=len(spans),
        phones=len(details["phones"]),
        frames=len(details["frame_ms"]),
        cuts=len(details["cut_ms"]),
        audio_tail_warning=details["audio_tail_warning"],
    )


def evidence(path, arrays=False):
    data = load(Path(path) / "evidence.json")
    if data.get("version") != 1:
        raise ValueError("特征版本不匹配")
    if not arrays:
        return data
    import numpy as np

    f = Path(path) / "measurements.npz"
    if sha(f) != data["arrays_sha256"]:
        raise ValueError("特征不属于同一份记录，另建目录重算")
    with np.load(f, allow_pickle=False) as z:
        return data, {k: z[k].astype("float32") for k in z.files}


def ctc(logp, names, terms, origin):
    """CTC Viterbi alignment of a known Japanese phoneme sequence in a bounded excerpt.
    Permit unrelated sounds at both ends. Blank-separated repeated phones cannot collapse.
    """
    import numpy as np

    if not terms or any(
        s not in names or s in ("PAD", "UNK", "sil", "pau", "SOS", "EOS") for s in terms
    ):
        raise ValueError("原语音素为空或含未知项，按日语读音核对词表")
    idx = {v: i for i, v in enumerate(names)}
    states = np.full(2 * len(terms) + 1, idx["PAD"], np.int32)
    states[1::2] = [idx[s] for s in terms]
    if len(logp) < len(terms) + sum(a == b for a, b in zip(terms, terms[1:])):
        raise ValueError("片段短于给定的音素序列")
    # Relative log probability compared to the local top prediction. Matching real phones earns a small bonus.
    logits = logp[:, states] - logp.max(axis=1, keepdims=True)
    logits[:, 1::2] += 0.15
    n = len(states)
    v = np.full(n, -np.inf)
    v[0] = 0
    trace = np.zeros((len(logp), n), np.uint8)
    score = -np.inf
    last = -1
    skip = np.zeros(n, bool)
    skip[2:] = (states[2:] != states[:-2]) & (states[2:] != idx["PAD"])
    options = np.full((3, n), -np.inf)
    for i, row in enumerate(logits):
        options[0] = v
        options[1, 1:] = v[:-1]
        options[2, 2:] = v[:-2]
        options[2, ~skip] = -np.inf
        trace[i] = np.argmax(options, axis=0)
        v = options.max(axis=0) + row
        v[0] = 0
        if v[-2] > score:
            score = float(v[-2])
            last = i
    if last < 0:
        raise ValueError("无可对齐路径")
    t = last
    s = n - 2
    indices = [[] for _ in terms]
    while t >= 0 and s:
        if s % 2:
            indices[s // 2].append(t)
        s -= int(trace[t, s])
        t -= 1
    if s or any(not z for z in indices):
        raise ValueError("不完整对齐路径")
    path = []
    for sound, ii in zip(terms, indices):
        label = idx[sound]
        k = max(ii, key=lambda z: logp[z, label])
        path.append(
            dict(
                phone=sound,
                peak_ms=origin + k * 20 + 12,
                p=round(math.exp(float(logp[k, label])), 4),
                top=bool(np.argmax(logp[k]) == label),
            )
        )
    match = sum(s["top"] for s in path) / len(path)
    confidence = float(np.median([s["p"] for s in path]))
    return dict(
        first_peak_ms=path[0]["peak_ms"],
        last_peak_ms=path[-1]["peak_ms"],
        matches=round(match, 3),
        median_p=round(confidence, 4),
        path=path,
        review_only=bool(
            len(terms) < 4
            or match < 0.62
            or confidence < 0.45
            or not path[0]["top"]
            or not path[-1]["top"]
            or min(indices[0]) < 3
            or last >= len(logp) - 3
        ),
    )


def align(a):
    z, arrays = evidence(a.evidence, True)
    if z["phoneme_model"] != JA_MODEL or "ja_logp" not in arrays:
        raise ValueError("先用 extract --ja 建立日语证据")
    todo = load(a.plan)
    keys = set()
    results = []
    if todo.get("language") != "ja" or not todo.get("segments"):
        raise ValueError("仅接收已确认的日语原句与读音，不对齐译文")
    if (
        todo.get("video_sha256") != z["video_sha256"]
        or type(todo.get("audio_stream")) != int
        or todo["audio_stream"] != z["audio_stream"]
    ):
        raise ValueError("原声版本或音轨不符")
    if "evidence_sha256" in todo and todo["evidence_sha256"] != sha(
        Path(a.evidence) / "evidence.json"
    ):
        raise ValueError("特征版本不符")
    for row in todo["segments"]:
        key = row["key"]
        start = row["start_ms"]
        end = row["end_ms"]
        if not key or key in keys or not str(row["spoken"]).strip():
            raise ValueError("需要唯一的段名和原句")
        keys.add(key)
        if (
            type(start) != int
            or type(end) != int
            or not 0 <= start < end <= z["decoded_end_ms"]
            or end - start > 30000
        ):
            raise ValueError("音素窗须在音轨内，每个短句至多 30 秒")
        lo = (start + 19) // 20
        hi = end // 20
        terms = row["phones"].split()
        if len(terms) > 500:
            raise ValueError("请按说话人和短句提供音素")
        result = ctc(arrays["ja_logp"][lo:hi], z["tokens"], terms, lo * 20)
        if row.get("overlap") or row.get("ambiguous"):
            result["review_only"] = True
        results.append({**row, **result})
    stats = dict(segments=len(results), low_support=sum(x["review_only"] for x in results))
    atomic(
        a.out,
        encode(
            dict(
                **stats,
                video_sha256=z["video_sha256"],
                audio_stream=z["audio_stream"],
                plan_sha256=sha(a.plan),
                results=results,
                scope="20 毫秒步幅。返回日语音素的证据峰，边界不是精确口型或收音。复听后再定中文入出点，低匹配、短喊、拖音、重叠与数字读法尤其要复核。",
            )
        ),
    )
    return stats
