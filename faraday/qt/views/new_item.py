"""The "New item" menu: one entry per kind of item."""

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu, QWidget

from ...models.schema import REGISTRY
from .. import icons


def new_item_menu(ctx, anchor: QWidget) -> None:
    """Let the user pick which kind of item to add, under ``anchor``."""
    def start(type_id: str):
        if ctx.window is not None and ctx.window.shell is not None:
            ctx.window.shell.new_entry(type_id)
    menu = QMenu(anchor)
    for spec in REGISTRY.values():
        menu.addAction(icons.icon(spec.icon, size=16), spec.label, lambda t=spec.type_id: start(t))
    menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))
    menu.deleteLater()
