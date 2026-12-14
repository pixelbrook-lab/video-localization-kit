"""Project checklists are derived from signed-off artifacts, never the reverse."""

import contextlib
import os
from pathlib import Path

from common import ROOT, atomic, encode, label, load, now, sha

STAGES = dict(
    source="核片与版本",
    context="人物、称谓与背景",
    sample="样片与样式",
    draft="场景初译与来源对照",
    listen="原声、笑点与疑点",
    polish="中文润色",
    typeset="时间轴、美术与译注",
    qa="静态检查及例外",
    playback="动态审片",
    delivery="交付核对",
)


@contextlib.contextmanager
def guard(folder):
    # Process-bound locks are released on crash.
    with (folder / ".vl.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def create(p, text):
    if not p.exists():
        atomic(p, text)


def base(a):
    root = Path(a.project).resolve()
    folder = root / "episodes" / label(a.episode)
    if not folder.resolve().is_relative_to(root):
        raise ValueError("工程路径越界")
    return root, folder


def init(a):
    root, ep = base(a)
    root.mkdir(exist_ok=True, parents=True)
    title = a.title.strip()
    if not title or "\n" in title:
        raise ValueError("请使用单行片名")
    with guard(root):
        meta = root / "project.json"
        if meta.exists() and load(meta).get("title") != title:
            raise ValueError("已有作品名称不同，另选工程目录")
        create(meta, encode(dict(title=title, created=now(), schema=1)))
        for name in (
            "00-工程规范.md",
            "01-人物与术语.md",
            "02-视觉与歌曲.md",
            "03-典故与译注.md",
            "04-问题与修复.md",
        ):
            create(
                root / name,
                (ROOT / "assets" / name).read_text(encoding="utf-8").replace("{{title}}", title),
            )
        ep.mkdir(exist_ok=True, parents=True)
        for sub in ("source", "drafts", "review", "release"):
            (ep / sub).mkdir(exist_ok=True)
        create(
            ep / "工作单.md",
            (ROOT / "assets/工作单.md")
            .read_text(encoding="utf-8")
            .replace("{{episode}}", a.episode),
        )
        create(ep / "state.json", encode(dict(schema=1, episode=a.episode, history=[])))
    return status(a)


def checkfiles(root, rec):
    bad = []
    for f in rec["files"]:
        p = root / f["path"]
        if not p.is_file() or p.stat().st_size != f["bytes"] or sha(p) != f["sha256"]:
            bad.append(f["path"])
    return bad


def summary(root, ep, st):
    events = {r["stage"]: r for r in st["history"]}
    lines = [
        "# " + load(root / "project.json")["title"] + " · " + st["episode"],
        "",
        "从 state.json 生成。人工说明请写进工作单。",
        "",
        "| 阶段 | 状态 | 说明 |",
        "|---|---|---|",
    ]
    stale = False
    next_stage = None
    problems = {}
    tracked = set()
    for key, zh in STAGES.items():
        rec = events.get(key)
        note = ""
        state = "待做"
        if rec:
            note = rec["note"].replace("|", "／").replace("\n", " ")
            stale = stale or rec.get("invalidated", False)
            bad = checkfiles(root, rec)
            if bad:
                problems[key] = bad
                state = "证据变动"
                note += " · " + ", ".join(bad)
                stale = True
            elif stale:
                state = "需复核"
            else:
                state = {
                    "ok": "有记录",
                    "partial": "部分完成",
                    "na": "不适用",
                    "blocked": "待处理",
                }[rec["result"]]
            tracked.update(f["path"] for f in rec["files"])
        if next_stage is None and (state not in ("有记录", "不适用")):
            next_stage = key
        lines.append(f"| {zh} | {state} | {note} |")
    untracked = [
        p.relative_to(root).as_posix()
        for p in sorted(ep.rglob("*"))
        if p.is_file()
        and p.suffix.lower() in (".ass", ".srt", ".ssa", ".vtt", ".tsv", ".csv", ".json", ".txt")
        and p.name != "state.json"
        and p.relative_to(root).as_posix() not in tracked
    ]
    lines += [
        "",
        "下一项建议处理 **" + STAGES.get(next_stage, "检查交付记录及未测范围") + "**。",
        "",
        "未登记的字幕或资料请先核实，确认能否沿用。",
    ]
    lines += ["- " + s for s in untracked]
    atomic(ep / "进度-自动.md", "\n".join(lines) + "\n", replace=True)
    return dict(
        directory=str(ep),
        next_stage=next_stage,
        changed=problems,
        untracked=untracked[:15],
        untracked_count=len(untracked),
        journal_entries=len(st["history"]),
    )


def status(a):
    root, ep = base(a)
    with guard(ep):
        return summary(root, ep, load(ep / "state.json"))


def mark(a):
    root, ep = base(a)
    with guard(ep):
        st = load(ep / "state.json")
        if not a.note.strip():
            raise ValueError("请记录实际结论、异常或未测条件")
        files = []
        for path in a.files or []:
            p = Path(path).resolve()
            if (
                not p.is_file()
                or not p.stat().st_size
                or p in (ep / "state.json", ep / "进度-自动.md")
            ):
                raise ValueError("缺少有效的独立证据 " + str(p))
            key = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
            files.append(dict(path=key, bytes=p.stat().st_size, sha256=sha(p)))
        if a.result == "ok" and not files:
            raise ValueError("完成阶段要附至少一个文件")
        if a.result == "ok" and a.stage == "delivery":
            missing = summary(root, ep, st)["next_stage"]
            if missing and missing != "delivery":
                raise ValueError("仍有未完成或变化的阶段 " + missing + "，可以记录 partial 交付")
        seq = list(STAGES)
        for old in st["history"]:
            if seq.index(old["stage"]) > seq.index(a.stage):
                old["invalidated"] = True
        st["history"].append(
            dict(time=now(), stage=a.stage, note=a.note, result=a.result, files=files)
        )
        atomic(ep / "state.json", encode(st), replace=True)
        return summary(root, ep, st)
