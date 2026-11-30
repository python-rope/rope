# Changelog fragments

Instead of editing `CHANGELOG.md` directly (which makes nearly
every pull request conflict with every other one), each pull
request adds a small file to this directory. The fragments are
merged into `CHANGELOG.md` by `make changelog` (part of
`make release`) when a new version is released.

## How to add an entry

Create a file named after the issue or pull request number, e.g.
`changelog.d/1234.md`. If you need more than one fragment for the
same number, add a suffix: `1234-docs.md`. The file name **must**
start with a digit and end in `.md`; other files (like this one)
are ignored.

The easiest way is to run

```sh
bin/news 1234        # or: make news N=1234
```

which opens `$VISUAL`/`$EDITOR` (falling back to `vi`) with a
template and saves the result as `changelog.d/1234.md`. Leaving
the entry empty aborts without creating anything.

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

For scripts, `bin/news 1234 'Short description (@you)'` (or
`make news N=1234 TEXT='...'`) writes the fragment without
starting an editor.

Use `bin/news preview` (or `make changelog-preview`) to see what
the next release section will look like.

`bin/news` is a plain POSIX shell script and the `Makefile` is
portable, so this works with both GNU and BSD make, on Linux, the
BSDs and macOS.
