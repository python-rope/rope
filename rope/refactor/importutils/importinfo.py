import copy
from abc import ABC, abstractmethod
from typing import List, Optional, Protocol, Tuple


class ImportStatement:
    """Represent an import in a module

    `readonly` attribute controls whether this import can be changed
    by import actions or not.

    """

    def __init__(
        self, import_info, start_line, end_line, main_statement=None, blank_lines=0
    ):
        self.start_line = start_line
        self.end_line = end_line
        self.readonly = False
        self.main_statement = main_statement
        self._import_info = None
        self.import_info = import_info
        self._is_changed = False
        self.new_start = None
        self.blank_lines = blank_lines
        self.shared_line = None

    def _get_import_info(self):
        return self._import_info

    def _set_import_info(self, new_import):
        if (
            not self.readonly
            and new_import is not None
            and not new_import == self._import_info
        ):
            self._is_changed = True
            self._import_info = new_import

    import_info = property(_get_import_info, _set_import_info)

    def get_import_statement(self):
        if self._is_changed or self.main_statement is None:
            return self.import_info.get_import_statement()
        else:
            return self.main_statement

    def is_moved_to_top(self):
        """Whether this import is written when imports are pulled to the top

        Imports that share a line are written once, with the first of them.
        """
        if self.shared_line is not None:
            return self.shared_line.get_moved_import() is self
        return not self.import_info.is_empty()

    def get_line(self):
        if self.shared_line is not None:
            return self.shared_line.get_text()
        return self.get_import_statement()

    def empty_import(self):
        self.import_info = ImportInfo.get_empty_import()

    def move(self, lineno, blank_lines=0):
        self.new_start = lineno
        self.blank_lines = blank_lines

    def get_old_location(self):
        return self.start_line, self.end_line

    def get_new_start(self):
        return self.new_start

    def is_changed(self):
        return self._is_changed or (
            self.new_start is not None or self.new_start != self.start_line
        )

    def accept(self, visitor):
        return visitor.dispatch(self)


class SharedLine:
    """A line with an import and other statements, separated by ``;``

    The statements stay together on their line, because they often depend
    on each other, like in ``import sys; sys.path.insert(0, "lib")``.

    `parts` are the statements in the order of the line: an `ImportStatement`
    for each import and the source code of the others.

    """

    def __init__(self, text, parts, ending, is_movable, has_docstring):
        self.text = text
        self.parts = parts
        self.ending = ending
        self.is_movable = is_movable
        self.has_docstring = has_docstring
        self.imports = [part for part in parts if isinstance(part, ImportStatement)]
        for import_stmt in self.imports:
            import_stmt.shared_line = self

    def is_order_relevant(self):
        """Whether the line runs other code between the imports at the top"""
        has_statements = len(self.imports) < len(self.parts)
        return self.is_movable and has_statements and bool(self.get_moved_import())

    def get_moved_import(self):
        if self.is_movable:
            for import_stmt in self.imports:
                if not import_stmt.import_info.is_empty():
                    return import_stmt

    def get_text(self):
        """The new source code of the line, empty if nothing is left of it"""
        if not any(import_stmt._is_changed for import_stmt in self.imports):
            return self.text
        parts = []
        for part in self.parts:
            if not isinstance(part, ImportStatement):
                parts.append(part)
            elif not part.import_info.is_empty():
                parts.append(part.get_import_statement())
        return "; ".join(parts) + self.ending if parts else ""


class ImportInfo(ABC):
    names_and_aliases: List[Tuple[str, Optional[str]]]
    is_lazy: bool = False

    @abstractmethod
    def get_imported_primaries(self, context) -> List[str]: ...

    def get_imported_names(self, context):
        return [
            primary.split(".")[0] for primary in self.get_imported_primaries(context)
        ]

    def __repr__(self):
        return f'<{self.__class__.__name__} "{self.get_import_statement()}">'

    def _with_names(self, names_and_aliases):
        """Rebuild an import with a different set of names, keeping its other properties."""
        result = copy.copy(self)
        result.names_and_aliases = names_and_aliases
        return result

    @abstractmethod
    def get_import_statement(self) -> str: ...

    def is_empty(self):
        pass

    def __hash__(self):
        return hash(self.get_import_statement())

    def _are_name_and_alias_lists_equal(self, list1, list2):
        if len(list1) != len(list2):
            return False
        for pair1, pair2 in zip(list1, list2):
            if pair1 != pair2:
                return False
        return True

    def __eq__(self, obj):
        return (
            isinstance(obj, self.__class__)
            and self.get_import_statement() == obj.get_import_statement()
        )

    def __ne__(self, obj):
        return not self.__eq__(obj)

    @staticmethod
    def get_empty_import():
        return EmptyImport()


class NormalImport(ImportInfo):
    def __init__(
        self,
        names_and_aliases: List[Tuple[str, Optional[str]]],
        *,
        is_lazy: bool = False,
    ) -> None:
        self.names_and_aliases = names_and_aliases
        self.is_lazy = is_lazy

    def get_imported_primaries(self, context) -> List[str]:
        result = []
        for name, alias in self.names_and_aliases:
            if alias:
                result.append(alias)
            else:
                result.append(name)
        return result

    def get_import_statement(self) -> str:
        result = "lazy import " if self.is_lazy else "import "
        for name, alias in self.names_and_aliases:
            result += name
            if alias:
                result += " as " + alias
            result += ", "
        return result[:-2]

    def is_empty(self):
        return len(self.names_and_aliases) == 0


class FromImport(ImportInfo):
    module_name: str
    level: int

    def __init__(
        self,
        module_name: str,
        level: int,
        names_and_aliases: List[Tuple[str, Optional[str]]],
        *,
        is_lazy: bool = False,
    ):
        self.module_name = module_name
        self.level = level
        self.names_and_aliases = names_and_aliases
        self.is_lazy = is_lazy

    def get_imported_primaries(self, context) -> List[str]:
        if self.names_and_aliases[0][0] == "*":
            module = self.get_imported_module(context)
            return [name for name in module if not name.startswith("_")]
        result = []
        for name, alias in self.names_and_aliases:
            if alias:
                result.append(alias)
            else:
                result.append(name)
        return result

    def get_imported_resource(self, context):
        """Get the imported resource

        Returns `None` if module was not found.
        """
        if self.level == 0:
            return context.project.find_module(self.module_name, folder=context.folder)
        else:
            return context.project.find_relative_module(
                self.module_name, context.folder, self.level
            )

    def get_imported_module(self, context):
        """Get the imported `PyModule`

        Raises `rope.base.exceptions.ModuleNotFoundError` if module
        could not be found.
        """
        if self.level == 0:
            return context.project.get_module(self.module_name, context.folder)
        else:
            return context.project.get_relative_module(
                self.module_name, context.folder, self.level
            )

    def get_import_statement(self) -> str:
        prefix = "lazy from " if self.is_lazy else "from "
        result = prefix + "." * self.level + self.module_name + " import "
        for name, alias in self.names_and_aliases:
            result += name
            if alias:
                result += " as " + alias
            result += ", "
        return result[:-2]

    def is_empty(self):
        return len(self.names_and_aliases) == 0

    def is_star_import(self):
        return len(self.names_and_aliases) > 0 and self.names_and_aliases[0][0] == "*"


class EmptyImport(ImportInfo):
    names_and_aliases = []

    def is_empty(self):
        return True

    def get_imported_primaries(self, context) -> List[str]:
        return []

    def get_import_statement(self) -> str:
        raise NotImplementedError()


class ImportContext:
    def __init__(self, project, folder):
        self.project = project
        self.folder = folder
