# compiled_fixturepkg

A package that looks like a compiled extension module, for testing rope's
autoimport on every platform without a C compiler.

The wheel holds one top-level module, once with the Linux/macOS suffix
(`.so`) and once with the Windows suffix (`.pyd`). Both files are plain text
placeholders: rope recognizes compiled modules by file name. They cannot be
imported.

To build this package, run:

```bash
$ python build_wheel.py
```

This writes the wheel to the `dist` folder. It needs only the standard
library, and the same script always writes the same contents.
