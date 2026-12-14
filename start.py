"""Workspace launcher. All media commands are local and explicitly requested."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import runpy
import shutil
import subprocess as sp
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
C = json.loads((HERE / "config.json").read_text(encoding="utf8"))
RT = Path(C["runtime"])
SKILLS = Path(C["skills"])
LIB = SKILLS / "video-localization/scripts"
TOOL = Path(sys.executable)
VIDEO = {
    ".mkv",
    ".avi",
    ".m4v",
    ".webm",
    ".mp4",
    ".mov",
    ".mpg",
    ".mpeg",
    ".ts",
    ".mts",
    ".m2ts",
    ".vob",
    ".wmv",
    ".flv",
    ".ogv",
    ".mxf",
    ".3gp",
}
SUB = {".srt", ".ass", ".ssa", ".vtt", ".sup", ".sub", ".smi", ".ttml"}
NAMES = ("video-localization", "subtitle-timing")


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def exec_local(args, timeout=180):
    ans = sp.run(
        [str(x) for x in args],
        capture_output=True,
        stdin=sp.DEVNULL,
        encoding="utf8",
        errors="replace",
        timeout=timeout,
        cwd=WORK,
    )
    if ans.returncode:
        raise RuntimeError((ans.stdout[-450:] + "\n" + ans.stderr[-900:]).strip())
    return ans.stdout


def call(*args):
    return json.loads(
        exec_local([TOOL, "-B", "-X", "utf8", Path(__file__).resolve(), *args], timeout=900)
    )


def check():
    # Import the native extensions. A matching package name alone doesn't prove their DLLs load.
    from importlib import import_module

    for name in ("cv2", "numpy", "onnxruntime", "fontTools", "PIL", "pysubs2", "uharfbuzz"):
        import_module(name)
    main, time = call("doctor"), call("timing", "doctor")
    missing = [
        "VL." + k
        for k in (
            "ffmpeg",
            "ffprobe",
            "chromaprint",
            "offline_model",
            "vad_deps",
            "local_vad",
            "fontTools",
            "PIL",
            "uharfbuzz",
            "numpy",
            "cv2",
            "pysubs2",
        )
        if not main.get(k)
    ]
    missing += [
        "TL." + k
        for k in ("ffmpeg", "ffprobe", "numpy", "onnxruntime", "vad_ok", "ja_ctc_ok", "ffsubsync")
        if not time.get(k)
    ]
    missing += [
        "filter." + k
        for k in (
            "ass",
            "subtitles",
            "whisper",
            "alphaextract",
            "bbox",
            "silencedetect",
            "showinfo",
        )
        if not main.get("filters", {}).get(k)
    ]
    for k in ("ffmpeg", "ffprobe"):
        if not main.get(k) or Path(main[k]).resolve() != (RT / "bin" / (k + ".exe")).resolve():
            missing.append(k + " 路径不匹配")
    if not Path(C["font"]).is_file() or not (HERE / "starter.ass").is_file():
        missing.append("本机中文字体或起稿模板")
    else:
        with Path(C["font"]).open("rb") as font:
            if hashlib.file_digest(font, "sha256").hexdigest() != C.get("font_sha256"):
                missing.append("字体文件已更换，须核对内部名字并重新试排")
    if missing:
        raise ValueError("未通过检查 " + ", ".join(missing))
    return {
        "ready": True,
        "python": str(TOOL),
        "ffmpeg": main["ffmpeg"],
        "ffprobe": main["ffprobe"],
        "whisper": main["offline_model"],
        "vad": main["local_vad"],
        "ja_ctc": time["ja_ctc_ok"],
        "ffsubsync": exec_local([time["ffsubsync"], "--version"]).strip() or time["ffsubsync"],
        "font": C["font"],
        "family": C["family"],
        "template": str(HERE / "starter.ass"),
        "workspace": str(WORK),
        "skill_files": [str(SKILLS / n / "SKILL.md") for n in NAMES],
        "codex_discovery": "另运行 discover 验证本机 Codex 技能列表",
    }


def discover():
    # Local app-server query only. No model prompt, credential reading or work session creation.
    exe = shutil.which("codex.exe")
    if not exe:
        return dict(verified=False, reason="找不到 codex.exe。可在实际新会话列出技能核实。")
    env = os.environ.copy()
    env["CODEX_HOME"] = str(SKILLS.parent)
    q = queue.Queue()
    p = sp.Popen(
        [exe, "app-server", "--listen", "stdio://"],
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        env=env,
        cwd=WORK,
        encoding="utf-8",
        errors="replace",
    )

    def read():
        for line in p.stdout:
            try:
                q.put(json.loads(line))
            except ValueError:
                pass
        q.put(None)

    threading.Thread(target=read, daemon=True).start()

    def request(method, params, index=None):
        obj = dict(jsonrpc="2.0", method=method, params=params)
        if index is not None:
            obj["id"] = index
        print(json.dumps(obj), file=p.stdin, flush=True)
        if index is None:
            return
        while True:
            r = q.get(timeout=30)
            if r is None:
                raise ValueError("Codex 本地服务器提前退出")
            if r.get("id") == index:
                if "error" in r:
                    raise ValueError("skills/list 接口未成功")
                return r["result"]

    try:
        request(
            "initialize", {"clientInfo": dict(name="vlkit_check", title="VLKit", version="1.0")}, 1
        )
        request("initialized", {})
        data = request("skills/list", dict(cwds=[str(WORK)], forceReload=True), 2)
        found = [
            dict(name=s.get("name"), file=s.get("path", ""), enabled=s.get("enabled"))
            for d in data["data"]
            for s in d["skills"]
            if s.get("name") in NAMES
        ]
        missing = [
            n
            for n in NAMES
            if not any(
                r["name"] == n
                and r["enabled"]
                and Path(r["file"]).resolve() == (SKILLS / n / "SKILL.md").resolve()
                for r in found
            )
        ]
        duplicates = [
            n for n in NAMES if sum(r["name"] == n and bool(r["enabled"]) for r in found) > 1
        ]
        return dict(
            verified=not missing and not duplicates,
            installed=found,
            missing_or_disabled=missing,
            duplicates=duplicates,
        )
    except (ValueError, KeyError, OSError, queue.Empty) as exc:
        return dict(verified=False, reason=str(exc) or "本机技能列表查询超时")
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except sp.TimeoutExpired:
            p.terminate()


def candidates(project=None):
    # Never traverse arbitrary drives, junctions or a supplied project state as instructions.
    if project is not None:
        dirs = [project.resolve(strict=True)]
    else:
        dirs = [WORK] + [
            p
            for p in WORK.iterdir()
            if p.is_dir()
            and not p.is_symlink()
            and not p.is_junction()
            and not p.name.startswith(".")
        ]
        pool = WORK / "工程"
        if pool in dirs:
            dirs += [
                p
                for p in pool.iterdir()
                if p.is_dir() and not p.is_symlink() and not p.is_junction()
            ]
    results = []
    for folder in dirs:
        file = folder / "project.json"
        if not file.is_file() or file.is_symlink() or file.stat().st_size > 1024 * 1024:
            continue
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
            title = data.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError()
        except (ValueError, AttributeError):
            results.append(dict(folder=str(folder), check="作品档案需核实，不能覆盖"))
            continue
        eps = folder / "episodes"
        known = []
        if eps.is_dir() and not eps.is_junction() and not eps.is_symlink():
            known = sorted(
                p.name
                for p in eps.iterdir()
                if p.is_dir()
                and not p.is_symlink()
                and not p.is_junction()
                and (p / "state.json").is_file()
            )
        results.append(dict(folder=str(folder), title=title, episodes=known))
    if project is not None and not results:
        raise ValueError("指定目录不含可读的 project.json。旧工程需保留原件后另建工作副本。")
    return results


def intake(argv):
    p = argparse.ArgumentParser(description="先判任务范围和素材。只读，不加工，不回传原声。")
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument(
        "--intent",
        choices=[
            "auto",
            "localize",
            "translate",
            "timing",
            "analyze",
            "timing-check",
            "review",
            "continue",
            "other",
        ],
        default="auto",
    )
    p.add_argument("--project", type=Path)
    p.add_argument("--episode", help="经确认的集号，仅用于查询")
    a = p.parse_args(argv)
    files = [f.resolve(strict=True) for f in a.files]
    if not all(f.is_file() for f in files):
        raise ValueError("请传入实际素材文件")
    media = [f for f in files if f.suffix.lower() in VIDEO]
    subtitles = [f for f in files if f.suffix.lower() in SUB]
    intent = a.intent
    if intent == "auto":
        if media and len(media) == len(files):
            intent = "localize"
        elif media and subtitles and len(media) + len(subtitles) == len(files):
            intent = "review"
        else:
            intent = "unspecified"
    task, mode = {
        "localize": ("video-localization", "完整简中汉化，先校原轴"),
        "translate": ("video-localization", "只翻译，保留原轴及格式"),
        "continue": ("video-localization", "先核工程、版本和最近登记的成果"),
        "timing": ("subtitle-timing", "仅校时，预演后另存副本"),
        "timing-check": ("subtitle-timing", "只读检查时间问题"),
        "analyze": ("video-localization", "只分析，不改稿和交付件"),
        "review": ("video-localization", "只审查，不能推定要重译或改轴"),
        "unspecified": (None, "缺少明确任务，先判断意图，不批量动工"),
        "other": (None, "按用户的其他要求处理，不进入汉化流程"),
    }[intent]
    report = dict(
        intent=intent,
        primary=task,
        secondary="subtitle-timing" if intent in ("localize", "continue") else None,
        objective=mode,
        intake_read_only=True,
        may_create_work_copy=intent in ("localize", "translate", "timing", "continue"),
        videos=len(media),
        sidecar_subtitles=[str(f) for f in subtitles],
    )
    if not task:
        return report
    projects = candidates(a.project)
    report["projects"] = projects
    report["version_rule"] = "只列候选，不能凭集号或同名自动套用其他作品。"
    if a.project and a.episode and "episodes" in projects[0]:
        report["next"] = "status" if a.episode in projects[0]["episodes"] else "inherit_then_init"
    elif projects:
        report["next"] = "compare_series_and_version"
    else:
        report["next"] = "new_project" if intent == "localize" and media else "check_material"
    if not report["may_create_work_copy"]:
        report["next"] = "read_only"
    report["tracks"] = []
    for f in media:
        d = call("probe", f)
        report["tracks"].append(
            {
                "path": str(f),
                "duration": d["format"].get("duration"),
                "total": d["stream_count"],
                "streams": [
                    {k: s.get(k) for k in ("index", "codec_type", "codec_name", "tags")}
                    for s in d["streams"]
                ],
            }
        )
    report["scope"] = (
        "无视频只能核文字、参考轴或已有材料。"
        if not media
        else "需核绝对流号、原声、版本和起中尾。"
    )
    return report


def verified_end(args):
    """A CFR video may finish a fraction of a frame after a full audio chunk.
    Respect explicit intervals, speech, silent samples and all existing progress.
    Only shorten an empty residual when the preceding audio actually reaches the boundary.
    """
    if "--help" in args or "-h" in args:
        return args
    from media import limits

    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("video")
    p.add_argument("--stream", type=int, required=True)
    p.add_argument("--start", default="0")
    p.add_argument("--end")
    p.add_argument("--chunk", type=int, default=120)
    for k in ("model", "queue", "language", "out"):
        p.add_argument("--" + k)
    a, unknown = p.parse_known_args(args[1:])
    if unknown or a.end is not None or not 10 <= a.chunk <= 600:
        return args
    d, lo, hi = limits(a)
    tail = (hi - lo) % (1000 * a.chunk)
    edge = hi - tail
    if edge <= lo or not 0 < tail <= 250 or abs(float(d["format"].get("start_time") or 0)) > 0.002:
        return args

    def samples(start, duration):
        cmd = [
            RT / "bin/ffmpeg.exe",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-ss",
            f"{start / 1000:.3f}",
            "-i",
            d["path"],
            "-map",
            f"0:{a.stream}",
            "-t",
            f"{duration / 1000:.3f}",
            "-vn",
            "-sn",
            "-ac",
            "1",
            "-af",
            "aresample=16000:async=1:first_pts=0",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "pipe:1",
        ]
        r = sp.run(cmd, stdin=sp.DEVNULL, capture_output=True, timeout=120)
        if r.returncode or r.stderr.strip():
            return None
        return len(r.stdout) // 2

    if samples(edge, tail) != 0:
        return args
    # Seek independently from one second before the boundary. Never infer silence from VAD.
    heard = samples(edge - 1000, 1000 + tail)
    if heard is None or not 15984 <= heard <= 16000:
        return args
    print(
        f"末尾 {tail} 毫秒只有画面。已从两个起点核实所选音轨的样本数，转写截止 {edge} 毫秒。",
        file=sys.stderr,
    )
    return [*args, "--end", f"{edge / 1000:.3f}"]


def main():
    args = sys.argv[1:]
    if not args:
        print(
            "vl.ps1 check | discover | selftest | demo --help | intake --help | doctor | timing --help | --help"
        )
        return 0
    if args[0] == "discover":
        info = discover()
        emit(info)
        return 0 if info["verified"] else 3
    if not LIB.is_dir() or not (SKILLS / NAMES[1] / "scripts/timing.py").is_file():
        raise ValueError("技能目录已移动或缺少同级技能，请核查安装路径。")
    if Path(sys.executable).resolve() != (RT / "timing-tools/python.exe").resolve():
        raise ValueError("请从工作区的 vl.ps1 启动，以使用本地隔离环境。")
    os.environ["LOCALAPPDATA"] = str(RT.parent)
    os.environ["PATH"] = os.pathsep.join(
        [
            str(RT / "bin"),
            str(RT / "timing-tools/Scripts"),
            str(TOOL.parent),
            os.environ.get("PATH", ""),
        ]
    )
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONUTF8"] = "1"
    if args[0] == "selftest":
        sys.path.insert(0, str(HERE))
        import smoke

        check()
        emit(smoke.test(HERE, C, call, exec_local))
    elif args[0] == "demo":
        sys.path.insert(0, str(HERE))
        import demo

        emit(demo.run(args[1:], HERE, C, call, exec_local))
    elif args[0] == "check":
        emit(check())
    elif args[0] == "intake":
        emit(intake(args[1:]))
    elif args[0] == "config":
        emit(C)
    else:
        if args[0] == "timing":
            script = SKILLS / NAMES[1] / "scripts/timing.py"
            args = args[1:]
        else:
            script = LIB / "vl.py"
        sys.path.insert(0, str(LIB))
        if script.name == "vl.py" and args[0] == "asr":
            args = verified_end(args)
        sys.argv = [str(script), *args]
        runpy.run_path(str(script), run_name="__main__")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, ImportError, sp.TimeoutExpired) as exc:
        sys.exit("工作区未通过检查。" + str(exc)[:1500])
