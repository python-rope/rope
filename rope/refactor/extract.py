import re
from contextlib import contextmanager
from itertools import chain
from typing import Dict

from rope.base import ast, codeanalyze
from rope.base.change import ChangeContents, ChangeSet
from rope.base.exceptions import RefactoringError
from rope.base.utils.datastructures import OrderedSet
from rope.refactor import patchedast, similarfinder, sourceutils, suites, usefunction


# Extract refactoring has lots of special cases.  I tried to split it
# to smaller parts to make it more manageable:
#
# _ExtractInfo: holds information about the refactoring; it is passed
# to the parts that need to have information about the refactoring
#
# _ExtractCollector: merely saves all of the information necessary for
# performing the refactoring.
#
# _DefinitionLocationFinder: finds where to insert the definition.
#
# _ExceptionalConditionChecker: checks for exceptional conditions in
# which the refactoring cannot be applied.
#
# _ExtractMethodParts: generates the pieces of code (like definition)
# needed for performing extract method.
#
# _ExtractVariableParts: like _ExtractMethodParts for variables.
#
# _ExtractPerformer: Uses above classes to collect refactoring
# changes.
#
# There are a few more helper functions and classes used by above
# classes.
class _ExtractRefactoring:
    kind_prefixes: Dict[str, str] = {}

    def __init__(self, project, resource, start_offset, end_offset, variable=False):
        self.project = project
        self.resource = resource
        self.start_offset = self._fix_start(resource.read(), start_offset)
        self.end_offset = self._fix_end(resource.read(), end_offset)

    def _fix_start(self, source, offset):
        while offset < len(source) and source[offset].isspace():
            offset += 1
        return offset

    def _fix_end(self, source, offset):
        while offset > 0 and source[offset - 1].isspace():
            offset -= 1
        return offset

    def get_changes(self, extracted_name, similar=False, global_=False, kind=None):
        """Get the changes this refactoring makes

        :parameters:
            - `extracted_name`: target name, when starts with @ - set kind to
            classmethod, $ - staticmethod
            - `similar`: if `True`, similar expressions/statements are also
              replaced.
            - `global_`: if `True`, the extracted method/variable will
              be global.
            - `kind`: kind of target refactoring to (staticmethod, classmethod)

        """
        extracted_name, kind = self._get_kind_from_name(extracted_name, kind)

        info = self._create_info(extracted_name, similar, global_, kind)
        new_contents = _ExtractPerformer(info).extract()
        changes = ChangeSet(f"Extract {info.kind} <{extracted_name}>")
        changes.add_change(ChangeContents(self.resource, new_contents))
        return changes

    def _get_similar_occurrences(self, global_=False, kind=None):
        """Return the number of regions similar extraction would affect."""
        # The name is not used in the result, but `self.<name>()` has to parse.
        info = self._create_info(
            "rope_placeholder_", similar=True, global_=global_, kind=kind
        )
        return len(_ExtractPerformer(info)._collect_matches().matches)

    def _create_info(self, extracted_name, similar, global_, kind):
        kind = self._get_kind(kind)
        info = _ExtractInfo(
            self.project,
            self.resource,
            self.start_offset,
            self.end_offset,
            extracted_name,
            variable=kind == "variable",
            similar=similar,
            make_global=global_,
        )
        info.kind = kind
        return info

    def _get_kind_from_name(self, extracted_name, kind):
        for sign, selected_kind in self.kind_prefixes.items():
            if extracted_name.startswith(sign):
                self._validate_kind_prefix(kind, selected_kind)
                return extracted_name[1:], selected_kind
        return extracted_name, kind

    @staticmethod
    def _validate_kind_prefix(kind, selected_kind):
        if kind and kind != selected_kind:
            raise RefactoringError("Kind and shortcut in name mismatch")

    @classmethod
    def _get_kind(cls, kind):
        raise NotImplementedError(f"You have to subclass {cls}")


class ExtractMethod(_ExtractRefactoring):
    kind = "method"
    allowed_kinds = ("function", "method", "staticmethod", "classmethod")
    kind_prefixes = {"@": "classmethod", "$": "staticmethod"}

    @classmethod
    def _get_kind(cls, kind):
        return kind if kind in cls.allowed_kinds else cls.kind


class ExtractVariable(_ExtractRefactoring):
    def __init__(self, *args, **kwds):
        kwds = dict(kwds)
        kwds["variable"] = True
        super().__init__(*args, **kwds)

    kind = "variable"

    def _get_kind(cls, kind):
        return cls.kind


