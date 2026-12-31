"""The box for typing tags, which suggests the tags already in use."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCompleter, QLineEdit


class TagCompleter(QCompleter):
    """Completes the tag being typed in a comma-separated list."""

    def pathFromIndex(self, index):
        typed = self.widget().text().rpartition(",")[0]
        return (f"{typed}, " if typed else "") + super().pathFromIndex(index)

    def splitPath(self, path):
        return [path.rpartition(",")[2].strip().lstrip("#")]


def tag_edit(known, tags=()) -> QLineEdit:
    """A line for tags separated by commas, filled with ``tags`` and suggesting the ``known`` ones."""
    line = QLineEdit(", ".join(tags))
    line.setPlaceholderText("Separate with commas, e.g. work, finance")
    line.setAccessibleName("Tags")
    completer = TagCompleter(list(known), line)
    completer.setCaseSensitivity(Qt.CaseInsensitive)
    line.setCompleter(completer)
    return line
