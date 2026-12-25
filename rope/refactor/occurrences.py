"""Find occurrences of a name in a project.

This module consists of a `Finder` that finds all occurrences of a name
in a project. The `Finder.find_occurrences()` method is a generator that
yields `Occurrence` instances for each occurrence of the name. To create
a `Finder` object, use the `create_finder()` function:

    finder = occurrences.create_finder(project, 'foo', pyname)
    for occurrence in finder.find_occurrences():
        pass

It's possible to filter the occurrences. They can be specified when
calling the `create_finder()` function.

  * `only_calls`: If True, return only those instances where the name is
    a function that's being called.

  * `imports`: If False, don't return instances that are in import
    statements.

  * `unsure`: If a predicate function, return instances where we don't
    know what the name references. It also filters based on the
    predicate function.

  * `docs`: If True, it will search for occurrences in regions normally
    ignored. E.g., strings and comments.

  * `in_hierarchy`: If True, it will find occurrences if the name is in
    the class's hierarchy.

  * `instance`: Used only when you want implicit interfaces to be
    considered.

  * `keywords`: If False, don't return instances that are the names of keyword
    arguments
"""

import contextlib
import functools
import re
from typing import Iterator

from rope.base import (
    ast,
    codeanalyze,
    evaluate,
    exceptions,
    pynames,
    pyobjects,
    pyobjectsdef,
    simplify,
    utils,
    worder,
)

# Only these escapes can spell or join the characters of an identifier inside
# a string literal, so only they can hide a name from a plain text search.
_SPELLING_ESCAPE = re.compile(
    r"\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|N\{[^}]+\}|[0-7]{1,3}|\r?\n)"
)


def _decode_escape(match):
    escape = match.group().replace("\r", "")
    try:
        return escape.encode("ascii").decode("unicode_escape")
    except UnicodeError:
        return match.group()


# Everything Python allows between two adjacent string literals.
_LITERAL_GAP = re.compile(r"(?:\s|\\\r?\n|#[^\n]*\n)*")


def _decode_escapes(text):
    return _SPELLING_ESCAPE.sub(_decode_escape, text) if "\\" in text else text


def _joined_literals(source):
    """Yield the content of each run of adjacent literals, as Python joins it"""
    run, end = [], 0
    for start, stop, groups in simplify.ignored_regions(source):
        if source[start] == "#":
            continue
        if run and not _LITERAL_GAP.fullmatch(source, end, start):
            yield "".join(run)
            run = []
        literal = source[start + len(groups["prefix"]) : stop]
        quotes = 3 if literal[:3] in ('"""', "'''") and len(literal) > 5 else 1
        run.append(_decode_escapes(literal[quotes:-quotes]))
        end = stop
    yield "".join(run)


@functools.lru_cache(maxsize=64)
def _split_start(name):
    """Match the first characters of `name` cut by the end of a literal"""
    cut = ""
    for character in reversed(name[1:-1]):
        cut = f"(?:{re.escape(character)}{cut})?"
    return re.compile(f"{re.escape(name[0])}{cut}['\"]")


def may_mention(source, name):
    """Tell whether `source` can hold an occurrence of `name`

    The text decides before the module is parsed: a source that spells the
    name neither plainly, nor through string escapes, nor across adjacent
    string literals has no occurrence.
    """
    if name in source:
        return True
    text = _decode_escapes(source)
    return name in text or (
        _split_start(name).search(text) is not None
        and any(name in literal for literal in _joined_literals(source))
    )


class Finder:
    """For finding occurrences of a name

    The constructor takes a `filters` argument.  It should be a list
    of functions that take a single argument.  For each possible
    occurrence, these functions are called in order with the an
    instance of `Occurrence`:

      * If it returns `None` other filters are tried.
      * If it returns `True`, the occurrence will be a match.
      * If it returns `False`, the occurrence will be skipped.
      * If all of the filters return `None`, it is skipped also.

    """

    def __init__(
        self, project, name, filters=None, docs=False, pynames=(), exports=False
    ):
        if filters is None:
            filters = [lambda o: True]
        self.project = project
        self.name = name
        self.docs = docs
        self.exports = exports
        self.filters = filters
        self.pynames = pynames
        self._textual_finder = _TextualFinder(name, docs=docs)

    def refers_to(self, pyname):
        """Tell whether `pyname` is one that this finder looks for"""
        return any(same_pyname(expected, pyname) for expected in self.pynames)

    def find_occurrences(self, resource=None, pymodule=None):
        """Generate `Occurrence` instances"""
        source = resource.read() if pymodule is None else pymodule.source_code
        if not may_mention(source, self.name):
            return
        tools = _OccurrenceToolsCreator(
            self.project, resource=resource, pymodule=pymodule, docs=self.docs
        )
        index = tools.pymodule.get_source_binding_index()
        exported = {
            reference[0]: reference
            for reference in (
                index.exported_name_references(self.name) if self.exports else ()
            )
        }
        quoted = {
            reference[0]: reference
            for reference in index.quoted_annotation_references(self.name)
        } | exported
        offsets = set(self._textual_finder.find_offsets(tools.pymodule)) | quoted.keys()
        for offset in sorted(offsets):
            occurrence = Occurrence(
                tools, offset, quoted.get(offset), offset in exported
            )
            for filter in self.filters:
                result = filter(occurrence)
                if result is None:
                    continue
                if result:
                    yield occurrence
                break


