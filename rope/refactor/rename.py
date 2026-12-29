import os
import sysconfig
import warnings
from keyword import iskeyword

from rope.base import (
    ast,
    codeanalyze,
    evaluate,
    exceptions,
    libutils,
    pynames,
    pyobjects,
    taskhandle,
    worder,
)
from rope.base.change import ChangeContents, ChangeSet, MoveResource
from rope.refactor import occurrences, sourceutils


class Rename:
    """A class for performing rename refactoring

    It can rename everything: classes, functions, modules, packages,
    methods, variables and keyword arguments.

    """

    def __init__(self, project, resource, offset=None):
        """If `offset` is None, the `resource` itself will be renamed"""
        self.project = project
        self.resource = resource
        if offset is not None:
            self.old_name = worder.get_name_at(self.resource, offset)
            this_pymodule = self.project.get_pymodule(self.resource)
            self.old_instance, self.old_pyname = evaluate.eval_location2(
                this_pymodule, offset
            )
            if self.old_pyname is None:
                raise exceptions.RefactoringError(
                    "Rename refactoring should be performed"
                    " on resolvable python identifiers."
                )
        else:
            if not resource.is_folder() and resource.name == "__init__.py":
                resource = resource.parent
            dummy_pymodule = libutils.get_string_module(self.project, "")
            self.old_instance = None
            self.old_pyname = pynames.ImportedModule(dummy_pymodule, resource=resource)
            if resource.is_folder():
                self.old_name = resource.name
            else:
                self.old_name = resource.name[:-3]

    def get_old_name(self):
        return self.old_name

    def get_changes(
        self,
        new_name,
        in_file=None,
        in_hierarchy=False,
        unsure=None,
        docs=False,
        resources=None,
        task_handle=taskhandle.DEFAULT_TASK_HANDLE,
    ):
        """Get the changes needed for this refactoring

        Parameters:

        - `in_hierarchy`: when renaming a method this keyword forces
          to rename all matching methods in the hierarchy
        - `docs`: when `True` rename refactoring will rename
          occurrences in comments and strings where the name is
          visible.  Setting it will make renames faster, too.
        - `unsure`: decides what to do about unsure occurrences.
          If `None`, they are ignored.  Otherwise `unsure` is
          called with an instance of `occurrence.Occurrence` as
          parameter.  If it returns `True`, the occurrence is
          considered to be a match.
        - `resources` can be a list of `rope.base.resources.File` to
          apply this refactoring on.  If `None`, the restructuring
          will be applied to all python files.
        - `in_file`: this argument has been deprecated; use
          `resources` instead.

        """
        if unsure in (True, False):
            warnings.warn(
                "unsure parameter should be a function that returns " "True or False",
                DeprecationWarning,
                stacklevel=2,
            )

            def unsure_func(value=unsure):
                return value

            unsure = unsure_func
        if in_file is not None:
            warnings.warn(
                "`in_file` argument has been deprecated; use `resources` " "instead. ",
                DeprecationWarning,
                stacklevel=2,
            )
            if in_file:
                resources = [self.resource]
        if _is_local(self.old_pyname):
            resources = [self.resource]
        all_project_resources = resources is None
        if resources is None:
            resources = self.project.get_python_files()
        self.validate_changes(new_name)
        changes = ChangeSet(f"Renaming <{self.old_name}> to <{new_name}>")
        finder = occurrences.create_finder(
            self.project,
            self.old_name,
            self.old_pyname,
            unsure=unsure,
            docs=docs,
            instance=self.old_instance,
            in_hierarchy=in_hierarchy and self.is_method(),
        )
        job_set = task_handle.create_jobset("Collecting Changes", len(resources))
        for file_ in resources:
            job_set.started_job(file_.path)
            new_content = rename_in_module(
                finder,
                new_name,
                resource=file_,
                preserve_imports=self._get_preserved_imports(file_),
                extra_ranges=() if docs else self._export_ranges(file_),
                rename_newtype_strings=True,
            )
            if new_content is not None:
                changes.add_change(ChangeContents(file_, new_content))
            job_set.finished_job()
        if self._is_renaming_a_module():
            resource = self.old_pyname.get_object().get_resource()
            if self._is_allowed_to_move(resources, resource, all_project_resources):
                self._rename_module(resource, new_name, changes)
        return changes

    def _export_ranges(self, resource):
        """Find literal __all__ entries bound to the name being renamed."""
        module = self.project.get_pymodule(resource)
        source = module.source_code
        if "__all__" not in source or self.old_name not in source:
            return
        names = module.get_attributes()
        exports = names.get("__all__")
        if not isinstance(exports, pynames.AssignedName):
            return
        if not occurrences.same_pyname(self.old_pyname, names.get(self.old_name)):
            return

        positions = codeanalyze.ASTLinesAdapter(source)
        for assignment in exports.assignments:
            value = assignment.ast_node
            if assignment.levels or not isinstance(value, (ast.List, ast.Tuple)):
                continue
            for item in value.elts:
                if not isinstance(item, ast.Constant) or item.value != self.old_name:
                    continue
                start, end = positions[item]
                literal = source[start:end].rstrip("\"'")
                if literal.endswith(self.old_name):
                    stop = start + len(literal)
                    yield stop - len(self.old_name), stop

    def _get_preserved_imports(self, resource):
        """Find imported names whose definitions are outside the project.

        This is a generator on purpose; see `rename_in_module()`.
        """
        pymodule = self.project.get_pymodule(resource)
        lines = codeanalyze.ASTLinesAdapter(pymodule.source_code)
        for node in ast.walk(pymodule.get_ast()):
            if not isinstance(node, ast.ImportFrom):
                continue
            names = [alias for alias in node.names if alias.name == self.old_name]
            if not names:
                continue
            imported_module = pynames.ImportedModule(
                pymodule, node.module or "", level=node.level
            ).get_object()
            imported_resource = (
                imported_module.get_resource()
                if isinstance(imported_module, pyobjects.AbstractModule)
                else None
            )
            if imported_resource is not None and (
                imported_resource.project == self.project
                and not self.project.is_ignored(imported_resource)
            ):
                continue
            for alias in names:
                start, _ = lines[alias]
                yield start, alias.asname is None

    def validate_changes(
        self,
        new_name: str,
        **_unused,
    ):
        if iskeyword(new_name):
            raise exceptions.RefactoringError(
                f"Invalid refactoring target name. '{new_name}' is a Python keyword."
            )

    def _is_allowed_to_move(self, resources, resource, all_project_resources=False):
        if resource.is_folder():
            try:
                return resource.get_child("__init__.py") in resources
            except exceptions.ResourceNotFoundError:
                if all_project_resources:
                    return True
                package_files = [
                    file
                    for file in self.project.get_python_files()
                    if resource.contains(file)
                ]
                return bool(package_files) and all(
                    file in resources for file in package_files
                )
        else:
            return resource in resources

    def _is_renaming_a_module(self):
        return isinstance(self.old_pyname.get_object(), pyobjects.AbstractModule)

    def is_method(self):
        pyname = self.old_pyname
        return (
            isinstance(pyname, pynames.DefinedName)
            and isinstance(pyname.get_object(), pyobjects.PyFunction)
            and isinstance(pyname.get_object().parent, pyobjects.PyClass)
        )

    def _rename_module(self, resource, new_name, changes):
        if not resource.is_folder():
            new_name = new_name + ".py"
        parent_path = resource.parent.path
        if parent_path == "":
            new_location = new_name
        else:
            new_location = parent_path + "/" + new_name
        changes.add_change(MoveResource(resource, new_location))