class _ExtractInfo:
    """Holds information about the extract to be performed"""

    def __init__(
        self, project, resource, start, end, new_name, variable, similar, make_global
    ):
        self.project = project
        self.resource = resource
        self.pymodule = project.get_pymodule(resource)
        self.global_scope = self.pymodule.get_scope()
        self.source = self.pymodule.source_code
        self.lines = self.pymodule.lines
        self.new_name = new_name
        self.variable = variable
        self.similar = similar
        self._init_parts(start, end)
        self.kind = None
        self._init_scope()
        self.make_global = make_global

    def _init_parts(self, start, end):
        self.region = (
            self._choose_closest_line_end(start),
            self._choose_closest_line_end(end, end=True),
        )

        start = self.logical_lines.logical_line_in(
            self.lines.get_line_number(self.region[0])
        )[0]
        end = self.logical_lines.logical_line_in(
            self.lines.get_line_number(self.region[1])
        )[1]
        self.region_lines = (start, end)

        self.lines_region = (
            self.lines.get_line_start(self.region_lines[0]),
            self.lines.get_line_end(self.region_lines[1]),
        )

    @property
    def logical_lines(self):
        return self.pymodule.logical_lines

    def _init_scope(self):
        start_line = self.region_lines[0]
        scope = self.global_scope.get_inner_scope_for_line(start_line)
        if scope.get_kind() != "Module" and scope.get_start() == start_line:
            scope = scope.parent
        self.scope = scope
        self.scope_region = self._get_scope_region(self.scope)

    def _get_scope_region(self, scope):
        return (
            self.lines.get_line_start(scope.get_start()),
            self.lines.get_line_end(scope.get_end()) + 1,
        )

    def _choose_closest_line_end(self, offset, end=False):
        lineno = self.lines.get_line_number(offset)
        line_start = self.lines.get_line_start(lineno)
        line_end = self.lines.get_line_end(lineno)
        if self.source[line_start:offset].strip() == "":
            if end:
                return line_start - 1
            else:
                return line_start
        elif self.source[offset:line_end].strip() == "":
            return min(line_end, len(self.source))
        return offset

    @property
    def one_line(self):
        return self.region != self.lines_region and (
            self.logical_lines.logical_line_in(self.region_lines[0])
            == self.logical_lines.logical_line_in(self.region_lines[1])
        )

    @property
    def global_(self):
        return self.scope.parent is None

    @property
    def method(self):
        return (
            self.scope.get_kind() == "Function"
            and self.scope.parent is not None
            and self.scope.parent.get_kind() == "Class"
        )

    @property
    def class_to_define_before(self):
        """The class the extracted function must be defined before, if any

        Class bodies run when the class is defined, so a function extracted
        from a class body has to be defined before the (outermost) class.
        """
        if self.scope.get_kind() != "Class":
            return None
        scope = self.scope
        while scope.parent.get_kind() == "Class":
            scope = scope.parent
        if self.make_global and scope.parent.get_kind() != "Module":
            return None
        return scope

    @property
    def new_name_scope(self):
        """The scope in which the new function, method or variable is defined"""
        if self.make_global:
            return self.global_scope
        if self.variable or self.global_:
            return self.scope
        if self.class_to_define_before is not None:
            return self.class_to_define_before.parent
        return self.scope.parent

    def check_new_name_not_hidden(self, scope):
        """Raise `RefactoringError` if `scope` cannot use the new name"""
        # New methods are called as attributes, which local names cannot hide
        if self.new_name_scope.get_kind() != "Class":
            sourceutils.check_name_not_hidden(scope, self.new_name_scope, self.new_name)

    @property
    def indents(self):
        return sourceutils.get_indents(self.pymodule.lines, self.region_lines[0])

    @property
    def scope_indents(self):
        if self.global_:
            return 0
        return sourceutils.get_indents(self.pymodule.lines, self.scope.get_start())

    @property
    def extracted(self):
        return self.source[self.region[0] : self.region[1]]

    _cached_parsed_extracted = None

    @property
    def _parsed_extracted(self):
        if self._cached_parsed_extracted is None:
            self._cached_parsed_extracted = _parse_text(self.extracted)
        return self._cached_parsed_extracted

    _returned = None

    @property
    def returned(self):
        """Does the extracted piece contain return statement"""
        if self._returned is None:
            self._returned = usefunction._returns_last(self._parsed_extracted)
        return self._returned

    _returning_named_expr = None

    @property
    def returning_named_expr(self):
        """Does the extracted piece contains named expression/:= operator)"""
        if self._returning_named_expr is None:
            self._returning_named_expr = usefunction._namedexpr_last(
                self._parsed_extracted
            )
        return self._returning_named_expr

    _returning_generator = None

    @property
    def returning_generator_exp(self):
        """Does the extracted piece contains a generator expression"""
        if self._returning_generator is None:
            self._returning_generator = (
                isinstance(self._parsed_extracted, ast.Module)
                and isinstance(self._parsed_extracted.body[0], ast.Expr)
                and isinstance(self._parsed_extracted.body[0].value, ast.GeneratorExp)
            )

        return self._returning_generator

    _awaiting = None

    @property
    def awaiting(self):
        """Does the extracted piece have to be in an async function"""
        if self._awaiting is None:
            self._awaiting = _AwaitFinder.has_await(self._parsed_extracted)
        return self._awaiting


class _ExtractCollector:
    """Collects information needed for performing the extract"""

    def __init__(self, info):
        self.definition = None
        self.body_pattern = None
        self.checks = {}
        self.replacement_pattern = None
        self.matches = None
        self.replacements = None
        self.definition_location = None


class _ExtractPerformer:
    def __init__(self, info):
        self.info = info
        _ExceptionalConditionChecker()(self.info)

    def extract(self):
        extract_info = self._collect_info()
        content = codeanalyze.ChangeCollector(self.info.source)
        definition = extract_info.definition
        lineno, indents = extract_info.definition_location
        offset = self.info.lines.get_line_start(lineno)
        indented = sourceutils.fix_indentation(definition, indents)
        content.add_change(offset, offset, indented)
        self._replace_occurrences(content, extract_info)
        return content.get_changed()

    def _replace_occurrences(self, content, extract_info):
        for match in extract_info.matches:
            replacement = similarfinder.CodeTemplate(extract_info.replacement_pattern)
            mapping = {}
            for name in replacement.get_names():
                node = match.get_ast(name)
                if node:
                    start, end = patchedast.node_region(match.get_ast(name))
                    mapping[name] = self.info.source[start:end]
                else:
                    mapping[name] = name
            start, end = match.get_region()
            replaced = replacement.substitute(mapping)
            if self._needs_parens(start, end):
                replaced = f"({replaced})"
            content.add_change(start, end, replaced)

    def _needs_parens(self, start, end):
        """Would the code around the call be read as a part of its ``await``"""
        source = self.info.source
        # The next statement can start with a bracket too.
        last_line = self.info.logical_lines.logical_line_in(
            self.info.lines.get_line_number(end)
        )[1]
        statement_end = self.info.lines.get_line_end(last_line)
        # Inside brackets there can be comments and new lines as well.
        space = r"(?:\s|\\\r?\n|#[^\n]*\n)"
        return (
            not self.info.variable
            and self.info.one_line
            and self.info.awaiting
            and (
                re.match(space + r"*[.(\[]", source[end:statement_end])
                or re.search(r"\bawait" + space + "+$", source[:start])
            )
        )

    def _collect_matches(self):
        extract_collector = _ExtractCollector(self.info)
        self._find_definition(extract_collector)
        self._find_matches(extract_collector)
        return extract_collector

    def _collect_info(self):
        extract_collector = self._collect_matches()
        self._check_new_name_in_matches(extract_collector)
        self._find_definition_location(extract_collector)
        return extract_collector

    def _find_matches(self, collector):
        regions = self._where_to_search()
        finder = similarfinder.SimilarFinder(self.info.pymodule)
        matches = []
        for start, end in regions:
            region_matches = finder.get_matches(
                collector.body_pattern, collector.checks, start, end
            )
            # Don't extract overlapping regions
            last_match_end = -1
            for region_match in region_matches:
                if self.info.one_line and self._is_assignment(region_match):
                    continue
                start, end = region_match.get_region()
                if last_match_end < start:
                    matches.append(region_match)
                    last_match_end = end
        collector.matches = matches

    def _check_new_name_in_matches(self, collector):
        for match in collector.matches:
            lineno = self.info.lines.get_line_number(match.get_region()[0])
            scope = self.info.global_scope.get_inner_scope_for_line(lineno)
            self.info.check_new_name_not_hidden(scope)

    @staticmethod
    def _is_assignment(region_match):
        return isinstance(
            region_match.ast, (ast.Attribute, ast.Subscript)
        ) and isinstance(region_match.ast.ctx, ast.Store)

    def _where_to_search(self):
        if self.info.similar:
            if self.info.make_global or self.info.global_:
                return [(0, len(self.info.pymodule.source_code))]
            if self.info.method and not self.info.variable:
                class_scope = self.info.scope.parent
                regions = []
                method_kind = _get_function_kind(self.info.scope)
                for scope in class_scope.get_scopes():
                    if method_kind == "method" and (
                        scope.get_kind() != "Function"
                        or _get_function_kind(scope) != "method"
                    ):
                        continue
                    start = self.info.lines.get_line_start(scope.get_start())
                    end = self.info.lines.get_line_end(scope.get_end())
                    regions.append((start, end))
                return regions
            else:
                if self.info.variable:
                    return [self.info.scope_region]
                else:
                    return [self.info._get_scope_region(self.info.scope.parent)]
        else:
            return [self.info.region]

    def _find_definition_location(self, collector):
        matched_lines = []
        for match in collector.matches:
            start = self.info.lines.get_line_number(match.get_region()[0])
            start_line = self.info.logical_lines.logical_line_in(start)[0]
            matched_lines.append(start_line)
        location_finder = _DefinitionLocationFinder(self.info, matched_lines)
        collector.definition_location = (
            location_finder.find_lineno(),
            location_finder.find_indents(),
        )

    def _find_definition(self, collector):
        if self.info.variable:
            parts = _ExtractVariableParts(self.info)
        else:
            parts = _ExtractMethodParts(self.info)
        collector.definition = parts.get_definition()
        collector.body_pattern = parts.get_body_pattern()
        collector.replacement_pattern = parts.get_replacement_pattern()
        collector.checks = parts.get_checks()


