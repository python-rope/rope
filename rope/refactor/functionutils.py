from typing import List, Tuple

from rope.base import ast, exceptions, pyobjects, worder
from rope.base.builtins import Lambda, bound_receiver
from rope.base.codeanalyze import ASTLinesAdapter


def _get_function_signature(pyfunction):
    """Read the original signature without using the legacy editable model."""
    pymodule = pyfunction.get_module()
    word_finder = worder.Worder(pymodule.source_code)
    start = pymodule.lines.get_line_start(pyfunction.get_ast().lineno)
    if isinstance(pyfunction, Lambda):
        return word_finder.get_lambda_and_args(start)
    return word_finder.get_function_and_args_in_header(start)


def _check_signature_parameters(pyfunction, *, allow_keyword_only=False):
    """Refuse parameter kinds the legacy signature writer cannot preserve."""
    arguments = pyfunction.get_ast().args
    if arguments.posonlyargs or (arguments.kwonlyargs and not allow_keyword_only):
        raise exceptions.RefactoringError(
            "This refactoring does not support positional-only or keyword-only parameters."
        )


class DefinitionInfo:
    def __init__(
        self,
        function_name,
        is_method,
        args_with_defaults,
        args_arg,
        keywords_arg,
        annotations=None,
        keyword_only=None,
    ):
        self.function_name = function_name
        self.is_method = is_method
        self.args_with_defaults = args_with_defaults
        self.args_arg = args_arg
        self.keywords_arg = keywords_arg
        self.annotations = annotations or {}
        self.keyword_only = [] if keyword_only is None else keyword_only

    def to_string(self, *, annotated=False):
        return f"{self.function_name}({self.arguments_to_string(annotated=annotated)})"

    def arguments_to_string(self, from_index=0, *, annotated=False):
        def parameter(name):
            annotation = self.annotations.get(name) if annotated else None
            return f"{name}: {annotation}" if annotation is not None else name

        params = []

        def definition(name, default):
            declaration = parameter(name)
            return declaration if default is None else f"{declaration}={default}"

        params.extend(definition(*pair) for pair in self.args_with_defaults)
        if self.args_arg is not None:
            params.append("*" + parameter(self.args_arg))
        elif self.keyword_only:
            params.append("*")
        params.extend(definition(*pair) for pair in self.keyword_only)
        if self.keywords_arg:
            params.append("**" + parameter(self.keywords_arg))
        return ", ".join(params[from_index:])

    @staticmethod
    def _read(pyfunction, code):
        kind = pyfunction.get_kind()
        is_method = kind == "method"
        is_lambda = kind == "lambda"
        info = _FunctionDefParser(code, is_method, is_lambda)
        arguments = info.ast.args
        positional = arguments.posonlyargs + arguments.args
        defaults = [None] * (len(positional) - len(arguments.defaults))
        defaults.extend(arguments.defaults)

        def definitions(parameters, values):
            return [
                (item.arg, None if value is None else info._get_source_range(value))
                for item, value in zip(parameters, values)
            ]

        return DefinitionInfo(
            info.get_function_name(),
            is_method,
            definitions(positional, defaults),
            arguments.vararg.arg if arguments.vararg else None,
            arguments.kwarg.arg if arguments.kwarg else None,
            {
                argument.arg: info._get_source_range(argument.annotation)
                for argument in ast.walk(arguments)
                if isinstance(argument, ast.arg) and argument.annotation is not None
            },
            keyword_only=definitions(arguments.kwonlyargs, arguments.kw_defaults),
        )

    @staticmethod
    def read(pyfunction):
        return DefinitionInfo._read(pyfunction, _get_function_signature(pyfunction))


class CallInfo:
    def __init__(
        self,
        function_name,
        args,
        keywords,
        args_arg,
        keywords_arg,
        implicit_arg,
        constructor,
    ):
        self.function_name = function_name
        self.args = args
        self.keywords = keywords
        self.args_arg = args_arg
        self.keywords_arg = keywords_arg
        self.implicit_arg = implicit_arg
        self.constructor = constructor

    def to_string(self):
        function = self.function_name
        if self.implicit_arg:
            function = self.args[0] + "." + self.function_name
        params = []
        start = 0
        if self.implicit_arg or self.constructor:
            start = 1
        if self.args[start:]:
            params.extend(self.args[start:])
        if self.keywords:
            params.extend([f"{name}={value}" for name, value in self.keywords])
        if self.args_arg is not None:
            params.append("*" + self.args_arg)
        if self.keywords_arg:
            params.append("**" + self.keywords_arg)
        return "{}({})".format(function, ", ".join(params))

    @staticmethod
    def read(primary, pyname, definition_info, code):
        is_method_call = CallInfo._is_method_call(primary, pyname)
        is_constructor = CallInfo._is_class(pyname)
        is_classmethod = CallInfo._is_classmethod(pyname)
        info = _FunctionCallParser(code, is_method_call or is_classmethod)
        args, keywords = info.get_parameters()
        args_arg = None
        keywords_arg = None
        if args and args[-1].startswith("**"):
            keywords_arg = args[-1][2:]
            del args[-1]
        if args and args[-1].startswith("*"):
            args_arg = args[-1][1:]
            del args[-1]
        if is_constructor:
            args.insert(0, definition_info.args_with_defaults[0][0])
        return CallInfo(
            info.get_function_name(),
            args,
            keywords,
            args_arg,
            keywords_arg,
            is_method_call or is_classmethod,
            is_constructor,
        )

    @staticmethod
    def _is_method_call(primary, pyname):
        return (
            primary is not None
            and isinstance(
                bound_receiver(primary.get_object()).get_type(),
                pyobjects.PyClass,
            )
            and CallInfo._is_method(pyname)
        )

    @staticmethod
    def _is_class(pyname):
        return pyname is not None and isinstance(pyname.get_object(), pyobjects.PyClass)

    @staticmethod
    def _is_method(pyname):
        if pyname is not None and isinstance(pyname.get_object(), pyobjects.PyFunction):
            return pyname.get_object().get_kind() == "method"
        return False

    @staticmethod
    def _is_classmethod(pyname):
        if pyname is not None and isinstance(pyname.get_object(), pyobjects.PyFunction):
            return pyname.get_object().get_kind() == "classmethod"
        return False


