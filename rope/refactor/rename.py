import warnings
from keyword import iskeyword
from pathlib import Path

from rope.base import (
    ast,
    builtins,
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
from rope.refactor import occurrences


class Rename:
    """A class for performing rename refactoring

    It can rename everything: classes, functions, modules, packages,
    methods, variables and keyword arguments.

    """

    def __init__(self, project, resource, offset=None):
        """If `offset` is None, the `resource` itself will be renamed"""
        self.project = project
        self.resource = resource
        self._declaring = resource
        if offset is not None:
            self.old_name = worder.get_name_at(self.resource, offset)
            this_pymodule = self.project.get_pymodule(self.resource)
            self.old_instance, self.old_pyname = evaluate.eval_location2(
                this_pymodule, offset
            )
            self._resolve_import_name(this_pymodule, offset)
            self._check_external_target(offset)
            if self.old_pyname is None:
                raise exceptions.RefactoringError(
                    "Rename refactoring should be performed"
                    " on resolvable python identifiers."
                )
        else:
            if not resource.is_folder() and resource.name == "__init__.py":
                resource = resource.parent
            self._declaring = resource.parent
            dummy_pymodule = libutils.get_string_module(self.project, "")
            self.old_instance = None
            self.old_pyname = pynames.ImportedModule(dummy_pymodule, resource=resource)
            if resource.is_folder():
                self.old_name = resource.name
            else:
                self.old_name = resource.name[:-3]

    def _resolve_import_name(self, pymodule, offset):
        """Rename the variable that an import writes, not an external object

        A name in an import statement stands for the imported object when the
        variable has other values, too. Only a declaration of the project can
        be renamed.
        """
        name = pymodule.get_source_binding_index().import_name_at(offset)
        if name is None or name.imported is None or self.old_pyname is name.bound:
            return
        if self._is_external(name.imported):
            if name.bound is not None:
                self.old_pyname = name.bound
            elif not self._has_reachable_definition(name.imported):
                self._raise_external_error()
        elif name.package is not None and not name.aliased:
            # The module reads the submodule through the variable, which may
            # hold something else than the package.
            scope = pymodule.get_scope().get_inner_scope_for_offset(offset)
            _, used = evaluate.eval_str2(scope, name.imported.module_name)
            if not occurrences.same_pyname(name.imported, used):
                self.old_pyname = None

    def _check_external_target(self, offset):
        """Refuse an attribute or a ``from`` module that the project only reads

        The project can give another name to a variable, but not to them. A
        rename that starts in the external file itself is deliberate.
        """
        if self.old_pyname is None or not self._is_project_resource(self.resource):
            return
        if self.old_instance is None:
            if not worder.Worder(self.resource.read()).is_from_statement_module(offset):
                return
        else:
            owner = self.old_instance.get_object()
            if isinstance(owner, pyobjects.AbstractModule):
                if not self._is_reachable(owner.get_resource()):
                    self._raise_external_error()
                # The attribute is a variable of a module of the project.
                return
        module, _ = self.old_pyname.get_definition_location()
        if isinstance(self.old_pyname, builtins.BuiltinName) or (
            module is not None and not self._has_reachable_definition(self.old_pyname)
        ):
            self._raise_external_error()

    def _raise_external_error(self):
        raise exceptions.RefactoringError(
            f"Cannot rename <{self.old_name}>: it is outside the project or"
            " cannot be found."
        )

    def _names_external_object(self, occurrence):
        """Tell whether only the external object has this name, not a variable"""
        primary, pyname = occurrence.get_primary_and_pyname() or (None, None)
        if occurrence.tools.word_finder.is_from_statement_module(occurrence.offset):
            return pyname is None or not self._has_reachable_definition(pyname)
        owner = None if primary is None else primary.get_object()
        return isinstance(owner, pyobjects.AbstractModule) and not self._is_reachable(
            owner.get_resource()
        )

    def _is_external(self, pyname):
        module, _ = pyname.get_definition_location()
        return module is None or not self._is_project_resource(module.get_resource())

    def _is_project_resource(self, resource):
        return (
            resource is not None
            and resource.project == self.project
            and not self.project.is_ignored(resource)
        )

    def _has_reachable_definition(self, pyname):
        module, _ = pyname.get_definition_location()
        return module is not None and self._is_reachable(module.get_resource())

    def _is_reachable(self, resource):
        """Tell whether a rename can change `resource`, here or in another project

        A cross-project refactoring finds the other projects through the
        ``python_path`` preference, and each project renames its own files.
        """
        if resource is None or self._is_project_resource(resource):
            return resource is not None
        path = Path(resource.real_path).resolve()
        return any(
            path.is_relative_to(Path(folder).resolve())
            for folder in self.project.prefs.get("python_path", [])
        )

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
        resources = list(resources)
        self.validate_changes(new_name)
        occurrences.check_opaque_references(
            self.project, self.old_pyname, resources, name=self.old_name
        )
        from rope.base import externaldata

        defining, _ = self.old_pyname.get_definition_location()
        if defining is not None:
            externaldata.check_rename(
                defining, self.old_name, self.old_pyname, self.old_instance
            )
        mentioning = [
            file_
            for file_ in resources
            if occurrences.may_mention(file_.read(), self.old_name)
        ]
        for file_ in mentioning:
            externaldata.check_rename(
                self.project.get_pymodule(file_),
                self.old_name,
                self.old_pyname,
                self.old_instance,
            )
        changes = ChangeSet(f"Renaming <{self.old_name}> to <{new_name}>")
        finder = occurrences.create_finder(
            self.project,
            self.old_name,
            self.old_pyname,
            unsure=unsure,
            docs=docs,
            instance=self.old_instance,
            in_hierarchy=in_hierarchy and self.is_method(),
            exports=True,
        )
        if self._is_project_resource(self.resource) and self._is_external(
            self.old_pyname
        ):
            # A variable of the project holds an external object.
            finder.filters.insert(
                0,
                lambda occurrence: (
                    False if self._names_external_object(occurrence) else None
                ),
            )
        job_set = task_handle.create_jobset("Collecting Changes", len(mentioning))
        for file_ in mentioning:
            job_set.started_job(file_.path)
            new_content = rename_in_module(
                finder,
                new_name,
                resource=file_,
                preserve_imports=self._get_preserved_imports(file_),
            )
            if new_content is not None:
                changes.add_change(ChangeContents(file_, new_content))
            job_set.finished_job()
        if self._is_renaming_a_module():
            resource = self.old_pyname.get_object().get_resource()
            if resource is not None and self._is_allowed_to_move(
                resources, resource, all_project_resources
            ):
                self._rename_module(resource, new_name, changes)
        return changes

    def _get_preserved_imports(self, resource):
        """Find imported names whose definitions are outside the project."""
        pymodule = self.project.get_pymodule(resource)
        lines = codeanalyze.ASTLinesAdapter(pymodule.source_code)
        for node in ast.walk(pymodule.get_ast()):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.partition(".")[0] == self.old_name and (
                        self._keeps_its_name(pymodule)
                    ):
                        start, _ = lines[alias]
                        yield start
                continue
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
                imported_resource == self._declaring
                or self._is_project_resource(imported_resource)
            ):
                # The rename starts at the declaration this import names (for a
                # module, its package), so the import follows it even when that
                # declaration is external.
                continue
            for alias in names:
                start, _ = lines[alias]
                yield start

    def _keeps_its_name(self, pymodule):
        """Tell whether `import <old name>` reads a module that stays as it is"""
        module = pynames.ImportedModule(pymodule, self.old_name).get_object()
        resource = (
            module.get_resource()
            if isinstance(module, pyobjects.AbstractModule)
            else None
        )
        # The rename may start at the external module itself.
        return not self._is_reachable(resource) and (
            resource is None or resource.parent != self._declaring
        )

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
        # A variable that holds a module is not the module.
        return not isinstance(
            self.old_pyname, (pynames.AssignedName, pynames.ParameterName)
        ) and isinstance(self.old_pyname.get_object(), pyobjects.AbstractModule)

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
        scope = getattr(self.old_pyname, "binding_scope", None)
        if scope is None or scope.get_kind() not in {
            "Lambda",
            "Comprehension",
            "TypeParameters",
        }:
            scope = self.pymodule.get_scope().get_structural_scope_for_offset(
                self.offset
            )
        return scope.get_region()

    def get_changes(self, new_name, only_calls=False, reads=True, writes=True):
        changes = ChangeSet(f"Changing <{self.old_name}> occurrences to <{new_name}>")
        scope_start, scope_end = self._get_scope_offset()
        occurrences.check_opaque_references(
            self.project,
            self.old_pyname,
            [self.resource],
            (scope_start, scope_end),
            name=self.old_name,
        )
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
):
    """Returns the changed source or `None` if there is no changes

    `preserve_imports` holds the offsets of the imported names whose
    declarations keep the old name.
    """
    if resource is not None:
        source_code = resource.read()
    else:
        source_code = pymodule.source_code
    change_collector = codeanalyze.ChangeCollector(source_code)
    preserved_imports = None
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
        if region is None or region[0] <= start < region[1]:
            name = occurrence.get_import_name()
            if name is None or (replace_primary and name.pyname is name.bound):
                change_collector.add_change(start, end, new_name)
                continue
            if preserved_imports is None:
                preserved_imports = frozenset(preserve_imports or ())
            for change in _rename_import_name(
                name,
                (start, end),
                source_code[start:end],
                new_name,
                occurrences_finder,
                start in preserved_imports,
            ):
                change_collector.add_change(*change)
    return change_collector.get_changed()


