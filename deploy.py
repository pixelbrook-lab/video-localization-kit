"""Windows user-local deployment. Invoked by setup.ps1 in a verified bootstrap."""

import argparse
import json
import shutil
import subprocess as sp
import sys
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import runtime as rt

NAMES = ("video-localization", "subtitle-timing")
KIND = "VLKit-1"
MARKER = ".vl/config.json"


def safe(p):
    if p.is_symlink() or p.is_junction():
        raise ValueError("目标是链接或联接点，请指定实际独立目录。" + str(p))


def validate_skills():
    """Only install regular files included in the verified package manifest."""
    rows = json.loads((BASE / "files.json").read_text(encoding="utf-8"))["files"]
    expected = {r["path"]: r["sha256"] for r in rows if r["path"].startswith("skills/")}
    src = BASE / "skills"
    safe(src)
    actual = {}
    for p in src.rglob("*"):
        safe(p)
        if p.is_file() and not ("__pycache__" in p.parts and p.suffix == ".pyc"):
            actual[p.relative_to(BASE).as_posix()] = rt.digest(p)
    if actual != expected or any("skills/" + n + "/SKILL.md" not in expected for n in NAMES):
        raise ValueError("技能目录含额外或不匹配的文件，请从发行包重新解压到空目录。")


def verify_skills(src, dst):
    safe(dst)
    if not dst.exists():
        return
    if not dst.is_dir():
        raise ValueError("同名路径不是目录 " + str(dst))

    def inventory(folder):
        files = {}
        for p in folder.rglob("*"):
            safe(p)
            if p.is_file() and not ("__pycache__" in p.parts and p.suffix == ".pyc"):
                files[p.relative_to(folder).as_posix()] = rt.digest(p)
        return files

    if inventory(src) != inventory(dst):
        raise ValueError("已有技能与这个包的版本或内容不同，已保留，未覆盖。请先比对 " + str(dst))


def check_targets(a):
    home = a.home
    work = a.workspace
    for p in (home, home / "skills", work, a.runtime, a.cache):
        safe(p)
        if p.exists() and not p.is_dir():
            raise ValueError("需要目录 " + str(p))
    for p in (home, a.runtime, a.cache, BASE):
        if work.resolve().is_relative_to(p.resolve()) or p.resolve().is_relative_to(work.resolve()):
            raise ValueError("工作区应独立于技能、接手包、缓存和运行目录。" + str(work))
    for n in NAMES:
        verify_skills(BASE / "skills" / n, home / "skills" / n)
    if work.exists() and any(work.iterdir()):
        for rel in (".vl", MARKER, "AGENTS.md", "vl.ps1", "AGENTS.override.md"):
            safe(work / rel)
        if not (work / MARKER).is_file() or (work / "AGENTS.override.md").exists():
            raise ValueError(
                "现有目录含其他内容，已全部保留。请用 -Workspace 指向空的影视专用新目录。"
                + str(work)
            )
        conf = json.loads((work / MARKER).read_text(encoding="utf8"))
        if conf.get("format") != KIND or Path(conf.get("skills", "")) != home / "skills":
            raise ValueError("工作区已绑定其他配置，请另选新目录。")


