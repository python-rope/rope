"""For performing many refactorings as a single command

`changestack` module can be used to perform many refactorings on top
of each other as one bigger command.  It can be used like::

  stack = ChangeStack(project, 'my big command')

  #..
  stack.push(refactoring1.get_changes())
  #..
  stack.push(refactoring2.get_changes())
  #..
  stack.push(refactoringX.get_changes())

  stack.pop_all()
  changes = stack.merged()

Now `changes` can be previewed or performed as before.
"""

from rope.base import change


class ChangeStack:
    def __init__(self, project, description="merged changes"):
        self.project = project
        self.description = description
        self.stack = []
        self._pending = []

    def push(self, changes):
        # Project history can skip or evict changes before the preview ends.
        self.project.history._perform_change(changes)
        self.stack.append(changes)
        self._pending.append(changes)

    def pop_all(self):
        # Keep the full stack for merged(), but undo each preview only once.
        while self._pending:
            self.project.history._perform_change(self._pending[-1], undo=True)
            self._pending.pop()

    def merged(self):
        result = change.ChangeSet(self.description)
        for changes in self.stack:
            if isinstance(changes, change.ChangeSet):
                result.skipped_resources.update(changes.skipped_resources)
            for c in self._basic_changes(changes):
                result.add_change(c)
        return result

    def _basic_changes(self, changes):
        if isinstance(changes, change.ChangeSet):
            for child in changes.changes:
                yield from self._basic_changes(child)
        else:
            yield changes
