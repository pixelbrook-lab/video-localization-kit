"""Build the public installer from an explicit set of files. Requires Python 3.12+."""

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "tools/package-files.txt"
PUBLIC = "VLKit-Windows-x64.zip"
OFFLINE = "VLKit-Windows-x64-Offline.zip"
MATERIALS = ROOT / "tools/offline-materials.json"
LOCAL = "VLKit-Private-Offline-Windows-x64.zip"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inputs():
    files = []
    seen = set()
    for name in LIST.read_text(encoding="utf8").splitlines():
        p = PurePosixPath(name)
        if (
            not name
            or name.casefold() in seen
            or p.is_absolute()
            or ".." in p.parts
            or "\\" in name
            or ":" in name
            or p.as_posix() != name
            or name == "files.json"
        ):
            raise ValueError(f"Invalid or duplicate distribution path: {name}")
        path = ROOT / p
        if not path.is_file() or path.resolve() != path or path.is_symlink():
            raise ValueError(f"Expected a regular source file: {name}")
        if p.suffix == ".png":
            if name != "docs/demo.png":
                raise ValueError("Only the synthetic demo PNG may be included")
        elif p.suffix in {".md", ".json", ".ass", ".html", ".py", ".yaml", ".ps1"}:
            data = path.read_bytes()
            if b"\r" in data or b"\0" in data:
                raise ValueError(f"Expected UTF-8 text with LF endings: {name}")
            data.decode("utf-8-sig")
            if p.suffix == ".ass" and (
                name != "skills/video-localization/assets/starter.ass" or b"Dialogue:" in data
            ):
                raise ValueError("Only the empty ASS style template may be included")
        else:
            raise ValueError(f"Unexpected release file type: {name}")
        files.append((name, path))
        seen.add(name.casefold())
    return files


def manifest(files):
    entries = [dict(path=n, sha256=digest(p)) for n, p in files]
    return (json.dumps(dict(schema=1, files=entries), indent=2, ensure_ascii=False) + "\n").encode(
        "utf8"
    )


def cache_items(cache):
    rows = json.loads((ROOT / "dependencies.lock.json").read_text(encoding="utf8"))["assets"]
    for entry in rows:
        name = entry["name"]
        if not name or Path(name).name != name or any(c in name for c in "/\\:"):
            raise ValueError("Invalid cache name")
        file = cache / name
        if (
            not file.is_file()
            or file.is_symlink()
            or file.stat().st_size != entry["size"]
            or digest(file) != entry["sha256"]
        ):
            raise ValueError(f"Missing or corrupt cache file: {name}")
        yield "payload/" + name, file


def public_materials(folder, download=False):
    """Keep notices, model cards and selected upstream source archives outside payload/."""
    rows = json.loads(MATERIALS.read_text(encoding="utf8"))
    if not rows:
        raise ValueError("Missing upstream materials list")
    yield "third-party/manifest.json", MATERIALS
    seen = set()
    for row in rows:
        name = row["path"]
        part = PurePosixPath(name)
        if (
            len(part.parts) != 2
            or part.parts[0] not in {"licenses", "source", "model-cards"}
            or part.as_posix() != name
            or part.name in (".", "..")
            or ":" in name
            or "\\" in name
            or name.casefold() in seen
        ):
            raise ValueError("Invalid upstream material name")
        seen.add(name.casefold())
        path = folder / part
        if path.is_symlink() or path.resolve() != folder.resolve() / part:
            raise ValueError(f"Expected regular files for {name}")
        if download and not path.exists():
            sys.path.insert(0, str(ROOT))
            try:
                from runtime import fetch
            finally:
                sys.path.pop(0)
            path.parent.mkdir(exist_ok=True, parents=True)
            fetch(
                path.parent,
                False,
                dict(name=part.name, size=row["bytes"], urls=[row["url"]], sha256=row["sha256"]),
            )
        if (
            not path.is_file()
            or path.stat().st_size != row["bytes"]
            or digest(path) != row["sha256"]
        ):
            raise ValueError(f"Missing or corrupt upstream material: {name}")
        yield "third-party/" + name, path


def pack(files, dest, local, *, offline=False):
    if local and offline:
        raise ValueError("Choose a single archive type")
    name = OFFLINE if offline else LOCAL if local else PUBLIC
    if len({key.casefold() for key, _ in files}) != len(files):
        raise ValueError("Duplicate archive entry")
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / name
    checksum = dest / (
        "SHA256SUMS-Offline.txt"
        if offline
        else "SHA256SUMS-private.txt"
        if local
        else "SHA256SUMS.txt"
    )
    if target.exists() or checksum.exists():
        raise FileExistsError("Please use an empty output directory")
    with zipfile.ZipFile(target, "x") as archive:
        for key, path in files:
            info = zipfile.ZipInfo(key, date_time=(2025, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = (
                zipfile.ZIP_STORED
                if key.startswith(("payload/", "third-party/source/"))
                else zipfile.ZIP_DEFLATED
            )
            with archive.open(info, "w") as out, path.open("rb") as src:
                shutil.copyfileobj(src, out, 1024 * 1024)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None or archive.namelist() != [k for k, _ in files]:
            raise ValueError("Archive verification failed")
    line = f"{digest(target)}  {name}\n"
    with checksum.open("x", encoding="ascii", newline="\n") as f:
        f.write(line)
    print(line.strip())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--refresh", action="store_true", help="regenerate files.json after reviewing source edits"
    )
    p.add_argument("--out", type=Path, help="empty directory for the new archive and checksums")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument(
        "--private-cache", type=Path, help="build a local-only archive with verified dependencies"
    )
    modes.add_argument(
        "--offline-cache",
        type=Path,
        help="public offline ZIP with dependencies and distribution materials",
    )
    p.add_argument("--materials", type=Path, help="directory of verified source and license files")
    p.add_argument(
        "--fetch-materials",
        action="store_true",
        help="download missing distribution materials from pinned URLs",
    )
    a = p.parse_args()
    if (a.private_cache or a.offline_cache) and not a.out:
        p.error("cache options require --out")
    if a.offline_cache and not a.materials:
        p.error("--offline-cache requires --materials")
    if (a.materials or a.fetch_materials) and not a.offline_cache:
        p.error("material options require --offline-cache")
    files = inputs()
    record = ROOT / "files.json"
    expected = manifest(files)
    if a.refresh:
        record.write_bytes(expected)
    if not record.is_file() or record.read_bytes() != expected:
        raise ValueError("files.json is stale. Review the changes before using --refresh.")
    print(f"{len(files)} installer files verified")
    if a.out:
        files.append(("files.json", record))
        if a.private_cache or a.offline_cache:
            files.extend(cache_items(a.private_cache or a.offline_cache))
        if a.offline_cache:
            files.extend(public_materials(a.materials, a.fetch_materials))
        if a.private_cache:
            print("Private cache selected. Do not publish this ZIP.")
        pack(files, a.out, a.private_cache is not None, offline=a.offline_cache is not None)


if __name__ == "__main__":
    main()
