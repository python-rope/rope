"""A module to ease code analysis

This module is here to help source code analysis.
"""

import re
import sys
import tokenize

from rope.base import codeanalyze, utils


@utils.cached(7)
def real_code(source):
    """Simplify `source` for analysis

    It replaces:

    * comments with spaces
    * strs with a new str filled with spaces
    * implicit and explicit continuations with spaces
    * tabs and semicolons with spaces

    The resulting code is a lot easier to analyze if we are interested
    only in offsets.
    """
    collector = codeanalyze.ChangeCollector(source)
    for start, end, matchgroups in ignored_regions(source):
        if source[start] == "#":
            replacement = " " * (end - start)
        elif any(
            prefix in matchgroups.get("prefix", "").lower() for prefix in ("f", "t")
        ):
            replacement = None
        else:
            replacement = '"%s"' % (" " * (end - start - 2))
        if replacement is not None:
            collector.add_change(start, end, replacement)
    source = collector.get_changed() or source
    collector = codeanalyze.ChangeCollector(source)
    parens = 0
    for match in _parens.finditer(source):
        i = match.start()
        c = match.group()
        if c in "({[":
            parens += 1
        if c in ")}]":
            parens -= 1
        if c == "\n" and parens > 0:
            collector.add_change(i, i + 1, " ")
    source = collector.get_changed() or source
    return source.replace("\\\n", "  ").replace("\t", " ").replace(";", "\n")


@utils.cached(7)
def ignored_regions(source):
    """Return ignored regions like strings and comments in `source`"""
    regions = []
    match = _str.search(source)
    while match is not None:
        start, end = match.span()
        if _stops_inside_replacement_field(match):
            end = _template_string_end(source, start) or end
        regions.append((start, end, match.groupdict()))
        match = _str.search(source, end)
    return regions


def _stops_inside_replacement_field(match):
    """Tell whether an f-string or t-string match ended inside a field

    Since Python 3.12 (PEP 701) a replacement field may hold a string
    that uses the same quote as the f-string around it, as in
    `f"{d["k"]} {x}"`. The string pattern stops at that inner quote, so
    the match is still inside a field where it ends.  Braces inside
    strings within a field, as in `f"{s.rstrip('}')} {x}"`, are not
    counted.  A string in a field that does not close before the match
    ends, as `"k"` above, also means the match stopped inside a field.
    """
    if sys.version_info < (3, 12):
        return False
    prefix = match.group("prefix") or ""
    if "f" not in prefix.lower() and "t" not in prefix.lower():
        return False
    text = match.group()
    quote = text[len(prefix) : len(prefix) + 3]
    if quote not in ('"""', "'''"):
        quote = quote[0]
    body = text[len(prefix) + len(quote) : len(text) - len(quote)]
    depth = 0
    i = 0
    while i < len(body):
        c = body[i]
        if depth == 0:
            if body.startswith(("{{", "}}"), i):
                i += 2
                continue
            if c == "{":
                depth = 1
        elif c in "\"'":
            inner = c * 3 if body.startswith(c * 3, i) else c
            end = _string_end(body, i + len(inner), inner)
            if end is None:
                return True
            i = end
            continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        i += 1
    return depth > 0


def _string_end(text, start, quote):
    """Return the index after `quote` closing a string that starts at `start`

    Return `None` if the string does not close within `text`.
    """
    i = start
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text.startswith(quote, i):
            return i + len(quote)
        else:
            i += 1
    return None


def _template_string_end(source, start):
    """Return where the f-string or t-string at `start` ends

    The tokenizer reads only as far as that string, starting at `start`.
    Return `None` if it cannot tokenize it, e.g. when it is not closed.

    Note that an unclosed string is only detected once the tokenizer
    reaches the end of `source`, so each such string costs time
    proportional to the rest of the buffer.  Many unclosed f-strings
    of this kind in a large buffer (e.g. 50 in 60 kB take about half a
    second) can therefore make `ignored_regions()` noticeably slower.
    This should be rare while editing, but keep it in mind before
    calling this for more strings than `_stops_inside_replacement_field`
    lets through.
    """
    starts = {tokenize.FSTRING_START, getattr(tokenize, "TSTRING_START", None)}
    ends = {tokenize.FSTRING_END, getattr(tokenize, "TSTRING_END", None)}
    line_starts = []
    position = start

    def readline():
        nonlocal position
        line_starts.append(position)
        line_end = source.find("\n", position) + 1 or len(source)
        line = source[position:line_end]
        position = line_end
        return line

    depth = 0
    try:
        for token in tokenize.generate_tokens(readline):
            if token.type in starts:
                depth += 1
            elif token.type in ends:
                depth -= 1
            elif depth == 0:
                return None
            if depth == 0:
                row, column = token.end
                return line_starts[row - 1] + column
    except (tokenize.TokenError, SyntaxError):
        pass
    return None


_str = re.compile(
    "|".join(
        [
            codeanalyze.get_comment_pattern(),
            codeanalyze.get_any_string_pattern(),
        ]
    )
)
_parens = re.compile(r"[\({\[\]}\)\n]")
