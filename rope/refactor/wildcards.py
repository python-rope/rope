import re

from rope.base import ast, builtins, evaluate, pynames, pyobjects
from rope.refactor import occurrences, patchedast

#: The constraints of the default wildcard that compare with a project object
OBJECT_CONSTRAINTS = ("name", "object", "type", "instance")


class Wildcard:
    def get_name(self):
        """Return the name of this wildcard"""

    def matches(self, suspect, arg):
        """Return `True` if `suspect` matches this wildcard"""


class Suspect:
    def __init__(self, pymodule, node, name):
        self.name = name
        self.pymodule = pymodule
        self.node = node


class DefaultWildcard:
    """The default restructuring wildcard

    The argument passed to this wildcard is in the
    ``key1=value1,key2=value2,...`` format.  Possible keys are:

    * name - for checking the reference
    * calls - match a direct call to the specified binding, regardless of arguments
    * type - for checking the type
    * object - for checking the object
    * instance - for checking types but similar to builtin isinstance
    * exact - matching only occurrences with the same name as the wildcard
    * scalar - match a single expression without positional unpacking
    * string_literal - full-match a pattern against a decoded string constant
    * guarded_by - require a positive guard on this name's attribute
    * unsure - matching unsure occurrences

    """

    def __init__(self, project):
        self.project = project

    def get_name(self):
        return "default"

    @staticmethod
    def compile_constraints(constraints):
        """Validate every alternative before matching and preserve native dispatch."""
        choices = (
            (constraints,) if isinstance(constraints, (str, dict)) else constraints
        )
        alternatives = tuple(parse_arg(choice) for choice in choices)
        if not alternatives:
            raise ValueError("A wildcard requires at least one alternative")
        for args in alternatives:
            unknown = args.keys() - {
                "object",
                "type",
                "instance",
                "name",
                "calls",
                "exact",
                "unsure",
                "scalar",
                "string_literal",
                "guarded_by",
            }
            if unknown:
                raise ValueError(f"Unsupported wildcard constraints: {sorted(unknown)}")
            for key in (
                "name",
                "calls",
                "object",
                "type",
                "instance",
                "guarded_by",
                "string_literal",
            ):
                if key in args and not isinstance(args[key], str):
                    raise ValueError(f"Expected a value for wildcard constraint {key}")
            if "guarded_by" in args and not args["guarded_by"].isidentifier():
                raise ValueError("A guard must name an attribute")
            if "string_literal" in args:
                re.compile(args["string_literal"])
        return "default", alternatives

    def matches(self, suspect, arg=""):
        if isinstance(arg, tuple):
            return any(self.matches(suspect, item) for item in arg)
        if isinstance(arg, str) and arg:
            _, (args,) = self.compile_constraints(arg)
        else:
            args = parse_arg(arg)

        if not self._check_exact(args, suspect):
            return False
        if args.get("scalar") and isinstance(suspect.node, ast.Starred):
            return False
        if "string_literal" in args and not (
            isinstance(suspect.node, ast.Constant)
            and isinstance(suspect.node.value, str)
            and re.fullmatch(args["string_literal"], suspect.node.value)
        ):
            return False
        if "guarded_by" in args and not self._guarded_by(suspect, args["guarded_by"]):
            return False
        if "calls" in args and not (
            isinstance(suspect.node, ast.Call)
            and _CheckObject(self.project, args["calls"], "name")(
                suspect.pymodule, suspect.node.func
            )
        ):
            return False
        return self._check_object(args, suspect)

    @staticmethod
    def _guarded_by(suspect, attribute):
        """Require a positive attribute guard on this binding in the same scope."""
        node = suspect.node
        if not isinstance(node, ast.Name) or not isinstance(attribute, str):
            return False
        index = suspect.pymodule.get_source_binding_index()
        context = index.context_for_node(node)
        binding = context.environment.lookup(node.id)
        if binding is None:
            return False

        def same_receiver(expr):
            return (
                isinstance(expr, ast.Attribute)
                and expr.attr == attribute
                and isinstance(expr.value, ast.Name)
                and expr.value.id == node.id
            )

        def rebinds(part):
            if isinstance(part, ast.Name):
                return part.id == node.id and isinstance(part.ctx, (ast.Store, ast.Del))
            if isinstance(part, ast.alias):
                return (part.asname or part.name.split(".")[0]) in (node.id, "*")
            if isinstance(
                part,
                (
                    ast.ExceptHandler,
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                    ast.MatchAs,
                    ast.MatchStar,
                ),
            ):
                return part.name == node.id
            if isinstance(part, ast.MatchMapping):
                return part.rest == node.id
            return same_receiver(part) and isinstance(part.ctx, (ast.Store, ast.Del))

        position = node.lineno, node.col_offset
        for guard in ast.walk(context.structural_scope.pyobject.get_ast()):
            if not isinstance(guard, ast.If) or not same_receiver(guard.test):
                continue
            first, last = guard.body[0], guard.body[-1]
            if (
                not (first.lineno, first.col_offset)
                <= position
                < (last.end_lineno, last.end_col_offset)
            ):
                continue
            owner = index.context_for_node(guard.test.value)
            if (
                owner.structural_scope is context.structural_scope
                and owner.environment.lookup(node.id) is binding
                and not any(
                    rebinds(part) for stmt in guard.body for part in ast.walk(stmt)
                )
            ):
                return True
        return False

    def _check_object(self, args, suspect):
        unsure = args.get("unsure", False)
        return all(
            _CheckObject(self.project, args[kind], kind, unsure=unsure)(
                suspect.pymodule, suspect.node
            )
            for kind in OBJECT_CONSTRAINTS
            if kind in args
        )

    def _check_exact(self, args, suspect):
        node = suspect.node
        if args.get("exact"):
            if not isinstance(node, ast.Name) or not node.id == suspect.name:
                return False
        else:
            if not isinstance(node, ast.expr):
                return False
        return True


