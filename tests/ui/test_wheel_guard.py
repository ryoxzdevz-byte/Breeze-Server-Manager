"""WheelGuard: wheel on value widgets is swallowed, scrolling and keys are not."""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mcsc_gui.qt_main import install_wheel_guard
from mcsc_gui.ui.wheel_guard import WheelGuard


def send_wheel(widget: QWidget, delta: int = -120) -> bool:
    """Deliver a real QWheelEvent to ``widget`` through the application filter chain."""
    event = QWheelEvent(
        QPointF(2, 2), QPointF(2, 2), QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    return QApplication.sendEvent(widget, event)


class CountingCombo(QComboBox):
    def __init__(self) -> None:
        super().__init__()
        self.wheel_count = 0

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        self.wheel_count += 1
        super().wheelEvent(event)


class CountingSpin(QSpinBox):
    def __init__(self) -> None:
        super().__init__()
        self.wheel_count = 0

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        self.wheel_count += 1
        super().wheelEvent(event)


class CountingSlider(QSlider):
    def __init__(self) -> None:
        super().__init__()
        self.wheel_count = 0

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        self.wheel_count += 1
        super().wheelEvent(event)


class CountingLineEdit(QLineEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.wheel_count = 0

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        self.wheel_count += 1
        super().wheelEvent(event)


@pytest.fixture
def guard(qapp):
    wheel_guard = WheelGuard()
    yield wheel_guard
    wheel_guard.uninstall()


def test_wheel_on_combo_spin_and_slider_is_consumed(qapp, guard):
    combo = CountingCombo()
    combo.addItems(["a", "b", "c"])
    spin = CountingSpin()
    spin.setRange(0, 10)
    slider = CountingSlider()
    slider.setRange(0, 10)
    widgets = (combo, spin, slider)

    for widget in widgets:  # baseline: the widgets do receive wheel events
        send_wheel(widget)
    assert [widget.wheel_count for widget in widgets] == [1, 1, 1]
    assert combo.currentIndex() == 1

    guard.install(qapp)
    for widget in widgets:
        send_wheel(widget)
    assert [widget.wheel_count for widget in widgets] == [1, 1, 1]
    assert combo.currentIndex() == 1  # value did not change


def test_wheel_on_internal_line_edits_is_consumed(qapp, guard):
    combo = CountingCombo()
    combo.setEditable(True)
    combo.addItems(["a", "b", "c"])
    combo_line = CountingLineEdit(combo)
    combo.setLineEdit(combo_line)
    spin = CountingSpin()
    spin_line = CountingLineEdit(spin)
    spin.setLineEdit(spin_line)

    send_wheel(combo_line)
    send_wheel(spin_line)
    assert (combo_line.wheel_count, spin_line.wheel_count) == (1, 1)
    index_before = combo.currentIndex()

    guard.install(qapp)
    send_wheel(combo_line)
    send_wheel(spin_line)
    assert (combo_line.wheel_count, spin_line.wheel_count) == (1, 1)
    assert combo.currentIndex() == index_before  # no value change through the line edit


def test_scroll_areas_and_item_views_still_scroll(qapp, qtbot, guard):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    content = QWidget()
    layout = QVBoxLayout(content)
    for _ in range(60):
        layout.addWidget(QComboBox())
    scroll.setWidget(content)
    scroll.resize(200, 120)
    qtbot.addWidget(scroll)
    scroll.show()

    listing = QListWidget()
    listing.addItems([f"item {i}" for i in range(60)])
    listing.resize(120, 100)
    qtbot.addWidget(listing)
    listing.show()

    table = QTableView()
    model = QStandardItemModel(60, 2)
    for row in range(60):
        for column in range(2):
            model.setItem(row, column, QStandardItem(f"{row}, {column}"))
    table.setModel(model)
    table.resize(200, 100)
    qtbot.addWidget(table)
    table.show()

    guard.install(qapp)
    send_wheel(scroll.viewport())
    send_wheel(listing.viewport())
    send_wheel(table.viewport())

    assert scroll.verticalScrollBar().value() > 0
    assert listing.verticalScrollBar().value() > 0
    assert table.verticalScrollBar().value() > 0


def test_combo_popup_view_still_scrolls(qapp, qtbot, guard):
    combo = QComboBox()
    combo.addItems([f"item {i}" for i in range(60)])
    combo.resize(120, 30)
    qtbot.addWidget(combo)
    combo.show()
    guard.install(qapp)
    combo.showPopup()
    view = combo.view()
    qtbot.waitUntil(lambda: view.isVisible() and view.verticalScrollBar().maximum() > 0,
                    timeout=2000)
    try:
        send_wheel(view.viewport())
        assert view.verticalScrollBar().value() > 0
    finally:
        combo.hidePopup()


def test_keyboard_operation_is_unchanged(qapp, guard):
    combo = QComboBox()
    combo.addItems(["a", "b", "c"])
    spin = QSpinBox()
    spin.setRange(0, 10)
    slider = QSlider()
    slider.setRange(0, 10)
    for widget in (combo, spin, slider):
        widget.show()
    guard.install(qapp)

    QTest.keyClick(combo, Qt.Key.Key_Down)
    QTest.keyClick(spin, Qt.Key.Key_Up)
    QTest.keyClick(slider, Qt.Key.Key_Right)

    assert combo.currentIndex() == 1
    assert spin.value() == 1
    assert slider.value() == 1


def test_qt_main_installer_keeps_one_strong_reference(qapp):
    installed = install_wheel_guard(qapp)
    assert install_wheel_guard(qapp) is installed
    combo = QComboBox()
    combo.addItems(["a", "b", "c"])
    combo.show()
    try:
        send_wheel(combo)
        assert combo.currentIndex() == 0
        installed.uninstall()
        send_wheel(combo)
        assert combo.currentIndex() == 1
    finally:
        installed.uninstall()