class _DefinitionLocationFinder:
    def __init__(self, info, matched_lines):
        self.info = info
        self.matched_lines = matched_lines
        # This only happens when subexpressions cannot be matched
        if not matched_lines:
            self.matched_lines.append(self.info.region_lines[0])

    def find_lineno(self):
        if self.info.variable and not self.info.make_global:
            return self._get_before_line()
        if self.info.class_to_define_before is not None:
            return self._get_before_class()
        if self.info.global_:
            toplevel = self._find_toplevel(self.info.scope)
            ast = self.info.pymodule.get_ast()
            newlines = sorted(self.matched_lines + [toplevel.get_end() + 1])
            return suites.find_visible(ast, newlines)
        if self.info.make_global:
            toplevel = self._find_toplevel(self.info.scope)
            return toplevel.get_end() + 1
        return self._get_after_scope()

    def _find_toplevel(self, scope):
        toplevel = scope
        if toplevel.parent is not None:
            while toplevel.parent.parent is not None:
                toplevel = toplevel.parent
        return toplevel

    def find_indents(self):
        if self.info.variable and not self.info.make_global:
            return sourceutils.get_indents(self.info.lines, self._get_before_line())
        if self.info.class_to_define_before is not None:
            return sourceutils.get_indents(self.info.lines, self._get_before_class())
        else:
            if self.info.global_ or self.info.make_global:
                return 0
        return self.info.scope_indents

    def _get_before_line(self):
        ast = self.info.scope.pyobject.get_ast()
        return suites.find_visible(ast, self.matched_lines)

    def _get_after_scope(self):
        return self.info.scope.get_end() + 1

    def _get_before_class(self):
        scope = self.info.class_to_define_before
        # Similar pieces can be used even before the class.
        return suites.find_visible(
            scope.parent.pyobject.get_ast(), [scope.get_start()] + self.matched_lines
        )


class _ExceptionalConditionChecker:
    def __call__(self, info):
        self.base_conditions(info)
        if info.one_line:
            self.one_line_conditions(info)
        else:
            self.multi_line_conditions(info)
        self.new_name_conditions(info)

    def base_conditions(self, info):
        if not info.extracted.strip():
            raise RefactoringError(
                "Extracted piece should contain at least one expression or statement."
            )
        if info.region[1] > info.scope_region[1]:
            raise RefactoringError("Bad region selected for extract method")

        end_line = info.region_lines[1]
        end_scope = info.global_scope.get_inner_scope_for_line(end_line)

        if end_scope != info.scope and end_scope.get_end() != end_line:
            raise RefactoringError("Bad region selected for extract method")
        try:
            extracted = info.extracted
            if info.one_line:
                extracted = "(%s)" % extracted
            if _UnmatchedBreakOrContinueFinder.has_errors(extracted):
                raise RefactoringError(
                    "A break/continue without having a matching for/while loop."
                )
        except SyntaxError:
            raise RefactoringError(
                "Extracted piece should contain complete statements."
            )

    def one_line_conditions(self, info):
        if self._is_region_on_a_word(info):
            raise RefactoringError("Should extract complete statements.")
        if info.variable and not info.one_line:
            raise RefactoringError("Extract variable should not span multiple lines.")
        if usefunction._named_expr_count(
            info._parsed_extracted
        ) - usefunction._namedexpr_last(info._parsed_extracted):
            raise RefactoringError(
                "Extracted piece cannot contain named expression (:= operator)."
            )

    def multi_line_conditions(self, info):
        node = _parse_text(info.source[info.region[0] : info.region[1]])
        count = usefunction._return_count(node)
        extracted = info.extracted
        if count > 1:
            raise RefactoringError(
                "Extracted piece can have only one return statement."
            )
        if usefunction._yield_count(node):
            raise RefactoringError("Extracted piece cannot have yield statements.")
        if count == 1 and not usefunction._returns_last(node):
            raise RefactoringError("Return should be the last statement.")
        if info.region != info.lines_region:
            raise RefactoringError(
                "Extracted piece should contain complete statements."
            )
        unbalanced_region_finder = _UnbalancedRegionFinder(
            info.region_lines[0], info.region_lines[1]
        )
        unbalanced_region_finder.visit(info.pymodule.ast_node)
        if unbalanced_region_finder.error:
            raise RefactoringError(
                "Extracted piece cannot contain the start of a block without the end."
            )

    def new_name_conditions(self, info):
        sourceutils.check_new_name(info.pymodule, info.new_name_scope, info.new_name)
        info.check_new_name_not_hidden(info.scope)

    def _is_region_on_a_word(self, info):
        if (
            info.region[0] > 0
            and self._is_on_a_word(info, info.region[0] - 1)
            or self._is_on_a_word(info, info.region[1] - 1)
        ):
            return True

    def _is_on_a_word(self, info, offset):
        prev = info.source[offset]
        if not (prev.isalnum() or prev == "_") or offset + 1 == len(info.source):
            return False
        next = info.source[offset + 1]
        return next.isalnum() or next == "_"


