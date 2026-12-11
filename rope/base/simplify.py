"""A module to ease code analysis

This module is here to help source code analysis.
"""

import re
import token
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
    literal_brackets = set()
    for start, end, matchgroups, brackets in _analysis_regions(source):
        literal_brackets.update(brackets)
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
        if i in literal_brackets:
            continue
        c = match.group()
        if c in "({[":
            parens += 1
        if c in ")}]":
            parens -= 1
        if c == "\n" and parens > 0:
            collector.add_change(i, i + 1, " ")
    source = collector.get_changed() or source
    return source.replace("\\\n", "  ").replace("\t", " ").replace(";", "\n")


def _analysis_regions(source):
    if not hasattr(token, "FSTRING_START"):
        for start, end, groups in ignored_regions(source):
            yield start, end, groups, ()
        return

    offset = 0
    while match := _analysis_pattern.search(source, offset):
        start = match.start()
        prefix = match["template_prefix"]
        if prefix is not None:
            parsed = _template_brackets(source, start)
            if parsed is not None:
                end, brackets = parsed
                yield start, end, {"prefix": prefix}, brackets
                offset = end
                continue
            fallback = _str.match(source, start)
            if fallback is None:
                offset = match.end()
                continue
            match = fallback
        offset = match.end()
        yield start, offset, match.groupdict(), ()


def _template_brackets(source, start):
    # Read only through the matching end token. Broken code later in the
    # buffer should not affect bracket counting for this string.
    lines = iter(_source_line.finditer(source, start))
    starts = []

    def readline():
        line = next(lines, None)
        if line is None:
            return ""
        starts.append(line.start())
        return line.group()

    operators = set()
    depth = 0
    try:
        for item in tokenize.generate_tokens(readline):
            name = token.tok_name[item.type]
            if name in ("FSTRING_START", "TSTRING_START"):
                depth += 1
            elif name in ("FSTRING_END", "TSTRING_END"):
                depth -= 1
                if depth == 0:
                    row, col = item.end
                    end = starts[row - 1] + col
                    return end, (
                        bracket.start()
                        for bracket in _bracket.finditer(source, start, end)
                        if bracket.start() not in operators
                    )
            elif item.type == token.OP and item.string in "()[]{}":
                row, col = item.start
                operators.add(starts[row - 1] + col)
            elif not depth:
                return None
    except (tokenize.TokenError, SyntaxError):
        return None


@utils.cached(7)
def ignored_regions(source):
    """Return ignored regions like strings and comments in `source`"""
    return [
        (match.start(), match.end(), match.groupdict())
        for match in _str.finditer(source)
    ]


_str = re.compile(
    "|".join(
        [
            codeanalyze.get_comment_pattern(),
            codeanalyze.get_any_string_pattern(),
        ]
    )
)
_parens = re.compile(r"[\({\[\]}\)\n]")


_analysis_pattern = re.compile(
    r"""\b(?P<template_prefix>[rR]?[fFtT]|[fFtT][rR])(?=['"])|""" + _str.pattern
)
_source_line = re.compile(r"[^\n]*\n|[^\n]+$")
_bracket = re.compile(r"[()\[\]{}]")