def create_finder(
    project,
    name,
    pyname,
    only_calls=False,
    imports=True,
    unsure=None,
    docs=False,
    instance=None,
    in_hierarchy=False,
    keywords=True,
    exports=False,
):
    """A factory for `Finder`

    Based on the arguments it creates a list of filters.  `instance`
    argument is needed only when you want implicit interfaces to be
    considered.  `exports` also finds the entries of ``__all__``, which
    only a refactoring that writes another name there can use.

    """
    pynames_ = {pyname}
    filters = []
    if only_calls:
        filters.append(CallsFilter())
    if not imports:
        filters.append(NoImportsFilter())
    if not keywords:
        filters.append(NoKeywordsFilter())
    from rope.base.sourcebindings import SourceValueName

    while isinstance(instance, SourceValueName):
        instance = instance.source_pyname
    if isinstance(instance, pynames.ParameterName):
        for pyobject in instance.get_objects():
            try:
                pynames_.add(pyobject[name])
            except exceptions.AttributeNotFoundError:
                pass
    for pyname in pynames_:
        filters.append(PyNameFilter(pyname))
        if in_hierarchy:
            filters.append(InHierarchyFilter(pyname))
    if unsure:
        filters.append(UnsureFilter(unsure))
    return Finder(
        project,
        name,
        filters=filters,
        docs=docs,
        pynames=pynames_,
        exports=exports,
    )


class Occurrence:
    def __init__(self, tools, offset, quoted=None, exported=False):
        self.tools = tools
        self.offset = offset
        self.resource = tools.resource
        self.quoted = quoted
        self.exported = exported

    @utils.saveit
    def get_word_range(self):
        if self.quoted is not None:
            return self.quoted[:2]
        return self.tools.word_finder.get_word_range(self.offset)

    @utils.saveit
    def get_primary_range(self):
        if self.quoted is not None:
            return self.quoted[2:4]
        return self.tools.word_finder.get_primary_range(self.offset)

    def get_primary_text(self):
        if self.quoted is not None:
            return self.quoted[5]
        start, end = self.get_primary_range()
        return self.tools.source_code[start:end]

    @utils.saveit
    def get_pyname(self):
        if self.quoted is not None:
            return self.get_primary_and_pyname()[1]
        with contextlib.suppress(exceptions.BadIdentifierError):
            return self.tools.name_finder.get_pyname_at(self.offset)

    @utils.saveit
    def get_primary_and_pyname(self):
        if self.quoted is not None:
            primary, pyname = evaluate.eval_str2(
                self.quoted[4].environment, self.quoted[5]
            )
            if self.exported and self.quoted[5] not in self.tools.pymodule:
                # A builtin of that name is no attribute of the module.
                pyname = self._get_submodule(self.quoted[5])
            return primary, pyname
        with contextlib.suppress(exceptions.BadIdentifierError):
            return self.tools.name_finder.get_primary_and_pyname_at(self.offset)

    def _get_submodule(self, name):
        """Return the submodule that the package exports without a binding"""
        pymodule = self.tools.pymodule
        resource = pymodule.get_resource()
        if resource is None or resource.name != "__init__.py":
            return None
        if "__getattr__" in pymodule:
            # The package itself decides which object the name gives.
            return None
        package = pymodule.pycore.project.get_pymodule(resource.parent)
        with contextlib.suppress(exceptions.AttributeNotFoundError):
            return package.get_attribute(name)

    @utils.saveit
    def get_import_name(self):
        """Return the `SourceImportName` at this occurrence, or None"""
        if self.quoted is not None:
            return None
        index = self.tools.pymodule.get_source_binding_index()
        return index.import_name_at(self.offset)

    @utils.saveit
    def is_in_import_statement(self):
        return any(
            start <= self.offset < end
            for layout in self.tools.pymodule.get_source_binding_index().import_layouts()
            for start, end in (layout.region,)
        )

    def is_called(self):
        if self.quoted is not None:
            return False
        return self.tools.word_finder.is_a_function_being_called(self.offset)

    def is_defined(self):
        if self.quoted is not None:
            return False
        return self.tools.word_finder.is_a_class_or_function_name_in_header(self.offset)

    def is_a_fixed_primary(self):
        if self.quoted is not None:
            return False
        return self.tools.word_finder.is_a_class_or_function_name_in_header(
            self.offset
        ) or self.tools.word_finder.is_a_name_after_from_import(self.offset)

    def is_written(self):
        if self.quoted is not None:
            return False
        return self.tools.word_finder.is_assigned_here(self.offset)

    def is_unsure(self):
        return unsure_pyname(self.get_pyname())

    def is_function_keyword_parameter(self):
        if self.quoted is not None:
            return False
        return self.tools.word_finder.is_function_keyword_parameter(self.offset)

    @property
    @utils.saveit
    def lineno(self):
        offset = self.get_word_range()[0]
        return self.tools.pymodule.lines.get_line_number(offset)


