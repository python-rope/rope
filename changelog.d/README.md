# Changelog fragments

Instead of editing `CHANGELOG.md` directly (which makes nearly
every pull request conflict with every other one), each pull
request adds a small file to this directory. The fragments are
merged into `CHANGELOG.md` when a new version is released.

## How to add an entry

Create a file named after the issue or pull request number, e.g.
`changelog.d/1234.md`, with any text editor. If you need more than
one fragment for the same number, add a suffix: `1234-docs.md`.
The file name **must** start with a digit and end in `.md`; other
files (like this one) are ignored.

The content is one or more Markdown list items, in the same style
as the existing `CHANGELOG.md`. Please don't limit yourself to a
terse one-liner: explain what changed, why, and what users of
rope may notice. Wrap long lines and indent continuation lines by
two spaces:

```markdown
- #1234 Fix renaming of keyword arguments when inlining a method
  whose body conflicts with names in the host scope; previously
  rope produced `__0__from_lang=` in the result. (@yourname)
```

Several related issues may be listed together, e.g.
`- #826, #940 Keep star imports …`.

## Helper script

Alternatively, run

```sh
python bin/news.py 1234
```

which opens your editor (`$VISUAL`, `$EDITOR` or git's
`core.editor`, falling back to Notepad on Windows and `vi`
elsewhere) with a template and saves the result as
`changelog.d/1234.md`. Leaving the entry empty aborts without
creating anything. `python bin/news.py 1234 'Short description
(@you)'` writes the fragment without starting an editor, and
`python bin/news.py preview` shows what the next release section
will look like.

The script needs nothing but Python, so it works on Windows as
well as on Linux, the BSDs and macOS. If you have `make`, the
same is available as `make news N=1234 [TEXT='...']` and
`make changelog-preview`.

## At release time

The release manager runs `make changelog` (part of `make
release`) or `python bin/news.py collect`, which folds the
fragments, sorted by number, into a new `# Release <version>`
section of `CHANGELOG.md` and removes them.
