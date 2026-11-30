#!/usr/bin/env python3
"""Manage changelog fragments in changelog.d/ (see changelog.d/README.md).

  python bin/news.py [add] <issue/PR> [text]  create changelog.d/<issue/PR>.md,
                                              in an editor unless text given
  python bin/news.py preview                  show the pending release section
  python bin/news.py collect                  fold the fragments into CHANGELOG.md

Only the standard library is used, so this works anywhere rope's
test suite does, including Windows.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEWS_DIR = ROOT / "changelog.d"
CHANGELOG = ROOT / "CHANGELOG.md"
PYPROJECT = ROOT / "pyproject.toml"

# The first line ends with a space, so that the cursor lands after it.
TEMPLATE = "- #{n} \n" + """
# Describe your change for the changelog of the next release.
#
# The entry is a Markdown list item starting with the issue/PR
# number; wrap long lines and indent continuation lines by two
# spaces. Do not hesitate to write more than a one-liner: say
# what changed, why, and what users of rope may notice.
# Credit yourself at the end, e.g. (@your-github-handle).
#
# Lines starting with '# ' are removed. Leaving the entry empty
# aborts.
"""


class NewsError(Exception):
    pass


def read_text(path):
    return path.read_text(encoding="utf-8")


def write_text(path, text):
    # Keep LF line endings on Windows too.
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def version():
    match = re.search(
        r"""^version\s*=\s*['"]([^'"]+)['"]""", read_text(PYPROJECT), re.M
    )
    if match is None:
        raise NewsError(f"Cannot find version in {PYPROJECT.name}")
    return match.group(1)


def fragment_key(path):
    """Sort by number, then 1234.md, 1234-2.md, …, 1234-10.md"""
    number = re.match(r"\d+", path.stem).group()
    suffix = path.stem[len(number) :]
    return int(number), len(suffix), suffix


def fragments():
    """Return the fragment files, sorted by issue/PR number"""
    return sorted(
        (
            path
            for path in NEWS_DIR.glob("*.md")
            if path.name[0].isdigit() and path.is_file()
        ),
        key=fragment_key,
    )


def fragment_path(n):
    path = NEWS_DIR / f"{n}.md"
    suffix = 2
    while path.exists():
        path = NEWS_DIR / f"{n}-{suffix}.md"
        suffix += 1
    return path


def editor_command():
    """Return the user's editor as an argument list

    Like git, prefer $VISUAL and $EDITOR, then git's own editor
    (core.editor), and fall back to notepad or vi.
    """
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor and shutil.which("git"):
        try:
            editor = subprocess.run(
                ["git", "var", "GIT_EDITOR"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except subprocess.CalledProcessError:
            editor = None
    if not editor:
        editor = "notepad" if os.name == "nt" else "vi"
    if os.name == "nt":
        # Keep backslashes in Windows paths, just strip the quotes.
        return [arg.strip('"') for arg in shlex.split(editor, posix=False)]
    return shlex.split(editor)


def clean_entry(text):
    """Drop comment lines and surrounding blank lines"""
    lines = [
        line.rstrip() for line in text.splitlines() if not re.match(r"#( |$)", line)
    ]
    return "\n".join(lines).strip("\n")


def cmd_add(n, text=None):
    if not re.fullmatch(r"\d+", n):
        raise NewsError(f"Not an issue/PR number: {n!r}")

    if text:
        entry = f"- #{n} {text}"
    else:
        # Edit in a private directory, so that an aborted edit
        # leaves nothing behind and the editor still sees a *.md
        # file name.
        with tempfile.TemporaryDirectory(prefix="news.") as tmpdir:
            tmp = Path(tmpdir) / f"{n}.md"
            write_text(tmp, TEMPLATE.format(n=n))
            try:
                subprocess.run([*editor_command(), str(tmp)], check=True)
            except (OSError, subprocess.CalledProcessError) as err:
                raise NewsError(f"Running the editor failed: {err}") from err
            entry = read_text(tmp)
    entry = clean_entry(entry)

    if not re.sub(rf"^- #{n}", "", entry).strip():
        raise NewsError("Empty entry, nothing written.")

    path = fragment_path(n)
    write_text(path, entry + "\n")
    print(f"Created {path.relative_to(ROOT).as_posix()}:")
    print(entry)


def release_section():
    files = fragments()
    if not files:
        raise NewsError(f"No fragments in {NEWS_DIR.name}/")
    entries = "".join(read_text(path).rstrip("\n") + "\n" for path in files)
    return f"# Release {version()}\n\n{entries}", files


def cmd_preview():
    section, _ = release_section()
    sys.stdout.write(section)


def cmd_collect():
    section, files = release_section()
    heading = section.splitlines()[0]
    changelog = read_text(CHANGELOG)
    if heading in changelog.splitlines():
        raise NewsError(
            f"{CHANGELOG.name} already has {heading!r}; "
            f"bump version in {PYPROJECT.name} first"
        )

    write_text(CHANGELOG, f"{section}\n{changelog}")
    for path in files:
        path.unlink()
    try:
        subprocess.run(
            ["git", "add", "-A", NEWS_DIR.name, CHANGELOG.name],
            cwd=ROOT,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"Warning: git add failed: {err}", file=sys.stderr)
    print(f"{CHANGELOG.name} updated for {version()}; review and commit.")


def usage():
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


def main(argv):
    if not argv:
        return usage()
    command, *args = argv
    try:
        if command == "add" and 1 <= len(args) <= 2:
            cmd_add(*args)
        elif command[0].isdigit() and len(args) <= 1:
            cmd_add(command, *args)
        elif command == "preview" and not args:
            cmd_preview()
        elif command == "collect" and not args:
            cmd_collect()
        else:
            return usage()
    except NewsError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