def parse_arg(arg):
    if isinstance(arg, dict):
        return arg
    result = {}
    tokens = arg.split(",")
    for token in tokens:
        if "=" in token:
            parts = token.split("=", 1)
            result[parts[0].strip()] = parts[1].strip()
        else:
            result[token.strip()] = True
    return result


def evaluate_constraint(project, code):
    """Return the `PyName` that the dotted name `code` refers to

    `code` starts with a module of the project or with ``__builtin__``.  The
    result is `None` when `code` names only a module.

    """
    attributes = code.split(".")
    pyname = None
    if attributes[0] in ("__builtin__", "__builtins__"):
        pyobject = _BuiltinsStub()
    else:
        pyobject = project.get_module(attributes[0])
    for attribute in attributes[1:]:
        pyname = pyobject[attribute]
        if pyname is None:
            return None
        pyobject = pyname.get_object()
    return pyname


class _BuiltinsStub:
    def __getitem__(self, name):
        return builtins.builtins[name]


class _CheckObject:
    def __init__(self, project, expected, kind="object", unsure=False):
        """`expected` is a dotted name, a `PyName` or a `PyObject`"""
        self.kind = kind
        self.unsure = unsure
        if isinstance(expected, str):
            expected = evaluate_constraint(project, expected)
        elif isinstance(expected, pyobjects.PyObject):
            expected = pynames.DefinedName(expected)
        self.expected = expected

    def __call__(self, pymodule, node):
        pyname = self._evaluate_node(pymodule, node)
        if pyname is None or self.expected is None:
            return self.unsure
        if self._unsure_pyname(pyname, unbound=self.kind == "name"):
            return True
        if self.kind == "name":
            return self._same_pyname(self.expected, pyname)
        else:
            pyobject = pyname.get_object()
            if self.kind == "object":
                objects = [pyobject]
            if self.kind == "type":
                objects = [pyobject.get_type()]
            if self.kind == "instance":
                objects = [pyobject]
                objects.extend(self._get_super_classes(pyobject))
                objects.extend(self._get_super_classes(pyobject.get_type()))
            for pyobject in objects:
                if self._same_pyobject(self.expected.get_object(), pyobject):
                    return True
            return False

    def _get_super_classes(self, pyobject):
        result = []
        if isinstance(pyobject, pyobjects.AbstractClass):
            for superclass in pyobject.get_superclasses():
                result.append(superclass)
                result.extend(self._get_super_classes(superclass))
        return result

    def _same_pyobject(self, expected, pyobject):
        return expected == pyobject

    def _same_pyname(self, expected, pyname):
        return occurrences.same_pyname(expected, pyname)

    def _unsure_pyname(self, pyname, unbound=True):
        return self.unsure and occurrences.unsure_pyname(pyname, unbound)

    def _evaluate_node(self, pymodule, node):
        scope = pymodule.get_scope().get_inner_scope_for_line(node.lineno)
        expression = node
        if isinstance(expression, ast.Name) and isinstance(expression.ctx, ast.Store):
            start, end = patchedast.node_region(expression)
            text = pymodule.source_code[start:end]
            return evaluate.eval_str(scope, text)
        else:
            return evaluate.eval_node(scope, expression)