class _ExtractMethodParts(ast.RopeNodeVisitor):
    def __init__(self, info):
        self.info = info
        self.info_collector = self._create_info_collector()
        if self.info.scope.get_kind() == "Class":
            self._adjust_to_class_body()
        self.info.kind = self._get_kind_by_scope()
        self._check_constraints()

    def _adjust_to_class_body(self):
        """Names bound in a class body are attributes, visible from anywhere

        But the functions and comprehensions in the class do not see them.
        """
        collector = self.info_collector
        names = _ClassBodyNamesFinder()
        names.visit(self.info._parsed_extracted)
        if names.unmovable:
            raise RefactoringError(
                "Cannot extract annotations of class attributes or `del` "
                "statements from a class body."
            )
        collector.written = names.written
        collector.maybe_written = names.maybe_written
        unsure = names.maybe_written - names.written
        if unsure - collector.prewritten - collector.postread:
            raise RefactoringError(
                "Cannot extract class attributes which are assigned conditionally."
            )
        # These are always defined in a class body.
        collector.prewritten |= ["__module__", "__qualname__"]
        # `x = x + 1` can read a global name and create an attribute.
        collector.prewritten |= collector.read & names.written
        collector.prewritten &= names.read | unsure
        collector.postread |= names.written | names.maybe_written

    def _get_kind_by_scope(self):
        if self.info.make_global:
            return self.info.kind
        if self._extacting_from_staticmethod():
            return "staticmethod"
        elif self._extracting_from_classmethod():
            return "classmethod"
        return self.info.kind

    def _check_constraints(self):
        if self._extracting_staticmethod() or self._extracting_classmethod():
            if not self.info.method:
                raise RefactoringError(
                    "Cannot extract to staticmethod/classmethod outside class"
                )

    def _extacting_from_staticmethod(self):
        return (
            self.info.method and _get_function_kind(self.info.scope) == "staticmethod"
        )

    def _extracting_from_classmethod(self):
        return self.info.method and _get_function_kind(self.info.scope) == "classmethod"

    def get_definition(self):
        if self.info.global_ or self.info.class_to_define_before is not None:
            return "\n%s\n" % self._get_function_definition()
        else:
            return "\n%s" % self._get_function_definition()

    def get_replacement_pattern(self):
        variables = []
        variables.extend(self._find_function_arguments())
        variables.extend(self._find_function_returns())
        return similarfinder.make_pattern(self._get_call(), variables)

    def get_body_pattern(self):
        variables = []
        variables.extend(self._find_function_arguments())
        variables.extend(self._find_function_returns())
        variables.extend(self._find_temps())
        return similarfinder.make_pattern(self._get_body(), variables)

    def _get_body(self):
        result = sourceutils.fix_indentation(self.info.extracted, 0)
        if self.info.one_line:
            result = "(%s)" % result
        return result

    def _find_temps(self):
        return usefunction.find_temps(self.info.project, self._get_body())

    def get_checks(self):
        if self.info.method and not self.info.make_global:
            enclosing_class = self.info.scope.parent.pyobject
            if _get_function_kind(self.info.scope) == "method":
                return {self._get_self_name(): {"type": enclosing_class}}
            if self._extracting_from_classmethod() and self.info.similar:
                return {self._get_self_name(): {"object": enclosing_class}}
        return {}

    def _create_info_collector(self):
        zero = self.info.scope.get_start() - 1
        start_line = self.info.region_lines[0] - zero
        end_line = self.info.region_lines[1] - zero
        info_collector = _FunctionInformationCollector(
            start_line, end_line, self.info.global_
        )
        body = self.info.source[self.info.scope_region[0] : self.info.scope_region[1]]
        node = _parse_text(body)
        info_collector.visit(node)
        if not self.info.global_:
            scope_start = self.info.scope_region[0]
            self._check_for_unbound_augmented_assignments(
                node,
                body,
                self.info.region[0] - scope_start,
                self.info.region[1] - scope_start,
            )
        return info_collector

    @staticmethod
    def _check_for_unbound_augmented_assignments(node, source, start, end):
        names = _find_unbound_augmented_assignments(node, source, start, end)
        if names:
            raise RefactoringError(
                "Cannot extract: {} {} augmented but never assigned in the "
                "enclosing function".format(
                    ", ".join(f"'{name}'" for name in names),
                    "is" if len(names) == 1 else "are",
                )
            )

    def _get_function_definition(self):
        args = self._find_function_arguments()
        returns = self._find_function_returns()

        result = []
        self._append_decorators(result)
        if self.info.awaiting:
            result.append("async ")
        result.append("def %s:\n" % self._get_function_signature(args))
        unindented_body = self._get_unindented_function_body(returns)
        indents = sourceutils.get_indent(self.info.project)
        function_body = sourceutils.indent_lines(unindented_body, indents)
        result.append(function_body)
        definition = "".join(result)

        return definition + "\n"

    def _append_decorators(self, result):
        if self._extracting_staticmethod():
            result.append("@staticmethod\n")
        elif self._extracting_classmethod():
            result.append("@classmethod\n")

    def _extracting_classmethod(self):
        return self.info.kind == "classmethod"

    def _extracting_staticmethod(self):
        return self.info.kind == "staticmethod"

    def _get_function_signature(self, args):
        args = list(args)
        prefix = ""
        if self._extracting_method() or self._extracting_classmethod():
            self_name = self._get_self_name()
            if self_name is None:
                raise RefactoringError(
                    "Extracting a method from a function with no self argument."
                )
            if self_name in args:
                args.remove(self_name)
            args.insert(0, self_name)
        return prefix + self.info.new_name + "(%s)" % self._get_comma_form(args)

    def _extracting_method(self):
        return not self._extracting_staticmethod() and (
            self.info.method
            and not self.info.make_global
            and _get_function_kind(self.info.scope) == "method"
        )

    def _get_self_name(self):
        if self._extracting_classmethod():
            return self._get_scope_cls_name() or "cls"
        return self._get_scope_self_name()

    def _get_scope_cls_name(self):
        if self._extracting_from_classmethod():
            arguments = self.info.scope.pyobject.get_ast().args
            for arg in arguments.posonlyargs + arguments.args:
                return arg.arg

    def _get_scope_self_name(self):
        if self.info.scope.pyobject.get_kind() == "staticmethod":
            return
        param_names = self.info.scope.pyobject.get_param_names()
        if param_names:
            return param_names[0]

    def _get_function_call(self, args):
        return "{prefix}{name}({args})".format(
            prefix=self._get_function_call_prefix(args),
            name=self.info.new_name,
            args=self._get_comma_form(args),
        )

    def _get_function_call_prefix(self, args):
        prefix = ""
        if self.info.method and not self.info.make_global:
            cls_name = self._get_scope_cls_name()
            if cls_name in args:
                # Not the name of the class: `cls` can be a subclass.
                args.remove(cls_name)
                prefix = cls_name + "."
            elif self._extracting_staticmethod() or self._extracting_classmethod():
                prefix = self.info.scope.parent.pyobject.get_name() + "."
            else:
                self_name = self._get_self_name()
                if self_name in args:
                    args.remove(self_name)
                prefix = self_name + "."
        return prefix

    def _get_comma_form(self, names):
        return ", ".join(names)

    def _get_call(self):
        args = self._find_function_arguments()
        returns = self._find_function_returns()
        call_prefix = ""
        if returns and (not self.info.one_line or self.info.returning_named_expr):
            assignment_operator = " := " if self.info.one_line else " = "
            call_prefix = self._get_comma_form(returns) + assignment_operator
        if self.info.returned:
            call_prefix = "return "
        if self.info.awaiting:
            call_prefix += "await "
        return call_prefix + self._get_function_call(args)

    def _find_function_arguments(self):
        # if not make_global, do not pass any global names; they are
        # all visible.
        if self.info.global_ and not self.info.make_global:
            result = (
                self.info_collector.read
                & self.info_collector.postread
                & self.info_collector.written
            )
            if self.info.one_line:
                result |= self._find_enclosing_names().intersection(
                    self._find_one_line_reads()
                )
            return list(result)
        if not self.info.one_line:
            result = self.info_collector.prewritten & self.info_collector.read
            result |= (
                self.info_collector.prewritten
                & self.info_collector.postread
                & (self.info_collector.maybe_written - self.info_collector.written)
            )
            return list(result)
        available = self.info_collector.prewritten | self._find_enclosing_names()
        return list(available.intersection(self._find_one_line_reads()))

    def _find_one_line_reads(self):
        start = self.info.region[0]
        if start == self.info.lines_region[0]:
            start = start + re.search("\\S", self.info.extracted).start()
        function_definition = self.info.source[start : self.info.region[1]]
        return _VariableReadsAndWritesFinder.find_reads_for_one_liners(
            function_definition
        )

    def _find_enclosing_names(self):
        node = patchedast.patch_ast(self.info.pymodule.get_ast(), self.info.source)
        names = _EnclosingNamesFinder.find_names(node, *self.info.region)
        scope_names, lambda_names = _NamedExprFinder(
            *self.info.region, self.info._parsed_extracted
        ).find_names(self.info.scope.pyobject.get_ast())
        globals_ = self.info_collector.globals_
        nonlocals_ = self.info_collector.nonlocals_
        if not self.info.global_:
            # The new function can see the other names by itself.
            scope_names -= globals_
            if not self.info.make_global:
                scope_names -= nonlocals_
            names |= scope_names
        # A parameter cannot be declared as global or nonlocal, too.
        lambda_names -= (globals_ | nonlocals_) & self._find_written()
        return names | lambda_names

    def _find_function_returns(self):
        if self.info.returned and not self.info.one_line:
            return []
        returns = self._find_written() & self.info_collector.postread
        if self.info.one_line and self.info.returning_named_expr:
            # The call returns the value of the outermost named expression.
            target = self.info._parsed_extracted.body[0].value.target.id
            if target in self._find_statement_reads():
                returns.add(target)
        return list(returns)

    def _find_written(self):
        """Find the names assigned in the extracted piece"""
        written = self.info_collector.written | self.info_collector.maybe_written
        if self.info.one_line:
            # The collector knows only lines, i.e. the whole statement.
            written &= set(_get_named_expr_names([self.info._parsed_extracted]))
        return written

    def _find_statement_reads(self):
        """Find the names read in the same statement outside of the region"""
        node = patchedast.patch_ast(self.info.pymodule.get_ast(), self.info.source)
        start, end = self.info.region
        statement_start, statement_end = self.info.lines_region
        return {
            name.id
            for name in ast.walk(node)
            if isinstance(name, ast.Name)
            and isinstance(name.ctx, ast.Load)
            and hasattr(name, "region")
            and (
                statement_start <= patchedast.node_region(name)[0] < start
                or end <= patchedast.node_region(name)[0] < statement_end
            )
        }

    def _get_unindented_function_body(self, returns):
        if self.info.one_line:
            return self._get_single_expression_function_body()
        return self._get_multiline_function_body(returns)

    def _get_multiline_function_body(self, returns):
        unindented_body = sourceutils.fix_indentation(self.info.extracted, 0)
        unindented_body = self._insert_globals(unindented_body)
        unindented_body = self._insert_nonlocals(unindented_body)
        if returns:
            unindented_body += "\nreturn %s" % self._get_comma_form(returns)
        return unindented_body

    def _get_single_expression_function_body(self):
        extracted = _get_single_expression_body(self.info.extracted, info=self.info)
        body = "return " + extracted
        body = self._insert_globals(body)
        body = self._insert_nonlocals(body)
        return body

    def _insert_globals(self, unindented_body):
        globals_in_body = self._get_globals_in_body(unindented_body)
        globals_ = self.info_collector.globals_ & self._find_written()
        globals_ = globals_ - globals_in_body

        if globals_:
            unindented_body = "global {}\n{}".format(
                ", ".join(globals_), unindented_body
            )
        return unindented_body

    def _insert_nonlocals(self, unindented_body):
        nonlocals_in_body = self._get_nonlocals_in_body(unindented_body)
        nonlocals_ = self.info_collector.nonlocals_ & self._find_written()
        nonlocals_ = nonlocals_ - nonlocals_in_body

        if nonlocals_:
            unindented_body = "nonlocal {}\n{}".format(
                ", ".join(nonlocals_), unindented_body
            )
        return unindented_body

    @staticmethod
    def _get_globals_in_body(unindented_body):
        node = _parse_text(unindented_body)
        visitor = _GlobalFinder()
        visitor.visit(node)
        return visitor.globals_

    @staticmethod
    def _get_nonlocals_in_body(unindented_body):
        node = _parse_text(unindented_body)
        visitor = _NonlocalFinder()
        visitor.visit(node)
        return visitor.nonlocals_


