import io
import tokenize

import rope.base.change  # Use fully qualified names for clarity.
from rope.base import codeanalyze, evaluate, exceptions, worder
from rope.refactor import occurrences, sourceutils


class IntroduceParameter:
    """Introduce parameter refactoring

    This refactoring adds a new parameter to a function and replaces
    references to an expression in it with the new parameter.

    The parameter finding part is different from finding similar
    pieces in extract refactorings.  In this refactoring parameters
    are found based on the object they reference to.  For instance
    in::

      class A(object):
          var = None

      class B(object):
          a = A()

      b = B()
      a = b.a

      def f(a):
          x = b.a.var + a.var

    using this refactoring on ``a.var`` with ``p`` as the new
    parameter name, will result in::

      def f(p=a.var):
          x = p + p

    """

    def __init__(self, project, resource, offset):
        self.project = project
        self.resource = resource
        self.offset = offset
        self.pymodule = self.project.get_pymodule(self.resource)
        scope = self.pymodule.get_scope().get_inner_scope_for_offset(offset)
        if scope.get_kind() != "Function":
            raise exceptions.RefactoringError(
                "Introduce parameter should be performed inside functions"
            )
        self.pyfunction = scope.pyobject
        self.name, self.pyname = self._get_name_and_pyname()
        if self.pyname is None:
            raise exceptions.RefactoringError(
                "Cannot find the definition of <%s>" % self.name
            )

    def _get_primary(self):
        word_finder = worder.Worder(self.resource.read())
        return word_finder.get_primary_at(self.offset)

    def _get_name_and_pyname(self):
        return (
            worder.get_name_at(self.resource, self.offset),
            evaluate.eval_location(self.pymodule, self.offset),
        )

    def get_changes(self, new_parameter):
        sourceutils.check_new_name(
            self.pymodule,
            self.pyfunction.get_scope(),
            new_parameter,
            replaced=self.pyname,
        )
        collector = codeanalyze.ChangeCollector(self.resource.read())
        parameter = f"{new_parameter}={self._get_primary()}"
        offset, text = self._parameter_insertion(parameter)
        collector.add_change(offset, offset, text)
        body_start, body_end = sourceutils.get_body_region(self.pyfunction)
        self._change_function_occurrences(
            collector, body_start, body_end, new_parameter
        )
        changes = rope.base.change.ChangeSet("Introduce parameter <%s>" % new_parameter)
        change = rope.base.change.ChangeContents(self.resource, collector.get_changed())
        changes.add_change(change)
        return changes

    def _parameter_insertion(self, parameter):
        # Insert into the original signature instead of rebuilding it without
        # annotations, comments or positional-only separators.
        node = self.pyfunction.get_ast()
        lines = self.pymodule.lines
        start = lines.get_line_start(node.lineno)
        source = self.pymodule.source_code
        # A default such as "lambda x, *args: x" can have its own star.
        defaults = node.args.defaults
        after_defaults = (
            codeanalyze.ASTLinesAdapter(source)[defaults[-1]][1] if defaults else start
        )
        brackets = []
        comma = None
        previous = None
        for token in tokenize.generate_tokens(io.StringIO(source[start:]).readline):
            if token.type in (tokenize.COMMENT, tokenize.NL):
                continue
            if token.type != tokenize.OP:
                # Since Python 3.12 the literal text of an f-string is a token
                # of its own and can look like a bracket, a comma or a star.
                previous = None
                continue
            row, column = token.start
            offset = lines.get_line_start(node.lineno + row - 1) + column
            if brackets == ["("] and token.string == ")":
                if previous == ",":
                    return comma, ", " + parameter
                return offset, parameter if previous == "(" else ", " + parameter
            if (
                brackets == ["("]
                and token.string in ("*", "**")
                and previous in ("(", ",")
                and offset >= after_defaults
            ):
                return offset, parameter + ", "
            if token.string in ("(", "[", "{"):
                brackets.append(token.string)
            elif token.string in (")", "]", "}"):
                brackets.pop()
            elif token.string == ",":
                comma = offset
            previous = token.string
        raise exceptions.RefactoringError("Cannot find the function parameter list")

    def _change_function_occurrences(
        self, collector, function_start, function_end, new_name
    ):
        finder = occurrences.create_finder(self.project, self.name, self.pyname)
        for occurrence in finder.find_occurrences(resource=self.resource):
            start, end = occurrence.get_primary_range()
            if function_start <= start < function_end:
                collector.add_change(start, end, new_name)