def same_pyname(expected, pyname):
    """Check whether `expected` and `pyname` are the same"""
    if expected is None or pyname is None:
        return False
    expected = getattr(expected, "source_pyname", expected)
    pyname = getattr(pyname, "source_pyname", pyname)
    if expected == pyname:
        return True
    if not isinstance(
        expected,
        (pynames.ImportedModule, pynames.ImportedName),
    ) and not isinstance(
        pyname,
        (pynames.ImportedModule, pynames.ImportedName),
    ):
        return False
    return (
        expected.get_definition_location() == pyname.get_definition_location()
        and expected.get_object() == pyname.get_object()
    )


def unsure_pyname(pyname, unbound=True):
    """Return `True` if we don't know what this name references"""
    if pyname is None:
        return True
    if not getattr(pyname, "is_refactoring_identity_safe", True):
        return True
    if unbound and not isinstance(pyname, pynames.UnboundName):
        return False
    if pyname.get_object() == pyobjects.get_unknown():
        return True


def check_opaque_references(project, pyname, resources, region=None, name=None):
    if not getattr(pyname, "is_refactoring_identity_safe", True):
        raise exceptions.RefactoringError(
            "Cannot refactor a name with an unresolved source binding."
        )
    for resource in resources:
        # Opaque references are Name nodes in annotation contexts; a module
        # whose source never spells the name cannot hold one, and building
        # its full source-binding index just to prove that is wasted work.
        if name is not None:
            source = resource.read()
            if name not in source or not re.search(rf"\b{re.escape(name)}\b", source):
                continue
        module = project.get_pymodule(resource)
        index = module.get_source_binding_index()
        for reference in index.opaque_references():
            if region is not None:
                start, _ = codeanalyze.ASTLinesAdapter(module.source_code)[
                    reference.node
                ]
                if not region[0] <= start < region[1]:
                    continue
            if reference.may_reference(pyname):
                raise exceptions.RefactoringError(
                    "Cannot refactor a name possibly referenced in an unresolved annotation binding."
                )


class PyNameFilter:
    """For finding occurrences of a name."""

    def __init__(self, pyname):
        self.pyname = pyname

    def __call__(self, occurrence):
        pyname = occurrence.get_pyname()
        if same_pyname(self.pyname, pyname):
            return True
        if isinstance(pyname, (pynames.ImportedModule, pynames.ImportedName)):
            # An import statement also writes the variable that it binds.
            name = occurrence.get_import_name()
            if name is not None and same_pyname(self.pyname, name.bound):
                return True