class _ExtractVariableParts:
    def __init__(self, info):
        self.info = info

    def get_definition(self):
        extracted = _get_single_expression_body(self.info.extracted, info=self.info)
        return self.info.new_name + " = " + extracted + "\n"

    def get_body_pattern(self):
        return "(%s)" % self.info.extracted.strip()

    def get_replacement_pattern(self):
        return self.info.new_name

    def get_checks(self):
        return {}


class _FunctionInformationCollector(ast.RopeNodeVisitor):
    def __init__(self, start, end, is_global):
        self.start = start
        self.end = end
        self.is_global = is_global
        self.prewritten = OrderedSet()
        self.maybe_written = OrderedSet()
        self.written = OrderedSet()
        self.read = OrderedSet()
        self.postread = OrderedSet()
        self.postwritten = OrderedSet()
        self.host_function = True
        self.conditional = False
        self.globals_ = OrderedSet()
        self.nonlocals_ = OrderedSet()
        self.surrounded_by_loop = 0
        self.loop_depth = 0

    def _read_variable(self, name, lineno):
        if self.start <= lineno <= self.end:
            if name not in self.written:
                if not self.conditional or name not in self.maybe_written:
                    self.read.add(name)
        if self.end < lineno:
            if name not in self.postwritten:
                self.postread.add(name)

    def _written_variable(self, name, lineno):
        if self.start <= lineno <= self.end:
            if self.conditional:
                self.maybe_written.add(name)
            else:
                self.written.add(name)
            if self.loop_depth > 0 and name in self.read:
                self.postread.add(name)
        if self.start > lineno:
            self.prewritten.add(name)
        if self.end < lineno:
            self.postwritten.add(name)

    def _FunctionDef(self, node):
        if not self.is_global and self.host_function:
            self.host_function = False
            for name in _get_argnames(node.args):
                self._written_variable(name, node.lineno)
            for child in node.body:
                self.visit(child)
        else:
            self._written_variable(node.name, node.lineno)
            visitor = _VariableReadsAndWritesFinder()
            for child in node.body:
                visitor.visit(child)
            for name in visitor.read - visitor.written:
                self._read_variable(name, node.lineno)

    def _Global(self, node):
        self.globals_.add(*node.names)

    def _Nonlocal(self, node):
        self.nonlocals_.add(*node.names)

    def _AsyncFunctionDef(self, node):
        self._FunctionDef(node)

    def _Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self._written_variable(node.id, node.lineno)
        if not isinstance(node.ctx, ast.Store):
            self._read_variable(node.id, node.lineno)

    def _MatchAs(self, node):
        self._written_variable(node.name, node.lineno)
        if node.pattern:
            self.visit(node.pattern)

    def _Assign(self, node):
        self.visit(node.value)
        for child in node.targets:
            self.visit(child)

    def _AugAssign(self, node):
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            target_id = node.target.id
            self._read_variable(target_id, node.target.lineno)
            self._written_variable(target_id, node.target.lineno)
        else:
            self.visit(node.target)

    def _ClassDef(self, node):
        if not self.is_global and self.host_function:
            self.host_function = False
            for child in node.body:
                self.visit(child)
        else:
            self._written_variable(node.name, node.lineno)

    def _ListComp(self, node):
        self._comp_exp(node)

    def _GeneratorExp(self, node):
        self._comp_exp(node)

    def _SetComp(self, node):
        self._comp_exp(node)

    def _DictComp(self, node):
        self._comp_exp(node)

    def _comp_exp(self, node):
        read = OrderedSet(self.read)
        written = OrderedSet(self.written)
        maybe_written = OrderedSet(self.maybe_written)

        for child in ast.iter_child_nodes(node):
            self.visit(child)

        comp_names = list(
            chain.from_iterable(
                _get_target_names(generator.target) for generator in node.generators
            )
        )
        self.read = self.read - comp_names | read
        self.written = self.written - comp_names | written
        self.maybe_written = self.maybe_written - comp_names | maybe_written

    def _If(self, node):
        self._handle_conditional_node(node)

    def _While(self, node):
        with self._handle_loop_context(node):
            self._handle_conditional_node(node)

    def _For(self, node):
        with self._handle_loop_context(node), self._handle_conditional_context(node):
            # iter has to be checked before the target variables
            self.visit(node.iter)
            self.visit(node.target)

            for child in node.body:
                self.visit(child)
            for child in node.orelse:
                self.visit(child)

    def _handle_conditional_node(self, node):
        with self._handle_conditional_context(node):
            for child in ast.iter_child_nodes(node):
                self.visit(child)

    @contextmanager
    def _handle_conditional_context(self, node):
        if self.start <= node.lineno <= self.end:
            self.conditional = True
        try:
            yield
        finally:
            self.conditional = False

    @contextmanager
    def _handle_loop_context(self, node):
        if node.lineno < self.start:
            self.loop_depth += 1
        try:
            yield
        finally:
            self.loop_depth -= 1


