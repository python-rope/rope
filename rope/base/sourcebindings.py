"""Canonical source identities for expression scopes and function headers.

The index is built solely from the module AST.  Structural scopes are resolved
only after construction, so looking up a decorator cannot recursively build a
partially published index.  Source identities never contain call-time values.
"""

import io
import re
import sys
import tokenize
import typing
from dataclasses import dataclass
from operator import attrgetter

from rope.base import (
    ast,
    codeanalyze,
    exceptions,
    nameanalyze,
    pynames,
    pyobjects,
    pyscopes,
)

_TYPE_ALIAS_TYPES = getattr(ast, "TypeAlias", ())

_NO_LINENO = object()

# Walk dispatch: node classes are classified once into the branch that
# ``_visit`` would take, so the per-node ``isinstance`` chain collapses into a
# dictionary lookup.  Subclasses fall back to the chain and are cached too.
_KIND_OTHER = 0
_KIND_FUNCTION = 1
_KIND_TYPEALIAS = 2
_KIND_CLASS = 3
_KIND_LAMBDA = 4
_KIND_COMPREHENSION = 5
_KIND_WALRUS = 6

_NODE_KINDS = {}

# Per node class, the fields whose values the generic walk must descend into:
# ``(field name, holds a list)``.  Computed from the first instance seen and
# sound for every instance of the class: scalar fields enter the spec only when
# they hold ``None`` or an AST (``_visit`` skips other values exactly like
# ``ast.iter_child_nodes``), list fields keep the per-item AST filter.
_CHILD_SPECS = {}

# A dotted name may hold blanks and line continuations around its dots.
_DOTTED_NAME = re.compile(r"\w+(?:[\s\\]*\.[\s\\]*\w+)*")
_LAST_WORD = re.compile(r"\w+\Z")


def _classify_node(node):
    kind = _KIND_OTHER
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        kind = _KIND_FUNCTION
    elif _TYPE_ALIAS_TYPES and isinstance(node, _TYPE_ALIAS_TYPES):
        kind = _KIND_TYPEALIAS
    elif isinstance(node, ast.ClassDef):
        kind = _KIND_CLASS
    elif isinstance(node, ast.Lambda):
        kind = _KIND_LAMBDA
    elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        kind = _KIND_COMPREHENSION
    elif isinstance(node, ast.NamedExpr):
        kind = _KIND_WALRUS
    _NODE_KINDS[node.__class__] = kind
    return kind


def _child_spec(node):
    spec = _CHILD_SPECS.get(node.__class__)
    if spec is None:
        fields = []
        for name in node._fields:
            try:
                value = getattr(node, name)
            except AttributeError:
                continue
            if value.__class__ is list:
                fields.append((name, True))
            elif value is None or isinstance(value, ast.AST):
                fields.append((name, False))
        spec = tuple(fields)
        _CHILD_SPECS[node.__class__] = spec
    return spec


def _resolved(environment):
    if isinstance(environment, _StructuralReference):
        return environment.resolve()
    return environment


