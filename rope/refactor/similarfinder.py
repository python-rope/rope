"""This module can be used for finding similar code"""

import re
from functools import partial

import rope.base.builtins  # Use full qualification for clarity.
import rope.refactor.wildcards  # Use full qualification for clarity.
from rope.base import ast, codeanalyze, exceptions, libutils
from rope.refactor import patchedast
from rope.refactor.patchedast import MismatchedTokenError


class BadNameInCheckError(exceptions.RefactoringError):
    pass


class SimilarFinder:
    """`SimilarFinder` can be used to find similar pieces of code

    See the notes in the `rope.refactor.restructure` module for more
    info.

    """

    def __init__(self, pymodule, wildcards=None):
        """Construct a SimilarFinder"""
        self.source = pymodule.source_code
        try:
            self.raw_finder = RawSimilarFinder(pymodule.source_code, pymodule.get_ast())
        except MismatchedTokenError:
            print("in file %s" % pymodule.resource.path)
            raise
        self.pymodule = pymodule
        if wildcards is None:
            self.wildcards = {}
            for wildcard in [
                rope.refactor.wildcards.DefaultWildcard(pymodule.pycore.project)
            ]:
                self.wildcards[wildcard.get_name()] = wildcard
        else:
            self.wildcards = wildcards

    def get_matches(self, code, args=None, start=0, end=None):
        if args is None:
            args = {}
        if end is None:
            end = len(self.source)
        skip_region = None
        if "skip" in args.get("", {}):
            resource, region = args[""]["skip"]
            if resource == self.pymodule.get_resource():
                skip_region = region
        return self.raw_finder.get_matches(
            code,
            start=start,
            end=end,
            skip=skip_region,
            does_match=partial(self._does_match, dict(args)),
        )

    def get_match_regions(self, *args, **kwds):
        for match in self.get_matches(*args, **kwds):
            yield match.get_region()

    def _does_match(self, args, node, name):
        arg = args.get(name, "")
        kind = "default"
        if isinstance(arg, (tuple, list)):
            kind = arg[0]
            arg = arg[1]
        suspect = rope.refactor.wildcards.Suspect(self.pymodule, node, name)
        return self.wildcards[kind].matches(suspect, arg)


class RawSimilarFinder:
    """A class for finding similar expressions and statements"""

    def __init__(self, source, node=None, does_match=None):
        if node is None:
            try:
                node = ast.parse(source)
            except SyntaxError:
                # needed to parse expression containing := operator
                node = ast.parse("(" + source + ")")
        if does_match is None:
            self.does_match = self._simple_does_match
        else:
            self.does_match = does_match
        self._init_using_ast(node, source)

    def _simple_does_match(self, node, name):
        return isinstance(node, (ast.expr, ast.Name))

    def _init_using_ast(self, node, source):
        self.source = source
        self._patterns = {}
        self._fixed_parts = None
        if not hasattr(node, "region"):
            patchedast.patch_ast(node, source)
        self.ast = node

    def get_matches(self, code, start=0, end=None, skip=None, *, does_match=None):
        """Search for `code` in source and return a list of `Match`-es

        `code` can contain wildcards.  ``${name}`` matches normal
        names and ``${?name} can match any expression.  You can use
        `Match.get_ast()` for getting the node that has matched a
        given pattern.

        """
        if end is None:
            end = len(self.source)
        if code not in self._patterns:
            pattern = self._create_pattern(code)
            self._patterns[code] = pattern, _fixed_parts(pattern)
        pattern, required = self._patterns[code]
        if required:
            if self._fixed_parts is None:
                self._fixed_parts = _fixed_parts(self.ast)
            if not required <= self._fixed_parts:
                return
        matcher = _ASTMatcher(
            self.ast,
            pattern,
            does_match or self.does_match,
            region=(start, end),
        )
        for match in matcher.find_matches():
            match_start, match_end = match.get_region()
            if start <= match_start and match_end <= end:
                if skip is not None and (skip[0] < match_end and skip[1] > match_start):
                    continue
                yield match

    def _create_pattern(self, expression):
        expression = self._replace_wildcards(expression)
        node = ast.parse(expression)
        # Getting Module.Stmt.nodes
        nodes = node.body
        if len(nodes) == 1 and isinstance(nodes[0], ast.Expr):
            # Getting Discard.expr
            wanted = nodes[0].value
        else:
            wanted = nodes
        return wanted

    def _replace_wildcards(self, expression):
        ropevar = _RopeVariable()
        template = CodeTemplate(expression)
        mapping = {name: ropevar.get_var(name) for name in template.get_names()}
        return template.substitute(mapping)


