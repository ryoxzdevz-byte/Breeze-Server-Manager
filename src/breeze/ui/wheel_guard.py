"""Application-wide guard against accidental wheel changes on value widgets.

A mouse wheel over a combo box, spin box or slider changes its value in Qt,
which is annoying when the user is just scrolling a page. :class:`WheelGuard`
is a single event filter installed on :class:`~PySide6.QtWidgets.QApplication`
that swallows those wheel events. Scroll areas, item views and a combo box's
popup view keep their normal scrolling; key events are never filtered.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QSlider,
    QWidget,
)

# QAbstractSlider covers QScrollBar too: scrollbars must keep scrolling.
_VALUE_WIDGETS = (QComboBox, QAbstractSpinBox, QSlider)
_LINE_EDIT_PARENTS = (QComboBox, QAbstractSpinBox)


class WheelGuard(QObject):
    """Consume wheel events on value widgets and their internal line edits.

    Constructing with an application installs the filter immediately; pass
    ``None`` and call :meth:`install` later if preferred. The caller must keep
    the guard alive (``qt_main`` keeps a module-level reference and Qt parents
    it to the application).
    """

    def __init__(self, app: QApplication | None = None) -> None:
        super().__init__(app)
        self._app: QApplication | None = None
        if app is not None:
            self.install(app)

    def install(self, app: QApplication | None = None) -> QApplication:
        """Install on ``app`` (the running application by default); idempotent."""
        app = app or QApplication.instance()
        if app is None:
            raise RuntimeError("WheelGuard needs a QApplication")
        if self._app is app:
            return app
        if self._app is not None:
            self._app.removeEventFilter(self)
        self.setParent(app)  # Qt owns the filter as long as the app lives
        app.installEventFilter(self)
        self._app = app
        return app

    def uninstall(self) -> None:
        """Stop filtering (used by tests; the app normally lives as long as the guard)."""
        if self._app is not None:
            self._app.removeEventFilter(self)
            self._app = None

    @staticmethod
    def _is_guarded(widget: QWidget) -> bool:
        if isinstance(widget, _VALUE_WIDGETS):
            return True
        # Editable combos and spin boxes do their wheel handling in an internal
        # QLineEdit child. Keep the check on the direct parent so the combo's
        # popup view (a QListView, not a line edit) is never caught here.
        return (isinstance(widget, QLineEdit)
                and isinstance(widget.parentWidget(), _LINE_EDIT_PARENTS))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, QWidget):
            return False
        if not self._is_guarded(watched):
            return False
        event.accept()
        return True