class ChangeOccurrences:
    """A class for changing the occurrences of a name in a scope

    This class replaces the occurrences of a name.  Note that it only
    changes the scope containing the offset passed to the constructor.
    What's more it does not have any side-effects.  That is for
    example changing occurrences of a module does not rename the
    module; it merely replaces the occurrences of that module in a
    scope with the given expression.  This class is useful for
    performing many custom refactorings.

    """

    def __init__(self, project, resource, offset):
        self.project = project
        self.resource = resource
        self.offset = offset
        self.old_name = worder.get_name_at(resource, offset)
        self.pymodule = project.get_pymodule(self.resource)
        self.old_pyname = evaluate.eval_location(self.pymodule, offset)

    def get_old_name(self):
        word_finder = worder.Worder(self.resource.read())
        return word_finder.get_primary_at(self.offset)

    def _get_scope_offset(self):
        scope = self.pymodule.get_scope().get_inner_scope_for_offset(self.offset)
        return scope.get_region()

    def get_changes(self, new_name, only_calls=False, reads=True, writes=True):
        changes = ChangeSet(f"Changing <{self.old_name}> occurrences to <{new_name}>")
        scope_start, scope_end = self._get_scope_offset()
        finder = occurrences.create_finder(
            self.project,
            self.old_name,
            self.old_pyname,
            imports=False,
            only_calls=only_calls,
        )
        new_contents = rename_in_module(
            finder,
            new_name,
            pymodule=self.pymodule,
            replace_primary=True,
            region=(scope_start, scope_end),
            reads=reads,
            writes=writes,
        )
        if new_contents is not None:
            changes.add_change(ChangeContents(self.resource, new_contents))
        return changes