def _rename_import_name(name, region, old_name, new_name, finder, preserved):
    """Yield the changes that rename one name of an import statement

    The name stands for the imported object and for the variable that the
    import writes. When only one of them gets the new name, an ``as`` clause
    keeps the two apart.
    """
    imported = name.imported is not None and finder.refers_to(name.imported)
    bound = name.binds and finder.refers_to(name.bound)
    if not imported and not bound:
        # The caller accepted an occurrence whose target is not certain.
        imported, bound = name.imported is not None, name.binds
    if preserved:
        imported = False
    provider = new_name if imported else old_name
    variable = new_name if bound else old_name
    if name.imported is None:
        yield (*region, variable)
    elif not name.binds or provider == variable:
        yield (*region, provider)
    elif name.dotted:
        # ``import a.b as c`` binds the submodule, so the package needs a
        # clause of its own.
        end = name.region[1]
        yield (*region, provider)
        yield end, end, f", {provider} as {variable}"
    else:
        yield (*region, f"{provider} as {variable}")


def _is_local(pyname):
    binding_scope = getattr(pyname, "binding_scope", None)
    if binding_scope is not None:
        return not isinstance(
            pyname, pynames.ParameterName
        ) and binding_scope.get_kind() in (
            "Function",
            "Lambda",
            "Comprehension",
            "TypeParameters",
        )
    if not isinstance(pyname, pynames.AssignedName):
        return False
    module, lineno = pyname.get_definition_location()
    if lineno is None:
        return False
    scope = module.get_scope().get_inner_scope_for_line(lineno)
    return scope.get_kind() == "Function" and pyname in scope.get_names().values()
