"""Pinned, private, per-user local tool runtime. No persistent PATH or shell changes."""

import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess as sp
import uuid
import zipfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
LOCK = HERE / "dependencies.lock.json"
DATA = json.loads(LOCK.read_text(encoding="utf-8"))
ASSETS = {x["key"]: x for x in DATA["assets"]}


def digest(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked(p, expected):
    if not p.is_file() or p.is_symlink() or digest(p) != expected:
        raise ValueError("校验未通过，已保留原件，请核查或另选缓存目录。文件 " + str(p))
    return p


def fetch(cache, offline, row):
    name = row["name"]
    if name != Path(name).name or ":" in name:
        raise ValueError("不支持的文件名")
    dst = cache / name
    if dst.exists():
        return checked(dst, row["sha256"])
    if offline:
        raise FileNotFoundError("离线缓存缺失 " + name)
    for turn, url in enumerate(row["urls"] * (4 if len(row["urls"]) == 1 else 2)):
        if not url.startswith("https://"):
            raise ValueError("下载要求 HTTPS")
        tmp = cache / (uuid.uuid4().hex + ".part")
        try:
            req = Request(url, headers={"User-Agent": "VLKit/1.0", "Accept-Encoding": "identity"})
            curl = Path(os.environ["SystemRoot"]) / "System32/curl.exe"
            if turn % 2 and curl.is_file():
                ans = sp.run(
                    [
                        curl,
                        "-q",
                        "--fail",
                        "--silent",
                        "--show-error",
                        "--location",
                        "--proto",
                        "=https",
                        "--proto-redir",
                        "=https",
                        "--connect-timeout",
                        "30",
                        "--max-time",
                        "900",
                        "--max-filesize",
                        str(row["size"]),
                        "--output",
                        tmp,
                        url,
                    ],
                    stdin=sp.DEVNULL,
                    capture_output=True,
                    timeout=920,
                )
                if ans.returncode:
                    raise OSError("curl 退出码 " + str(ans.returncode))
                n = tmp.stat().st_size
            else:
                with urlopen(req, timeout=120) as res, tmp.open("xb") as out:
                    if not res.url.startswith("https://"):
                        raise ValueError("下载重定向必须为 HTTPS")
                    n = 0
                    while block := res.read(512 * 1024):
                        n += len(block)
                        if n > row["size"]:
                            raise ValueError("长度超过发布清单")
                        out.write(block)
            if n != row["size"] or digest(tmp) != row["sha256"]:
                raise ValueError("下载不完整或哈希不符")
            try:
                tmp.rename(dst)
            except FileExistsError:
                checked(dst, row["sha256"])
            print("  已验证", name, flush=True)
            return dst
        except (OSError, ValueError, EOFError, HTTPException, sp.TimeoutExpired) as e:
            print(f"  {name} 第 {turn + 1} 次未完成，{type(e).__name__}", flush=True)
            error = str(e).split("?")[0][:160]
        finally:
            tmp.unlink(missing_ok=True)
    raise OSError("多次下载未成功，可重试或使用核过的离线缓存。" + name + " " + error)


def get_all(cache, offline):
    cache.mkdir(parents=True, exist_ok=True)
    print(f"[2/5] 校验 {len(ASSETS)} 项已锁定的下载。只访问依赖发布源。", flush=True)
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(fetch, cache, offline, row) for row in ASSETS.values()]
        for task in concurrent.futures.as_completed(futures):
            try:
                task.result()
            except Exception as exc:
                errors.append(str(exc))
    if errors:
        raise ValueError("\n".join(errors))
    return {k: cache / v["name"] for k, v in ASSETS.items()}


def unpackage_zipped(src, dst):
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            p = dst / info.filename
            if (
                not p.resolve().is_relative_to(dst.resolve())
                or ":" in info.filename
                or info.external_attr >> 28 == 10
            ):
                raise ValueError("不安全的压缩项")
        z.extractall(dst)


def check_components(rt):
    for rel, h in DATA["components"].items():
        checked(rt / rel, h)


def runtime_manifest(rt):
    trees = [rt / p for p in ("timing-tools", "models", "bin", "fonts")]
    return {
        p.relative_to(rt).as_posix(): digest(p)
        for folder in trees
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not ("__pycache__" in p.parts and p.suffix == ".pyc")
    }