class ArgumentMapping:
    def __init__(self, definition_info, call_info):
        self.definition_info = definition_info
        self.call_info = call_info
        self.param_dict = {}
        self.keyword_args = []
        self.args_arg = []
        for index, value in enumerate(call_info.args):
            if index < len(definition_info.args_with_defaults):
                name = definition_info.args_with_defaults[index][0]
                self.param_dict[name] = value
            else:
                self.args_arg.append(value)
        for name, value in call_info.keywords:
            index = -1
            for pair in definition_info.args_with_defaults:
                if pair[0] == name:
                    self.param_dict[name] = value
                    break
            else:
                self.keyword_args.append((name, value))

    def to_call_info(self, definition_info, *, preserve_argument_order=False):
        if preserve_argument_order:
            original_parameters = self.definition_info.args_with_defaults
            args = [
                value
                for index, value in enumerate(self.call_info.args)
                if index >= len(original_parameters)
                or original_parameters[index][0] in self.param_dict
            ]
            surviving_keywords = set(self.param_dict)
            surviving_keywords.update(name for name, _ in self.keyword_args)
            keywords = [
                (name, value)
                for name, value in self.call_info.keywords
                if name in surviving_keywords
            ]
        else:
            args = []
            keywords = []
            for index in range(len(definition_info.args_with_defaults)):
                name = definition_info.args_with_defaults[index][0]
                if name in self.param_dict:
                    args.append(self.param_dict[name])
                else:
                    for i in range(index, len(definition_info.args_with_defaults)):
                        name = definition_info.args_with_defaults[i][0]
                        if name in self.param_dict:
                            keywords.append((name, self.param_dict[name]))
                    break
            args.extend(self.args_arg)
            keywords.extend(self.keyword_args)
        return CallInfo(
            self.call_info.function_name,
            args,
            keywords,
            self.call_info.args_arg,
            self.call_info.keywords_arg,
            self.call_info.implicit_arg,
            self.call_info.constructor,
        )


class _BaseFunctionParser:
    call: str
    implicit_arg: bool
    _lines: ASTLinesAdapter

    def __init__(self, call: str, implicit_arg: bool, is_lambda: bool = False):
        self.call = call
        self.implicit_arg = implicit_arg
        self.word_finder = worder.Worder(self.call)
        if is_lambda:
            self.last_parens = self.call.rindex(":")
        else:
            self.last_parens = self.call.rindex(")")
        self.first_parens = self.word_finder._find_parens_start(self.last_parens)

    def get_function_name(self):
        if self.is_called_as_a_method():
            return self.word_finder.get_word_at(self.first_parens - 1)
        else:
            return self.word_finder.get_primary_at(self.first_parens - 1)

    def is_called_as_a_method(self):
        return self.implicit_arg and "." in self.call[: self.first_parens]

    def _get_source_range(self, tree: ast.AST) -> str:
        source = self._lines.get_source_segment(tree)
        if source is None:
            raise exceptions.RefactoringError("Missing native function source range")
        return source


class _FunctionDefParser(_BaseFunctionParser):
    def __init__(self, call, implicit_arg, is_lambda=False):
        super().__init__(call, implicit_arg, is_lambda=False)
        _modified_call = "def " + call.rstrip(":") + ": pass"
        self._lines = ASTLinesAdapter(_modified_call)
        self.ast = ast.parse(_modified_call).body[0]
        assert isinstance(self.ast, ast.FunctionDef)


class _FunctionCallParser(_BaseFunctionParser):
    ast: ast.Call

    def __init__(self, call, implicit_arg, is_lambda=False):
        super().__init__(call, implicit_arg, is_lambda=False)
        self._lines = ASTLinesAdapter(call)
        self.ast = ast.parse(call).body[0].value
        assert isinstance(self.ast, ast.Call)

    def get_parameters(self) -> Tuple[List[str], List[Tuple[str, str]]]:
        args = []
        for arg in self.ast.args:
            arg_value = self._get_source_range(arg)
            args.append(arg_value)
        kwargs = []
        for kw in self.ast.keywords:
            kw_value = self._get_source_range(kw.value)
            assert kw.arg
            kwargs.append((kw.arg, kw_value))
        if self.is_called_as_a_method():
            instance = self.call[: self.call.rindex(".", 0, self.first_parens)]
            args.insert(0, instance.strip())
        return args, kwargs