def rename_in_module(
    occurrences_finder,
    new_name,
    resource=None,
    pymodule=None,
    replace_primary=False,
    region=None,
    reads=True,
    writes=True,
    preserve_imports=None,
    is_expression=False,
    extra_ranges=(),
    rename_newtype_strings=False,
):
    """Returns the changed source or `None` if there is no changes

    If `is_expression` is true, `new_name` is the source of an
    expression.  It's put in parentheses where the surrounding code would
    otherwise regroup it.

    If `rename_newtype_strings` is true, renaming the target of an
    assignment such as ``MyType = typing.NewType("MyType", int)`` also
    renames the string passed to ``typing.NewType``.

    `preserve_imports` is an optional iterable of ``(offset, unaliased)``
    pairs, one for each name in a ``from`` import whose module is outside
    the project: `offset` is where the imported name starts and
    `unaliased` tells whether it has no ``as`` alias yet.  Those names
    are kept, and ``as <new_name>`` is added when there is no alias.

    It is consumed only when an occurrence inside an import statement is
    about to be renamed.  `Rename.get_changes()` passes a generator, so
    the imports of a module are resolved (which calls
    ``project.get_pymodule()``) only for modules that import the renamed
    name.  Keep it lazy: building a list or dict up front would parse
    every module in the project on each rename.

    `extra_ranges` is an optional iterable of ``(start, end)`` offsets
    that are replaced with `new_name` in addition to the occurrences.
    `Rename.get_changes()` passes the names in ``__all__``: they are
    strings, so `occurrences_finder` does not find them.  A range must
    not overlap an occurrence.
    """
    if resource is not None:
        source_code = resource.read()
    else:
        source_code = pymodule.source_code
    change_collector = codeanalyze.ChangeCollector(source_code)
    for start, end in extra_ranges:
        change_collector.add_change(start, end, new_name)
    preserved_imports = None
    newtype_strings = []
    for occurrence in occurrences_finder.find_occurrences(resource, pymodule):
        if replace_primary and occurrence.is_a_fixed_primary():
            continue
        if replace_primary:
            start, end = occurrence.get_primary_range()
        else:
            start, end = occurrence.get_word_range()
        if (not reads and not occurrence.is_written()) or (
            not writes and occurrence.is_written()
        ):
            continue
        if any(first <= start < last for first, last in newtype_strings):
            # already renamed together with its ``NewType`` assignment
            continue
        if region is None or region[0] <= start < region[1]:
            replacement = new_name
            if preserve_imports is not None and occurrence.is_in_import_statement():
                if preserved_imports is None:
                    preserved_imports = dict(preserve_imports)
                if start in preserved_imports:
                    if not preserved_imports[start]:
                        continue
                    if source_code[start:end] != new_name:
                        replacement = source_code[start:end] + " as " + new_name
            elif is_expression:
                replacement = sourceutils.group_expression(
                    source_code, start, end, new_name
                )
            change_collector.add_change(start, end, replacement)
            if (
                rename_newtype_strings
                and occurrence.is_written()
                and not occurrence.is_in_import_statement()
            ):
                string_range = _get_newtype_string_range(occurrence, start, end)
                if string_range is not None:
                    newtype_strings.append(string_range)
                    quote = source_code[string_range[0]]
                    change_collector.add_change(
                        string_range[0],
                        string_range[1],
                        quote + new_name + quote,
                    )
    return change_collector.get_changed()


