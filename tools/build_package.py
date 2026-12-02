"""Build the HopMend install package from the allow-list only. $0, no network.

    python3 tools/build_package.py --ui-dist demo/dist --wheelhouse <dir of dependency wheels> --out <dir>

Only the repository paths listed in packaging/allowlist.txt enter the build. They are copied into a clean temporary folder (tracked files only:
`git ls-files`; a symbolic link, an absolute path, `..` or a missing file is an error), the built UI (`--ui-dist`) is added as the wheel's
`hopmend/static/`, and the product wheel is built there. The archive holds the product wheel, the dependency wheels given with --wheelhouse,
THIRD-PARTY-NOTICES (the licence and notice files found in each dependency wheel), and INSTALL.md.
The archive is reproducible and in one fixed shape (tools/tarcanon.py): plain ustar, fixed order, mtime, owner and mode, no gzip timestamp. Its SHA-256 goes into build-record.json next to it.
tools/check_package.py inspects the finished archive; the allow-list limits what goes in, it does not vouch for what comes out.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tarcanon import canonical_gzip, canonical_tar  # noqa: E402
from zipcanon import canonical_zip  # noqa: E402
ALLOWLIST = "packaging/allowlist.txt"
WHEEL_PYPROJECT = "packaging/pyproject.toml"      # becomes pyproject.toml of the build tree
EPOCH = 1700000000                                  # fixed mtime of every file in the archive and the build tree
LICENSE_NAME = re.compile(r"^(licen[cs]e|notice|copying|authors)([-_.].*)?$", re.I)


class BuildError(ValueError):
    pass


def _pattern(p: str) -> re.Pattern:
    out, i = "", 0
    while i < len(p):
        if p.startswith("**", i):
            out, i = out + ".*", i + 2
        elif p[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(p[i]), i + 1
    return re.compile("^" + out + "$")


def read_allowlist(path) -> list[str]:
    pats = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        segs = line.split("/")
        if line.startswith("/") or "\\" in line or ".." in segs or "" in segs or re.match(r"^[A-Za-z]:", line):
            raise BuildError("an allow-list entry is an absolute or escaping path")
        pats.append(line)
    if not pats:
        raise BuildError("the allow-list is empty")
    return pats


def tracked_files(repo: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], check=True, capture_output=True).stdout
    except (subprocess.CalledProcessError, OSError):
        raise BuildError("the tracked file list could not be read")
    return sorted(p for p in out.decode("utf-8").split("\0") if p)


def select_files(repo: Path, patterns: list[str], tracked: list[str]) -> list[str]:
    """Every pattern must match at least one tracked file (a stale entry is an error); symbolic links are refused."""
    chosen: set[str] = set()
    for pat in patterns:
        rx = _pattern(pat)
        hit = [f for f in tracked if rx.match(f)]
        if not hit:
            raise BuildError("an allow-list entry matches no tracked file")
        chosen.update(hit)
    root = repo.resolve()
    for f in sorted(chosen):
        p = repo / f
        if p.is_symlink() or not p.is_file():
            raise BuildError("an allow-listed path is not a regular file")
        # no directory on the way may be a symbolic link either: the bytes must come from inside the repository
        if p.resolve() != root / f or any((repo / Path(*Path(f).parts[:i])).is_symlink() for i in range(1, len(Path(f).parts))):
            raise BuildError("an allow-listed path goes through a symbolic link")
    return sorted(chosen)


def _copy_tree(repo: Path, files: list[str], dest: Path) -> None:
    for f in files:
        if f == "packaging/INSTALL.md":
            continue                                # goes beside the wheels, not into the wheel build tree
        target = dest / "pyproject.toml" if f == WHEEL_PYPROJECT else dest / f
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / f, target)
        os.utime(target, (EPOCH, EPOCH))


def _add_ui(ui_dist: Path, dest_static: Path) -> None:
    if ui_dist.is_symlink() or not (ui_dist / "index.html").is_file():
        raise BuildError("the built UI is missing (cd demo && npm ci && npm run build)")
    for p in sorted(ui_dist.rglob("*")):
        if p.is_symlink():
            raise BuildError("the built UI contains a symbolic link")
        if p.is_file():
            t = dest_static / p.relative_to(ui_dist)
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, t)
            os.utime(t, (EPOCH, EPOCH))


def _build_wheel(tree: Path, out: Path) -> Path:
    import importlib.util
    if importlib.util.find_spec("setuptools") is None:
        # the wheel is built without network and without build isolation, so the build environment must already hold setuptools
        raise BuildError("setuptools is not installed in this environment (pip install setuptools)")
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(EPOCH), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index", "-q", "-w", str(out), str(tree)],
                       capture_output=True, env=env)
    if r.returncode != 0:
        raise BuildError("the product wheel could not be built")
    wheels = sorted(out.glob("*.whl"))
    if len(wheels) != 1:
        raise BuildError("the product wheel build did not produce exactly one wheel")
    return wheels[0]


def canonical_wheel(path: Path) -> bytes:
    """The product wheel rewritten in the one zip shape the check accepts (stored, sorted, fixed timestamp; see tools/zipcanon.py). The members' bytes
    are unchanged, so the RECORD hashes in the wheel still hold."""
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if any(i.is_dir() for i in infos):
            raise BuildError("the product wheel holds a directory entry")
        return canonical_zip((i.filename, z.read(i)) for i in infos)


def collect_notices(wheels: list[Path]) -> tuple[str, list[str]]:
    """THIRD-PARTY-NOTICES text and the names of wheels that carry no licence or notice file."""
    parts, missing = [], []
    for w in wheels:
        found = []
        with zipfile.ZipFile(w) as z:
            for info in sorted(z.infolist(), key=lambda i: i.filename):
                segs = info.filename.split("/")
                if len(segs) >= 2 and segs[0].endswith(".dist-info") and not info.is_dir() and LICENSE_NAME.match(segs[-1]):
                    found.append((info.filename, z.read(info).decode("utf-8", "replace")))
        if not found:
            missing.append(w.name)
        for name, text in found:
            parts.append(f"===== {w.name} :: {name} =====\n{text.rstrip()}\n")
    return "\n".join(parts) if parts else "(no third-party files)\n", missing


def _tar_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    """The archive in the one allowed shape (tools/tarcanon.py): a plain ustar tar with fixed metadata inside a fixed gzip wrapper."""
    try:
        return canonical_gzip(canonical_tar(entries))
    except ValueError:
        raise BuildError("an archive member cannot be written in the allowed tar shape")


def build(repo: Path, out_dir: Path, ui_dist: Path, wheelhouse: Path | None, *, tracked: list[str] | None = None) -> dict:
    repo, out_dir = Path(repo), Path(out_dir)
    patterns = read_allowlist(repo / ALLOWLIST)
    files = select_files(repo, patterns, tracked if tracked is not None else tracked_files(repo))
    third: list[Path] = []
    if wheelhouse is not None:
        wh = Path(wheelhouse)
        if wh.is_symlink() or not wh.is_dir():
            raise BuildError("the wheelhouse is not a directory")
        for p in sorted(wh.iterdir()):
            if p.is_symlink() or not p.is_file() or p.suffix != ".whl":
                raise BuildError("the wheelhouse holds something other than wheels")
            third.append(p)
    if out_dir.exists():
        raise BuildError("the output directory already exists")
    with tempfile.TemporaryDirectory(prefix="hopmend-build-") as tmp:
        tree = Path(tmp) / "tree"
        _copy_tree(repo, files, tree)
        _add_ui(Path(ui_dist), tree / "src" / "edgeprobation" / "hopmend" / "static")
        wheel = _build_wheel(tree, Path(tmp) / "wheel")
        notices, missing = collect_notices(third)
        entries = [(f"hopmend-package/{wheel.name}", canonical_wheel(wheel)),
                   ("hopmend-package/INSTALL.md", (repo / "packaging/INSTALL.md").read_bytes()),
                   ("hopmend-package/THIRD-PARTY-NOTICES", notices.encode("utf-8"))]
        entries += [(f"hopmend-package/wheelhouse/{w.name}", w.read_bytes()) for w in third]
        blob = _tar_bytes(entries)
    out_dir.mkdir(parents=True)
    archive = out_dir / "hopmend-package.tar.gz"
    archive.write_bytes(blob)
    record = {"archive": archive.name, "sha256": hashlib.sha256(blob).hexdigest(), "allowlist_files": files,
              "product_wheel": wheel.name, "dependency_wheels": [w.name for w in third], "wheels_without_license_file": missing,
              "source_date_epoch": EPOCH}
    (out_dir / "build-record.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return record


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ui-dist", required=True)
    ap.add_argument("--wheelhouse")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        rec = build(REPO, Path(a.out), Path(a.ui_dist), Path(a.wheelhouse) if a.wheelhouse else None)
    except BuildError as e:
        print(f"FAIL: {e}")
        return 1
    print(f"built {rec['archive']} sha256 {rec['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