class _StructuralReference:
    """An AST owner, without forcing Rope's structural visitor during build."""

    def __init__(self, index, node, parent=None, entry=None):
        self.index = index
        self.node = node
        self.parent = parent
        self.entry = parent if entry is None else entry
        self._scope = None
        self.header_slots = {}
        self.redirected_headers = {}
        self._installed_slots = False
        self._installing_slots = False

    def resolve(self):
        if self._scope is None:
            if self.parent is None:
                self._scope = self.index.pymodule.get_scope()
            else:
                parent_scope = self.parent.resolve()
                for scope in parent_scope.get_scopes():
                    if scope.pyobject.get_ast() is self.node:
                        self._scope = scope
                        break
                if self._scope is None:
                    raise RuntimeError("source owner has no structural scope")
        if (
            (self.header_slots or self.redirected_headers)
            and not self._installed_slots
            and not self._installing_slots
        ):
            self._installing_slots = True
            try:
                self._install_header_slots()
                self._installed_slots = True
            finally:
                self._installing_slots = False
        return self._scope

    def _install_header_slots(self):
        from rope.base import pynamesdef

        names = self._scope.get_names()
        for name, assignments in self.header_slots.items():
            binding = names.get(name)
            if not isinstance(binding, (pynames.AssignedName, pynames.ParameterName)):
                binding = pynamesdef.AssignedName(
                    assignments[0].get_lineno(), self.index.pymodule
                )
                names[name] = binding
                if self.get_kind() in ("Module", "Class"):
                    self._scope.pyobject._get_structural_attributes()[name] = binding
                    attributes = self._scope.pyobject.attributes.get()
                    if attributes is not None:
                        attributes[name] = binding
            binding.binding_scope = self._scope
            value_binding = binding
            if isinstance(binding, pynamesdef.ParameterName):
                if binding.assigned_value is None:
                    binding.assigned_value = pynamesdef.AssignedName(
                        module=self.index.pymodule
                    )
                    binding.assigned_value.initial_binding = binding
                value_binding = binding.assigned_value
            if isinstance(value_binding, pynames.AssignedName):
                present = {
                    id(assignment.ast_node) for assignment in value_binding.assignments
                }
                value_binding.assignments.extend(
                    assignment
                    for assignment in assignments
                    if id(assignment.ast_node) not in present
                )
                if isinstance(binding, pynamesdef.ParameterName):
                    value_binding.assignments.sort(
                        key=lambda assignment: self.index._span(
                            assignment.ast_node or assignment.type_hint
                        )[0]
                    )
                value_binding.invalidate()
        for name, owner in self.redirected_headers.items():
            names[name] = owner.resolve().get_names()[name]

    def lookup(self, name):
        return self.resolve().lookup(name)

    def _propagated_lookup(self, name):
        return self.resolve()._propagated_lookup(name)

    def get_names(self):
        return self.resolve().get_names()

    def get_defined_names(self):
        return self.resolve().get_defined_names()

    def get_propagated_names(self):
        return self.resolve().get_propagated_names()

    def get_module(self):
        return self.index.pymodule

    def get_region(self):
        return self.resolve().get_region()

    def __getattr__(self, name):
        return getattr(self.resolve(), name)

    def get_kind(self):
        if isinstance(self.node, ast.ClassDef):
            return "Class"
        if isinstance(self.node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return "Function"
        return "Module"

    @property
    def pyobject(self):
        return self.resolve().pyobject


class _PropagationView:
    """Use an enclosing environment without inheriting ordinary class names."""

    def __init__(self, environment):
        self.environment = environment
        self.parent = environment.parent

    def lookup(self, name):
        return self.environment._propagated_lookup(name)

    def _propagated_lookup(self, name):
        return self.lookup(name)

    def get_names(self):
        return self.environment.get_propagated_names()

    def get_propagated_names(self):
        return self.get_names()

    def __getattr__(self, name):
        return getattr(self.environment, name)


@dataclass(frozen=True)
class AnnotationPolicy:
    mode: str
    runtime_profile: tuple
    resolver_contract: str


@dataclass(frozen=True)
class SourceClassLayout:
    """Source regions and native annotation bindings of one class declaration."""

    region: tuple[int, int]
    header: tuple[int, int]
    header_end: int
    body: tuple[int, int]
    name_region: tuple[int, int]
    bases_insertion_offset: int
    arguments_region: tuple[int, int] | None
    keywords: tuple[tuple[int, int], ...]
    bases: tuple[tuple[int, int], ...]
    base_bindings: tuple[tuple[tuple[int, int], pynames.PyName | None], ...]
    decorators: tuple[tuple[int, int], ...]
    type_parameters: tuple[tuple[str, tuple[int, int]], ...]
    annotated_bindings: tuple[tuple[tuple[int, int], pynames.PyName | None, bool], ...]


@dataclass(frozen=True)
class SourceAssignmentLayout:
    """Native assignment identity, regions and original value binding."""

    kind: str
    region: tuple[int, int]
    targets: tuple[tuple[str, tuple[int, int]], ...]
    value: tuple[int, int] | None
    annotation: tuple[int, int] | None
    value_binding: pynames.PyName | None
    root_binding: pynames.PyName | None
    string_sequence: tuple[str, ...] | None
    type_parameters: tuple[tuple[str, tuple[int, int]], ...]
    string_tokens: tuple[tuple[str, tuple[int, int]], ...] | None = None
    attribute_docstring: tuple[int, int] | None = None


@dataclass(frozen=True)
class SourceImportLayout:
    """Existing import declarations and lexical provider/alias regions."""

    region: tuple[int, int]
    module_region: tuple[int, int] | None
    module_name: str | None
    level: int
    aliases: tuple[tuple[str, str | None, tuple[int, int]], ...]
    separators: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class SourceImportName:
    """The two roles of a name in an import statement.

    `imported` is what the name reads from another module, None for the name
    after ``as``. `bound` is the variable that the name writes in the importing
    scope, None when it does not write one (`binds` is false) or when Rope
    ignores the import. The two differ when the variable has other values, too.
    `package` holds the imported module of a dotted name.
    """

    region: tuple[int, int]
    imported: pynames.PyName | None = None
    package: pynames.PyName | None = None
    binds: bool = False
    bound: pynames.PyName | None = None
    # Whether a submodule follows the name that the import binds.
    dotted: bool = False
    # Whether the import writes the name after ``as`` instead.
    aliased: bool = False

    @property
    def pyname(self):
        """What the name stands for: the variable only if that is all it is."""
        from rope.refactor.occurrences import same_pyname

        if self.binds and (
            self.bound is None
            or self.imported is None
            or same_pyname(self.imported, self.bound)
        ):
            return self.bound
        return self.imported


@dataclass(frozen=True)
class SourceStringSequence:
    """A selected keyword value and its literal string tokens, when known."""

    name: str
    argument_region: tuple[int, int]
    region: tuple[int, int]
    tokens: tuple[tuple[str, tuple[int, int]], ...] | None


@dataclass(frozen=True)
class SourceCallArgument:
    """A selected call argument's original region and lexical binding shape."""

    selector: int | str
    region: tuple[int, int]
    name: str | None
    binding: pynames.PyName | None
    call_arity: tuple[int, int] | None


@dataclass(frozen=True)
class SourceStringMapping:
    """Literal mapping tokens and wrapper provenance from an indexed call."""

    region: tuple[int, int]
    callee_binding: pynames.PyName | None
    wrapper_bindings: tuple[pynames.PyName | None, ...]
    entries: tuple[tuple[str, tuple[str, ...], tuple[tuple[int, int], ...]], ...] | None
    key_regions: tuple[tuple[int, int], ...] = ()
    call_region: tuple[int, int] | None = None
    structural_scope: pyscopes.Scope | None = None
    callee_member: str | None = None
    sequence_arguments: tuple[SourceStringSequence, ...] = ()
    argument_region: tuple[int, int] | None = None
    arguments: tuple[SourceCallArgument, ...] = ()


class SourceContext:
    """A recorded node environment (hand-rolled frozen dataclass equivalent).

    The index records one context per visited node, so the class keeps the
    dataclass public surface (fields, defaults, equality, hash, repr) while
    avoiding the generated frozen ``__init__`` on the hot build path.
    """

    __slots__ = (
        "_environment",
        "_structural_scope",
        "source_node",
        "role",
        "annotation_owner",
        "annotation_policy",
        "branch_context",
    )

    def __init__(
        self,
        _environment,
        _structural_scope,
        source_node,
        role,
        annotation_owner=None,
        annotation_policy=None,
        branch_context=(),
    ):
        self._environment = _environment
        self._structural_scope = _structural_scope
        self.source_node = source_node
        self.role = role
        self.annotation_owner = annotation_owner
        self.annotation_policy = annotation_policy
        self.branch_context = branch_context

    @property
    def environment(self):
        return _resolved(self._environment)

    @property
    def structural_scope(self):
        return _resolved(self._structural_scope)

    @property
    def access(self):
        context = getattr(self.source_node, "ctx", None)
        if isinstance(context, ast.Load):
            return "read"
        if isinstance(context, ast.Store):
            return "write"
        if isinstance(context, ast.Del):
            return "delete"
        return None

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return (
                self._environment,
                self._structural_scope,
                self.source_node,
                self.role,
                self.annotation_owner,
                self.annotation_policy,
                self.branch_context,
            ) == (
                other._environment,
                other._structural_scope,
                other.source_node,
                other.role,
                other.annotation_owner,
                other.annotation_policy,
                other.branch_context,
            )
        return NotImplemented

    def __hash__(self):
        return hash(
            (
                self._environment,
                self._structural_scope,
                self.source_node,
                self.role,
                self.annotation_owner,
                self.annotation_policy,
                self.branch_context,
            )
        )

    def __repr__(self):
        return (
            f"SourceContext(_environment={self._environment!r}, "
            f"_structural_scope={self._structural_scope!r}, "
            f"source_node={self.source_node!r}, role={self.role!r}, "
            f"annotation_owner={self.annotation_owner!r}, "
            f"annotation_policy={self.annotation_policy!r}, "
            f"branch_context={self.branch_context!r})"
        )


class SourceFragment:
    """A recorded node span (hand-rolled frozen dataclass equivalent)."""

    __slots__ = ("start", "end", "depth", "context")

    def __init__(self, start, end, depth, context):
        self.start = start
        self.end = end
        self.depth = depth
        self.context = context

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return (
                self.start,
                self.end,
                self.depth,
                self.context,
            ) == (other.start, other.end, other.depth, other.context)
        return NotImplemented

    def __hash__(self):
        return hash((self.start, self.end, self.depth, self.context))

    def __repr__(self):
        return (
            f"SourceFragment(start={self.start!r}, end={self.end!r}, "
            f"depth={self.depth!r}, context={self.context!r})"
        )


class SourceLocalName(pynames.AssignedName):
    def __init__(self, environment, name, node):
        self.environment = environment
        self.binding_scope = environment
        self.name = name
        self.node = node
        self.assignments = []
        self._value_name = None

    def get_object(self, *, branch_context=()):
        if self.assignments:
            if self._value_name is None:
                from rope.base import pynamesdef

                self._value_name = pynamesdef.AssignedName(
                    self.node.lineno, self.environment.get_module()
                )
                self._value_name.assignments.extend(self.assignments)
            return self._value_name.get_object(branch_context=branch_context)
        return pyobjects.get_unknown()

    def get_definition_location(self):
        return self.environment.get_module(), self.node.lineno

    def invalidate(self):
        if self._value_name is not None:
            self._value_name.invalidate()


class LambdaParameterName(pynames.ParameterName):
    def __init__(self, pyfunction, name, index, node):
        self.pyfunction = pyfunction
        self.binding_scope = pyfunction.get_scope()
        self.name = name
        self.index = index
        self.node = node

    def get_object(self):
        return pyobjects.get_unknown()

    def get_objects(self):
        return []

    def get_definition_location(self):
        return self.pyfunction.get_module(), self.node.lineno


class TypeParameterName(SourceLocalName):
    """A PEP 695 parameter: one runtime type variable per declaration."""

    def __init__(self, environment, name, node):
        super().__init__(environment, name, node)
        from rope.base import builtins

        # The ``ast`` node classes carry the names of the ``typing`` classes
        # the interpreter instantiates: TypeVar, ParamSpec and TypeVarTuple.
        variable = getattr(typing, type(node).__name__)
        self._variable = pyobjects.PyObject(builtins._runtime_class(variable))

    def get_object(self, *, branch_context=()):
        return self._variable


class SourceValueName(pynames.PyName):
    """An attribute's call value, retaining its canonical source name."""

    def __init__(self, source_pyname, pyobject):
        self.source_pyname = source_pyname
        self.pyobject = pyobject

    def get_object(self):
        return self.pyobject

    def get_definition_location(self):
        return self.source_pyname.get_definition_location()

    def __getattr__(self, name):
        return getattr(self.source_pyname, name)


def source_lambda_attribute_value(primary, attribute):
    """Separate an initializer's lambda value from the class namespace value."""
    from rope.base import evaluate

    receiver = primary.get_object()
    class_access = isinstance(receiver, pyobjects.AbstractClass)
    receiver_class = receiver if class_access else receiver.get_type()
    if not isinstance(receiver_class, pyobjects.PyClass):
        return None
    module, _ = attribute.get_definition_location()
    if module is None:
        return None
    index = module._get_source_binding_index()
    storage = {"class": [], "instance": []}
    for assignment in getattr(attribute, "assignments", ()):
        context = index.context_for_node(assignment.ast_node)
        if context is None or assignment.levels:
            continue
        owner = context.structural_scope
        if owner.get_kind() == "Class" and owner.pyobject is receiver_class:
            kind = "class"
        elif (
            owner.get_kind() == "Function"
            and owner.pyobject.parent is receiver_class
            and owner.pyobject.get_name() == "__init__"
            and owner.pyobject.get_kind() == "method"
        ):
            kind = "instance"
        else:
            continue
        if any(
            isinstance(statement, (ast.Assign, ast.AnnAssign))
            and statement.value is assignment.ast_node
            for statement in owner.pyobject.get_ast().body
        ):
            storage[kind].append((assignment, context))
    if not storage["class"] or not storage["instance"]:
        return None
    assignment, context = storage["class" if class_access else "instance"][-1]
    value = evaluate.eval_node(context.environment, assignment.ast_node)
    function = value.get_object() if value is not None else None
    if isinstance(function, SourceLambdaFunction):
        return SourceValueName(attribute, function)
    return None


class OpaqueSourceName(pynames.PyName):
    is_refactoring_identity_safe = False

    def __init__(self, environment, name, node, candidates):
        self.environment = environment
        self.name = name
        self.node = node
        self.reason = "generic annotation resolver identity is not established"
        self.candidate_environments = tuple(candidates)

    def get_object(self):
        return pyobjects.get_unknown()

    def get_definition_location(self):
        return self.environment.get_module(), self.node.lineno

    @property
    def candidate_binders(self):
        result = []
        for environment in self.candidate_environments:
            candidate = environment.lookup(self.name)
            if candidate is not None and candidate is not self:
                if (
                    not isinstance(candidate, OpaqueSourceName)
                    and candidate not in result
                ):
                    result.append(candidate)
        return tuple(result)

    def may_reference(self, pyname):
        from rope.refactor.occurrences import same_pyname

        return any(
            same_pyname(candidate, pyname) for candidate in self.candidate_binders
        )


@dataclass(frozen=True)
class OpaqueReference:
    node: object
    context: SourceContext
    pyname: OpaqueSourceName

    def may_reference(self, pyname):
        return self.pyname.may_reference(pyname)


class _SourceObject(pyobjects.PyObject):
    def __init__(self, environment):
        super().__init__(pyobjects.get_base_type("Unknown"))
        self.environment = environment

    def get_module(self):
        return self.environment.get_module()

    def get_scope(self):
        return self.environment

    def get_ast(self):
        return self.environment.node

    def get_attributes(self):
        return self.environment.get_names()

    def get_kind(self):
        return self.environment.get_kind()


class BindingEnvironment(pyscopes.Scope):
    def __init__(self, index, node, parent, structural_scope, kind):
        self.index = index
        self.node = node
        self.structural_reference = structural_scope
        self.kind = kind
        self.names = {}
        self.children = []
        self.capture_parent = parent
        super().__init__(index.pymodule.pycore, _SourceObject(self), parent)

    @property
    def structural_scope(self):
        return _resolved(self.structural_reference)

    def get_module(self):
        return self.index.pymodule

    def get_names(self):
        return self.names

    def get_defined_names(self):
        return self.names

    def _create_scopes(self):
        return []

    def get_binding_scopes(self):
        return self.index.children_of(self)

    def get_kind(self):
        return self.kind

    def get_start(self):
        return self.node.lineno

    def get_end(self):
        return getattr(self.node, "end_lineno", self.node.lineno)

    def get_body_start(self):
        return self.get_start()

    def get_logical_end(self):
        return self.get_end()

    def get_region(self):
        return self.index._span(self.node)

    def _get_global_scope(self):
        return self.index.pymodule.get_scope()

    start = property(get_start)
    end = property(get_end)
    logical_end = property(get_logical_end)


class AnnotationEnvironment(BindingEnvironment):
    def __init__(
        self, index, node, entry, owner, policy, generic_names, candidates=None
    ):
        super().__init__(index, node, entry, owner, "Annotation")
        self.policy = policy
        self.capture_parent = index._capture(entry)
        self.generic_names = generic_names
        self.candidates = candidates
        self.opaque_names = {}

    def lookup(self, name):
        if name in self.generic_names:
            if name not in self.opaque_names:
                candidates = self.candidates or self.index._candidate_environments(
                    self.parent
                )
                self.opaque_names[name] = OpaqueSourceName(
                    self, name, self.node, candidates
                )
            return self.opaque_names[name]
        class_reference = self.parent
        if isinstance(class_reference, _GenericOwnerEnvironment):
            class_reference = class_reference.structural_reference
        if (
            self.policy.mode in ("eager", "lazy")
            and isinstance(class_reference, _StructuralReference)
            and class_reference.get_kind() == "Class"
        ):
            cutoff = self.node if self.policy.mode == "eager" else None
            status = self.index._class_binding_before(
                class_reference.node, name, cutoff
            )
            if status == "absent":
                return self.index._class_fallback(class_reference, name).lookup(name)
            if status == "ambiguous":
                if name not in self.opaque_names:
                    fallback = self.index._class_fallback(class_reference, name)
                    self.opaque_names[name] = OpaqueSourceName(
                        self, name, self.node, (class_reference, fallback)
                    )
                return self.opaque_names[name]
        return self.parent.lookup(name)

    def _propagated_lookup(self, name):
        return self.lookup(name)

    def get_names(self):
        names = set(self.generic_names)
        environment = self.parent
        direct = True
        while environment is not None:
            visible = (
                environment.get_names()
                if direct
                else environment.get_propagated_names()
            )
            names.update(visible)
            if not isinstance(environment, TypeParameterEnvironment):
                direct = False
            environment = environment.parent
        result = {}
        for name in names:
            binding = self.lookup(name)
            if binding is not None:
                result[name] = binding
        return result

    def get_propagated_names(self):
        return self.get_names()


class TypeAliasEnvironment(AnnotationEnvironment):
    """A lazy alias resolver with its own canonical type parameters."""

    def __init__(self, index, node, entry, generic, owner):
        super().__init__(
            index,
            node,
            generic,
            owner,
            index.alias_policy,
            index._generic_names(generic),
        )
        self.entry_environment = entry

    def _class_reference(self):
        entry = self.entry_environment
        if isinstance(entry, _GenericOwnerEnvironment) and entry.kind == "Class":
            entry = entry.structural_reference
        if isinstance(entry, _StructuralReference) and entry.get_kind() == "Class":
            return entry
        return None

    def _parameter_environment(self, name):
        environment = self.parent
        while environment is not None:
            if (
                isinstance(environment, TypeParameterEnvironment)
                and name in environment.names
            ):
                return environment
            environment = environment.parent
        return None

    def opaque_binding(self, name):
        class_reference = self._class_reference()
        if class_reference is None:
            return None
        status = self.index._class_binding_before(class_reference.node, name, None)
        parameter = self._parameter_environment(name)
        if parameter is not None and status != "absent":
            candidates = (class_reference, parameter)
        elif parameter is None and status == "ambiguous":
            candidates = (
                class_reference,
                self.index._class_fallback(class_reference, name),
            )
        else:
            return None
        if name not in self.opaque_names:
            self.opaque_names[name] = OpaqueSourceName(
                self, name, self.node, candidates
            )
        return self.opaque_names[name]

    def lookup(self, name):
        opaque = self.opaque_binding(name)
        if opaque is not None:
            return opaque
        class_reference = self._class_reference()
        if class_reference is not None and name not in self.generic_names:
            status = self.index._class_binding_before(class_reference.node, name, None)
            if status == "absent":
                return self.index._class_fallback(class_reference, name).lookup(name)
        return self.parent.lookup(name)


class ComprehensionBindingScope(BindingEnvironment):
    pass


class LambdaBindingScope(BindingEnvironment):
    pass


class TypeParameterEnvironment(BindingEnvironment):
    def lookup(self, name):
        return self.names[name] if name in self.names else self.parent.lookup(name)


class _LambdaArgumentValues:
    """Match values locally without changing the ordinary Arguments protocol."""

    def __init__(self, function, receiver):
        self.function = function
        self.receiver_name = (
            function.positional[0]
            if receiver is not None and function.positional
            else None
        )

    def match(self, argument_nodes, argument_scope):
        from rope.base import evaluate

        values = {}
        positional = [
            name for name in self.function.positional if name != self.receiver_name
        ]
        keyword_names = set(self.function.keywords) - {self.receiver_name}
        next_position = 0
        expanded_position = False
        expanded_keyword = False
        keyword_supplied = set()
        conflicts = set()
        for node in argument_nodes:
            if isinstance(node, ast.Starred):
                expanded_position = True
            elif isinstance(node, ast.keyword):
                if node.arg is None:
                    expanded_keyword = True
                elif node.arg in keyword_names:
                    if node.arg in values:
                        conflicts.add(node.arg)
                    keyword_supplied.add(node.arg)
                    values[node.arg] = evaluate.eval_node(argument_scope, node.value)
            elif not expanded_position:
                if next_position < len(positional):
                    values[positional[next_position]] = evaluate.eval_node(
                        argument_scope, node
                    )
                next_position += 1
        for name in tuple(values):
            if (
                name in conflicts
                or (expanded_keyword and name in keyword_names)
                or (
                    expanded_position
                    and name in positional
                    and name in keyword_supplied
                )
            ):
                values[name] = None
        for name, expression in self.function.defaults.items():
            if name in values or name == self.receiver_name:
                continue
            if expanded_position and name in positional:
                continue
            if expanded_keyword and name in keyword_names:
                continue
            values[name] = evaluate.eval_node(
                _resolved(self.function.creation_scope), expression
            )
        return values


class SourceLambdaFunction(pyobjects.AbstractFunction):
    def __init__(self, index, node, creation_scope, scope):
        super().__init__()
        self.index = index
        self.node = node
        self.creation_scope = creation_scope
        self.source_function = self
        self.bound_creation_scope = None
        self.bound_receiver = None
        self.descriptor_kind = "function"
        self.scope = scope
        args = node.args
        self.posonly = [arg.arg for arg in args.posonlyargs]
        self.positional = self.posonly + [arg.arg for arg in args.args]
        self.keywords = [arg.arg for arg in args.args + args.kwonlyargs]
        self.param_names = self.positional + [arg.arg for arg in args.kwonlyargs]
        if args.vararg is not None:
            self.param_names.append(args.vararg.arg)
        if args.kwarg is not None:
            self.param_names.append(args.kwarg.arg)
        self.defaults = dict(
            zip(
                self.positional[len(self.positional) - len(args.defaults) :],
                args.defaults,
            )
        )
        self.defaults.update(
            (arg.arg, default)
            for arg, default in zip(args.kwonlyargs, args.kw_defaults)
            if default is not None
        )

    def get_parameters(self):
        return {name: self.scope.names[name] for name in self.param_names}

    def bind_creation_scope(self, scope):
        bound = object.__new__(SourceLambdaFunction)
        bound.__dict__ = dict(self.__dict__)
        bound.source_function = self.source_function
        bound.bound_creation_scope = scope
        bound.creation_scope = scope
        return bound

    def as_descriptor(self, kind):
        descriptor = object.__new__(SourceLambdaFunction)
        descriptor.__dict__ = dict(self.__dict__)
        descriptor.descriptor_kind = kind
        return descriptor

    def bind_receiver(self, receiver):
        bound = object.__new__(SourceLambdaFunction)
        bound.__dict__ = dict(self.__dict__)
        bound.bound_receiver = receiver
        return bound

    def descriptor_receiver(self, primary, attribute):
        from rope.base import evaluate

        if self.bound_receiver is not None:
            return None
        receiver = primary.get_object()
        receiver_class = (
            receiver
            if isinstance(receiver, pyobjects.AbstractClass)
            else receiver.get_type()
        )
        if not isinstance(receiver_class, pyobjects.PyClass):
            return None
        module, _ = attribute.get_definition_location()
        if module is None:
            return None
        class_storage = False
        for assignment in getattr(attribute, "assignments", ()):
            context = module._get_source_binding_index().context_for_node(
                assignment.ast_node
            )
            if context is None or context.structural_scope.get_kind() != "Class":
                continue
            value = evaluate.eval_node(context.environment, assignment.ast_node)
            assigned = value.get_object() if value is not None else None
            if (
                isinstance(assigned, SourceLambdaFunction)
                and assigned.source_function is self.source_function
            ):
                class_storage = True
                break
        if not class_storage or self.descriptor_kind == "staticmethod":
            return None
        if self.descriptor_kind == "classmethod":
            return pynames.UnboundName(receiver_class)
        if not isinstance(receiver, pyobjects.AbstractClass):
            return primary
        return None

    @property
    def parent(self):
        return self.scope.structural_scope.pyobject

    def get_param_names(self, special_args=True):
        if not special_args:
            return self.positional + [arg.arg for arg in self.node.args.kwonlyargs]
        return list(self.param_names)

    def get_positional_param_names(self):
        return list(self.positional)

    def get_keyword_param_names(self):
        return list(self.keywords)

    def get_parameter_defaults(self):
        return dict(self.defaults)

    def get_scope(self):
        return self.scope

    def get_module(self):
        return self.index.pymodule

    def get_ast(self):
        return self.node

    def get_name(self):
        return "lambda"

    def get_kind(self):
        return "lambda"

    def get_attributes(self):
        return {}

    def get_returned_object(self, arguments):
        from rope.base import arguments as argument_matching
        from rope.base import evaluate

        values = {}
        receiver = self.bound_receiver
        if isinstance(arguments, argument_matching.MixedArguments):
            if receiver is None:
                receiver = arguments.pyname
            arguments = arguments.args
        if arguments is not None and hasattr(arguments, "args"):
            values.update(
                _LambdaArgumentValues(self, receiver).match(
                    arguments.args, arguments.scope
                )
            )
        elif arguments is not None:
            names = (
                self.param_names[1:]
                if receiver is not None and self.positional
                else self.param_names
            )
            values.update(zip(names, arguments.get_pynames(names)))
        else:
            values.update(
                _LambdaArgumentValues(self, receiver).match(
                    [], _resolved(self.creation_scope)
                )
            )
        if receiver is not None and self.positional:
            values[self.positional[0]] = receiver
        for name in self.param_names:
            if values.get(name) is None:
                values[name] = pynames.UnboundName()
        capture = self.bound_creation_scope
        if capture is None:
            capture = _resolved(self.scope.parent)
        overlay = evaluate.SourceValueScope(self.scope, capture, values)
        result = evaluate.eval_node(overlay, self.node.body)
        return result.get_object() if result is not None else pyobjects.get_unknown()


class SourceBindingIndex:
    def __init__(self, pymodule, *, _defer_bodies=False):
        self.pymodule = pymodule
        self._defer_bodies = _defer_bodies
        self._pending_bodies = {}
        self._attribute_write_index = None
        self._name_write_index = None
        self._name_accesses = None
        self._direct_names = None
        self._token_offsets = None
        self.source = pymodule.source_code
        self.fragments = []
        self._fragment_positions = {}
        self.node_contexts = {}
        self._node_ids = None
        self._branch_context = ()
        self.token_bindings = []
        self._import_aliases = {}
        self.source_callables = {}
        self.comprehensions = {}
        self.environments = []
        self._opaque_references = []
        # Contexts whose node can be an opaque annotation reference, keyed by
        # node id (mirroring node_contexts).  Recorded during the walk so
        # `opaque_references` scans only these instead of every context.
        self._annotation_name_contexts = {}
        self.lines = codeanalyze.ASTLinesAdapter(self.source)
        tree = pymodule.get_ast()
        self.global_reference = _StructuralReference(self, tree)
        self.owner_references = [self.global_reference]
        self._owners_by_node = {id(tree): self.global_reference}
        self._preparing_headers = False
        self._class_symbols = {}
        self.future_annotations = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "__future__"
            and any(alias.name == "annotations" for alias in node.names)
            for node in tree.body
        )
        mode = (
            "future-string"
            if self.future_annotations
            else "lazy" if sys.version_info >= (3, 14) else "eager"
        )
        self.policy = AnnotationPolicy(
            mode,
            sys.version_info[:2],
            "default-function-hints" if self.future_annotations else "source-value",
        )
        self.alias_policy = AnnotationPolicy(
            "lazy", sys.version_info[:2], "source-value"
        )
        self.state = "BUILDING"
        self._visit(tree, self.global_reference, self.global_reference, "module", 0)
        if not self._pending_bodies:
            self._sort_fragments()
        self.state = "FROZEN"

    def group_attribute_receivers(self, lines):
        """Expose a formatter break before the last dot in each selected chain.

        Only group a single-line receiver. Grouping leaves attribute lookup
        and evaluation order intact, including calls with side effects.
        """
        selected = set(lines)
        changes = codeanalyze.ChangeCollector(self.source)
        tree = self.global_reference.node
        pending = [(tree, False)]
        while pending and selected:
            node, formatted = pending.pop()
            if isinstance(node, ast.pattern):
                continue
            if isinstance(node, ast.FormattedValue):
                _, end = self._span(node.value)
                if self.source[end:].lstrip().startswith("="):
                    continue
                formatted = True
            if (
                isinstance(node, ast.Attribute)
                and node.lineno in selected
                and node.end_lineno == node.lineno
                and isinstance(node.value, ast.Attribute)
            ):
                start, end = self._span(node.value)
                if (
                    self.source[start - 1 : start] != "("
                    or self.source[end : end + 1] != ")"
                ):
                    changes.add_change(start, start, "(\n" if formatted else "(")
                    changes.add_change(end, end, "\n)" if formatted else ")")
                selected.remove(node.lineno)
            pending.extend((child, formatted) for child in ast.iter_child_nodes(node))
        result = changes.get_changed()
        if result and ast.dump(ast.parse(result)) != ast.dump(tree):
            raise exceptions.RefactoringError("Grouping would change the expression")
        return result or self.source

    def is_stable_import(self, node, binding):
        """Prove one unconditional import precedes this lexical read."""
        name = node.id
        context = self.context_for_node(node)
        if context is None or self.name_writes(binding, name):
            return False
        scope = context.structural_scope
        while scope is not None and scope.get_defined_names().get(name) is not binding:
            scope = scope.parent
        if scope is None:
            return False
        declarations = self.import_bindings(scope).get(name, ())
        return (
            len(declarations) == 1
            and declarations[0].region[1] <= self._span(node)[0]
            and declarations[0] in self.import_layouts(scope=scope)
        )

    def _typing_arm(self, test):
        from rope.base.oi import soi

        inverse = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
        if soi._is_type_checking(test.operand if inverse else test, self.pymodule):
            return not inverse
        return None

    def runtime_generic_alias_edits(self):
        """Keep static parameters for classes without runtime subscription.

        Only specialize a direct subscription of a statically resolved plain
        Python class. Dynamic construction, metaclasses and stubs are opaque.
        """
        from rope.base import evaluate

        edits = []
        scope = self.pymodule.get_scope()
        if scope.lookup("types") is not None:
            return ()
        guards = {
            self._span(stmt): guard
            for guard in self.global_reference.node.body
            if isinstance(guard, ast.If) and isinstance(guard.test, ast.Name)
            for stmt in guard.body
            if isinstance(stmt, (ast.ImportFrom, ast.Import))
        }
        if not guards:
            return ()
        bindings = self.import_bindings(scope)
        for alias in ast.walk(self.global_reference.node):
            if not isinstance(alias, _TYPE_ALIAS_TYPES):
                continue
            value = alias.value
            if not isinstance(value, ast.Subscript) or alias.lineno != alias.end_lineno:
                continue
            context = self.context_for_node(value)
            if context is None or context.branch_context:
                continue
            primary = value.value
            while isinstance(primary, ast.Attribute):
                primary = primary.value
            if not isinstance(primary, ast.Name):
                continue
            imports = bindings.get(primary.id, ())
            guard = guards.get(imports[0].region) if len(imports) == 1 else None
            if (
                guard is None
                or guard.lineno >= alias.lineno
                or not self._typing_arm(guard.test)
            ):
                continue
            owner = context.structural_scope
            if owner.lookup(guard.test.id) is not scope.lookup(guard.test.id):
                continue
            if owner.lookup("types") is not None or owner.lookup(
                primary.id
            ) is not scope.lookup(primary.id):
                continue
            if any(param.name == "types" for param in alias.type_params):
                continue
            name = evaluate.eval_node(context.structural_scope, value.value)
            obj = name.get_object() if name is not None else None
            if not isinstance(obj, pyobjects.PyClass):
                continue
            if "__class_getitem__" in obj.get_attributes():
                continue
            if not self._plain_class_tree(obj):
                continue
            start, end = self._span(alias)
            left = self.pymodule.lines.get_line_start(alias.lineno)
            indent = self.source[left:start]
            if indent.strip() or self.source[end:].partition("\n")[0].strip():
                continue
            prefix = self.source[start : self._span(value)[0]]
            origin = self.source[slice(*self._span(value.value))]
            args = self.source[slice(*self._span(value.slice))]
            if isinstance(value.slice, ast.Tuple):
                args = f"({args})"
            if not edits:
                point = self._span(guard)[0]
                edits.append((point, point, "import types\n"))
            edits.append(
                (
                    start,
                    end,
                    (
                        f"if {guard.test.id}:\n{indent}    {self.source[start:end]}\n"
                        f"{indent}else:\n{indent}    {prefix}types.GenericAlias({origin}, {args})"
                    ),
                )
            )
        return tuple(edits)

    @staticmethod
    def _plain_class_tree(obj):
        pending = [obj]
        seen = set()
        while pending:
            cls = pending.pop()
            if cls in seen:
                continue
            seen.add(cls)
            if not isinstance(cls, pyobjects.PyClass):
                return False
            node = cls.get_ast()
            resource = cls.get_module().get_resource()
            if resource is None or not resource.path.endswith(".py"):
                return False
            if node.keywords or node.decorator_list or getattr(node, "type_params", ()):
                return False
            bases = cls.get_superclasses()
            if len(bases) != len(node.bases):
                return False
            pending.extend(bases)
        return True

    def runtime_alias_import_edits(self, route=None):
        """Expose imports needed when evaluating a runtime type alias.

        Only move unique module bindings directly inside a proven typing
        branch. Keep competing declarations and shadowed names untouched.
        """
        body = self.global_reference.node.body
        if not any(isinstance(node, ast.If) for node in body):
            return ()
        names, _ = self._accesses()
        needed = {
            name
            for name, refs in names.items()
            if any(ref.context.role == "type-alias-value" for ref in refs)
            and any(
                ref.context.role == "type-alias-value"
                and not any(
                    isinstance(branch, ast.If) and self._typing_arm(branch.test) is arm
                    for branch, arm in ref.context.branch_context
                )
                for ref in self.name_references(name)
            )
        }
        if not needed:
            return ()
        bindings = self.import_bindings()
        edits = []
        for guard in body:
            if not isinstance(guard, ast.If):
                continue
            arm = self._typing_arm(guard.test)
            if arm is None:
                continue
            suite = guard.body if arm else guard.orelse
            moved, replacements = [], []
            for node in suite:
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                start, end = self._span(node)
                if "#" in self.source[start:end]:
                    continue
                take, keep = [], []
                for alias in node.names:
                    local = alias.asname or alias.name.partition(".")[0]
                    target = keep
                    if local in needed and len(bindings.get(local, ())) == 1:
                        binding = self.pymodule.get_scope().lookup(local)
                        if isinstance(
                            binding, (pynames.ImportedName, pynames.ImportedModule)
                        ) and not self.name_writes(binding, local):
                            target = take
                    target.append((alias.name, alias.asname))
                if not take:
                    continue
                for name, alias in take:
                    local = alias or name.partition(".")[0]
                    statement = self._alias_import(
                        node, [(name, alias)]
                    ).get_import_statement()
                    provider = (
                        "." * node.level + (node.module or "")
                        if isinstance(node, ast.ImportFrom)
                        else name
                    )
                    receiver = route(provider, local, statement) if route else None
                    if receiver is None:
                        moved.append(statement)
                        continue
                    self._route_alias_import(local, receiver, bindings, moved, edits)
                retained = self._alias_import(node, keep)
                text = retained.get_import_statement() if keep else ""
                replacements.append((start, end, text))
            if not replacements:
                continue
            start, end = self._span(guard)
            empty = len(replacements) == len(suite) and not any(
                text for _, _, text in replacements
            )
            prefix = "\n".join(moved)
            if empty and not guard.orelse and "#" not in self.source[start:end]:
                edits.append((start, end, prefix))
                continue
            if prefix:
                edits.append((start, start, prefix + "\n"))
            for left, right, text in replacements:
                if (
                    empty
                    or self.source[self.source.rfind("\n", 0, left) + 1 : left].strip()
                    or self.source[right:].lstrip(" \t").startswith(";")
                ):
                    text = text or "pass"
                edits.append((left, right, text))
        return tuple(edits)

    @staticmethod
    def _alias_import(node, items):
        from rope.refactor.importutils.importinfo import FromImport, NormalImport

        if isinstance(node, ast.ImportFrom):
            return FromImport(node.module or "", node.level, items)
        return NormalImport(items)

    def _route_alias_import(self, local, receiver, bindings, moved, edits):
        from rope.refactor.importutils.importinfo import FromImport, NormalImport

        package, _, leaf = receiver.rpartition(".")
        declaration = (
            FromImport(package, 0, [(leaf, None)])
            if package
            else NormalImport([(leaf, None)])
        )
        refs = self.name_references(local)
        scope = self.pymodule.get_scope()
        if any(
            ref.context.environment.lookup(leaf) is not scope.lookup(leaf)
            or ref.context.access != "read"
            for ref in refs
        ):
            raise exceptions.RefactoringError(
                f"Cannot qualify {local} through shadowed {leaf}"
            )
        if leaf == local:
            raise exceptions.RefactoringError(f"Receiver would replace {local}")
        if leaf in bindings:
            imports = bindings[leaf]
            if len(imports) != 1 or imports[0] not in self.import_layouts(scope=scope):
                raise exceptions.RefactoringError(f"Ambiguous receiver {leaf}")
            existing = imports[0]
            if (
                existing.level
                or (existing.module_name or "") != package
                or not any(
                    original == leaf and not alias
                    for original, alias, _ in existing.aliases
                )
            ):
                raise exceptions.RefactoringError(f"Conflicting receiver {leaf}")
        elif scope.lookup(leaf) is not None:
            raise exceptions.RefactoringError(f"Bound receiver {leaf}")
        elif declaration.get_import_statement() not in moved:
            moved.append(declaration.get_import_statement())
        edits.extend((ref.start, ref.end, f"{leaf}.{local}") for ref in refs)

    def import_dependencies(self, package):
        """Return runtime and exclusively type-checked import targets.

        Include imports in local scopes. A type-only branch stays type-only
        inside nested definitions. Unknown guards retain both runtime paths.
        """
        from importlib.util import resolve_name

        runtime, static = set(), set()
        for node, checked in self._import_nodes():
            targets = static if checked else runtime
            if isinstance(node, ast.Import):
                targets.update(alias.name for alias in node.names)
            else:
                source = resolve_name("." * node.level + (node.module or ""), package)
                targets.add(source)
                targets.update(f"{source}.{alias.name}" for alias in node.names)
        return frozenset(runtime), frozenset(static - runtime)

    def _import_nodes(self):
        """Carry static guards across deferred function and class bodies."""
        pending = [(self.global_reference.node, False)]
        while pending:
            node, checked = pending.pop()
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                yield node, checked
            elif isinstance(node, ast.If) and not checked:
                arm = self._typing_arm(node.test)
                pending.extend((child, arm is True) for child in node.body)
                pending.extend((child, arm is False) for child in node.orelse)
            else:
                pending.extend(
                    (child, checked)
                    for child in ast.iter_child_nodes(node)
                    if isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case))
                )

    def attribute_writes(self, name):
        """Return matching stores/deletions from this immutable source snapshot."""
        if self._attribute_write_index is None:
            index = {}
            for node in ast.walk(self.global_reference.node):
                if isinstance(node, ast.Attribute) and isinstance(
                    node.ctx, (ast.Store, ast.Del)
                ):
                    index.setdefault(node.attr, []).append(node)
            self._attribute_write_index = {
                key: tuple(nodes) for key, nodes in index.items()
            }
        return self._attribute_write_index.get(name, ())

    def name_writes(self, pyname, name):
        """Return the stores/deletions of `name` that write the `pyname` binding

        A write in another scope counts when it resolves to the same binding,
        as under a ``global`` or ``nonlocal`` declaration.
        """
        if self._name_write_index is None:
            index = {}
            for node in ast.walk(self.global_reference.node):
                if isinstance(node, ast.Name) and isinstance(
                    node.ctx, (ast.Store, ast.Del)
                ):
                    index.setdefault(node.id, []).append(node)
            self._name_write_index = index
        return tuple(
            node
            for node in self._name_write_index.get(name, ())
            if self.context_for_node(node).environment.lookup(name) is pyname
        )

    def _sort_fragments(self):
        self.fragments.sort(key=attrgetter("start", "end", "depth"))
        self._fragment_positions = {
            id(fragment.context.source_node): position
            for position, fragment in enumerate(self.fragments)
        }

    def _complete(self):
        if not self._defer_bodies:
            return self
        self._defer_bodies = False
        while self._pending_bodies:
            self._materialize_body(next(iter(self._pending_bodies)))
        self._sort_fragments()
        return self

    def _materialize_body(self, key):
        node, environment, owner, depth = self._pending_bodies.pop(key)
        previous = self._branch_context
        self._branch_context = ()
        try:
            for statement in node.body:
                self._visit(statement, environment, owner, "function-body", depth + 1)
        finally:
            self._branch_context = previous

    def _materialize_at(self, offset):
        # Completing an outer body discovers nested declarations in the same
        # index; descend only into the body containing the requested source.
        while True:
            for key, (node, _, _, _) in self._pending_bodies.items():
                first = node.body[0]
                start = min(
                    self._span(part)[0]
                    for part in [first, *getattr(first, "decorator_list", ())]
                )
                _, end = self._span(node)
                if start <= offset < end:
                    self._materialize_body(key)
                    break
            else:
                return

    def _span(self, node):
        if not hasattr(node, "lineno"):
            return 0, len(self.source)
        return self.lines[node]

    def _record(self, node, environment, owner, role, depth, annotation=None):
        lineno = getattr(node, "lineno", _NO_LINENO)
        if lineno is _NO_LINENO and not isinstance(node, ast.Module):
            return None
        if annotation is None:
            context = SourceContext(
                environment, owner, node, role, branch_context=self._branch_context
            )
        else:
            context = SourceContext(
                environment,
                owner,
                node,
                role,
                annotation,
                (
                    self.alias_policy
                    if isinstance(annotation, _TYPE_ALIAS_TYPES)
                    else self.policy
                ),
                self._branch_context,
            )
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                self._annotation_name_contexts[id(node)] = context
        key = id(node)
        self.node_contexts[key] = context
        if lineno is not _NO_LINENO:
            start, end = self.lines[node]
            fragment = SourceFragment(start, end, depth, context)
            position = self._fragment_positions.get(key)
            if position is None:
                self._fragment_positions[key] = len(self.fragments)
                self.fragments.append(fragment)
            else:
                self.fragments[position] = fragment
        return context

    def absolute_import_roots(self):
        """Return absolute import roots from the existing declaration index."""
        roots = set()
        for fragment in self.fragments:
            node = fragment.context.source_node
            if isinstance(node, ast.Import):
                roots.update(alias.name.partition(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.partition(".")[0])
        return frozenset(roots)

    def class_layout(self, scope):
        """Read class layout and annotation origins from this indexed module."""
        from rope.base import evaluate, worder

        owner = scope.pyobject
        if owner.get_module() is not self.pymodule:
            raise ValueError("class layout scope belongs to another source module")
        node = owner.get_ast()
        if not isinstance(node, ast.ClassDef):
            raise TypeError("class layout requires a source class scope")
        start, end = self._span(node)
        body_start, _ = self._span(node.body[0])
        leading_decorators = getattr(node.body[0], "decorator_list", ())
        if leading_decorators:
            body_start = self.pymodule.lines.get_line_start(
                min(item.lineno for item in leading_decorators)
            )
        words = worder.Worder(self.source[start:body_start])
        name_offset = words.code_finder._find_first_non_space_char(
            words.get_word_range(0)[1]
        )
        name_start, name_end = words.get_word_range(name_offset)
        type_parameters = getattr(node, "type_params", ())
        insertion = (
            words.get_word_parens_range(name_start, "[", "]")[1]
            if type_parameters
            else name_end
        )
        next_token = words.code_finder._find_first_non_space_char(insertion)
        arguments = None
        if words.code_finder.code[next_token : next_token + 1] == "(":
            first, last = words.get_word_parens_range(insertion - 1)
            arguments = (start + first + 1, start + last - 1)
        colon_start = arguments[1] - start + 1 if arguments is not None else insertion
        colon = words.code_finder.code.index(":", colon_start)
        annotations = []
        for member in node.body:
            if not isinstance(member, ast.AnnAssign):
                continue
            annotation = member.annotation
            qualifier = (
                annotation.value
                if isinstance(annotation, ast.Subscript)
                else annotation
            )
            context = self.node_contexts[id(qualifier)]
            annotations.append(
                (
                    self._span(member),
                    evaluate.eval_node(context.environment, qualifier),
                    member.value is not None,
                )
            )
        return SourceClassLayout(
            region=(start, end),
            header=(start, body_start),
            header_end=start + colon + 1,
            body=(body_start, end),
            name_region=(start + name_start, start + name_end),
            bases_insertion_offset=start + insertion,
            arguments_region=arguments,
            keywords=tuple(self._span(keyword) for keyword in node.keywords),
            bases=tuple(self._span(base) for base in node.bases),
            base_bindings=tuple(
                (
                    self._span(base),
                    evaluate.eval_node(self.node_contexts[id(base)].environment, base),
                )
                for base in node.bases
            ),
            decorators=tuple(self._span(item) for item in node.decorator_list),
            type_parameters=tuple(
                (parameter.name, self._span(parameter)) for parameter in type_parameters
            ),
            annotated_bindings=tuple(annotations),
        )

    def decorator_bindings(self, scope):
        """Resolve decorator callees in their recorded source environments."""
        from rope.base import evaluate

        owner = scope.pyobject
        if owner.get_module() is not self.pymodule:
            raise ValueError("decorator scope belongs to another source module")
        decorators = getattr(owner.get_ast(), "decorator_list", ())
        callees = (
            item.func if isinstance(item, ast.Call) else item for item in decorators
        )
        return tuple(
            evaluate.eval_node(self.node_contexts[id(callee)].environment, callee)
            for callee in callees
        )

    def _accesses(self):
        if self._name_accesses is None:
            self._complete()
            names = {}
            members = set()
            for fragment in self.fragments:
                node = fragment.context.source_node
                if isinstance(node, ast.Name):
                    names.setdefault(node.id, []).append(fragment)
                elif isinstance(node, ast.Attribute):
                    members.add(node.attr)
            self._name_accesses = names, frozenset(members.union(names))
        return self._name_accesses

    def name_offsets(self, name):
        """Keep the token table for the lifetime of this source revision."""
        if self._token_offsets is None:
            self._token_offsets = codeanalyze._name_offsets(self.source)
        return self._token_offsets.get(name, ())

    def accessed_names(self):
        """Return identifiers used as names or attributes, excluding literal text."""
        return self._accesses()[1]

    def name_references(self, name, scope=None):
        """Return source reads, stores and deletions resolving to one lexical name."""
        if scope is None:
            scope = self.pymodule.get_scope()
        elif scope.pyobject.get_module() is not self.pymodule:
            raise ValueError("reference scope belongs to another source module")
        binding = scope.lookup(name)
        names, _ = self._accesses()
        return tuple(
            ref
            for ref in names.get(name, ())
            if ref.context.environment.lookup(name) is binding
        )

    def import_guard_edits(self, exceptions):
        """Unwrap module imports caught only by the specified exception classes.

        Leave success and cleanup clauses intact. Resolve handlers in their
        source environment so aliases work and shadowed builtins stay untouched.
        """
        from textwrap import dedent

        from rope.base import builtins, evaluate

        def matches(expr):
            if isinstance(expr, ast.Tuple):
                return bool(expr.elts) and all(matches(item) for item in expr.elts)
            if not isinstance(expr, (ast.Name, ast.Attribute)):
                return False
            binding = evaluate.eval_node(self.context_for_node(expr).environment, expr)
            if binding is None:
                return False
            origin = binding.get_object()
            return any(
                builtins._is_runtime_class(origin, kind, binding=binding)
                for kind in exceptions
            )

        edits = []
        for node in self.pymodule.get_ast().body:
            if (
                not isinstance(node, ast.Try)
                or node.orelse
                or node.finalbody
                or not node.handlers
                or not all(
                    isinstance(stmt, (ast.Import, ast.ImportFrom)) for stmt in node.body
                )
                or not all(matches(handler.type) for handler in node.handlers)
            ):
                continue
            first, last = node.body[0], node.body[-1]
            start = (
                self._span(first)[0]
                if first.lineno == node.lineno
                else self.pymodule.lines.get_line_start(node.lineno + 1)
            )
            end = self.pymodule.lines.get_line_end(last.end_lineno)
            replacement = tuple(dedent(self.source[start:end]).splitlines())
            edits.append((node.lineno, node.end_lineno, replacement))
        return tuple(edits)

    def import_contexts(self):
        """Pair each import with its module ownership and typing-only status."""
        scope = self.pymodule.get_scope()
        guards = dict(self._import_nodes())
        return tuple(
            (layout, context.structural_scope is scope, guards[context.source_node])
            for context, layout in self._import_declarations()
        )

    def import_layouts(self, *, scope=None):
        """Return all imports, or only statements directly in the requested body."""
        if scope is None:
            return tuple(layout for _, layout in self._import_declarations())
        if scope.pyobject.get_module() is not self.pymodule:
            raise ValueError("import scope belongs to another source module")
        return tuple(layout for _, layout in self._import_declarations(scope))

    def import_bindings(self, scope=None):
        """Group import declarations by the name bound in the requested scope.

        Preserve competing declarations. A single statement can bind names
        in multiple scopes through global and nonlocal directives.
        """
        if scope is None:
            scope = self.pymodule.get_scope()
        elif scope.pyobject.get_module() is not self.pymodule:
            raise ValueError("import scope belongs to another source module")
        bindings = {}
        for context, layout in self._import_declarations():
            owner = context._structural_scope
            for name, alias, _ in layout.aliases:
                if name == "*":
                    continue
                local = alias or name.partition(".")[0]
                if self._binding_owner(owner, local).resolve() is scope:
                    bindings.setdefault(local, []).append(layout)
        return {name: tuple(entries) for name, entries in bindings.items()}

    def _import_declarations(self, scope=None):
        from rope.base import worder

        self._complete()
        if scope is None:
            contexts = (fragment.context for fragment in self.fragments)
        else:
            contexts = (
                self.context_for_node(node)
                for node in scope.pyobject.get_ast().body
                if isinstance(node, (ast.Import, ast.ImportFrom))
            )
        for context in contexts:
            node = context.source_node
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            start, end = self._span(node)
            words = worder.Worder(self.source[start:end]).code_finder
            provider = None
            if isinstance(node, ast.ImportFrom):
                # The node already proves the grammar. Use Rope's lexical
                # source to locate the provider before the import keyword.
                keyword = words.code.rindex(
                    "import", 0, self._span(node.names[0])[0] - start
                )
                first = words._find_first_non_space_char(4)
                last = words._find_last_non_space_char(keyword - 1)
                provider = (start + first, start + last + 1)
            yield (
                context,
                SourceImportLayout(
                    (start, end),
                    provider,
                    node.module if isinstance(node, ast.ImportFrom) else None,
                    node.level if isinstance(node, ast.ImportFrom) else 0,
                    tuple(
                        (alias.name, alias.asname, self._span(alias))
                        for alias in node.names
                    ),
                    tuple(
                        (start + comma, start + comma + 1)
                        for left, right in zip(node.names, node.names[1:])
                        for comma in (
                            words.code.index(
                                ",",
                                self._span(left)[1] - start,
                                self._span(right)[0] - start,
                            ),
                        )
                    ),
                ),
            )

    def string_argument_candidates(self):
        """Return possible string arguments paired with the calling expression.

        Follow lexical assignments, retaining alternative definitions rather
        than choosing a runtime branch. The offset belongs to the call, not
        the alias definition, so clients can attribute each use to its caller.
        """
        self._complete()
        candidates = set()
        for fragment in self.fragments:
            call = fragment.context.source_node
            if not isinstance(call, ast.Call):
                continue
            pending = list(call.args)
            pending.extend(keyword.value for keyword in call.keywords)
            seen = set()
            while pending:
                node = pending.pop()
                if id(node) in seen:
                    continue
                seen.add(id(node))
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    candidates.add((self._span(call)[0], node.value))
                elif isinstance(node, ast.IfExp):
                    pending.extend((node.body, node.orelse))
                elif isinstance(node, (ast.Starred, ast.NamedExpr)):
                    pending.append(node.value)
                elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                    pending.extend(node.elts)
                elif isinstance(node, ast.Dict):
                    # A mapping iterated by a positional splat supplies keys.
                    # Retain both sides for aliases and nested mapping spreads.
                    pending.extend(key for key in node.keys if key is not None)
                    pending.extend(node.values)
                elif isinstance(node, ast.Name) and id(node) in self.node_contexts:
                    binding = self._argument_binding(node)
                    if isinstance(binding, SourceValueName):
                        binding = binding.source_pyname
                    if isinstance(binding, pynames.AssignedName):
                        pending.extend(
                            item.ast_node
                            for item in binding.assignments
                            if id(item.ast_node) in self.node_contexts
                        )
        return tuple(sorted(candidates))

    def string_mapping_arguments(
        self,
        callee,
        position,
        *,
        keyword=None,
        sequence_keywords=(),
        argument_selectors=(),
    ):
        """Read literal mapping arguments through the existing declaration index.

        Any keyword option also selects calls by imported name or a bare
        qualifier's member and provides source regions.
        Ambiguous calls retain their provenance without editable tokens.
        """
        include_call = keyword is not None or bool(
            sequence_keywords or argument_selectors
        )
        selected = []
        for fragment in self.fragments:
            call = fragment.context.source_node
            if not isinstance(call, ast.Call):
                continue
            arguments = []
            if 0 <= position < len(call.args):
                arguments.append(call.args[position])
            arguments.extend(
                item.value
                for item in call.keywords
                if keyword is not None and item.arg == keyword
            )
            unpacked = include_call and (
                any(isinstance(item, ast.Starred) for item in call.args)
                or any(item.arg is None for item in call.keywords)
            )
            if not arguments and not unpacked:
                continue
            binding = self._string_mapping_callee(call.func, callee, include_call)
            if binding is None:
                continue
            callee_binding, callee_member = binding
            argument = None if unpacked or len(arguments) > 1 else arguments[0]
            if argument is None:
                value, wrappers, entries, sequences = call, (), None, ()
            else:
                value, wrappers = self._literal_argument(
                    argument, unwrap=True, local=include_call
                )
                entries = self._string_mapping_entries(value)
                sequences = tuple(
                    self._string_sequence_argument(item)
                    for item in call.keywords
                    if item.arg in sequence_keywords
                )
            selected.append(
                SourceStringMapping(
                    self._span(value),
                    callee_binding,
                    wrappers,
                    entries,
                    key_regions=(
                        tuple(self._span(key) for key in value.keys)
                        if include_call and entries is not None
                        else ()
                    ),
                    call_region=self._span(call) if include_call else None,
                    structural_scope=(
                        fragment.context.structural_scope if include_call else None
                    ),
                    callee_member=callee_member,
                    sequence_arguments=sequences,
                    argument_region=(
                        self._span(argument)
                        if include_call and argument is not None
                        else None
                    ),
                    arguments=(
                        self._selected_call_arguments(call, argument_selectors)
                        if argument is not None and argument_selectors
                        else ()
                    ),
                )
            )
        return tuple(selected)

    def _selected_call_arguments(self, call, selectors):
        values = list(enumerate(call.args))
        values.extend((item.arg, item.value) for item in call.keywords)
        arguments = []
        for selector, value in values:
            if selector not in selectors:
                continue
            call_arity = None
            expression = value
            if isinstance(value, ast.Call):
                call_arity = len(value.args), len(value.keywords)
                expression = value.func
            arguments.append(
                SourceCallArgument(
                    selector,
                    self._span(value),
                    expression.id if isinstance(expression, ast.Name) else None,
                    (
                        self._argument_binding(expression)
                        if isinstance(expression, ast.Name)
                        or (
                            call_arity is not None
                            and isinstance(expression, ast.Attribute)
                        )
                        else None
                    ),
                    call_arity,
                )
            )
        return tuple(arguments)

    def _argument_binding(self, node):
        from rope.base import evaluate

        return evaluate.eval_node(self.node_contexts[id(node)].environment, node)

    def _string_mapping_callee(self, function, callee, include_call):
        if isinstance(function, ast.Name):
            if not include_call and function.id != callee:
                return None
            binding = self._argument_binding(function)
            if function.id == callee or (
                isinstance(binding, pynames.ImportedName)
                and binding.imported_name == callee
            ):
                return binding, None
        if (
            include_call
            and isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.attr == callee
        ):
            return self._argument_binding(function.value), function.attr
        return None

    def _literal_argument(self, value, *, unwrap, local):
        wrappers = []
        visited = set()
        while id(value) not in visited:
            visited.add(id(value))
            if isinstance(value, ast.Name):
                binding = self._argument_binding(value)
                if isinstance(binding, SourceValueName):
                    binding = binding.source_pyname
                if not isinstance(binding, pynames.AssignedName):
                    break
                if len(binding.assignments) != 1:
                    break
                assigned = binding.assignments[0].ast_node
                context = self.node_contexts.get(id(assigned))
                if context is None or (
                    local
                    and (
                        context.structural_scope
                        is not self.node_contexts[id(value)].structural_scope
                        or self._span(assigned)[0] >= self._span(value)[0]
                    )
                ):
                    break
                value = assigned
                continue
            if (
                unwrap
                and isinstance(value, ast.Call)
                and len(value.args) == 1
                and not value.keywords
            ):
                wrappers.append(self._argument_binding(value.func))
                value = value.args[0]
                continue
            break
        return value, tuple(wrappers)

    def _string_mapping_entries(self, value):
        if not isinstance(value, ast.Dict):
            return None
        entries = []
        for key, item in zip(value.keys, value.values):
            values = item.elts if isinstance(item, ast.Tuple) else (item,)
            if not (
                isinstance(key, ast.Constant)
                and isinstance(key.value, str)
                and all(
                    isinstance(part, ast.Constant) and isinstance(part.value, str)
                    for part in values
                )
            ):
                return None
            entries.append(
                (
                    key.value,
                    tuple(part.value for part in values),
                    tuple(self._span(part) for part in values),
                )
            )
        return tuple(entries)

    def _string_sequence_argument(self, keyword):
        value, _ = self._literal_argument(keyword.value, unwrap=False, local=True)
        tokens = (
            ()
            if isinstance(value, ast.Constant) and value.value is None
            else self._string_sequence_tokens(value, self._literal_strings(value))
        )
        return SourceStringSequence(
            keyword.arg, self._span(keyword.value), self._span(value), tokens
        )

    def _string_sequence_tokens(self, value, strings):
        if strings is None:
            return None
        return tuple(zip(strings, (self._span(item) for item in value.elts)))

    @staticmethod
    def _assignment_targets(node):
        if isinstance(node, ast.Assign):
            return node.targets
        if isinstance(node, _TYPE_ALIAS_TYPES):
            return (node.name,)
        return (node.target,)

    def _direct_declarations(self):
        """Keep competing declarations in source order, including unpacking."""
        if self._direct_names is None:
            names = {}
            for node in self.pymodule.get_ast().body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        if alias.name != "*":
                            name = alias.asname or alias.name.partition(".")[0]
                            names.setdefault(name, []).append((node, alias))
                elif isinstance(
                    node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    names.setdefault(node.name, []).append((node, None))
                elif isinstance(node, (ast.Assign, ast.AnnAssign, _TYPE_ALIAS_TYPES)):
                    if node.value is not None:
                        for target in self._assignment_targets(node):
                            for name, _ in nameanalyze.get_name_levels(target):
                                names.setdefault(name, []).append((node, target))
            self._direct_names = names
        return self._direct_names

    def direct_definition_names(self):
        """Direct module definitions, excluding imports and bare annotations."""
        return frozenset(
            name
            for name, entries in self._direct_declarations().items()
            if any(
                not isinstance(node, (ast.Import, ast.ImportFrom))
                for node, _ in entries
            )
        )

    def direct_binding_names(self):
        """Names bound directly in the module body, including imports."""
        return frozenset(self._direct_declarations())

    def direct_alias_name(self, name):
        """Follow simple aliases only while their captured binding is stable."""
        declarations = self._direct_declarations()
        while True:
            entries = declarations.get(name)
            if not entries:
                return name
            node, target = entries[-1]
            if not (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and isinstance(target, ast.Name)
                and isinstance(node.value, ast.Name)
            ):
                return name
            origin = node.value.id
            originals = declarations.get(origin)
            if originals and self._span(originals[-1][0])[0] >= self._span(node)[0]:
                return name
            name = origin

    @staticmethod
    def same_import(node, alias, other, item):
        """Compare one imported target and its local spelling."""
        return (
            type(other) is type(node)
            and item.name == alias.name
            and item.asname == alias.asname
            and (
                isinstance(node, ast.Import)
                or (node.level, node.module) == (other.level, other.module)
            )
        )

    def compatible_import(self, node, alias, other):
        """Can both imports share a binding without replacing its provider?"""
        return any(
            self.same_import(node, alias, other, item)
            or (
                isinstance(node, ast.Import)
                and isinstance(other, ast.Import)
                and item.asname is alias.asname is None
                and item.name.partition(".")[0] == alias.name.partition(".")[0]
            )
            for item in other.names
        )

    def competing_import_matches(self, node, alias):
        """Return None for no competitor, True for identical imports only."""
        if not any(item is alias for item in node.names):
            raise ValueError("alias does not belong to import")
        name = alias.asname or alias.name.partition(".")[0]
        found = None
        for other, item in self._direct_declarations().get(name, ()):
            if other is node and item is alias:
                continue
            if not self.same_import(node, alias, other, item):
                return False
            found = True
        return found

    def assignment_layouts(
        self,
        scope=None,
        *,
        name=None,
        resolve_values=False,
        include_string_tokens=False,
    ):
        """Return direct binding regions without reparsing the module source."""
        from rope.base import evaluate

        owner = self.pymodule if scope is None else scope.pyobject
        if owner.get_module() is not self.pymodule:
            raise ValueError("assignment scope belongs to another source module")
        assignments = []
        body = owner.get_ast().body
        for position, node in enumerate(body):
            if not (
                isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                or (_TYPE_ALIAS_TYPES and isinstance(node, _TYPE_ALIAS_TYPES))
            ):
                continue
            targets = self._assignment_targets(node)
            selected = tuple(
                (target.id, self._span(target))
                for target in targets
                if isinstance(target, ast.Name)
            )
            if name is not None and all(target != name for target, _ in selected):
                continue
            value = node.value
            strings = self._literal_strings(value)
            annotation = getattr(node, "annotation", None)
            root = value
            while isinstance(root, ast.Attribute):
                root = root.value
            # PEP 258 attaches a following string statement to a simple
            # assignment, independently of whitespace and physical lines.
            docstring = None
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and len(targets) == 1
                and isinstance(targets[0], (ast.Name, ast.Attribute))
                and position + 1 < len(body)
            ):
                following = body[position + 1]
                if (
                    isinstance(following, ast.Expr)
                    and isinstance(following.value, ast.Constant)
                    and isinstance(following.value.value, str)
                ):
                    docstring = self._span(following)
            assignments.append(
                SourceAssignmentLayout(
                    kind=type(node).__name__,
                    region=self._span(node),
                    targets=selected,
                    attribute_docstring=docstring,
                    value=self._span(value) if value is not None else None,
                    annotation=(
                        self._span(annotation) if annotation is not None else None
                    ),
                    value_binding=(
                        evaluate.eval_node(
                            self.node_contexts[id(value)].environment, value
                        )
                        if resolve_values and value is not None
                        else None
                    ),
                    root_binding=(
                        evaluate.eval_node(
                            self.node_contexts[id(root)].environment, root
                        )
                        if resolve_values and isinstance(root, ast.Name)
                        else None
                    ),
                    string_sequence=strings,
                    type_parameters=tuple(
                        (parameter.name, self._span(parameter))
                        for parameter in getattr(node, "type_params", ())
                    ),
                    string_tokens=(
                        self._string_sequence_tokens(value, strings)
                        if include_string_tokens
                        else None
                    ),
                )
            )
        return tuple(assignments)

    @staticmethod
    def _literal_strings(value):
        """Return the strings of a literal list, tuple or set, else None."""
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)) and all(
            isinstance(item, ast.Constant) and isinstance(item.value, str)
            for item in value.elts
        ):
            return tuple(item.value for item in value.elts)
        return None

    def assignment_string_sequence(self, name, scope=None, *, class_metadata=False):
        """Read a direct string-sequence declaration from the existing parse."""
        if scope is not None and class_metadata:
            raise ValueError("Select either an explicit scope or class metadata")
        if scope is not None and not isinstance(
            scope, (pyscopes.GlobalScope, pyscopes.ClassScope)
        ):
            raise TypeError("Assignment query requires a module or class scope")
        if scope is not None and scope.pyobject.get_module() is not self.pymodule:
            raise ValueError("Assignment scope belongs to another source module")
        module_body = self.pymodule.get_ast().body
        body = module_body if scope is None else scope.pyobject.get_ast().body
        visited = set()
        declared = False
        suffix = ()
        before = None
        forward = False
        while (id(body), name, before) not in visited:
            # Python binds the last direct assignment; a later ``+=`` extends
            # it and a bare annotation never rebinds an assigned name.
            found = False
            value = None
            extensions = []
            for statement in body:
                if (
                    before is not None
                    and (statement.lineno, statement.col_offset) >= before
                    and found
                ):
                    break
                if isinstance(statement, ast.AugAssign):
                    if (
                        found
                        and isinstance(statement.target, ast.Name)
                        and statement.target.id == name
                    ):
                        extensions.append(statement)
                    continue
                if isinstance(statement, ast.Assign):
                    targets = statement.targets
                elif isinstance(statement, ast.AnnAssign):
                    targets = (statement.target,)
                else:
                    continue
                if not any(
                    isinstance(target, ast.Name) and target.id == name
                    for target in targets
                ) or (found and statement.value is None):
                    continue
                found = True
                declaration = statement
                if (
                    before is not None
                    and (statement.lineno, statement.col_offset) >= before
                ):
                    forward = True
                value = statement.value
                extensions = []
            if not found:
                if class_metadata and not declared:
                    class_metadata = False
                    classes = [
                        node for node in module_body if isinstance(node, ast.ClassDef)
                    ]
                    if len(classes) == 1:
                        body = classes[0].body
                        continue
                return () if declared else None
            visited.add((id(body), name, before))
            declared = True
            extended = ()
            for extension in extensions:
                items = self._literal_strings(extension.value)
                if not isinstance(extension.op, ast.Add) or items is None:
                    return ()
                extended += items
            suffix = extended + suffix
            if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
                items = self._literal_strings(value)
                return () if forward or items is None else items + suffix
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id in {"tuple", "list", "set", "frozenset"}
                and len(value.args) == 1
                and not value.keywords
            ):
                value = value.args[0]
            if not isinstance(value, ast.Name):
                return ()
            name = value.id
            # References read the binding at the declaration, not at the end
            # of the module. Follow a forward-only reference only to report a
            # cycle; it cannot supply a value.
            before = declaration.lineno, declaration.col_offset
            body = module_body
        raise ValueError("Cyclic native string-sequence declaration: %s" % name)

    def context_at(self, offset):
        self._materialize_at(offset)
        matched = [item for item in self.fragments if item.start <= offset < item.end]
        if matched:
            return max(
                matched, key=lambda item: (item.depth, -item.end + item.start)
            ).context
        scope = self.pymodule.get_scope().get_structural_scope_for_offset(offset)
        return SourceContext(scope, scope, self.pymodule.get_ast(), "structure")

    def context_for_node(self, node):
        if (
            id(node) not in self.node_contexts
            and hasattr(node, "lineno")
            and id(node) in self._module_node_ids()
        ):
            self._materialize_at(self._span(node)[0])
        return self.node_contexts.get(id(node))

    def _module_node_ids(self):
        # Why: a node from another AST (another module, or a consumer's own
        # parse of this text) carries positions that do not belong to this
        # source; it can never be recorded here, and spanning it reads
        # arbitrary bytes, possibly inside a UTF-8 code point.
        if self._node_ids is None:
            self._node_ids = frozenset(
                id(node) for node in ast.walk(self.pymodule.get_ast())
            )
        return self._node_ids

    def binding_for_token(self, offset):
        self._materialize_at(offset)
        for start, end, binding in self.token_bindings:
            if start <= offset < end:
                if isinstance(binding, tuple):
                    owner, name = binding
                    return owner.resolve().get_names().get(name)
                return binding
        return None

    def import_name_at(self, offset):
        """Return the `SourceImportName` whose text holds `offset`, or None.

        The position after the last character of a name belongs to it, too. The
        module that a ``from`` statement reads is not such a name: it binds
        nothing.
        """
        from rope.base import pynamesdef

        if not self.source[offset : offset + 1].isidentifier():
            offset -= 1
        self._materialize_at(offset)
        for region, node, alias, environment in self._import_aliases.values():
            if region[0] <= offset < region[1]:
                break
        else:
            return None
        start, end = region
        if alias.asname is not None:
            local = _LAST_WORD.search(self.source, start, end).start()
            if offset >= local:
                return SourceImportName(
                    region, binds=True, bound=environment.lookup(alias.asname)
                )
        written = _DOTTED_NAME.match(self.source, start, end)
        if offset >= written.end():
            return None
        binds = alias.asname is None
        if isinstance(node, ast.ImportFrom):
            if alias.name == "*":
                return None
            origin = pynamesdef.ImportedModule(
                self.pymodule, node.module or "", node.level
            )
            return SourceImportName(
                region,
                imported=pynamesdef.ImportedName(origin, alias.name),
                binds=binds,
                bound=environment.lookup(alias.name) if binds else None,
                aliased=not binds,
            )
        parts = alias.name.split(".")
        depth = self.source.count(".", start, offset)
        imported, package = (
            (
                pynamesdef.ImportedModule(self.pymodule, ".".join(parts[:count]))
                if count
                else None
            )
            for count in (depth + 1, depth)
        )
        binds = binds and depth == 0
        return SourceImportName(
            region,
            imported=imported,
            package=package,
            binds=binds,
            bound=environment.lookup(parts[0]) if binds else None,
            dotted=binds and len(parts) > 1,
            aliased=alias.asname is not None,
        )

    def callable_for_node(self, node):
        self.context_for_node(node)
        return self.source_callables.get(id(node))

    def comprehension_scope(self, node):
        self.context_for_node(node)
        return self.comprehensions.get(id(node))

    def prepare_header_bindings(self, scope=None):
        if self.state == "FROZEN" and not self._preparing_headers:
            self._preparing_headers = True
            try:
                if scope is not None:
                    owner = self._owners_by_node.get(id(scope.pyobject.get_ast()))
                    if owner is not None and (
                        owner.header_slots or owner.redirected_headers
                    ):
                        owner._scope = scope
                        owner.resolve()
                else:
                    for owner in self.owner_references:
                        if (
                            owner.header_slots or owner.redirected_headers
                        ) and owner.get_kind() in ("Module", "Class"):
                            owner.resolve()
            finally:
                self._preparing_headers = False

    def opaque_references(self):
        known = {id(reference.node) for reference in self._opaque_references}
        for context in self._annotation_name_contexts.values():
            node = context.source_node
            if id(node) not in known:
                binding = context.environment.lookup(node.id)
                if isinstance(binding, OpaqueSourceName):
                    self._opaque_references.append(
                        OpaqueReference(node, context, binding)
                    )
                    known.add(id(node))
        return tuple(self._opaque_references)

    @staticmethod
    def _cast_operand(call):
        """Return the quoted operand `call` would have if it were a typing.cast."""
        operand = (
            call.args[0]
            if call.args
            else next((kw.value for kw in call.keywords if kw.arg == "typ"), None)
        )
        if not isinstance(operand, (ast.Constant, ast.Subscript, ast.BinOp)):
            return None
        if not any(
            isinstance(part, ast.Constant) and isinstance(part.value, str)
            for part in ast.walk(operand)
        ):
            return None
        return operand

    def _is_cast(self, call):
        """Tell whether `call` resolves to typing.cast"""
        from rope.base import builtins, evaluate

        if call not in self._cast_calls:
            environment = self.context_for_node(call).environment
            binding = evaluate.eval_node(environment, call.func)
            self._cast_calls[call] = binding is not None and builtins._is_runtime_form(
                binding.get_object(), typing.cast
            )
        return self._cast_calls[call]

    def quoted_annotation_references(self, name):
        """Index native type operands in quoted annotations, never literal values."""
        self._complete()
        cache = getattr(self, "_quoted_reference_cache", None)
        if cache is None:
            cache = self._quoted_reference_cache = {}
        if name in cache:
            return cache[name]
        references = []
        for node, _ in self._annotation_roots(name):
            context = self.context_for_node(node)
            references.extend(
                self._quoted_type_operands(node, self.source, None, context, name)
            )
        cache[name] = tuple(references)
        return cache[name]

    def exported_name_references(self, name):
        """Locate the entries of the module's ``__all__`` that spell `name`"""
        self._complete()
        references = []
        for entry in self._export_entries():
            if entry.value != name:
                continue
            region = self._literal_text_region(entry)
            if region is not None:
                references.append(
                    (*region, *region, self.context_for_node(entry), name)
                )
        return tuple(references)

    def _export_entries(self):
        """Yield the strings that module-level statements put in ``__all__``"""

        def is_exports(node):
            return isinstance(node, ast.Name) and node.id == "__all__"

        pending = list(self.pymodule.get_ast().body)
        while pending:
            node = pending.pop()
            if isinstance(node, ast.Assign):
                if any(is_exports(target) for target in node.targets):
                    yield from self._sequence_entries(node.value)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                if is_exports(node.target):
                    yield from self._sequence_entries(node.value)
            elif isinstance(node, ast.Expr):
                call = node.value
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and is_exports(call.func.value)
                ):
                    if call.func.attr == "extend":
                        for argument in call.args:
                            yield from self._sequence_entries(argument)
                    elif call.func.attr in {"append", "insert", "remove"}:
                        yield from filter(self._is_string, call.args)
            elif not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                pending.extend(
                    child
                    for child in ast.iter_child_nodes(node)
                    if not isinstance(child, ast.expr)
                )

    @staticmethod
    def _is_string(node):
        return isinstance(node, ast.Constant) and isinstance(node.value, str)

    def _sequence_entries(self, value):
        """Yield the strings that are items of a literal sequence"""
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            for item in value.elts:
                if isinstance(item, ast.Starred):
                    yield from self._sequence_entries(item.value)
                elif self._is_string(item):
                    yield item
        elif isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            yield from self._sequence_entries(value.left)
            yield from self._sequence_entries(value.right)

    def _literal_text_region(self, node):
        """Return the region between the quotes of a string, or None

        Adjacent literals form one region, from the first opening quote to the
        last closing one. No region exists when those quotes differ or when a
        comment stands between the literals.
        """
        start, end = self.lines[node]
        # The parentheses let a literal continue on the next line.
        text = f"({self.source[start:end]})"
        lines = codeanalyze.SourceLinesAdapter(text)
        literals = []
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                return None
            if token.type == tokenize.STRING:
                left = lines.get_line_start(token.start[0]) + token.start[1]
                literals.append((left, token.string))
        quotes = [
            re.match(r"[A-Za-z]*(\"{3}|'{3}|\"|')", literal)[1]
            for _, literal in literals
        ]
        if not literals or quotes[0] != quotes[-1]:
            return None
        first, opening = literals[0]
        last, closing = literals[-1]
        return (
            start - 1 + first + opening.index(quotes[0]) + len(quotes[0]),
            start - 1 + last + len(closing) - len(quotes[-1]),
        )

    def quoted_annotation_lines(self):
        """Locate annotation roots containing strings in type positions."""
        self._complete()
        return tuple(
            node.lineno
            for node, strings in self._annotation_roots()
            if strings
            and any(
                self._quoted_type_operands(
                    node, self.source, None, self.context_for_node(node), None
                )
            )
        )

    def _annotation_roots(self, name=None):
        """Yield annotation roots with their strings, spelling `name` if given

        A call is resolved only after its strings are selected: the inference
        costs far more than the text test.
        """
        roots = getattr(self, "_quoted_annotation_roots", None)
        if roots is None:
            self._cast_calls = {}
            root_nodes = []
            for node in ast.walk(self.pymodule.get_ast()):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    arguments = (
                        node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                    )
                    arguments += [
                        arg
                        for arg in (node.args.vararg, node.args.kwarg)
                        if arg is not None
                    ]
                    root_nodes.extend(
                        (arg.annotation, None)
                        for arg in arguments
                        if arg.annotation is not None
                    )
                    if node.returns is not None:
                        root_nodes.append((node.returns, None))
                elif isinstance(node, ast.Call):
                    operand = self._cast_operand(node)
                    if operand is not None:
                        root_nodes.append((operand, node))
                elif isinstance(node, ast.AnnAssign):
                    root_nodes.append((node.annotation, None))
                elif isinstance(node, _TYPE_ALIAS_TYPES):
                    root_nodes.append((node.value, None))
            roots = self._quoted_annotation_roots = tuple(
                (
                    node,
                    tuple(
                        part.value
                        for part in ast.walk(node)
                        if isinstance(part, ast.Constant)
                        and isinstance(part.value, str)
                    ),
                    call,
                )
                for node, call in root_nodes
            )
        for node, strings, call in roots:
            if name is not None and not any(name in value for value in strings):
                continue
            if call is None or self._is_cast(call):
                yield node, strings

    @staticmethod
    def annotation_arguments(node, environment):
        """Separate type operands from runtime values using the resolved origin."""
        from rope.base import builtins, evaluate

        binding = evaluate.eval_node(environment, node.value)
        origin = None if binding is None else binding.get_object()
        arguments = (
            node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        )
        if builtins._is_runtime_form(origin, typing.Literal):
            return (), arguments
        if builtins._is_runtime_class(
            origin, typing.Annotated
        ) or builtins._is_runtime_form(origin, typing.Annotated):
            return arguments[:1], arguments[1:]
        return arguments, ()

    def _quoted_type_operands(self, node, source, coordinates, context, name):
        from rope.base import builtins, evaluate

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if name is None:
                yield node
                return
            if name not in node.value:
                return
            try:
                expression = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                return
            positions = (
                self.lines
                if coordinates is None
                else codeanalyze.ASTLinesAdapter(source)
            )
            start, end = positions[node]
            token = source[start:end]
            opening = next(index for index, char in enumerate(token) if char in "\"'")
            quote = token[opening : opening + 3]
            if quote not in ("'''", '"""'):
                quote = token[opening]
            prefix = token[: opening + len(quote)]
            body = token[len(prefix) : -len(quote)]
            mapped = []
            previous = ""
            first = 0
            for cut in range(1, len(body) + 1):
                try:
                    decoded = ast.literal_eval(prefix + body[:cut] + quote)
                except SyntaxError:
                    continue
                if not node.value.startswith(decoded) or len(decoded) <= len(previous):
                    continue
                left, right = start + len(prefix) + first, start + len(prefix) + cut
                physical = (
                    (left, right)
                    if coordinates is None
                    else (coordinates[left][0], coordinates[right - 1][1])
                )
                mapped.extend([physical] * (len(decoded) - len(previous)))
                previous, first = decoded, cut
            if previous != node.value or len(mapped) != len(node.value):
                raise exceptions.RefactoringError(
                    "Quoted type has no exact native literal source mapping."
                )
            yield from self._quoted_type_operands(
                expression, node.value, mapped, context, name
            )
            return
        if isinstance(node, (ast.Name, ast.Attribute)):
            if (
                coordinates is not None
                and (node.id if isinstance(node, ast.Name) else node.attr) == name
            ):
                positions = codeanalyze.ASTLinesAdapter(source)
                first, last = positions[node]
                word = last - len(name)
                yield (
                    coordinates[word][0],
                    coordinates[last - 1][1],
                    coordinates[first][0],
                    coordinates[last - 1][1],
                    context,
                    ast.unparse(node),
                )
            if isinstance(node, ast.Attribute):
                yield from self._quoted_type_operands(
                    node.value, source, coordinates, context, name
                )
            return
        if isinstance(node, ast.Subscript):
            yield from self._quoted_type_operands(
                node.value, source, coordinates, context, name
            )
            arguments, _ = self.annotation_arguments(node, context.environment)
            for argument in arguments:
                yield from self._quoted_type_operands(
                    argument, source, coordinates, context, name
                )
        elif isinstance(node, ast.Call):
            forward_ref = typing.ForwardRef
            binding = evaluate.eval_node(context.environment, node.func)
            origin = None if binding is None else binding.get_object()
            attribute = None
            if binding is None and isinstance(node.func, ast.Attribute):
                binding = evaluate.eval_node(context.environment, node.func.value)
                attribute = node.func.attr
            if (
                builtins._is_runtime_class(
                    origin, forward_ref, binding=binding, attribute=attribute
                )
                and node.args
            ):
                yield from self._quoted_type_operands(
                    node.args[0], source, coordinates, context, name
                )
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            for operand in (node.left, node.right):
                yield from self._quoted_type_operands(
                    operand, source, coordinates, context, name
                )
        elif isinstance(node, (ast.Tuple, ast.List)):
            for operand in node.elts:
                yield from self._quoted_type_operands(
                    operand, source, coordinates, context, name
                )

    def children_of(self, environment):
        self._complete()
        if isinstance(environment, BindingEnvironment):
            return tuple(environment.children)
        return tuple(
            candidate
            for candidate in self.environments
            if _resolved(candidate.parent) is environment
        )

    def _capture(self, environment):
        if isinstance(environment, TypeAliasEnvironment):
            return environment.capture_parent
        if isinstance(environment, AnnotationEnvironment):
            if environment.generic_names:
                capture = AnnotationEnvironment(
                    self,
                    environment.node,
                    environment.capture_parent,
                    environment.structural_reference,
                    environment.policy,
                    environment.generic_names,
                    environment.candidates,
                )
                capture.opaque_names = environment.opaque_names
                return self._environment(capture)
            return environment.capture_parent
        if (
            isinstance(environment, _GenericOwnerEnvironment)
            and environment.kind == "Class"
        ):
            return _PropagationView(environment.parent)
        if isinstance(environment, TypeParameterEnvironment):
            return _PropagationView(environment)
        if (
            isinstance(environment, _StructuralReference)
            and environment.get_kind() == "Class"
        ):
            return self._capture(environment.entry)
        return environment

    def _candidate_environments(self, environment):
        result = []
        while environment is not None:
            if environment not in result:
                result.append(environment)
            environment = environment.parent
        if self.global_reference not in result:
            result.append(self.global_reference)
        return result

    def _environment(self, environment):
        self.environments.append(environment)
        if isinstance(environment.parent, BindingEnvironment):
            environment.parent.children.append(environment)
        return environment

    def _token(self, node, name, binding):
        start = self._span(node)[0]
        while self.source[start : start + 1] == "*":
            start += 1
        self.token_bindings.append((start, start + len(name), binding))

    def _generic_names(self, environment):
        names = set()
        while environment is not None:
            if isinstance(environment, TypeParameterEnvironment):
                names.update(environment.names)
            environment = environment.parent
        return names

    def _class_fallback(self, reference, name):
        names, globals_, nonlocals = self._class_lexical_symbols(reference.node)
        if name in globals_ or (name in names and name not in nonlocals):
            return self.global_reference
        return _PropagationView(reference.entry)

    def _class_lexical_symbols(self, node):
        cached = self._class_symbols.get(id(node))
        if cached is None:
            cached = self._class_symbols[id(node)] = self._lexical_symbols(node.body)
        return cached

    def _lexical_symbols(self, statements):
        names, globals_, nonlocals = set(), set(), set()

        def visit(expression):
            if isinstance(expression, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(expression.name)
                headers = expression.decorator_list + expression.args.defaults
                headers += [
                    value for value in expression.args.kw_defaults if value is not None
                ]
                if self.policy.mode == "eager":
                    arguments = (
                        expression.args.posonlyargs
                        + expression.args.args
                        + expression.args.kwonlyargs
                    )
                    arguments += [
                        arg
                        for arg in (expression.args.vararg, expression.args.kwarg)
                        if arg is not None
                    ]
                    headers += [
                        arg.annotation
                        for arg in arguments
                        if arg.annotation is not None
                    ]
                    if expression.returns is not None:
                        headers.append(expression.returns)
                for header in headers:
                    visit(header)
                return
            if isinstance(expression, ast.ClassDef):
                names.add(expression.name)
                for header in expression.decorator_list + expression.bases:
                    visit(header)
                for keyword in expression.keywords:
                    visit(keyword.value)
                return
            if isinstance(expression, ast.Lambda):
                for default in expression.args.defaults + [
                    value for value in expression.args.kw_defaults if value is not None
                ]:
                    visit(default)
                return
            if isinstance(
                expression, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
            ):
                visit(expression.generators[0].iter)
                return
            if isinstance(expression, ast.Name) and isinstance(
                expression.ctx, (ast.Store, ast.Del)
            ):
                names.add(expression.id)
            elif isinstance(expression, ast.Global):
                globals_.update(expression.names)
            elif isinstance(expression, ast.Nonlocal):
                nonlocals.update(expression.names)
            elif isinstance(expression, (ast.Import, ast.ImportFrom)):
                names.update(
                    alias.asname or alias.name.split(".")[0]
                    for alias in expression.names
                )
            elif isinstance(expression, ast.ExceptHandler) and expression.name:
                names.add(expression.name)
            elif (
                isinstance(expression, (ast.MatchAs, ast.MatchStar)) and expression.name
            ):
                names.add(expression.name)
            elif isinstance(expression, ast.MatchMapping) and expression.rest:
                names.add(expression.rest)
            for child in ast.iter_child_nodes(expression):
                visit(child)

        for statement in statements:
            visit(statement)
        return names, globals_, nonlocals

    def _class_binding_before(self, node, name, expression):
        status = "absent"
        for statement in node.body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                headers = list(statement.decorator_list) + list(statement.args.defaults)
                headers.extend(
                    value for value in statement.args.kw_defaults if value is not None
                )
                if self.policy.mode == "eager":
                    arguments = statement.args.posonlyargs + statement.args.args
                    arguments += (
                        [statement.args.vararg]
                        if statement.args.vararg is not None
                        else []
                    )
                    arguments += statement.args.kwonlyargs
                    arguments += (
                        [statement.args.kwarg]
                        if statement.args.kwarg is not None
                        else []
                    )
                    headers.extend(
                        arg.annotation
                        for arg in arguments
                        if arg.annotation is not None
                    )
                    if statement.returns is not None:
                        headers.append(statement.returns)
                for header in headers:
                    if expression is header:
                        if self._header_binding_status(header, name) != "absent":
                            return "ambiguous"
                        return status
                    if expression is not None and statement.lineno > expression.lineno:
                        break
                    header_status = self._header_binding_status(header, name)
                    if header_status != "absent":
                        status = header_status
                if expression is not None and statement.lineno >= expression.lineno:
                    break
                if statement.name == name:
                    status = "bound"
                continue
            if expression is not None and statement.lineno >= expression.lineno:
                break
            if isinstance(statement, ast.ClassDef):
                if statement.name == name:
                    status = "bound"
                continue
            if _TYPE_ALIAS_TYPES and isinstance(statement, _TYPE_ALIAS_TYPES):
                if statement.name.id == name:
                    status = "bound"
                continue
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                if isinstance(statement, ast.AnnAssign) and statement.value is None:
                    continue
                targets = (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                )
                if any(
                    isinstance(child, ast.Name)
                    and child.id == name
                    and isinstance(child.ctx, ast.Store)
                    for target in targets
                    for child in ast.walk(target)
                ):
                    status = "bound"
                continue
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                if any(
                    (alias.asname or alias.name.split(".")[0]) == name
                    for alias in statement.names
                ):
                    status = "bound"
                continue
            if isinstance(statement, ast.Delete):
                if any(
                    isinstance(child, ast.Name) and child.id == name
                    for child in ast.walk(statement)
                ):
                    status = "absent"
                continue
            if name in self._lexical_symbols([statement])[0]:
                status = "ambiguous"
        return status

    def _header_binding_status(self, expression, name):
        if isinstance(expression, ast.NamedExpr) and expression.target.id == name:
            return "bound"
        if isinstance(expression, ast.Lambda):
            expressions = expression.args.defaults + [
                value for value in expression.args.kw_defaults if value is not None
            ]
            statuses = [
                self._header_binding_status(value, name) for value in expressions
            ]
            return next(
                (status for status in reversed(statuses) if status != "absent"),
                "absent",
            )
        if any(
            isinstance(child, ast.NamedExpr) and child.target.id == name
            for child in ast.walk(expression)
        ):
            return "ambiguous"
        return "absent"

    def _binding_owner(self, owner, name):
        if owner.parent is None:
            return owner
        _, globals_, nonlocals = self._class_lexical_symbols(owner.node)
        if name in globals_:
            return self.global_reference
        if name not in nonlocals:
            return owner
        outer = owner.parent
        while outer is not None:
            if outer.get_kind() == "Function":
                names, outer_globals, outer_nonlocals = self._class_lexical_symbols(
                    outer.node
                )
                args = outer.node.args
                parameters = args.posonlyargs + args.args + args.kwonlyargs
                parameters += [
                    arg for arg in (args.vararg, args.kwarg) if arg is not None
                ]
                locals_ = names | {arg.arg for arg in parameters}
                if (
                    name in locals_
                    and name not in outer_globals
                    and name not in outer_nonlocals
                ):
                    return outer
            outer = outer.parent
        raise exceptions.RefactoringError(
            "Cannot resolve the declared nonlocal source binding."
        )

    def _register_header_binding(self, owner, target, value):
        declaring = self._binding_owner(owner, target.id)
        declaring.header_slots.setdefault(target.id, []).append(
            pynames.AssignmentValue(value, branch_context=self._branch_context)
        )
        if declaring is not owner:
            owner.redirected_headers[target.id] = declaring
        self._token(target, target.id, (declaring, target.id))
        return declaring

    def _typeparams(self, node, entry, owner, depth, visit_expressions=True):
        parameters = getattr(node, "type_params", ())
        if not parameters:
            return entry
        environment = self._environment(
            TypeParameterEnvironment(self, node, entry, owner, "TypeParameters")
        )
        for parameter in parameters:
            name = parameter.name
            binding = TypeParameterName(environment, name, parameter)
            environment.names[name] = binding
            self._record(parameter, environment, owner, "type-parameter-token", depth)
            self._token(parameter, name, binding)
        if visit_expressions:
            for parameter in parameters:
                for field in ("bound", "default_value"):
                    expression = getattr(parameter, field, None)
                    if expression is not None:
                        self._visit(
                            expression,
                            environment,
                            owner,
                            "type-parameter-expression",
                            depth + 1,
                        )
        return environment

    def _visit(self, node, environment, owner, role, depth, annotation=None):
        previous = self._branch_context
        if type(node).__name__ in (
            "For",
            "AsyncFor",
            "While",
            "Try",
            "TryStar",
            "Match",
        ):
            self._branch_context = previous + ((node, None),)
        try:
            return self._visit_node(node, environment, owner, role, depth, annotation)
        finally:
            self._branch_context = previous

    def _visit_node(self, node, environment, owner, role, depth, annotation=None):
        if node is None:
            return
        self._record(node, environment, owner, role, depth, annotation)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                self._import_aliases[id(alias)] = (
                    self._span(alias),
                    node,
                    alias,
                    environment,
                )
        if isinstance(node, ast.AnnAssign):
            self._visit(node.target, environment, owner, role, depth + 1)
            self._visit(
                node.annotation,
                environment,
                owner,
                "variable-annotation",
                depth + 1,
                node,
            )
            if node.value is not None:
                self._visit(node.value, environment, owner, role, depth + 1)
            return
        if isinstance(node, ast.If):
            self._visit(node.test, environment, owner, role, depth + 1, annotation)
            previous = self._branch_context
            try:
                for arm, statements in ((True, node.body), (False, node.orelse)):
                    self._branch_context = previous + ((node, arm),)
                    for statement in statements:
                        self._visit(
                            statement, environment, owner, role, depth + 1, annotation
                        )
            finally:
                self._branch_context = previous
            return
        cls = node.__class__
        kind = _NODE_KINDS.get(cls, -1)
        if kind < 0:
            kind = _classify_node(node)
        if kind == _KIND_FUNCTION:
            self._function(node, environment, owner, depth)
            return
        if kind == _KIND_TYPEALIAS:
            generic = self._typeparams(
                node, environment, owner, depth + 1, visit_expressions=False
            )
            alias_environment = self._environment(
                TypeAliasEnvironment(self, node, environment, generic, owner)
            )
            self._visit(node.name, environment, owner, "type-alias-name", depth + 1)
            for parameter in node.type_params:
                for field in ("bound", "default_value"):
                    expression = getattr(parameter, field, None)
                    if expression is not None:
                        self._visit(
                            expression,
                            alias_environment,
                            owner,
                            "type-parameter-expression",
                            depth + 2,
                            node,
                        )
            self._visit(
                node.value,
                alias_environment,
                owner,
                "type-alias-value",
                depth + 1,
                node,
            )
            return
        if kind == _KIND_CLASS:
            class_owner = _StructuralReference(self, node, owner, environment)
            self.owner_references.append(class_owner)
            self._owners_by_node[id(node)] = class_owner
            generic = self._typeparams(node, environment, class_owner, depth + 1)
            for expression in node.decorator_list:
                self._visit(expression, environment, owner, "decorator", depth + 1)
            for expression in node.bases:
                self._visit(expression, generic, class_owner, "class-base", depth + 1)
            for keyword in node.keywords:
                self._visit(
                    keyword.value, generic, class_owner, "class-keyword", depth + 1
                )
            body_env = class_owner
            if self._generic_names(generic):
                body_env = self._environment(
                    _GenericOwnerEnvironment(self, node, generic, class_owner, "Class")
                )
            self._record(node, body_env, class_owner, "class-body", depth)
            for statement in node.body:
                self._visit(statement, body_env, class_owner, "class-body", depth + 1)
            return
        if kind == _KIND_LAMBDA:
            self._lambda(node, environment, owner, depth, annotation)
            return
        if kind == _KIND_COMPREHENSION:
            self._comprehension(node, environment, owner, depth, annotation)
            return
        if kind == _KIND_WALRUS:
            target_env = environment
            while isinstance(target_env, ComprehensionBindingScope):
                target_env = target_env.parent
            if isinstance(target_env, BindingEnvironment) and not isinstance(
                target_env, AnnotationEnvironment
            ):
                if node.target.id not in target_env.names:
                    target_env.names[node.target.id] = SourceLocalName(
                        target_env, node.target.id, node.target
                    )
                self._token(
                    node.target, node.target.id, target_env.names[node.target.id]
                )
            elif isinstance(target_env, _StructuralReference):
                target_env = self._register_header_binding(
                    target_env, node.target, node.value
                )
            elif (
                isinstance(target_env, AnnotationEnvironment)
                and target_env.policy.mode == "eager"
            ):
                declaring = target_env.parent
                while isinstance(declaring, BindingEnvironment):
                    declaring = declaring.parent
                if isinstance(declaring, _StructuralReference):
                    target_env = self._register_header_binding(
                        declaring, node.target, node.value
                    )
            self._visit(
                node.target,
                target_env,
                owner,
                "named-expression-target",
                depth + 1,
                annotation,
            )
            self._visit(node.value, environment, owner, role, depth + 1, annotation)
            return
        child_depth = depth + 1
        visit = self._visit
        spec = _CHILD_SPECS.get(cls)
        if spec is None:
            spec = _child_spec(node)
        for name, is_list in spec:
            value = getattr(node, name)
            if is_list:
                for item in value:
                    if isinstance(item, ast.AST):
                        visit(item, environment, owner, role, child_depth, annotation)
            elif isinstance(value, ast.AST):
                visit(value, environment, owner, role, child_depth, annotation)

    def _function(self, node, entry, parent_owner, depth):
        owner = _StructuralReference(self, node, parent_owner, entry)
        self.owner_references.append(owner)
        self._owners_by_node[id(node)] = owner
        generic = self._typeparams(node, entry, owner, depth + 1)
        args = node.args
        parameters = args.posonlyargs + args.args + args.kwonlyargs
        parameters += [arg for arg in (args.vararg, args.kwarg) if arg is not None]
        for parameter in parameters:
            self._record(parameter, owner, owner, "formal-token", depth + 1)
            # Positional-only and keyword-only formals of ordinary functions
            # resolve through the function scope's parameter protocol
            # (get_parameters), which models every parameter category.
            self._token(parameter, parameter.arg, (owner, parameter.arg))
        for expression in node.decorator_list:
            self._visit(expression, entry, parent_owner, "decorator", depth + 1)
        for expression in args.defaults + [
            value for value in args.kw_defaults if value is not None
        ]:
            self._visit(expression, entry, parent_owner, "function-default", depth + 1)
        annotated_parameters = args.posonlyargs + args.args
        annotated_parameters += [args.vararg] if args.vararg is not None else []
        annotated_parameters += args.kwonlyargs
        annotated_parameters += [args.kwarg] if args.kwarg is not None else []
        annotations = [
            (arg.annotation, "parameter-annotation") for arg in annotated_parameters
        ]
        annotations.append((node.returns, "return-annotation"))
        future_annotations = self.future_annotations
        if future_annotations:
            resolver = self.global_reference
            own_parameters = getattr(node, "type_params", ())
            names = set(generic.names) if own_parameters else set()
            candidates = (
                (generic, self.global_reference)
                if own_parameters
                else (self.global_reference,)
            )
        else:
            resolver = generic
            names = self._generic_names(generic)
            candidates = None
        for expression, role in annotations:
            if expression is None:
                continue
            annotation_env = self._environment(
                AnnotationEnvironment(
                    self, expression, resolver, owner, self.policy, names, candidates
                )
            )
            self._visit(expression, annotation_env, owner, role, depth + 2, node)
        body_env = owner
        if self._generic_names(generic):
            body_env = self._environment(
                _GenericOwnerEnvironment(self, node, generic, owner, "Function")
            )
        previous = self._branch_context
        self._branch_context = ()
        try:
            self._record(node, body_env, owner, "function-body", depth)
            # Future annotations share the module's environment order when
            # header bindings already require eager body discovery.
            if self._defer_bodies and (
                not self.pymodule.requires_header_bindings()
                or (
                    not self.future_annotations
                    and not any(
                        isinstance(child, ast.NamedExpr)
                        for statement in node.body
                        for child in ast.walk(statement)
                    )
                )
            ):
                self._pending_bodies[id(node)] = (node, body_env, owner, depth)
            else:
                for statement in node.body:
                    self._visit(statement, body_env, owner, "function-body", depth + 1)
        finally:
            self._branch_context = previous

    def _lambda(self, node, entry, owner, depth, annotation):
        environment = self._environment(
            LambdaBindingScope(self, node, self._capture(entry), owner, "Lambda")
        )
        callable_ = SourceLambdaFunction(self, node, entry, environment)
        environment.pyobject = callable_
        self._record(node, environment, owner, "lambda-body", depth, annotation)
        self.source_callables[id(node)] = callable_
        parameters = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        parameters += [
            arg for arg in (node.args.vararg, node.args.kwarg) if arg is not None
        ]
        for number, parameter in enumerate(parameters):
            binding = LambdaParameterName(callable_, parameter.arg, number, parameter)
            environment.names[parameter.arg] = binding
            self._record(
                parameter, environment, owner, "lambda-formal", depth + 1, annotation
            )
            self._token(parameter, parameter.arg, binding)
        previous = self._branch_context
        self._branch_context = ()
        try:
            self._predeclare_walrus(node.body, environment)
        finally:
            self._branch_context = previous
        for expression in node.args.defaults + [
            value for value in node.args.kw_defaults if value is not None
        ]:
            self._visit(
                expression, entry, owner, "lambda-default", depth + 1, annotation
            )
        self._branch_context = ()
        try:
            self._visit(
                node.body, environment, owner, "lambda-body", depth + 1, annotation
            )
        finally:
            self._branch_context = previous

    def _predeclare_walrus(self, node, environment):
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, ast.NamedExpr):
            if node.target.id not in environment.names:
                environment.names[node.target.id] = SourceLocalName(
                    environment, node.target.id, node.target
                )
            binding = environment.names[node.target.id]
            if isinstance(binding, SourceLocalName):
                binding.assignments.append(
                    pynames.AssignmentValue(
                        node.value, branch_context=self._branch_context
                    )
                )
        for child in ast.iter_child_nodes(node):
            self._predeclare_walrus(child, environment)

    def _comprehension(self, node, entry, owner, depth, annotation):
        environment = self._environment(
            ComprehensionBindingScope(
                self, node, self._capture(entry), owner, "Comprehension"
            )
        )
        self.comprehensions[id(node)] = environment
        self._record(node, environment, owner, "comprehension-inner", depth, annotation)
        for generator in node.generators:
            for child in ast.walk(generator.target):
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    if child.id not in environment.names:
                        environment.names[child.id] = SourceLocalName(
                            environment, child.id, child
                        )
                    self._token(child, child.id, environment.names[child.id])
            for name, levels in nameanalyze.get_name_levels(generator.target):
                environment.names[name].assignments.append(
                    pynames.AssignmentValue(
                        generator.iter,
                        levels,
                        ".__iter__().next()",
                        branch_context=self._branch_context,
                    )
                )
        for number, generator in enumerate(node.generators):
            self._visit(
                generator.iter,
                entry if number == 0 else environment,
                owner,
                "comprehension-first-iter" if number == 0 else "comprehension-inner",
                depth + 1,
                annotation,
            )
            self._visit(
                generator.target,
                environment,
                owner,
                "comprehension-store",
                depth + 1,
                annotation,
            )
            for condition in generator.ifs:
                self._visit(
                    condition,
                    environment,
                    owner,
                    "comprehension-inner",
                    depth + 1,
                    annotation,
                )
        for field in ("elt", "key", "value"):
            expression = getattr(node, field, None)
            if expression is not None:
                self._visit(
                    expression,
                    environment,
                    owner,
                    "comprehension-inner",
                    depth + 1,
                    annotation,
                )


class _GenericOwnerEnvironment(BindingEnvironment):
    def lookup(self, name):
        own = self.structural_scope.get_names().get(name)
        return own if own is not None else self.parent._propagated_lookup(name)

    def _propagated_lookup(self, name):
        if self.kind == "Class":
            return self.parent._propagated_lookup(name)
        return self.lookup(name)

    def get_names(self):
        return self.structural_scope.get_names()
