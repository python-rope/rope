from __future__ import annotations

import warnings
from typing import Callable, List, Mapping, Optional, Sequence

from rope.base import (
    ast,
    builtins,
    change,
    codeanalyze,
    libutils,
    pynames,
    pyobjects,
    taskhandle,
)
from rope.base.pyobjectsdef import PyModule
from rope.base.resources import File
from rope.refactor import patchedast, similarfinder, sourceutils, wildcards
from rope.refactor.importutils import module_imports

MatchFilter = Callable[[PyModule, similarfinder.Match], bool]
ImportFilter = Callable[[File, List[str]], Sequence[str]]


class Restructure:
    """A class to perform python restructurings

    A restructuring transforms pieces of code matching `pattern` to
    `goal`.  In the `pattern` wildcards can appear.  Wildcards match
    some piece of code based on their kind and arguments that are
    passed to them through `args`.

    `args` is a dictionary of wildcard names to wildcard arguments.
    If the argument is a tuple, the first item of the tuple is
    considered to be the name of the wildcard to use; otherwise the
    "default" wildcard is used.  For getting the list arguments a
    wildcard supports, see the pydoc of the wildcard.  (see
    `rope.refactor.wildcard.DefaultWildcard` for the default
    wildcard.)

    `wildcards` is the list of wildcard types that can appear in
    `pattern`.  See `rope.refactor.wildcards`.  If a wildcard does not
    specify its kind (by using a tuple in args), the wildcard named
    "default" is used.  So there should be a wildcard with "default"
    name in `wildcards`.

    `imports` is the list of imports that changed modules should
    import.  Note that rope handles duplicate imports and does not add
    the import if it already appears.

    Example #1::

      pattern ${pyobject}.get_attribute(${name})
      goal ${pyobject}[${name}]
      args pyobject: instance=rope.base.pyobjects.PyObject

    Example #2::

      pattern ${name} in ${pyobject}.get_attributes()
      goal ${name} in {pyobject}
      args pyobject: instance=rope.base.pyobjects.PyObject

    Example #3::

      pattern ${pycore}.create_module(${project}.root, ${name})
      goal generate.create_module(${project}, ${name})

      imports
       from rope.contrib import generate

      args
       project: type=rope.base.project.Project

    Example #4::

      pattern ${pow}(${param1}, ${param2})
      goal ${param1} ** ${param2}
      args pow: name=mod.pow, exact

    Example #5::

      pattern ${inst}.longtask(${p1}, ${p2})
      goal
       ${inst}.subtask1(${p1})
       ${inst}.subtask2(${p2})
      args
       inst: type=mod.A,unsure

    """

    def __init__(
        self,
        project,
        pattern: str,
        goal: str,
        args: Optional[Mapping[str, object]] = None,
        imports: Optional[Sequence[str]] = None,
        wildcards: Optional[Mapping[str, object]] = None,
        match_filter: Optional[MatchFilter] = None,
        import_filter: Optional[ImportFilter] = None,
    ) -> None:
        """Construct a restructuring

        See class pydoc for more info about the arguments.

        `match_filter`, when given, is called as ``match_filter(pymodule,
        match)`` for every match found in a module; only the matches it
        returns a true value for are restructured.

        `import_filter`, when given, is called as ``import_filter(resource,
        imports)`` before `imports` are added to a changed module; only the
        imports it returns are added.

        """
        self.project = project
        self.pattern = pattern
        self.goal = goal
        self.args = args
        if self.args is None:
            self.args = {}
        self.imports = imports
        if self.imports is None:
            self.imports = []
        self.wildcards = wildcards
        self.match_filter = match_filter
        self.import_filter = import_filter
        self.template = similarfinder.CodeTemplate(self.goal)

    def get_changes(
        self,
        checks=None,
        imports=None,
        resources=None,
        task_handle=taskhandle.DEFAULT_TASK_HANDLE,
    ):
        """Get the changes needed by this restructuring

        `resources` can be a list of `rope.base.resources.File` to
        apply the restructuring on.  If `None`, the restructuring will
        be applied to all python files.

        `checks` argument has been deprecated.  Use the `args` argument
        of the constructor.  The usage of::

          strchecks = {'obj1.type': 'mod.A', 'obj2': 'mod.B',
                       'obj3.object': 'mod.C'}
          checks = restructuring.make_checks(strchecks)

        can be replaced with::

          args = {'obj1': 'type=mod.A', 'obj2': 'name=mod.B',
                  'obj3': 'object=mod.C'}

        where obj1, obj2 and obj3 are wildcard names that appear
        in restructuring pattern.

        The checks are added to the constraints given by `args`, and they
        apply to this call only.

        """
        if checks is not None:
            warnings.warn(
                "The use of checks parameter is deprecated; "
                "use the args parameter of the constructor instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            args = self._add_checks(checks)
        else:
            args = self.args
        if imports is not None:
            warnings.warn(
                "The use of imports parameter is deprecated; "
                "use imports parameter of the constructor, instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            self.imports = imports
        changes = change.ChangeSet(f"Restructuring <{self.pattern}> to <{self.goal}>")
        if resources is not None:
            files = [
                resource
                for resource in resources
                if libutils.is_python_file(self.project, resource)
            ]
        else:
            files = self.project.get_python_files()
        job_set = task_handle.create_jobset("Collecting Changes", len(files))
        for resource in files:
            job_set.started_job(resource.path)
            pymodule = self.project.get_pymodule(resource)
            finder = similarfinder.SimilarFinder(pymodule, wildcards=self.wildcards)
            matches = list(finder.get_matches(self.pattern, args))
            if self.match_filter is not None:
                matches = [
                    match for match in matches if self.match_filter(pymodule, match)
                ]
            computer = self._compute_changes(matches, pymodule)
            result = computer.get_changed()
            if result is not None:
                imported_source = self._add_imports(resource, result, self.imports)
                changes.add_change(change.ChangeContents(resource, imported_source))
            job_set.finished_job()
        return changes

    def _compute_changes(self, matches, pymodule):
        return _ChangeComputer(
            pymodule.source_code,
            pymodule.get_ast(),
            pymodule.lines,
            self.template,
            matches,
        )

    def _add_imports(self, resource, source, imports):
        if self.import_filter is not None:
            imports = list(self.import_filter(resource, list(imports)))
        if not imports:
            return source
        import_infos = self._get_import_infos(resource, imports)
        pymodule = libutils.get_string_module(self.project, source, resource)
        imports = module_imports.ModuleImports(self.project, pymodule)
        for import_info in import_infos:
            imports.add_import(import_info)
        return imports.get_changed_source()

    def _get_import_infos(self, resource, imports):
        pymodule = libutils.get_string_module(
            self.project, "\n".join(imports), resource
        )
        imports = module_imports.ModuleImports(self.project, pymodule)
        return [imports.import_info for imports in imports.imports]

    def make_checks(self, string_checks):
        """Return the `checks` for `get_changes`

        `string_checks` maps a wildcard, or a wildcard and the kind of its
        check, to a dotted name.  Every name is looked up in the project now,
        so that a wrong one is reported here.  This function is here to ease
        writing a UI.

        """
        for key, name in string_checks.items():
            self._split_check(key)
            if wildcards.evaluate_constraint(self.project, name) is None:
                raise similarfinder.BadNameInCheckError(
                    f"Check <{key}> needs a name inside a module, not <{name}>"
                )
        return dict(string_checks)

    def _add_checks(self, checks):
        """Return `args` with every check added to its wildcard's constraints"""
        args = dict(self.args)
        for key, expected in checks.items():
            name, kind = self._split_check(key)
            check = kind, self._get_checked_name(key, kind, expected)
            constraints = args.get(name, "")
            if not isinstance(constraints, (tuple, list)):
                args[name] = self._constrain(constraints, *check)
                continue
            wildcard, constraints = constraints
            if wildcard != "default":
                raise similarfinder.BadNameInCheckError(
                    f"Check <{key}> does not apply to the <{wildcard}> wildcard"
                )
            args[name] = wildcard, self._constrain(constraints, *check)
        return args

    @staticmethod
    def _split_check(key):
        name, dot, kind = key.partition(".")
        if not dot:
            return name, "name"
        if kind not in wildcards.OBJECT_CONSTRAINTS:
            raise similarfinder.BadNameInCheckError(f"Unknown kind of check <{key}>")
        return name, kind

    @staticmethod
    def _get_checked_name(key, kind, expected):
        """Return the dotted name of a check

        A name, unlike an object, means the same in every project of a
        multi-project refactoring and after the project has changed.

        """
        if isinstance(expected, str):
            return expected
        if isinstance(expected, pynames.PyName) and (
            kind != "name" or isinstance(expected, pynames.DefinedName)
        ):
            expected = expected.get_object()
        if isinstance(expected, (builtins.BuiltinClass, builtins.BuiltinFunction)) or (
            isinstance(expected, pyobjects.PyDefinedObject)
            and expected.parent is not None
        ):
            return similarfinder._pydefined_to_str(expected)
        raise similarfinder.BadNameInCheckError(
            f"Check <{key}> needs a dotted name, or an object defined by one"
        )

    def _constrain(self, constraints, kind, name):
        if isinstance(constraints, dict):
            return {**constraints, kind: name}
        if isinstance(constraints, str):
            return ",".join(filter(None, (constraints, f"{kind}={name}")))
        return tuple(self._constrain(choice, kind, name) for choice in constraints)


def replace(code, pattern, goal):
    """used by other refactorings"""
    ast = patchedast.get_patched_ast(code)
    # The change computer looks up the matched nodes in this same tree.
    finder = similarfinder.RawSimilarFinder(code, ast)
    matches = list(finder.get_matches(pattern))
    lines = codeanalyze.SourceLinesAdapter(code)
    template = similarfinder.CodeTemplate(goal)
    computer = _ChangeComputer(code, ast, lines, template, matches)
    result = computer.get_changed()
    if result is None:
        return code
    return result


class _ChangeComputer:
    def __init__(self, code, ast, lines, goal, matches):
        self.source = code
        self.goal = goal
        self.matches = matches
        self.ast = ast
        self.lines = lines
        self.matched_asts = {}
        self._nearest_roots = {}
        if self._is_expression():
            for match in self.matches:
                self.matched_asts[match.ast] = match

    def get_changed(self):
        if self._is_expression():
            result = self._get_node_text(self.ast)
            if result == self.source:
                return None
            return result
        else:
            collector = codeanalyze.ChangeCollector(self.source)
            last_end = -1
            for match in self.matches:
                start, end = match.get_region()
                if start < last_end:
                    if not self._is_expression():
                        continue
                last_end = end
                replacement = self._get_matched_text(match)
                collector.add_change(start, end, replacement)
            return collector.get_changed()

    def _is_expression(self):
        return self.matches and isinstance(
            self.matches[0], similarfinder.ExpressionMatch
        )

    def _get_matched_text(self, match):
        mapping = {}
        for name in self.goal.get_names():
            node = match.get_ast(name)
            if node is None:
                raise similarfinder.BadNameInCheckError("Unknown name <%s>" % name)
            force = self._is_expression() and match.ast == node
            mapping[name] = self._get_node_text(node, force)
        unindented = self.goal.substitute(mapping)
        return self._auto_indent(match.get_region()[0], unindented)

    def _get_node_text(self, node, force=False):
        if not force and node in self.matched_asts:
            return self._get_matched_text(self.matched_asts[node])
        start, end = patchedast.node_region(node)
        main_text = self.source[start:end]
        collector = codeanalyze.ChangeCollector(main_text)
        for node in self._get_nearest_roots(node):
            sub_start, sub_end = patchedast.node_region(node)
            collector.add_change(
                sub_start - start, sub_end - start, self._get_node_text(node)
            )
        result = collector.get_changed()
        if result is None:
            return main_text
        return result

    def _auto_indent(self, offset, text):
        lineno = self.lines.get_line_number(offset)
        indents = sourceutils.get_indents(self.lines, lineno)
        result = []
        for index, line in enumerate(text.splitlines(True)):
            if index != 0 and line.strip():
                result.append(" " * indents)
            result.append(line)
        return "".join(result)

    def _get_nearest_roots(self, node):
        if node not in self._nearest_roots:
            result = []
            for child in ast.iter_child_nodes(node):
                if child in self.matched_asts:
                    result.append(child)
                else:
                    result.extend(self._get_nearest_roots(child))
            self._nearest_roots[node] = result
        return self._nearest_roots[node]