def _get_newtype_string_range(occurrence, start, end):
    """Return the range of the name string of a ``typing.NewType`` call

    `start` and `end` delimit the assigned name in
    ``Name = typing.NewType("Name", ...)``.  The range is returned only if
    the callee really resolves to ``typing.NewType`` and the string is
    exactly the assigned name in a plain quoted literal.
    """
    pymodule = occurrence.tools.pymodule
    source_code = pymodule.source_code
    old_name = source_code[start:end]
    lines = pymodule.lines
    for node in ast.walk(pymodule.get_ast()):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id != old_name:
            continue
        if _node_offset(lines, target.lineno, target.col_offset) != start:
            continue
        call = node.value
        if not (
            isinstance(call, ast.Call)
            and len(call.args) == 2
            and not call.keywords
            and isinstance(call.args[0], ast.Constant)
            and call.args[0].value == old_name
        ):
            return None
        scope = pymodule.get_scope().get_inner_scope_for_line(call.lineno)
        pyname = evaluate.eval_node(scope, call.func)
        pyobject = pyname.get_object() if pyname is not None else None
        if not _is_stdlib_newtype(pyobject):
            return None
        string = call.args[0]
        if string.end_lineno != string.lineno:
            return None
        first = _node_offset(lines, string.lineno, string.col_offset)
        last = _node_offset(lines, string.end_lineno, string.end_col_offset)
        if source_code[first:last] not in (f"'{old_name}'", f'"{old_name}"'):
            return None
        return first, last
    return None


def _is_stdlib_newtype(pyobject):
    """Whether `pyobject` is ``NewType`` defined in the standard library

    The module is identified by its file, not by its name, so that a
    ``typing`` module of the analyzed project (or any other module that
    shadows it) is not mistaken for the standard library one.  Anything
    that cannot be positively identified is rejected.
    """
    if not (
        isinstance(pyobject, pyobjects.PyDefinedObject)
        and pyobject.get_name() == "NewType"
    ):
        return False
    resource = pyobject.get_module().get_resource()
    if resource is None:
        return False
    stdlib_typing = os.path.join(sysconfig.get_path("stdlib"), "typing.py")
    try:
        return os.path.samefile(resource.real_path, stdlib_typing)
    except OSError:
        return False


def _node_offset(lines, lineno, col_offset):
    # ``col_offset`` counts UTF-8 bytes, rope offsets count characters
    line = lines.get_line(lineno)
    prefix = line.encode("utf-8")[:col_offset].decode("utf-8")
    return lines.get_line_start(lineno) + len(prefix)


def _is_local(pyname):
    if not isinstance(pyname, pynames.AssignedName):
        return False
    module, lineno = pyname.get_definition_location()
    if lineno is None:
        return False
    scope = module.get_scope().get_inner_scope_for_line(lineno)
    return scope.get_kind() == "Function" and pyname in scope.get_names().values()
