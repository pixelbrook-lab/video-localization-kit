"""Strict UTF-8 ASS/SRT reader plus source coverage by one-based Dialogue ordinal."""

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from asr import parse_srt
from common import atomic, ms, sha, stamp


def title_style(style):
    """Title-specific flags must not apply to ordinary dialogue, notes, lyrics or signs."""
    return bool(
        re.match(
            r"^(?:title|previewtitle|episodetitle|nexttitle|片名|题名|标题|副标题|预告标题|下集标题|集名|本集标题)(?:$|[\s_.-]|\d)",
            style,
            re.I,
        )
    )


def layout_rows(doc, e):
    """Explicit ASS rows before any renderer wrapping. Lower-case n is conditional."""
    wrap = int(doc.info.get("wrapstyle", "0"))
    modes = re.findall(r"\\q([0-3])", "".join(re.findall(r"\{([^{}]*)\}", e.raw)))
    if modes:
        wrap = int(modes[-1])
    text = re.sub(r"\{[^{}]*\}", "", e.raw)
    return (
        text.replace(r"\n", "\n" if wrap == 2 else " ")
        .replace(r"\N", "\n")
        .replace(r"\h", " ")
        .split("\n")
    )


@dataclass
class Cue:
    i: int
    start: int
    end: int
    style: str
    raw: str
    name: str = ""
    layer: str = "0"
    line: int = 0
    margins: dict = field(default_factory=dict)
    effect: str = ""

    @property
    def text(self):
        drawing = False
        plain = []
        for part in re.split(r"(\{[^{}]*\})", self.raw):
            if part.startswith("{"):
                for tag in re.finditer(r"\\p(\d+)|\\r", part):
                    drawing = bool(int(tag[1] or 0))
            elif not drawing:
                plain.append(part)
        return re.sub(r"\\[nN]", "\n", "".join(plain)).replace(r"\h", " ").strip()

    @property
    def cps(self):
        return len(re.sub(r"\s", "", self.text)) * 1000 / max(1, self.end - self.start)

    @property
    def kind(self):
        n = self.style.casefold()
        if n in ("note", "noteextra", "translatornote", "译注", "注释"):
            return "note"
        if re.match(r"^(op|ed|insertsong|karaoke|lyrics?|song)(?:\b|_|\d)", n):
            return "song"
        if title_style(n) or re.match(r"^(sign|logo|title|previewtitle|drawing|fx)(?:\b|_|\d)", n):
            return "sign"
        return "line"


@dataclass
class Doc:
    styles: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    info: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)


def parse(path):
    p = Path(path)
    src = p.read_text(encoding="utf-8-sig")
    doc = Doc()
    if p.suffix.lower() == ".srt":
        doc.events = [Cue(i, x, y, "Default", t) for i, (x, y, t) in enumerate(parse_srt(src), 1)]
        doc.styles["Default"] = {}
    else:
        section = ""
        fmt = []
        for line, row in enumerate(src.splitlines(), 1):
            s = row.strip()
            if s.startswith("["):
                section = s.lower()
                fmt = []
                continue
            if not s or s.startswith(";") or ":" not in s:
                continue
            key, rhs = s.split(":", 1)
            key = key.casefold()
            if section == "[script info]":
                doc.info[key] = rhs.strip()
            if key == "format":
                fmt = [k.strip().casefold() for k in rhs.split(",")]
                continue
            if section not in ("[events]", "[v4+ styles]", "[v4 styles]") or key not in (
                "dialogue",
                "style",
            ):
                continue
            try:
                if not fmt or key == "dialogue" and fmt[-1] != "text":
                    raise ValueError("缺少 Format 或 Text 不在末尾")
                fields = dict(
                    zip(fmt, [v.strip() for v in rhs.split(",", len(fmt) - 1)], strict=True)
                )
                if key == "style":
                    name = fields["name"]
                    if name in doc.styles:
                        raise ValueError("重复样式 " + name)
                    if not fields["fontname"] or not float(fields["fontsize"]) > 0:
                        raise ValueError("字体名或字号无效")
                    doc.styles[name] = fields
                else:
                    if any(":" not in fields[k] for k in ("start", "end")):
                        raise ValueError("ASS 时间必须包含时分秒")
                    doc.events.append(
                        Cue(
                            len(doc.events) + 1,
                            ms(fields["start"]),
                            ms(fields["end"]),
                            fields["style"],
                            fields["text"],
                            fields.get("name", ""),
                            fields.get("layer", "0"),
                            line,
                            {
                                k: int(fields.get(k, "0") or 0)
                                for k in ("marginl", "marginr", "marginv")
                            },
                            fields.get("effect", ""),
                        )
                    )
            except (KeyError, ValueError) as exc:
                doc.issues.append(f"第 {line} 行 {exc}")
    if not doc.events:
        doc.issues.append("没有可解析的字幕事件")
    return doc


