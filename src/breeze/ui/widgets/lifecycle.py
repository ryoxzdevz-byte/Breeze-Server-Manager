"""State-aware Start / Restart / Stop controls.

Three buttons that always say what the server is doing right now:

* stopped  -> only Start, as the primary action
* starting -> a disabled "Starting…" plus Stop
* running  -> Stop as the primary action, plus Restart
* stopping -> a disabled "Stopping…"

Keeping the irrelevant buttons hidden means there is never a wall of grey
buttons where the user has to guess which one is actually available.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QPushButton

from breeze_core import MinecraftServer, ServerState

from breeze.core import server_manager as sm
from breeze.core.translations import translate as _
from breeze.ui.theme.icons import icon
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.common import set_prop

_ICON_COLORS = {
    "primary": TOKENS.palette.text_on_accent,
    "secondary": TOKENS.palette.text_muted,
    "ghost": TOKENS.palette.text_muted,
    "danger": "#ffffff",
}


def _apply(
    button: QPushButton,
    text: str,
    icon_name: str,
    variant: str,
    tone: str | None,
    enabled: bool,
    visible: bool,
    tooltip: str,
) -> None:
    """Write one button's text, icon, style and availability in one place."""
    button.setText(text)
    set_prop(button, "variant", variant)
    set_prop(button, "tone", tone or "")
    button.setIcon(icon(icon_name, _ICON_COLORS.get(variant, TOKENS.palette.text_muted)))
    button.setIconSize(QSize(18, 18))
    button.setVisible(visible)
    button.setEnabled(enabled)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip or text)


def _hide(button: QPushButton) -> None:
    """Hide a lifecycle button that does not apply to the current state."""
    button.setVisible(False)
    button.setEnabled(False)


def sync_lifecycle_buttons(
    server: MinecraftServer,
    start: QPushButton,
    restart: QPushButton,
    stop: QPushButton,
) -> None:
    """Show only the actions that make sense for the server's current state."""
    state = ServerState(server.state)
    busy = sm.is_busy(server)

    if state is ServerState.STOPPED:
        _apply(
            start,
            _("Start"),
            "play_arrow",
            "primary",
            None,
            sm.can_start(server),
            True,
            _("Start the server and let players join.")
            if not busy else _("Wait for the current operation to finish."),
        )
        _hide(restart)
        _hide(stop)
    elif state is ServerState.STARTING:
        _apply(
            start,
            _("Starting…"),
            "play_arrow",
            "primary",
            None,
            False,
            True,
            _("The server is starting. Players can join when it is ready."),
        )
        _hide(restart)
        _apply(
            stop,
            _("Stop"),
            "stop",
            "secondary",
            "danger",
            sm.can_stop(server),
            True,
            _("Stop the server before it finishes starting."),
        )
    elif state is ServerState.RUNNING:
        _hide(start)
        _apply(
            restart,
            _("Restart"),
            "restart",
            "secondary",
            None,
            sm.can_restart(server),
            True,
            _("Restart the server: stop it and start it again."),
        )
        _apply(
            stop,
            _("Stop"),
            "stop",
            "primary",
            "danger",
            sm.can_stop(server),
            True,
            _("Stop the server safely and save the world."),
        )
    else:  # ServerState.STOPPING
        _hide(start)
        _hide(restart)
        _apply(
            stop,
            _("Stopping…"),
            "stop",
            "primary",
            "danger",
            False,
            True,
            _("The server is stopping and saving."),
        )