def _fixed_parts(tree):
    """Return the plain values, such as names, that a match has to repeat.

    Wildcards are left out: what they match is decided by their constraints.
    """
    ropevar = _RopeVariable()
    parts = set()
    pending = list(tree) if isinstance(tree, list) else [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and ropevar.is_var(node.id):
            continue
        for _field, value in ast.iter_fields(node):
            for child in value if isinstance(value, list) else (value,):
                if isinstance(child, ast.AST):
                    pending.append(child)
                elif child is not None:
                    parts.add((type(child), child))
    return parts


class _ASTMatcher:
    def __init__(self, body, pattern, does_match, region=None):
        """Searches the given pattern in the body AST.

        body is an AST node and pattern can be either an AST node or
        a list of ASTs nodes.  Subtrees that lie wholly outside the source
        region are not searched.
        """
        self.body = body
        self.region = region
        self.pattern = pattern
        self.matches = None
        self.ropevar = _RopeVariable()
        self.matches_callback = does_match

    def find_matches(self):
        if self.matches is None:
            self.matches = []
            # call_for_nodes traverses self.body's entire tree, except the
            # inside of f-strings, which _check_node walks itself.
            ast.call_for_nodes(self.body, self._check_node)
        return self.matches

    def _check_node(self, node):
        if self._is_outside_region(node):
            return True
        if isinstance(self.pattern, list):
            self._check_statements(node)
        else:
            self._check_expression(node)
        if isinstance(node, ast.JoinedStr):
            self._check_replacement_fields(node)
            return True
        return False

    def _is_outside_region(self, node):
        # A node's region encloses those of its descendants, so no match in
        # the searched region can be found below a node outside of it.
        if self.region is None or not hasattr(node, "region"):
            return False
        start, end = self.region
        node_start, node_end = node.region
        return node_end < start or end < node_start

    def _check_replacement_fields(self, node):
        # The literal pieces and format specs of an f-string are fragments of
        # its source, not expressions: patchedast gives them no region.  Only
        # the expressions in the replacement fields can match.
        for value in node.values:
            if isinstance(value, ast.FormattedValue):
                ast.call_for_nodes(value.value, self._check_node)
                if value.format_spec is not None:
                    self._check_replacement_fields(value.format_spec)

    def _check_expression(self, node):
        mapping = {}
        if self._match_nodes(self.pattern, node, mapping):
            self.matches.append(ExpressionMatch(node, mapping))

    def _check_statements(self, node):
        for field, child in ast.iter_fields(node):
            if isinstance(child, (list, tuple)):
                self.__check_stmt_list(child)

    def __check_stmt_list(self, nodes):
        for index in range(len(nodes)):
            if len(nodes) - index >= len(self.pattern):
                current_stmts = nodes[index : index + len(self.pattern)]
                mapping = {}
                if self._match_stmts(current_stmts, mapping):
                    self.matches.append(StatementMatch(current_stmts, mapping))

    def _match_nodes(self, expected, node, mapping):
        wildcards = []
        return self._match_structure(
            expected, node, wildcards
        ) and self._match_wildcards(wildcards, mapping)

    def _match_wildcards(self, wildcards, mapping):
        # A wildcard check may infer types.  It runs only once the whole
        # shape has matched, in source order, so a later structural mismatch
        # never pays for an earlier wildcard.
        return all(
            self._match_wildcard(expected, node, mapping)
            for expected, node in wildcards
        )

    def _match_structure(self, expected, node, wildcards):
        if isinstance(expected, ast.Name):
            if self.ropevar.is_var(expected.id):
                wildcards.append((expected, node))
                return True
        if not isinstance(expected, ast.AST):
            return expected == node
        if expected.__class__ != node.__class__:
            return False

        children1 = self._get_children(expected)
        children2 = self._get_children(node)
        if len(children1) != len(children2):
            return False
        for child1, child2 in zip(children1, children2):
            if isinstance(child1, ast.AST):
                if not self._match_structure(child1, child2, wildcards):
                    return False
            elif isinstance(child1, (list, tuple)):
                if not isinstance(child2, (list, tuple)) or len(child1) != len(child2):
                    return False
                for c1, c2 in zip(child1, child2):
                    if not self._match_structure(c1, c2, wildcards):
                        return False
            else:
                if type(child1) is not type(child2) or child1 != child2:
                    return False
        return True

    def _get_children(self, node):
        """Return not `ast.expr_context` children of `node`"""
        return [
            child
            for field, child in ast.iter_fields(node)
            if not isinstance(child, ast.expr_context)
        ]

    def _match_stmts(self, current_stmts, mapping):
        if len(current_stmts) != len(self.pattern):
            return False
        wildcards = []
        for stmt, expected in zip(current_stmts, self.pattern):
            if not self._match_structure(expected, stmt, wildcards):
                return False
        return self._match_wildcards(wildcards, mapping)

    def _match_wildcard(self, node1, node2, mapping):
        name = self.ropevar.get_base(node1.id)
        if name not in mapping:
            if self.matches_callback(node2, name):
                mapping[name] = node2
                return True
            return False
        else:
            return self._match_nodes(mapping[name], node2, {})


class Match:
    def __init__(self, mapping):
        self.mapping = mapping

    def get_region(self):
        """Returns match region"""

    def get_ast(self, name: str) -> ast.AST | None:
        """Return the ast node that has matched rope variables"""
        return self.mapping.get(name, None)

    def get_capture_region(self, name):
        """Return the captured variable's half-open source character range."""
        if name not in self.mapping:
            raise ValueError("Match has no captured variable: %s" % name)
        return patchedast.node_region(self.mapping[name])


class ExpressionMatch(Match):
    def __init__(self, ast, mapping):
        super().__init__(mapping)
        self.ast = ast

    def get_region(self) -> tuple[int, int]:
        return self.ast.region


class StatementMatch(Match):
    def __init__(self, ast_list, mapping):
        super().__init__(mapping)
        self.ast_list = ast_list

    def get_region(self) -> tuple[int, int]:
        return self.ast_list[0].region[0], self.ast_list[-1].region[1]


class CodeTemplate:
    _dollar_name_pattern = r"(?P<name>\$\{[^\s\$\}]*\})"

    def __init__(self, template):
        self.template = template
        self._find_names()

    @classmethod
    def _get_pattern(cls):
        if cls._match_pattern is None:
            pattern = "|".join(
                (
                    codeanalyze.get_comment_pattern(),
                    codeanalyze.get_string_pattern(),
                    f"(?P<fstring>{codeanalyze.get_formatted_string_pattern()})",
                    cls._dollar_name_pattern,
                )
            )
            cls._match_pattern = re.compile(pattern)
        return cls._match_pattern

    def _find_names(self):
        self.names = {}
        for match in CodeTemplate._get_pattern().finditer(self.template):
            if "name" in match.groupdict() and match.group("name") is not None:
                start, end = match.span("name")
                name = self.template[start + 2 : end - 1]
                if name not in self.names:
                    self.names[name] = []
                self.names[name].append((start, end))

            elif "fstring" in match.groupdict() and match.group("fstring") is not None:
                self._fstring_case(match)

    def _fstring_case(self, fstring_match: re.Match):
        """Needed because CodeTemplate._match_pattern short circuits
        as soon as it sees a '#', even if that '#' is inside a f-string
        that has a ${variable}."""

        string_start, string_end = fstring_match.span("fstring")

        for match in re.finditer(self._dollar_name_pattern, self.template):
            if match.start("name") < string_start:
                continue

            if match.end("name") > string_end:
                break

            start, end = match.span("name")
            name = self.template[start + 2 : end - 1]
            if name not in self.names:
                self.names[name] = []
            self.names[name].append((start, end))

    def get_names(self):
        return self.names.keys()

    def substitute(self, mapping):
        collector = codeanalyze.ChangeCollector(self.template)
        for name, occurrences in self.names.items():
            for region in occurrences:
                collector.add_change(region[0], region[1], mapping[name])
        result = collector.get_changed()
        if result is None:
            return self.template
        return result

    _match_pattern = None


class _RopeVariable:
    """Transform and identify rope inserted wildcards"""

    _normal_prefix = "__rope__variable_normal_"
    _any_prefix = "__rope__variable_any_"

    def get_var(self, name):
        if name.startswith("?"):
            return self._get_any(name)
        else:
            return self._get_normal(name)

    def is_var(self, name):
        return self._is_normal(name) or self._is_var(name)

    def get_base(self, name):
        if self._is_normal(name):
            return name[len(self._normal_prefix) :]
        if self._is_var(name):
            return "?" + name[len(self._any_prefix) :]

    def _get_normal(self, name):
        return self._normal_prefix + name

    def _get_any(self, name):
        return self._any_prefix + name[1:]

    def _is_normal(self, name):
        return name.startswith(self._normal_prefix)

    def _is_var(self, name):
        return name.startswith(self._any_prefix)


def make_pattern(code, variables):
    variables = set(variables)
    collector = codeanalyze.ChangeCollector(code)

    def does_match(node, name):
        return isinstance(node, ast.Name) and node.id == name

    finder = RawSimilarFinder(code, does_match=does_match)
    for variable in variables:
        for match in finder.get_matches("${%s}" % variable):
            start, end = match.get_region()
            collector.add_change(start, end, "${%s}" % variable)
    result = collector.get_changed()
    return result if result is not None else code


def _pydefined_to_str(pydefined):
    address = []
    if isinstance(
        pydefined, (rope.base.builtins.BuiltinClass, rope.base.builtins.BuiltinFunction)
    ):
        return f"__builtins__.{pydefined.get_name()}"
    while pydefined.parent is not None:
        address.insert(0, pydefined.get_name())
        pydefined = pydefined.parent
    module_name = libutils.modname(pydefined.resource)
    return ".".join(module_name.split(".") + address)
