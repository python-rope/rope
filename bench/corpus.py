"""Freeze a source tree into a benchmark corpus.

The corpus is a plain directory of ``.py`` files, so every benchmark run
reads the same inputs regardless of the source checkout moving. The source
identity (git revision, or a content digest outside git) is written to
``.corpus-identity`` and returned to the caller.

Usage::

    python bench/corpus.py <source> <dest>
"""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

IDENTITY_FILE = ".corpus-identity"


def source_identity(source: Path) -> str:
    """Return the git revision of `source`, or a content digest outside git."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"],
            capture_output=True,
            check=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        digest = hashlib.sha256()
        for path in sorted(source.rglob("*.py")):
            digest.update(path.relative_to(source).as_posix().encode())
            digest.update(path.read_bytes())
        return "content:" + digest.hexdigest()
    return completed.stdout.strip()


def freeze(source: Path, dest: Path) -> str:
    """Copy the `.py` files of `source` into `dest`; return the source identity."""
    source = Path(source)
    dest = Path(dest)
    if not source.is_dir():
        raise NotADirectoryError(source)
    identity = source_identity(source)
    if dest.exists():
        shutil.rmtree(dest)
    for path in sorted(source.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        target = dest / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / IDENTITY_FILE).write_text(identity + "\n", encoding="utf-8")
    return identity


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    source, dest = (Path(argument) for argument in argv)
    identity = freeze(source, dest)
    print(f"froze {source} -> {dest} ({identity})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
