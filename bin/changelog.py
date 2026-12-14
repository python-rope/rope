#!/usr/bin/env python3
"""Manage changelog entries in changelog.d/ (see changelog.d/README.md)."""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRIES_DIR = ROOT / "changelog.d"
TEMPLATE = ENTRIES_DIR / "TEMPLATE.md"
CHANGELOG = ROOT / "CHANGELOG.md"
PYPROJECT = ROOT / "pyproject.toml"

# Entries live in changelog.d/<N>.md (or <N>-<suffix>.md), one or
# more per pull request, and are only folded into CHANGELOG.md at
# release time, so that pull requests do not all conflict on the
# top of CHANGELOG.md.


class ChangelogError(Exception):
    pass


def read_text(path):
    return path.read_text(encoding="utf-8")


def write_text(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def version():
    match = re.search(
        r"""^version\s*=\s*['"]([^'"]+)['"]""", read_text(PYPROJECT), re.M
    )
    if match is None:
        raise ChangelogError(f"Cannot find version in {PYPROJECT.name}")
    return match.group(1)


def entry_key(path):
    """Sort by number, then 1234.md, 1234-2.md, …, 1234-10.md"""
    number = re.match(r"\d+", path.stem).group()
    suffix = path.stem[len(number) :]
    return int(number), len(suffix), suffix


def entry_files():
    """Return the entry files, sorted by issue/PR number"""
    return sorted(
        (
            path
            for path in ENTRIES_DIR.glob("*.md")
            if path.name[0].isdigit() and path.is_file()
        ),
        key=entry_key,
    )


def entry_path(n):
    path = ENTRIES_DIR / f"{n}.md"
    suffix = 2
    while path.exists():
        path = ENTRIES_DIR / f"{n}-{suffix}.md"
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
    """Drop HTML comments, trailing whitespace and blank lines around"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(lines).strip("\n")


def cmd_add(n, text=None):
    if not re.fullmatch(r"\d+", n):
        raise ChangelogError(f"Not an issue/PR number: {n!r}")

    if text:
        entry = f"- #{n} {text}"
    else:
        template = read_text(TEMPLATE).replace("NNNN", n)
        # Edit in a private directory, so that an aborted edit
        # leaves nothing behind and the editor still sees a *.md
        # file name.
        with tempfile.TemporaryDirectory(prefix="changelog.") as tmpdir:
            tmp = Path(tmpdir) / f"{n}.md"
            write_text(tmp, template)
            try:
                subprocess.run([*editor_command(), str(tmp)], check=True)
            except (OSError, subprocess.CalledProcessError) as err:
                raise ChangelogError(f"Running the editor failed: {err}") from err
            entry = read_text(tmp)
        if clean_entry(entry) == clean_entry(template):
            raise ChangelogError("Entry left unchanged, nothing written.")
    entry = clean_entry(entry)

    if not re.sub(rf"^- #{n}", "", entry).strip():
        raise ChangelogError("Empty entry, nothing written.")

    path = entry_path(n)
    write_text(path, entry + "\n")
    print(f"Created {path.relative_to(ROOT).as_posix()}:")
    print(entry)


def release_section():
    files = entry_files()
    if not files:
        raise ChangelogError(f"No entries in {ENTRIES_DIR.name}/")
    entries = "".join(clean_entry(read_text(path)) + "\n" for path in files)
    return f"# Release {version()}\n\n{entries}", files


def cmd_preview():
    section, _ = release_section()
    sys.stdout.write(section)


def cmd_collect():
    section, files = release_section()
    heading = section.splitlines()[0]
    changelog = read_text(CHANGELOG)
    if heading in changelog.splitlines():
        raise ChangelogError(
            f"{CHANGELOG.name} already has {heading!r}; "
            f"bump version in {PYPROJECT.name} first"
        )

    # Keep whatever precedes the first release (the header).
    match = re.search(r"^# Release ", changelog, re.M)
    pos = match.start() if match else len(changelog)
    write_text(CHANGELOG, f"{changelog[:pos]}{section}\n{changelog[pos:]}")
    for path in files:
        path.unlink()
    try:
        subprocess.run(
            ["git", "add", "-A", ENTRIES_DIR.name, CHANGELOG.name],
            cwd=ROOT,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"Warning: git add failed: {err}", file=sys.stderr)
    print(f"{CHANGELOG.name} updated for {version()}; review and commit.")


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="changelog.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser(
        "add",
        help="add changelog.d/N.md (the default command)",
        description="Add changelog.d/N.md, in an editor unless TEXT is given.",
    )
    add.add_argument("n", metavar="N", help="issue or pull request number")
    add.add_argument("text", metavar="TEXT", nargs="?", help="the entry text")
    commands.add_parser("preview", help="show the next release section")
    commands.add_parser("collect", help="fold the entries into CHANGELOG.md")
    # `changelog.py 1234 ...` is short for `changelog.py add 1234 ...`
    if argv and argv[0].isdigit():
        argv = ["add", *argv]
    return parser.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    try:
        if args.command == "add":
            cmd_add(args.n, args.text)
        elif args.command == "preview":
            cmd_preview()
        else:
            cmd_collect()
    except ChangelogError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