def install_skills(home):
    root = home / "skills"
    root.mkdir(parents=True, exist_ok=True)
    results = {}
    for name in NAMES:
        src = BASE / "skills" / name
        dst = root / name
        verify_skills(src, dst)
        if dst.exists():
            results[name] = "相同，复用"
            continue
        move_from = root / (".vl-new-" + uuid.uuid4().hex)
        shutil.copytree(src, move_from, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        verify_skills(src, move_from)
        move_from.rename(dst)
        results[name] = "已安装"
    return results


FONT_TEST = r"""
import sys,re
from fontTools.ttLib import TTFont
p=sys.argv[1]
font=TTFont(p,fontNumber=0,lazy=True)
try:
    name=font['name'].getBestFamilyName()
    cmap=font.getBestCmap()
    if not name or re.search(r'[\r\n,{}\\]',name) or any(ord(c) not in cmap for c in '简体中文字幕对白汉化，。！？'):
        raise ValueError('字体内部名或常用简体字覆盖不合格')
    print(name)
finally:font.close()
"""


def settings(a, r):
    font = (
        r / "fonts/NotoSansCJKsc-Regular.otf"
        if a.font == "auto"
        else Path(a.font).resolve(strict=True)
    )
    if font.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
        raise ValueError("请使用合法的 TTF、OTF、TTC 或 OTC 字体文件")
    resp = sp.run(
        [r / "timing-tools/python.exe", "-B", "-X", "utf8", "-c", FONT_TEST, font],
        encoding="utf8",
        errors="replace",
        capture_output=True,
        cwd=r,
        timeout=60,
        env=rt.private_env(r),
    )
    if resp.returncode:
        raise ValueError("字体核查失败。" + resp.stderr[-440:])
    family = resp.stdout.strip()
    cfg = dict(
        format=KIND,
        skills=str(a.home / "skills"),
        runtime=str(r),
        font=str(font),
        font_sha256=rt.digest(font),
        family=family,
        template=str(a.workspace / ".vl/starter.ass"),
    )
    # Only a pinned interpreter is placed in the launcher; never evaluate text from the material.
    exe = str(r / "timing-tools/python.exe").replace("'", "''")
    entry = (
        "$ErrorActionPreference = 'Stop'\r\n"
        "& '" + exe + "' -B -X utf8 (Join-Path $PSScriptRoot '.vl\\start.py') @args\r\n"
        "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\r\n"
    )
    body = (
        (BASE / "workspace.md")
        .read_text(encoding="utf8")
        .replace("{{skills}}", str(a.home / "skills"))
        .replace("{{family}}", family)
    )
    starter = (BASE / "skills/video-localization/assets/starter.ass").read_text(
        encoding="utf-8-sig"
    )
    starter = starter.replace("Noto Sans CJK SC", family)
    return {
        ".vl/start.py": (BASE / "start.py").read_bytes(),
        ".vl/demo.py": (BASE / "demo.py").read_bytes(),
        ".vl/smoke.py": (BASE / "smoke.py").read_bytes(),
        ".vl/starter.ass": starter.encode("utf-8-sig"),
        "vl.ps1": entry.encode("utf-8-sig"),
        MARKER: (json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf8"),
        "AGENTS.md": body.encode("utf8"),
    }


def no_conflicts(folder, files):
    for rel, data in files.items():
        p = folder / rel
        safe(p)
        if p.exists() and (not p.is_file() or p.read_bytes() != data):
            raise ValueError("已有配置内容不同，已保留，未替换。请另选空工作区或先比对。" + str(p))


def place(folder, files):
    for rel, data in files.items():
        p = folder / rel
        if p.exists():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as f:
            f.write(data)


def launch(r, work, cmd):
    p = sp.run(
        [r / "timing-tools/python.exe", "-B", "-X", "utf8", work / ".vl/start.py", cmd],
        capture_output=True,
        stdin=sp.DEVNULL,
        cwd=work,
        timeout=1800 if cmd == "selftest" else 120,
        encoding="utf8",
        errors="replace",
    )
    if p.returncode and not (cmd == "discover" and p.returncode == 3):
        raise RuntimeError(cmd + " 未通过 " + p.stderr[-900:])
    return json.loads(p.stdout)


def main():
    p = argparse.ArgumentParser()
    for k in ("home", "workspace", "runtime", "cache"):
        p.add_argument("--" + k, type=Path, required=True)
    p.add_argument("--font", default="auto")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--download-only", action="store_true")
    a = p.parse_args()
    if a.download_only:
        rt.get_all(a.cache, a.offline)
        print("仅准备离线缓存。未安装技能，未创建工作区。", a.cache)
        return
    validate_skills()
    check_targets(a)
    r = rt.existing(a.runtime)
    if r is None:
        r = rt.build_runtime(a.runtime, rt.get_all(a.cache, a.offline))
    else:
        print("[2/5] 本地运行目录及文件哈希核对通过。")
        print("[3/5] 复用同版运行环境。", r)
    files = settings(a, r)
    check_targets(a)
    no_conflicts(a.workspace, files)
    print("[4/5] 连接两个同级技能和专用工作区。", flush=True)
    changes = install_skills(a.home)
    place(a.workspace, files)
    no_conflicts(a.workspace, files)
    print("[5/5] 检查本地工具、字体、语音模型和技能。", flush=True)
    result = launch(r, a.workspace, "check")
    print("用本地合成样片复核任务分流、转写、打轴、字幕渲染与封装读回。", flush=True)
    tested = launch(r, a.workspace, "selftest")
    if not tested.get("passed"):
        raise ValueError("样片自检未通过。")
    # The CLI may be omitted in a desktop-only distribution. Report that separately.
    try:
        discovery = launch(r, a.workspace, "discover")
    except (ValueError, RuntimeError, sp.TimeoutExpired, OSError) as exc:
        discovery = dict(verified=False, reason=str(exc))
    report = dict(
        skills=changes,
        workspace=str(a.workspace),
        runtime_ready=result["ready"],
        font=result["family"],
        discovery=discovery,
        selftest=tested,
        launcher=str(a.workspace / "vl.ps1"),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not discovery.get("verified"):
        print(
            "本地引擎通过。技能发现尚未验证，请在目标 Codex 新会话核实，必要时按完整路径读两个 SKILL.md。"
        )
    print("本地样片验收完成。请在 Codex 打开上方工作区，新建会话以加载目录规则。")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("安装未完成。" + str(exc)[:3500], file=sys.stderr)
        sys.exit(2)