def existing(root):
    # A fresh suffix on failure keeps interrupted or locally modified installs intact.
    prefix = "r-" + digest(LOCK)[:8] + "-"
    if not root.is_dir():
        return None
    for release in sorted(root.iterdir()):
        if not release.name.startswith(prefix) or release.is_symlink() or release.is_junction():
            continue
        rt = release / "video-localization"
        f = rt / "ready.json"
        if not f.is_file():
            continue
        try:
            old = json.loads(f.read_text(encoding="utf8"))
            if old["lock"] != digest(LOCK) or old["runtime"] != str(rt):
                continue
            check_components(rt)
            if runtime_manifest(rt) == old["files"]:
                return rt
        except (KeyError, OSError, ValueError):
            pass
        print("  旧运行目录有变动，保留原样。", rt, flush=True)
    return None


def private_env(rt):
    env = os.environ.copy()
    env.update(
        LOCALAPPDATA=str(rt.parent),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PATH=os.pathsep.join(
            [
                str(rt / "bin"),
                str(rt / "timing-tools/Scripts"),
                str(rt / "timing-tools"),
                env.get("PATH", ""),
            ]
        ),
    )
    return env


def build_runtime(root, source):
    rt = root / ("r-" + digest(LOCK)[:8] + "-" + uuid.uuid4().hex[:6]) / "video-localization"
    if ";" in str(rt):
        raise ValueError("运行目录不能包含分号，请另选 -RuntimeRoot")
    rt.mkdir(parents=True, exist_ok=False)
    print("[3/5] 配置独立 Python、FFmpeg、语音模型和打轴工具。", rt, flush=True)
    py = rt / "timing-tools"
    unpackage_zipped(source["python.zip"], py)
    (py / "python312._pth").write_text(
        "python312.zip\n.\nLib/site-packages\nimport site\n", encoding="ascii"
    )
    site = py / "Lib/site-packages"
    site.mkdir(parents=True)
    unpackage_zipped(source["pip"], site)
    bindir = rt / "bin"
    bindir.mkdir()
    env = private_env(rt)

    def run(*args, timeout=900):
        cmd = [str(v) for v in args]
        p = sp.run(cmd, cwd=rt, env=env, stdin=sp.DEVNULL, capture_output=True, timeout=timeout)
        if p.returncode:
            output = (p.stdout[-1000:] + b"\n" + p.stderr[-2000:]).decode("utf8", "replace")
            raise RuntimeError(Path(cmd[0]).name + " 退出码 " + str(p.returncode) + "\n" + output)

    run(
        source["7zr.exe"],
        "e",
        "-y",
        "-o" + str(bindir),
        source["ffmpeg.7z"],
        r"ffmpeg-9.0.2-full_build\bin\ffmpeg.exe",
        r"ffmpeg-9.0.2-full_build\bin\ffprobe.exe",
    )
    models = rt / "models"
    ja = models / "ja-phoneme-v4-q4"
    ja.mkdir(parents=True)
    shutil.copyfile(source["phoneme.onnx"], ja / "model_q4.onnx")
    shutil.copyfile(source["vocab.json"], ja / "vocab.json")
    shutil.copyfile(source["whisper.bin"], models / "ggml-small-q5_1.bin")
    with zipfile.ZipFile(source["silero-vad"]) as whl:
        (models / "silero-vad-6.3.onnx").write_bytes(whl.read("silero_vad/data/silero_vad.onnx"))
    (rt / "fonts").mkdir()
    for item in ("NotoSansCJKsc-Regular.otf", "Noto-LICENSE.txt"):
        shutil.copyfile(source[item], rt / "fonts" / item)
    # Only preverified local artifacts. The two pure Python sdists build with the locked backend.
    python = [py / "python.exe", "-B", "-X", "utf8"]
    pip = python + ["-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir"]
    install = pip + [
        "install",
        "--no-build-isolation",
        "--no-index",
        "--no-deps",
        "--no-compile",
        "--no-warn-script-location",
        "--no-input",
    ]
    build = ["setuptools", "wheel", "packaging"]
    packages = [
        k for k, v in ASSETS.items() if "version" in v and k not in build + ["pip", "silero-vad"]
    ]
    run(*install, *(source[k] for k in build))
    run(*install, *(source[k] for k in packages))
    check_components(rt)
    run(*pip, "check")
    run(
        *python,
        "-c",
        "import cv2,numpy,onnxruntime,uharfbuzz,fontTools,PIL,pysubs2,ffsubsync,sqlite3",
    )
    run(py / "Scripts/ffsubsync.exe", "--version")
    receipt = dict(lock=digest(LOCK), runtime=str(rt), files=runtime_manifest(rt))
    (rt / "ready.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=1), encoding="utf8"
    )
    return rt
