from rope.base import evaluate, exceptions, pynames, worder
from rope.refactor.rename import Rename


class LocalToField:
    def __init__(self, project, resource, offset):
        self.project = project
        self.resource = resource
        self.offset = offset

        this_pymodule = self.project.get_pymodule(self.resource)
        source = this_pymodule.source_code
        pyname = None
        if 0 <= offset < len(source):
            try:
                pyname = evaluate.eval_location(this_pymodule, offset)
            except exceptions.BadIdentifierError:
                pass
        function_scope = self._get_method_scope(pyname)
        if function_scope is None:
            raise exceptions.RefactoringError(
                "Convert local variable to field should be performed on "
                "a local variable of a method."
            )

        name = worder.Worder(source).get_word_at(offset)
        # The field name and offset assume the source stays unchanged
        # until get_changes() is called.
        self._new_name = self._get_field_name(function_scope.pyobject, name)

    def get_changes(self):
        changes = Rename(self.project, self.resource, self.offset).get_changes(
            self._new_name, resources=[self.resource]
        )
        return changes

    def _check_redefinition(self, name, function_scope):
        class_scope = function_scope.parent
        if name in class_scope.pyobject:
            raise exceptions.RefactoringError("The field %s already exists" % name)

    def _get_field_name(self, pyfunction, name):
        self_name = pyfunction.get_param_names()[0]
        new_name = self_name + "." + name
        return new_name

    def _get_method_scope(self, pyname):
        if not isinstance(pyname, pynames.AssignedName):
            return None
        pymodule, lineno = pyname.get_definition_location()
        if pymodule is None or lineno is None:
            return None
        holding_scope = pymodule.get_scope().get_inner_scope_for_line(lineno)
        parent = holding_scope.parent
        if (
            holding_scope.get_kind() == "Function"
            and parent is not None
            and parent.get_kind() == "Class"
            and pyname in holding_scope.get_names().values()
            and holding_scope.pyobject.get_param_names()
            and holding_scope.pyobject.get_kind() != "staticmethod"
        ):
            return holding_scope
        return None
