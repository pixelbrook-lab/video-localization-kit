"""Cross-episode concordance scoped strictly to the supplied, approved subtitle versions."""

import sqlite3
import unicodedata
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path

from common import atomic, encode, label, sha, stamp
from cues import parse


def key(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


def recall(a):
    if not 1 <= a.limit <= 80 or not 0 <= a.neighbors <= 5:
        raise ValueError("每个词显示 1–80 个结果，上下文各取 0–5 条")
    if not a.entry or not a.query or any(not key(q) or len(key(q)) > 240 for q in a.query):
        raise ValueError("需要明确的集号、字幕文件和有效查询词")
    files = {}
    data = {}
    results = []
    count = 0
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("create table subs (ep text,n integer,k text,unique(ep,n))")
        for name, p in a.entry:
            label(name)
            if name.casefold() in (i.casefold() for i in files):
                raise ValueError("同一集只能给一个确认版本 " + name)
            doc = parse(p)
            if doc.issues or any(e.start >= e.end for e in doc.events):
                raise ValueError("请核对字幕 " + str(p))
            ordered = sorted(doc.events, key=lambda e: (e.start, e.i))
            data[name] = ordered
            count += len(ordered)
            files[name] = dict(file=Path(p).name, sha256=sha(p), events=len(ordered))
            db.executemany(
                "insert into subs values(?,?,?)",
                [(name, i, key(e.text)) for i, e in enumerate(ordered)],
            )
        try:
            db.execute("create virtual table trigrams using fts5(k,tokenize='trigram')")
            db.execute("insert into trigrams(rowid,k) select rowid,k from subs")
            fts = True
        except sqlite3.OperationalError:
            fts = False

        def line(e):
            return dict(id=e.i, at=stamp(e.start), kind=e.kind, text=e.text)

        for q in dict.fromkeys(a.query):
            want = key(q)
            if fts and len(want) >= 3:
                rows = db.execute(
                    "select ep,n,k from subs where rowid in (select rowid from trigrams where trigrams match ?) and instr(k,?)>0",
                    ('"' + want + '"', want),
                )
            else:
                rows = db.execute("select ep,n,k from subs where instr(k,?)>0", (want,))
            hits = [(1.0, name, n, s) for name, n, s in rows]
            exact = len(hits)
            if a.near and len(want) >= 3 and exact < a.limit:
                for name, n, s in db.execute(
                    "select ep,n,k from subs where length(k) between ? and ? and instr(k,?)=0",
                    (len(want) * 0.55, len(want) * 1.7, want),
                ):
                    score = SequenceMatcher(None, want, s, autojunk=False).ratio()
                    if score >= 0.66:
                        hits.append((score, name, n, s))
            hits.sort(key=lambda h: (-h[0], abs(len(h[3]) - len(want)), h[1], h[2]))
            out = []
            for score, ep, n, s in hits[: a.limit]:
                sequence = data[ep]
                out.append(
                    dict(
                        episode=ep,
                        match="contains" if score == 1 else "similar",
                        similarity=round(score, 3),
                        cue=line(sequence[n]),
                        before=[line(c) for c in sequence[max(0, n - a.neighbors) : n]],
                        after=[line(c) for c in sequence[n + 1 : n + a.neighbors + 1]],
                    )
                )
            results.append(dict(query=q, exact_count=exact, hits=out))
    summary = dict(
        episodes=len(files),
        events=count,
        search_terms=len(results),
        trigram=fts,
        results=sum(len(x["hits"]) for x in results),
    )
    atomic(
        a.out,
        encode(
            dict(
                **summary,
                files=files,
                queries=results,
                scope="只查显式指定的已核字幕。匹配忽略大小写、空白和标点，近似命中只作线索。角色身份、版本、出场先后和上下文仍需复核。未改写字幕。",
            )
        ),
    )
    return summary