class InHierarchyFilter:
    """Finds the occurrence if the name is in the class's hierarchy."""

    def __init__(self, pyname, implementations_only=False):
        self.pyname = pyname
        self.impl_only = implementations_only
        self.pyclass = self._get_containing_class(pyname)
        if self.pyclass is not None:
            self.name = pyname.get_object().get_name()
            self.roots = self._get_root_classes(self.pyclass, self.name)
        else:
            self.roots = None

    def __call__(self, occurrence):
        if self.roots is None:
            return
        pyclass = self._get_containing_class(occurrence.get_pyname())
        if pyclass is not None:
            roots = self._get_root_classes(pyclass, self.name)
            if self.roots.intersection(roots):
                return True

    def _get_containing_class(self, pyname):
        if isinstance(pyname, pynames.DefinedName):
            scope = pyname.get_object().get_scope()
            parent = scope.parent
            if parent is not None and parent.get_kind() == "Class":
                return parent.pyobject

    def _get_root_classes(self, pyclass, name):
        if self.impl_only and pyclass == self.pyclass:
            return {pyclass}
        result = set()
        for superclass in pyclass.get_superclasses():
            if name in superclass:
                result.update(self._get_root_classes(superclass, name))
        if not result:
            return {pyclass}
        return result


class UnsureFilter:
    """Occurrences where we don't knoow what the name references."""

    def __init__(self, unsure):
        self.unsure = unsure

    def __call__(self, occurrence):
        if occurrence.is_unsure() and self.unsure(occurrence):
            return True


class NoImportsFilter:
    """Don't include import statements as occurrences."""

    def __call__(self, occurrence):
        if occurrence.is_in_import_statement():
            return False


class CallsFilter:
    """Filter out non-call occurrences."""

    def __call__(self, occurrence):
        if not occurrence.is_called():
            return False


class VariableCallsFilter:
    """Calls through a variable whose only value is the function

    An import under a ``global`` or ``nonlocal`` declaration gives the function
    to a variable of another scope, which may hold ``None`` until then.
    """

    def __init__(self, pyname):
        self.pyname = pyname

    def __call__(self, occurrence):
        if occurrence.is_called() and self._holds_function(occurrence.get_pyname()):
            return True

    def _holds_function(self, variable):
        if not isinstance(variable, pynames.AssignedName):
            return False
        # An annotation may declare the variable without a value.
        values = [
            value
            for value in variable.assignments
            if not (
                value.ast_node is None
                or isinstance(value.ast_node, ast.Constant)
                and value.ast_node.value is None
            )
        ]
        bindings = [
            value.pyname for value in values if isinstance(value, pynames.BindingValue)
        ]
        if len(bindings) != len(values):
            return False
        if variable.pre_assignment_binding is not None:
            bindings.append(variable.pre_assignment_binding)
        return bool(bindings) and all(
            same_pyname(self.pyname, binding) for binding in bindings
        )


class NoKeywordsFilter:
    """Filter out keyword parameters."""

    def __call__(self, occurrence):
        if occurrence.is_function_keyword_parameter():
            return False


class _TextualFinder:
    def __init__(self, name, docs=False):
        self.name = name
        self.docs = docs

    def find_offsets(self, pymodule: pyobjectsdef.PyModule) -> Iterator[int]:
        source = pymodule.source_code
        if not self._fast_file_query(source):
            return
        if self.docs:
            yield from self._normal_search(source)
        else:
            yield from pymodule.get_source_binding_index().name_offsets(self.name)

    def _normal_search(self, source: str) -> Iterator[int]:
        current = 0
        while True:
            try:
                found = source.index(self.name, current)
                current = found + len(self.name)
                if (found == 0 or not self._is_id_char(source[found - 1])) and (
                    current == len(source) or not self._is_id_char(source[current])
                ):
                    yield found
            except ValueError:
                break

    def _is_id_char(self, c):
        return c.isalnum() or c == "_"

    def _fast_file_query(self, source):
        return self.name in source

    def _get_source(self, resource, pymodule):
        if resource is not None:
            return resource.read()
        else:
            return pymodule.source_code


class _OccurrenceToolsCreator:
    def __init__(self, project, resource=None, pymodule=None, docs=False):
        self.project = project
        self.__resource = resource
        self.__pymodule = pymodule
        self.docs = docs

    @property
    @utils.saveit
    def name_finder(self):
        return evaluate.ScopeNameFinder(self.pymodule)

    @property
    @utils.saveit
    def source_code(self):
        return self.pymodule.source_code

    @property
    @utils.saveit
    def word_finder(self):
        return worder.Worder(self.source_code, self.docs)

    @property
    @utils.saveit
    def resource(self):
        if self.__resource is not None:
            return self.__resource
        if self.__pymodule is not None:
            return self.__pymodule.resource

    @property
    @utils.saveit
    def pymodule(self):
        if self.__pymodule is not None:
            return self.__pymodule
        return self.project.get_pymodule(self.resource)