def tsv_text(s):
    clean = s.replace("\t", " ").replace("\r", " ").replace("\n", r"\N")
    if clean.lstrip().startswith(("=", "+", "-", "@", "'", "＝", "＋", "－", "＠")):
        return "'" + clean
    return clean


def export(a):
    doc = parse(a.file)
    if doc.issues:
        raise ValueError(str(doc.issues[:3]))
    rows = ["id\tstart\tend\tstyle\tname\ttext"]
    for e in doc.events:
        text = tsv_text(e.text)
        rows.append(
            f"{e.i}\t{stamp(e.start)}\t{stamp(e.end)}\t{tsv_text(e.style)}\t{tsv_text(e.name)}\t{text}"
        )
    atomic(a.out, "\n".join(rows) + "\n", bom=True)
    return dict(rows=len(doc.events), file=a.out, sha256=sha(a.file))


def mapping(source, doc, path):
    src = parse(source)
    if src.issues or doc.issues:
        raise ValueError(
            "原文件或成品不能完整解析，禁止靠行号推断覆盖 " + str((src.issues + doc.issues)[:3])
        )
    valid = {
        "keep": (1, 1),
        "merge": (2, 1),
        "split": (1, 2),
        "omit": (1, 0),
        "add": (0, 1),
        "regroup": (2, 2),
    }
    seen = [set(), set()]
    errors = []
    counts = {}
    sizes = [len(src.events), len(doc.events)]
    with Path(path).open(encoding="utf-8-sig") as f:
        rd = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        if rd.fieldnames != ["source", "target", "action", "reason"]:
            raise ValueError("映射表头应为 source、target、action、reason，制表符分隔")
        for i, row in enumerate(rd, 2):
            action = row["action"]
            try:
                if action not in valid or None in row or not (row["reason"] or "").strip():
                    raise ValueError("动作、列数或依据缺失")
                parts = []
                for col, n, size, ids in zip(("source", "target"), valid[action], sizes, seen):
                    indices = [int(x) for x in row[col].split(",")] if row[col].strip() else []
                    if len(indices) < n or n < 2 and len(indices) != n:
                        raise ValueError(f"{col} 的数量与 {action} 不符")
                    if len(indices) != len(set(indices)) or any(
                        x in ids or not 1 <= x <= size for x in indices
                    ):
                        raise ValueError(f"{col} 编号重复或越界")
                    parts.append(indices)
                for ids, indices in zip(seen, parts):
                    ids.update(indices)
                counts[action] = counts.get(action, 0) + 1
            except (TypeError, ValueError) as exc:
                errors.append(f"映射第 {i} 行 {exc}")
    missing = [sorted(set(range(1, size + 1)) - ids) for size, ids in zip(sizes, seen)]
    return dict(
        source=sizes[0],
        target=sizes[1],
        source_sha256=sha(source),
        mapping_sha256=sha(path),
        counts=counts,
        errors=errors,
        unmapped_source=missing[0],
        unmapped_target=missing[1],
        complete=not (errors or any(missing)),
    )
