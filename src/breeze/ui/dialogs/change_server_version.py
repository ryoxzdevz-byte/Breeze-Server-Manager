"""Confirmation for changing a stopped server's Minecraft version."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from breeze_core import MinecraftServer

from breeze.core.translations import translate as _
from breeze.ui.widgets.overlay_dialog import MessageDialog


class ChangeServerVersionDialog(MessageDialog):
    """``accepted`` means "change the version and reinstall the server"."""

    def __init__(self, parent: QWidget, server: MinecraftServer, new_version: str) -> None:
        message = _(
            "The server version will change from {old} to {new}.\n\n"
            "Worlds, plugins, mods and config files are kept. A \"Before upgrade\" "
            "backup is created first, so you can go back to the old version.",
            old=server.config.version, new=new_version,
        )
        super().__init__(
            parent, _("Change server version?"), message,
            confirm=_("Change version"), cancel=_("Cancel"), confirm_icon="download",
        )
        self.cancel_button.setDefault(True)
        self.confirm_button.setDefault(False)
        self.server = server
        self.new_version = new_version
