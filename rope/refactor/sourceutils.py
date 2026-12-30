import ast
import functools
import io
import re
import tokenize

from rope.base import codeanalyze


def get_indents(lines, lineno):
    return codeanalyze.count_line_indents(lines.get_line(lineno))


def find_minimum_indents(source_code):
    result = 80
    lines = source_code.split("\n")
    for line in lines:
        if line.strip() == "":
            continue
        result = min(result, codeanalyze.count_line_indents(line))
    return result


def indent_lines(source_code, amount):
    if amount == 0:
        return source_code
    lines = source_code.splitlines(True)
    result = []
    for line in lines:
        if line.strip() == "":
            result.append("\n")
            continue
        if amount < 0:
            indents = codeanalyze.count_line_indents(line)
            result.append(max(0, indents + amount) * " " + line.lstrip())
        else:
            result.append(" " * amount + line)
    return "".join(result)


def fix_indentation(code: str, new_indents: int) -> str:
    """Change the indentation of `code` to `new_indents`"""
    min_indents = find_minimum_indents(code)
    return indent_lines(code, new_indents - min_indents)


def add_methods(pymodule, class_scope, methods_sources):
    source_code = pymodule.source_code
    lines = pymodule.lines
    insertion_line = class_scope.get_end()
    if class_scope.get_scopes():
        insertion_line = class_scope.get_scopes()[-1].get_end()
    insertion_offset = lines.get_line_end(insertion_line)
    methods = "\n\n" + "\n\n".join(methods_sources)
    indented_methods = fix_indentation(
        methods,
        get_indents(lines, class_scope.get_start())
        + get_indent(pymodule.pycore.project),
    )
    result = []
    result.append(source_code[:insertion_offset])
    result.append(indented_methods)
    result.append(source_code[insertion_offset:])
    return "".join(result)


def get_body(pyfunction):
    """Return unindented function body"""
    # FIXME scope = pyfunction.get_scope()
    pymodule = pyfunction.get_module()
    start, end = get_body_region(pyfunction)
    return fix_indentation(pymodule.source_code[start:end], 0)


def get_body_region(defined):
    """Return the start and end offsets of function body"""
    scope = defined.get_scope()
    pymodule = defined.get_module()
    lines = pymodule.lines
    node = defined.get_ast()
    start_line = node.lineno
    if defined.get_doc() is None:
        start_line = node.body[0].lineno
    elif len(node.body) > 1:
        start_line = node.body[1].lineno
    start = lines.get_line_start(start_line)
    scope_start = pymodule.logical_lines.logical_line_in(scope.start)
    if scope_start[1] >= start_line:
        # a one-liner!
        # XXX: what if colon appears in a string
        start = pymodule.source_code.index(":", start) + 1
        while pymodule.source_code[start].isspace():
            start += 1
    end = min(lines.get_line_end(scope.end) + 1, len(pymodule.source_code))
    return start, end


def group_expression(source, start, end, expression):
    """Return `expression` as it should be put at ``source[start:end]``

    It's put in parentheses if Python would otherwise group the
    surrounding code differently, as in ``a * 3`` when ``a`` is replaced
    with ``1 + 2``.  A comment at its end is dropped if code follows it.
    """
    try:
        value = ast.parse(f"({expression}\n)", mode="eval").body
    except SyntaxError:
        return expression
    code = strip_trailing_comment(expression)
    if source[end:].split("\n", 1)[0].strip():
        expression = code
    # Most values can't be split by an operator, so skip the check for them.
    # In an f-string, a value starting with a brace could be read as an escape.
    if (
        isinstance(value, _SELF_CONTAINED)
        and source[end : end + 1] != "."
        and not code.startswith("{")
    ):
        return expression

    grouped = f"({code})"
    placeholder = "_rope_inlined_"
    for before, after in _enclosing_statements(source, start, end):
        template = _dump(before + placeholder + after)
        if template is None:
            continue  # e.g. an `elif`, which needs its `if`
        # Nothing is replaced if the region is in a comment or a string.
        expected = template.replace(
            ast.dump(ast.Name(placeholder, ast.Load())), ast.dump(value)
        )
        if (
            expected != template
            and _dump(before + expression + after) != expected
            and _dump(before + grouped + after) == expected
        ):
            return grouped
        break
    return expression


_BOM = "\ufeff"

_SELF_CONTAINED = (
    ast.Attribute,
    ast.Call,
    ast.Constant,
    ast.List,
    ast.Name,
    ast.Subscript,
)


def strip_trailing_comment(expression):
    """Remove a trailing comment without removing hashes inside strings."""
    if "#" not in expression:
        return expression
    code = f"({expression}\n)"
    tokens = tokenize.generate_tokens(io.StringIO(code).readline)
    try:
        # The last one is the parenthesis added above.
        *_, last, _ = (token for token in tokens if token.string.strip())
    except (tokenize.TokenError, SyntaxError):
        return expression
    if last.type != tokenize.COMMENT:
        return expression
    return expression[: expression.rindex(last.string)].rstrip()


def simple_statement_end(source, start, end):
    """Return where the simple statement that contains `start` ends

    `end` is the end of its logical line, which can also have a trailing
    comment or, after a semicolon, other statements.
    """
    code = source[start:end]
    line_starts = [0, *(match.end() for match in re.finditer("\n", code))]
    depth = 0
    result = start
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            if not token.string.strip():
                continue
            # The text of an f-string can be a ";" token of its own.
            is_operator = token.type == tokenize.OP
            if depth == 0 and (
                token.type == tokenize.COMMENT or (is_operator and token.string == ";")
            ):
                break
            if is_operator:
                depth += (token.string in "([{") - (token.string in ")]}")
            row, column = token.end
            result = start + line_starts[row - 1] + column
    except (tokenize.TokenError, SyntaxError):
        return end
    return result


def _enclosing_statements(source, start, end):
    """Yield the code before and after a region in each statement around it

    The innermost statement comes first and the whole module last.
    """
    line_starts, statements = _statement_lines(source)
    for first, last in statements:
        region_start, region_end = line_starts[first - 1], line_starts[last]
        if region_start <= start and end <= region_end:
            before = source[region_start:start]
            if source[region_start].isspace():
                before = "if True:\n" + before
            yield before, source[end:region_end]
    yield source[:start], source[end:]


@functools.lru_cache(maxsize=1)
def _statement_lines(source):
    """Return the line offsets and each statement's lines, shortest first"""
    line_starts = [0, *(match.end() for match in re.finditer("\r\n?|\n", source))]
    line_starts.append(len(source))
    try:
        module = ast.parse(source.lstrip(_BOM))
    except SyntaxError:
        return line_starts, []
    statements = set()
    for node in ast.walk(module):
        if isinstance(node, ast.stmt):
            decorators = getattr(node, "decorator_list", [])
            first = min(item.lineno for item in [node, *decorators])
            statements.add((first, node.end_lineno))
    return line_starts, sorted(statements, key=lambda lines: lines[1] - lines[0])


def _dump(source):
    try:
        return ast.dump(ast.parse(source.lstrip(_BOM)))
    except SyntaxError:
        return None


def get_indent(project):
    return project.prefs.get("indent_size", 4)
