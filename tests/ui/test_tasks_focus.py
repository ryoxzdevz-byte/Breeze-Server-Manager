"""run_task/focus handling: disabling a button must not steal the focus ring."""

from concurrent.futures import Future

from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from mcsc_gui.ui import tasks


def _buttons(qtbot):
    host = QWidget()
    layout = QVBoxLayout(host)
    first = QPushButton("Auto fix")
    second = QPushButton("History")
    third = QPushButton("Other")
    for item in (first, second, third):
        layout.addWidget(item)
    qtbot.addWidget(host)
    host.show()
    first.setFocus()
    qtbot.waitUntil(first.hasFocus, timeout=1000)
    return host, first, second, third


def test_focus_returns_to_the_button_disabled_by_a_task(qtbot):
    _host, first, _second, _third = _buttons(qtbot)
    future: Future[None] = Future()
    future.set_result(None)

    tasks._track(future, None, None, [first], None, None, False)  # noqa: SLF001

    qtbot.waitUntil(first.hasFocus, timeout=2000)


def test_focus_is_not_stolen_back_after_the_user_clicks_elsewhere(qtbot):
    _host, first, _second, third = _buttons(qtbot)
    future: Future[None] = Future()

    tasks._track(future, None, None, [first], None, None, False)  # noqa: SLF001
    third.setFocus()
    qtbot.waitUntil(third.hasFocus, timeout=1000)
    future.set_result(None)

    qtbot.wait(50)
    assert third.hasFocus()
