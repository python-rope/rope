# Changelog entries

Every pull request adds its changelog entry as a file in this
directory, named after the issue or pull request number, e.g.
`changelog.d/1234.md`. The entries are collected into
`CHANGELOG.md` when a new version is released.

## How to add an entry

Run

```sh
python bin/changelog.py 1234
```

It opens a text editor with `TEMPLATE.md` and saves the result
as `changelog.d/1234.md`. To use a different editor than the one
it picks, set the `VISUAL` or `EDITOR` environment variable. Or
give the text on the command line and skip the editor:

```sh
python bin/changelog.py 1234 'Fix renaming of keyword arguments (@yourname)'
```

Alternatively, copy `TEMPLATE.md` to `changelog.d/1234.md` and
edit it by hand. `TEMPLATE.md` also describes how to write the
entry.

`python bin/changelog.py preview` shows how the entries will look
in the next release; `python bin/changelog.py --help` lists all
commands.