def _find_unbound_augmented_assignments(node, source, start, end):
    """Find names that the region only ever augments, never binds

    Return the names that are the target of an augmented assignment
    (``name += 1``) inside the lines `start` to `end` of the function in
    `node`, and that have no other binding in that function: no parameter,
    assignment, import, ``global`` or ``nonlocal`` declaration and so on.
    Such a name is always unbound when the augmented assignment runs, so
    the scope of the variable cannot be determined and the selected code
    cannot be extracted correctly.  Only the scope of the function itself
    is considered: a binding made inside a nested function, class or
    lambda does not bind the name in the function.
    """
    function = node
    if len(node.body) == 1 and isinstance(
        node.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        function = node.body[0]
    finder = _OwnScopeBindingFinder()
    finder.visit_scope(function)
    if finder.star_import:
        return []
    names = []
    source_lines = codeanalyze.SourceLinesAdapter(source)
    for name, augmented in finder.augmented:
        if name in finder.bound or name in names:
            continue
        line_start = source_lines.get_line_start(augmented.lineno)
        line = source[line_start : source_lines.get_line_end(augmented.lineno)]
        line_bytes = line.encode()
        augmented_start = line_start + len(
            line_bytes[: augmented.col_offset].decode()
        )
        augmented_end = line_start + len(
            line_bytes[: augmented.end_col_offset].decode()
        )
        if start <= augmented_start and augmented_end <= end:
            names.append(name)
    return names


class _OwnScopeBindingFinder(ast.NodeVisitor):
    """Collect the names bound and augmented in a scope, not its children"""

    def __init__(self):
        self.bound = set()
        self.augmented = []
        self.star_import = False

    def visit_scope(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._bind_arguments(node.args)
            statements = node.body
        else:
            statements = getattr(node, "body", [])
        for statement in statements:
            self.visit(statement)

    def _bind_arguments(self, arguments):
        for arg in (
            list(getattr(arguments, "posonlyargs", []))
            + arguments.args
            + arguments.kwonlyargs
        ):
            self.bound.add(arg.arg)
        for arg in (arguments.vararg, arguments.kwarg):
            if arg:
                self.bound.add(arg.arg)

    def _visit_outer_parts(self, node, *, with_arguments):
        # Decorators, defaults and bases are evaluated in the enclosing scope
        for decorator in node.decorator_list:
            self.visit(decorator)
        if with_arguments:
            for default in node.args.defaults + node.args.kw_defaults:
                if default is not None:
                    self.visit(default)

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            self.bound.add(node.id)

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name):
            self.augmented.append((node.target.id, node))
        else:
            self.visit(node.target)
        self.visit(node.value)

    def visit_FunctionDef(self, node):
        self.bound.add(node.name)
        self._visit_outer_parts(node, with_arguments=True)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.bound.add(node.name)
        self._visit_outer_parts(node, with_arguments=False)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)

    def visit_Lambda(self, node):
        for default in node.args.defaults + node.args.kw_defaults:
            if default is not None:
                self.visit(default)

    def _visit_comprehension(self, node):
        # Targets are local to the comprehension, but an assignment
        # expression binds its target in the enclosing function.
        for generator in node.generators:
            self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_DictComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension

    def visit_Import(self, node):
        for alias in node.names:
            self.bound.add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name == "*":
                self.star_import = True
            else:
                self.bound.add(alias.asname or alias.name)

    def visit_Global(self, node):
        self.bound.update(node.names)

    visit_Nonlocal = visit_Global

    def visit_ExceptHandler(self, node):
        if node.name:
            self.bound.add(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.bound.add(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.bound.add(node.rest)
        self.generic_visit(node)


def _get_argnames(arguments):
    result = []
    result.extend(node.arg for node in getattr(arguments, "posonlyargs", []))
    result.extend(node.arg for node in arguments.args)
    if arguments.vararg:
        result.append(arguments.vararg.arg)
    if arguments.kwarg:
        result.append(arguments.kwarg.arg)
    result.extend(node.arg for node in arguments.kwonlyargs)
    return result


def _get_target_names(target):
    """Return the names bound by the target of a comprehension"""
    return [
        node.id
        for node in ast.walk(target)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    ]


class _EnclosingNamesFinder(ast.RopeNodeVisitor):
    """Find names which only exist in the comprehensions and lambdas around a region

    The visited node has to be patched by `patchedast`.
    """

    def __init__(self, start, end):
        self.start = start
        self.end = end
        self.names = OrderedSet()

    @classmethod
    def find_names(cls, node, start, end):
        visitor = cls(start, end)
        visitor.visit(node)
        return visitor.names

    def _is_around_region(self, node):
        if not hasattr(node, "region"):
            # `patchedast` does not know the node which contains this one.
            return False
        start, end = patchedast.node_region(node)
        return start <= self.start < end

    def _ListComp(self, node):
        self._comp_exp(node)

    def _GeneratorExp(self, node):
        self._comp_exp(node)

    def _SetComp(self, node):
        self._comp_exp(node)

    def _DictComp(self, node):
        self._comp_exp(node)

    def _comp_exp(self, node):
        if not self._is_around_region(node):
            return
        first_target = patchedast.node_region(node.generators[0].target)
        in_element = self.end <= first_target[0]
        for generator in node.generators:
            # The iterable is evaluated before its target is assigned.
            if in_element or patchedast.node_region(generator.iter)[1] <= self.start:
                for name in _get_target_names(generator.target):
                    self.names.add(name)
        self.generic_visit(node)

    def _Lambda(self, node):
        if not self._is_around_region(node):
            return
        # The default values are evaluated outside of the lambda.
        in_body = (
            patchedast.node_region(node)[0] < self.start
            and patchedast.node_region(node.body)[0] < self.end
        )
        if in_body:
            for name in _get_argnames(node.args):
                self.names.add(name)
        self.generic_visit(node)


_SCOPE_NODES = (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _get_named_expr_names(nodes):
    """Yield the names assigned by ``:=`` in the scope of the nodes"""
    for node in nodes:
        if isinstance(node, ast.NamedExpr):
            yield node.target.id
        if not isinstance(node, _SCOPE_NODES):
            yield from _get_named_expr_names(ast.iter_child_nodes(node))


def _get_evaluation_steps(node):
    """Return the children of a node in the order of their evaluation

    The first returned value is a list of tuples: a child and the truth
    value it must have for the evaluation to get to the next child, or
    `None` if any value will do.  The second one is the number of the
    children which are evaluated every time.
    """
    if isinstance(node, ast.BoolOp):
        return [(value, isinstance(node.op, ast.And)) for value in node.values], 1
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        steps = []
        for generator in node.generators:
            steps.append((generator.iter, None))
            steps.extend((condition, True) for condition in generator.ifs)
        elements = (
            [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        )
        return steps + [(element, None) for element in elements], 1
    if isinstance(node, ast.Compare):
        return [(child, None) for child in [node.left, *node.comparators]], 2
    if isinstance(node, ast.Dict):
        pairs = chain.from_iterable(zip(node.keys, node.values))
        children = [child for child in pairs if child is not None]
    else:
        children = list(ast.iter_child_nodes(node))
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        children.sort(key=lambda child: child is not node.value)
    if isinstance(node, (ast.If, ast.IfExp, ast.While)):
        return [(child, child is node.test or None) for child in children], 1
    if isinstance(node, ast.match_case):
        return [(child, child is node.guard or None) for child in children], 1
    if isinstance(node, ast.Assert):
        return [(child, False) for child in children], 1
    certain = 0 if isinstance(node, _SCOPE_NODES) else len(children)
    return [(child, None) for child in children], certain


def _get_evaluated_nodes(node, value=None):
    """Yield the nodes evaluated every time when `node` has the truth value

    A node is yielded when its evaluation ends, i.e. after its children.
    """
    steps, certain = _get_evaluation_steps(node)
    if isinstance(node, ast.BoolOp):
        if value is steps[0][1]:
            certain = len(steps)
        else:
            value = None
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        value = None if value is None else not value
    elif not isinstance(node, ast.NamedExpr):
        value = None
    for child, _ in steps[:certain]:
        yield from _get_evaluated_nodes(child, value)
    yield node


class _NamedExprFinder:
    """Find names assigned by ``:=`` which can be passed to a function

    The arguments are evaluated even if the extracted piece does not
    get to reading them.  So a name can be passed only if it surely has
    a value before the region, or if the region reads it every time.
    """

    def __init__(self, start, end, extracted):
        self.start = start
        self.end = end
        self.read = set()
        assigned = set()
        for node in _get_evaluated_nodes(extracted):
            if isinstance(node, ast.NamedExpr):
                assigned.add(node.target.id)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in assigned:
                    self.read.add(node.id)

    def find_names(self, node):
        """Return the names from the scope and from the lambdas inside of it

        `node` is the node of the scope, patched by `patchedast`.
        """
        scope_names = self._find_read_names(ast.iter_child_nodes(node))
        lambda_names = OrderedSet()
        names = scope_names
        while node is not None and not self._is_in_region(node):
            next_node = None
            for child, value in self._get_steps(node):
                if self._overlaps_region(child):
                    next_node = child
                    break
                for evaluated in _get_evaluated_nodes(child, value):
                    if isinstance(evaluated, ast.NamedExpr):
                        names.add(evaluated.target.id)
            if isinstance(node, ast.Lambda) and next_node is node.body:
                own_names = set(_get_named_expr_names([node.body]))
                scope_names -= own_names
                lambda_names -= own_names
                lambda_names |= self._find_read_names([node.body])
                names = lambda_names
            node = next_node
        return scope_names, lambda_names

    def _find_read_names(self, nodes):
        return OrderedSet(_get_named_expr_names(nodes)).intersection(self.read)

    def _get_steps(self, node):
        if isinstance(node, ast.IfExp) and self._overlaps_region(node.orelse):
            return [(node.test, False), (node.orelse, None)]
        return _get_evaluation_steps(node)[0]

    def _is_in_region(self, node):
        if not hasattr(node, "region"):
            return False
        start, end = patchedast.node_region(node)
        return self.start <= start and end <= self.end

    def _overlaps_region(self, node):
        if not hasattr(node, "region"):
            return any(map(self._overlaps_region, ast.iter_child_nodes(node)))
        start, end = patchedast.node_region(node)
        return start < self.end and self.start < end


class _VariableReadsAndWritesFinder(ast.RopeNodeVisitor):
    def __init__(self):
        self.written = set()
        self.read = set()

    def _Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.written.add(node.id)
        if not isinstance(node.ctx, ast.Store):
            self.read.add(node.id)

    def _FunctionDef(self, node):
        self.written.add(node.name)
        visitor = _VariableReadsAndWritesFinder()
        for child in ast.iter_child_nodes(node):
            visitor.visit(child)
        self.read.update(visitor.read - visitor.written)

    def _Class(self, node):
        self.written.add(node.name)

    @staticmethod
    def find_reads_and_writes(code):
        if code.strip() == "":
            return set(), set()
        node = _parse_text(code)
        visitor = _VariableReadsAndWritesFinder()
        visitor.visit(node)
        return visitor.read, visitor.written

    @staticmethod
    def find_reads_for_one_liners(code):
        if code.strip() == "":
            return set(), set()
        node = _parse_text(code)
        visitor = _VariableReadsAndWritesFinder()
        visitor.visit(node)
        return visitor.read


class _ClassBodyNamesFinder(ast.RopeNodeVisitor):
    """Find the names which code in a class body reads and binds in the class

    Functions, lambdas, comprehensions and nested classes have scopes of
    their own; only the parts evaluated outside of these are visited.
    """

    def __init__(self):
        self.read = OrderedSet()
        self.written = OrderedSet()
        self.maybe_written = OrderedSet()
        self.conditional = False
        self.unmovable = False

    def _bind(self, name):
        if name is not None:
            (self.maybe_written if self.conditional else self.written).add(name)

    def _Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self._bind(node.id)
        else:
            self.read.add(node.id)

    def _AugAssign(self, node):
        if isinstance(node.target, ast.Name):
            self.read.add(node.target.id)
        self.generic_visit(node)

    def _AnnAssign(self, node):
        self.unmovable = True

    def _Delete(self, node):
        self.unmovable = True

    def _alias(self, node):
        self._bind(node.asname or node.name.split(".")[0])

    def _FunctionDef(self, node):
        self._bind(node.name)
        for child in ast.iter_child_nodes(node):
            if child not in node.body:
                self.visit(child)

    def _AsyncFunctionDef(self, node):
        self._FunctionDef(node)

    def _ClassDef(self, node):
        self._FunctionDef(node)

    def _Lambda(self, node):
        self.visit(node.args)

    def _comp_exp(self, node):
        self.visit(node.generators[0].iter)

    _ListComp = _SetComp = _DictComp = _GeneratorExp = _comp_exp

    def _conditional_node(self, node):
        previous, self.conditional = self.conditional, True
        self.generic_visit(node)
        self.conditional = previous

    _If = _For = _AsyncFor = _While = _Try = _TryStar = _Match = _conditional_node

    def _MatchAs(self, node):
        self._bind(node.name)
        self.generic_visit(node)

    _MatchStar = _MatchAs

    def _MatchMapping(self, node):
        self._bind(node.rest)
        self.generic_visit(node)


class _BaseErrorFinder(ast.RopeNodeVisitor):
    @classmethod
    def has_errors(cls, code):
        if code.strip() == "":
            return False
        node = _parse_text(code)
        visitor = cls()
        visitor.visit(node)
        return visitor.error


class _UnmatchedBreakOrContinueFinder(_BaseErrorFinder):
    def __init__(self):
        self.error = False
        self.loop_count = 0

    def _For(self, node):
        self.loop_encountered(node)

    def _While(self, node):
        self.loop_encountered(node)

    def loop_encountered(self, node):
        self.loop_count += 1
        for child in node.body:
            self.visit(child)
        self.loop_count -= 1
        if node.orelse:
            if isinstance(node.orelse, (list, tuple)):
                for node_ in node.orelse:
                    self.visit(node_)
            else:
                self.visit(node.orelse)

    def _Break(self, node):
        self.check_loop()

    def _Continue(self, node):
        self.check_loop()

    def check_loop(self):
        if self.loop_count < 1:
            self.error = True

    def _FunctionDef(self, node):
        pass

    def _ClassDef(self, node):
        pass


class _UnbalancedRegionFinder(_BaseErrorFinder):
    """
    Flag an error if we are including the start of a block without the end.
    We detect this by ensuring there is no AST node that starts inside the
    selected range but ends outside of it.
    """

    def __init__(self, line_start: int, line_end: int):
        self.error = False
        self.line_start = line_start
        self.line_end = line_end

    def generic_visit(self, node: ast.AST):
        if not hasattr(node, "end_lineno"):
            super().generic_visit(node)  # Visit children
            return
        ends_before_range_starts = node.end_lineno < self.line_start
        starts_after_range_ends = node.lineno > self.line_end
        if ends_before_range_starts or starts_after_range_ends:
            return  # Don't visit children
        starts_on_or_after_range_start = node.lineno >= self.line_start
        ends_after_range_ends = node.end_lineno > self.line_end
        if starts_on_or_after_range_start and ends_after_range_ends:
            self.error = True
            return  # Don't visit children
        super().generic_visit(node)  # Visit children


class _GlobalFinder(ast.RopeNodeVisitor):
    def __init__(self):
        self.globals_ = OrderedSet()

    def _Global(self, node):
        self.globals_.add(*node.names)


class _NonlocalFinder(ast.RopeNodeVisitor):
    def __init__(self):
        self.nonlocals_ = OrderedSet()

    def _Nonlocal(self, node):
        self.nonlocals_.add(*node.names)


class _AwaitFinder(ast.RopeNodeVisitor):
    """Look for code that is only allowed directly in an async function"""

    def __init__(self):
        self.found = False

    @classmethod
    def has_await(cls, node):
        visitor = cls()
        visitor.visit(node)
        return visitor.found

    def _Await(self, node):
        self.found = True

    def _AsyncFor(self, node):
        self.found = True

    def _AsyncWith(self, node):
        self.found = True

    def _comprehension(self, node):
        if node.is_async:
            self.found = True
        self.generic_visit(node)

    def _GeneratorExp(self, node):
        # Only the first iterable is evaluated outside of the generator.
        self.visit(node.generators[0].iter)

    def _FunctionDef(self, node):
        # The decorators and the default values are evaluated outside of it.
        for child in ast.iter_child_nodes(node):
            if child not in node.body:
                self.visit(child)

    def _AsyncFunctionDef(self, node):
        self._FunctionDef(node)


def _get_function_kind(scope):
    return scope.pyobject.get_kind()


def _parse_text(body):
    body = sourceutils.fix_indentation(body, 0)
    try:
        node = ast.parse(body)
    except SyntaxError:
        # needed to parse expression containing := operator
        try:
            node = ast.parse("(" + body + ")")
        except SyntaxError:
            node = ast.parse(
                "async def __rope_placeholder__():\n"
                + sourceutils.fix_indentation(body, 4)
            )
            node.body = node.body[0].body
    return node


def _join_lines(code):
    lines = []
    for line in code.splitlines():
        if line.endswith("\\"):
            lines.append(line[:-1].strip())
        else:
            lines.append(line.strip())
    return " ".join(lines)


def _get_single_expression_body(extracted, info):
    extracted = sourceutils.fix_indentation(extracted, 0)
    already_parenthesized = (
        extracted.lstrip()[0] in "({[" and extracted.rstrip()[-1] in ")}]"
    )
    large_multiline = extracted.count("\n") >= 2 and already_parenthesized
    if not large_multiline:
        extracted = _join_lines(extracted)
    multiline_expression = "\n" in extracted
    if (
        info.returning_named_expr
        or info.returning_generator_exp
        or (multiline_expression and not large_multiline)
    ):
        extracted = "(" + extracted + ")"
    return extracted
