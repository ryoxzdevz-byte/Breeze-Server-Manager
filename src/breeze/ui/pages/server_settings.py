"""Server settings: grouped server.properties, name, RAM, backups and integrations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QCompleter, QFrame, QGridLayout, \
    QHBoxLayout, QLineEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from breeze_core import MinecraftServer, ServerState, suggested_ram_gb, total_ram_gb

from breeze.core import craftip
from breeze.core import discord_bot
from breeze.core import players
from breeze.core import server_manager as sm
from breeze.core.translations import translate as _
from breeze.ui import backup_actions
from breeze.ui import config_help
from breeze.ui.dialogs.change_server_version import ChangeServerVersionDialog
from breeze.ui.dialogs.fields import Field, name_field, validate_name
from breeze.ui.navigator import SERVER_SETTINGS
from breeze.ui.pages.server_base import ServerPage
from breeze.ui.server_events import ServerEvents
from breeze.ui.server_setting_specs import BOOL, CHOICE, INT, GROUPS, SettingSpec
from breeze.ui.tasks import run_blocking, run_task
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.card import Card
from breeze.ui.widgets.common import button, icon_button, label, repolish, separator
from breeze.ui.widgets.ram_slider import RamSlider
from breeze.ui.widgets.spinner import Spinner

ExportPicker = Callable[[QWidget, MinecraftServer], str | None]


class SettingRow(QWidget):
    """One editable ``server.properties`` key, with its original value kept."""

    changed = Signal()

    def __init__(self, spec: SettingSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(spec.key)
        self.spec = spec
        self.key = spec.key
        self.original = spec.default
        self._loading = False

        tooltip = config_help.description("server.properties", spec.key)
        self.setToolTip(tooltip)
        self.setAccessibleDescription(tooltip)

        if spec.kind == BOOL:
            control = QCheckBox()
            control.setChecked(bool(spec.default))
            control.toggled.connect(self._on_edited)
        elif spec.kind == INT:
            control = QSpinBox()
            control.setRange(spec.minimum if spec.minimum is not None else 0,
                             spec.maximum if spec.maximum is not None else 2_000_000_000)
            control.setValue(int(spec.default))
            control.valueChanged.connect(self._on_edited)
        elif spec.kind == CHOICE:
            control = QComboBox()
            for choice in spec.choices:
                control.addItem(choice.capitalize(), choice)
            control.setCurrentIndex(max(0, control.findData(spec.default)))
            control.currentIndexChanged.connect(self._on_edited)
        else:
            control = QLineEdit(str(spec.default))
            control.textChanged.connect(self._on_edited)

        self.widget = control
        self.control = control
        control.setObjectName(f"{spec.key}_value")
        control.setToolTip(tooltip)
        control.setAccessibleName(spec.label)
        control.setAccessibleDescription(tooltip)

        caption = label(spec.label, "caption")
        caption.setBuddy(control)
        caption.setToolTip(tooltip)
        s = TOKENS.spacing
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(s.md)
        layout.addWidget(caption, 1)
        layout.addWidget(control, 0 if spec.kind in (BOOL, INT) else 1)

    def _on_edited(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()

    def value(self) -> Any:
        """Current typed value of the control."""
        if self.spec.kind == BOOL:
            return self.widget.isChecked()
        if self.spec.kind == INT:
            return self.widget.value()
        if self.spec.kind == CHOICE:
            data = self.widget.currentData()
            return data if data is not None else self.widget.currentText().strip()
        return self.widget.text()

    def set_value(self, raw: Any) -> None:
        """Show a value from disk without marking the row as edited."""
        self._loading = True
        try:
            value = self.spec.parse(raw)
            if self.spec.kind == BOOL:
                self.widget.setChecked(value)
            elif self.spec.kind == INT:
                self.widget.setValue(value)
            elif self.spec.kind == CHOICE:
                index = self.widget.findData(value)
                if index < 0:
                    self.widget.addItem(str(value), str(value))
                    index = self.widget.findData(str(value))
                self.widget.setCurrentIndex(max(0, index))
            else:
                self.widget.setText(value)
        finally:
            self._loading = False

    def reset_original(self) -> None:
        """Treat the value currently shown as the one on disk."""
        self.original = self.value()

    def is_changed(self) -> bool:
        return self.value() != self.original

    def property_value(self) -> str:
        """Value formatted for ``server.properties``."""
        return self.spec.as_property(self.value())


class ServerSettingsPage(ServerPage):
    section = SERVER_SETTINGS
    saved = Signal()

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None, *,
                 choose_export_path: ExportPicker = backup_actions.pick_export_path) -> None:
        super().__init__(server, events, parent)
        self._choose_export_path = choose_export_path
        config = server.config
        s = TOKENS.spacing
        self._saved_version = config.version
        self._versions_available = False
        self._loading_versions = False
        self._versions_request = 0
        self._properties: dict[str, str] = {}
        self.setting_rows: dict[str, SettingRow] = {}
        self.cards: dict[str, Card] = {}
        self.group_cards = self.cards  # convenience alias for the grouped cards

        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea#SettingsScroll, QScrollArea#SettingsScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(s.lg)
        self.scroll = scroll

        grid = QGridLayout()
        grid.setSpacing(s.lg)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        left = QVBoxLayout()
        left.setSpacing(s.lg)

        # ------------------------------------------------------------- server
        server_card = Card(padding=s.lg)
        server_card.setObjectName(_("SERVER"))
        server_card.layout_.setSpacing(s.md)
        server_card.layout_.addWidget(label(_("SERVER"), "overline"))
        self.name = name_field(config.name)
        server_card.layout_.addWidget(self.name)
        self.eula = QCheckBox(_("Accept EULA (Required)"))
        self.eula.setChecked(server.eula_accepted)
        self.eula.setEnabled(False)
        server_card.layout_.addWidget(self.eula)
        server_card.layout_.addWidget(separator())
        # The configured RAM may exceed this machine's: keep it reachable
        self.ram = RamSlider(max(total_ram_gb(), config.ram_gb), config.ram_gb,
                             suggested_ram_gb())
        server_card.layout_.addWidget(self.ram)
        server_card.layout_.addWidget(separator())

        row = QHBoxLayout()
        row.setSpacing(s.md)
        type_edit = QLineEdit(config.server_type.label)
        type_edit.setReadOnly(True)
        type_edit.setEnabled(False)
        row.addWidget(Field(_("Server Type"), type_edit), 1)

        # Same row as before, but the version can now be changed while stopped.
        version_box = QWidget()
        version_layout = QHBoxLayout(version_box)
        version_layout.setContentsMargins(0, 0, 0, 0)
        version_layout.setSpacing(s.sm)
        self.version_combo = QComboBox()
        self.version_combo.setEditable(True)
        self.version_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.version_combo.addItem(config.version)
        self.version_combo.setCurrentText(config.version)
        self.version_combo.setToolTip(_(
            "Choose another Minecraft version for this server. The server must "
            "be stopped: worlds, addons and config files are kept, and a backup "
            "is created first."))
        completer = QCompleter(self.version_combo.model(), self.version_combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.popup().setObjectName("CompleterPopup")
        self.version_combo.setCompleter(completer)
        version_layout.addWidget(self.version_combo, 1)
        self.version_spinner = Spinner(18)
        self.version_spinner.hide()
        version_layout.addWidget(self.version_spinner)
        self.version_field = Field(_("Server Version"), version_box)
        self.version_field.caption.setBuddy(self.version_combo)
        self.version_combo.setAccessibleName(_("Server Version"))
        row.addWidget(self.version_field, 1)
        server_card.layout_.addLayout(row)
        self.version_note = label(_(
            "Stop the server to change its version. Its worlds and configs are kept."),
            "caption", wrap=True)
        server_card.layout_.addWidget(self.version_note)
        left.addWidget(server_card)
        self.cards["SERVER"] = server_card

        # ------------------------------------------------- backups and startup
        backups_card = Card(padding=s.lg)
        backups_card.setObjectName(_("BACKUPS & STARTUP"))
        backups_card.layout_.setSpacing(s.md)
        backups_card.layout_.addWidget(label(_("BACKUPS & STARTUP"), "overline"))
        self.auto_backup = QComboBox()
        app_policy = _(sm.BACKUP_POLICY_LABELS[sm.app_backup_policy()])
        for policy in sm.SERVER_BACKUP_POLICIES:
            text = _(sm.BACKUP_POLICY_LABELS[policy])
            if policy == sm.DEFAULT_POLICY:
                text = f"{text} ({app_policy})"
            self.auto_backup.addItem(text, policy)
        self._saved_policy = sm.server_backup_policy(server)
        self.auto_backup.setCurrentIndex(max(0, self.auto_backup.findData(self._saved_policy)))
        backups_card.layout_.addWidget(Field(_("Automatic backups"), self.auto_backup))

        self.auto_start = QCheckBox(_("Start automatically when the app opens"))
        self._saved_auto_start = sm.server_auto_start(server)
        self.auto_start.setChecked(self._saved_auto_start)
        backups_card.layout_.addWidget(self.auto_start)
        left.addWidget(backups_card)
        self.cards["BACKUPS & STARTUP"] = backups_card

        # -------------------------------------------------- Breeze integration
        integration_card = Card(padding=s.lg)
        integration_card.setObjectName(_("BREEZE INTEGRATION"))
        integration_card.layout_.setSpacing(s.md)
        integration_card.layout_.addWidget(label(_("BREEZE INTEGRATION"), "overline"))
        self.player_tracking = QCheckBox(_("Track online players"))
        self._saved_player_tracking = sm.player_tracking_enabled(server)
        self.player_tracking.setChecked(self._saved_player_tracking)
        self.player_tracking.setToolTip(_(
            "Breeze turns on the Query protocol (enable-query and query.port in "
            "server.properties) to read the online players. Query answers on UDP on the "
            "server port and shares the player names, the version and the plugins: it is "
            "not reachable from the internet unless you forward UDP too. When off, Breeze "
            "leaves server.properties alone and shows only the player count."))
        self.player_tracking.toggled.connect(self._update_tracking_note)
        integration_card.layout_.addWidget(self.player_tracking)
        self.tracking_note = label(_("The change applies at the next start."), "caption")
        self.tracking_note.hide()
        integration_card.layout_.addWidget(self.tracking_note)
        self.managed_note = label(_("Managed by Breeze while player tracking is on."),
                                  "caption", wrap=True)
        integration_card.layout_.addWidget(self.managed_note)

        self.craftip_enabled = QCheckBox(_("Enable CraftIP tunnel"))
        self._saved_craftip = craftip.server_config(server).enabled
        self.craftip_enabled.setChecked(self._saved_craftip)
        self.craftip_enabled.setToolTip(_(
            "Players connect with the CraftIP address shown on the server overview."))
        integration_card.layout_.addWidget(self.craftip_enabled)
        self.craftip_note = label(
            _("The address is generated immediately and stays the same until the key is reset."),
            "caption", wrap=True)
        integration_card.layout_.addWidget(self.craftip_note)

        self._saved_discord_token = discord_bot.get_token(server) or ""
        self.discord_token = QLineEdit(self._saved_discord_token)
        self.discord_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.discord_token.setPlaceholderText(_("Paste a Discord bot token"))
        self.discord_token.setToolTip(_(
            "Stored encrypted on this PC. The bot is DM-only and runs while Breeze runs."))
        token_row = QHBoxLayout()
        token_row.setSpacing(s.sm)
        token_row.addWidget(Field(_("Discord bot token"), self.discord_token), 1)
        self.confirm_token = icon_button("check", _("Confirm token"))
        self.confirm_token.setObjectName("ConfirmDiscordTokenButton")
        self.confirm_token.clicked.connect(self._confirm_discord_token)
        token_row.addWidget(self.confirm_token)
        self.edit_token = icon_button("edit", _("Edit token"))
        self.edit_token.setObjectName("EditDiscordTokenButton")
        self.edit_token.clicked.connect(self._edit_discord_token)
        token_row.addWidget(self.edit_token)
        self.remove_token = icon_button("delete", _("Remove token"))
        self.remove_token.setObjectName("RemoveDiscordTokenButton")
        self.remove_token.clicked.connect(self._remove_discord_token)
        token_row.addWidget(self.remove_token)
        integration_card.layout_.addLayout(token_row)

        self._saved_control_password = discord_bot.get_password(server)
        self.control_password = QLineEdit(self._saved_control_password)
        self.control_password.setMaxLength(4)
        self.control_password.setPlaceholderText(_("4-digit password"))
        self.control_password.setToolTip(_(
            "Required by the Discord Start/Stop/Restart buttons. /info stays public."))
        password_row = QHBoxLayout()
        password_row.setSpacing(s.sm)
        password_row.addWidget(Field(_("Control password"), self.control_password), 1)
        self.confirm_password = icon_button("check", _("Confirm password"))
        self.confirm_password.setObjectName("ConfirmDiscordPasswordButton")
        self.confirm_password.clicked.connect(self._confirm_control_password)
        password_row.addWidget(self.confirm_password)
        self.edit_password = icon_button("edit", _("Edit password"))
        self.edit_password.setObjectName("EditDiscordPasswordButton")
        self.edit_password.clicked.connect(self._edit_control_password)
        password_row.addWidget(self.edit_password)
        integration_card.layout_.addLayout(password_row)
        self._set_control_password_locked(bool(self._saved_control_password))
        self._refresh_control_password()
        self._set_discord_token_locked(bool(self._saved_discord_token))
        self.discord_status = label("", "caption", wrap=True)
        self.discord_status.setObjectName("DiscordBotStatus")
        integration_card.layout_.addWidget(self.discord_status)
        integration_card.layout_.addWidget(label(_(
            "Stored encrypted on this PC. The bot is DM-only and runs while Breeze runs."),
            "caption", wrap=True))
        left.addWidget(integration_card)

        self._discord_status_timer = QTimer(self)
        self._discord_status_timer.setInterval(4000)
        self._discord_status_timer.timeout.connect(self._refresh_discord_status)
        self._discord_status_timer.start()
        self._refresh_discord_status()
        self.cards["BREEZE INTEGRATION"] = integration_card

        # -------------------------------------------------- server.properties
        left.addWidget(label(_(
            "Only the essentials are here. Advanced keys stay in Configuration."),
            "muted", wrap=True))
        for group in GROUPS:
            card = Card(padding=s.lg)
            card.setObjectName(_(group.title))
            card.layout_.setSpacing(s.sm)
            card.layout_.addWidget(label(_(group.title), "overline"))
            for spec in group.specs:
                setting = SettingRow(spec)
                card.layout_.addWidget(setting)
                self.setting_rows[spec.key] = setting
                setting.changed.connect(self._update_property_note)
            left.addWidget(card)
            self.cards[group.title] = card
        self.properties_note = label(_("Changes apply at the next start."), "caption", wrap=True)
        self.properties_note.setObjectName("PropertiesRestartNote")
        self.properties_note.hide()
        left.addWidget(self.properties_note)

        # ------------------------------------------------- export / delete
        side = QVBoxLayout()
        side.setSpacing(s.lg)
        move = Card(padding=s.lg)
        move.layout_.addWidget(label(_("MOVE THE SERVER"), "overline"))
        move.layout_.addWidget(label(
            _("Export the whole server to a single .zip, to keep it or import it on "
              "another PC."), "muted", wrap=True))
        self.export_button = button(_("Export server"), "export")
        self.export_button.clicked.connect(self.export)
        move.layout_.addWidget(self.export_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(move)

        copy = Card(padding=s.lg)
        copy.layout_.addWidget(label(_("CLONE THE SERVER"), "overline"))
        copy.layout_.addWidget(label(
            _("Creates a new server with a copy of this one's files and settings."),
            "muted", wrap=True))
        self.clone_button = button(_("Clone server"), "content_copy")
        self.clone_button.clicked.connect(lambda: self.clone_requested.emit(self.server.id))
        copy.layout_.addWidget(self.clone_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(copy)

        danger = Card(padding=s.lg)
        danger.setObjectName("DangerZone")
        danger.setStyleSheet(
            f"QFrame#DangerZone {{ border-color: {TOKENS.palette.danger_shadow}; }}")
        title = label(_("DANGER ZONE"), "overline")
        title.setStyleSheet(f"color: {TOKENS.palette.danger_text};")
        danger.layout_.addWidget(title)
        danger.layout_.addWidget(label(
            _("Removes the server from Breeze. You choose whether to delete its folder and "
              "its backups too."), "muted", wrap=True))
        self.delete_button = button(_("Delete server"), "delete", variant="danger")
        self.delete_button.clicked.connect(lambda: self.delete_requested.emit(self.server.id))
        danger.layout_.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(danger)
        side.addStretch(1)

        grid.addLayout(left, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(side, 0, 1, Qt.AlignmentFlag.AlignTop)
        content_layout.addLayout(grid, 1)

        # Footer stays reachable even when the grouped cards need scrolling
        save_row = QHBoxLayout()
        save_row.setSpacing(s.md)
        save_row.addWidget(label(_("RAM changes apply at the next start."), "muted"), 1)
        self.save_button = button(_("Save"), "save", variant="primary")
        self.save_button.clicked.connect(self.save)
        save_row.addWidget(self.save_button)
        content_layout.addLayout(save_row)

        scroll.setWidget(content)
        self.body.addWidget(scroll, 1)

        self._load_properties()
        self.refresh()
        self.reload_versions()

    # ------------------------------------------------------ server.properties

    def _load_properties(self) -> None:
        """Read the (tiny) properties file so rows show disk values immediately."""
        try:
            data = self.server.read_properties()
        except OSError:
            data = {}
        self._properties = dict(data) if isinstance(data, dict) else {}
        for row in self.setting_rows.values():
            raw = self._properties.get(row.key, row.spec.default)
            row.set_value(raw)
            row.reset_original()
        self._update_property_note()

    @property
    def property_originals(self) -> dict[str, Any]:
        """Typed values last read from disk (or vanilla defaults), by key."""
        return {key: row.original for key, row in self.setting_rows.items()}

    def _update_property_note(self, *_args) -> None:
        self.properties_note.setVisible(
            any(row.is_changed() for row in self.setting_rows.values()))

    def _save_properties(self) -> None:
        """Write back only edited keys, keeping every other line of the file."""
        changed = {key: row.property_value()
                   for key, row in self.setting_rows.items() if row.is_changed()}
        if not changed or not self.server.has_server_properties:
            return
        try:
            full = dict(self.server.read_properties())
        except OSError:
            return
        full.update(changed)
        try:
            self.server.write_properties(full)
        except OSError:
            return
        self._properties = full
        for key in changed:
            self.setting_rows[key].reset_original()
        self._update_property_note()

    # ------------------------------------------------------------- versions

    @property
    def version(self) -> str:
        return self.version_combo.currentText().strip()

    @property
    def versions(self) -> list[str]:
        return [self.version_combo.itemText(i) for i in range(self.version_combo.count())]

    def reload_versions(self) -> None:
        """Load the versions available for this server's fork (never blocks the UI)."""
        self._versions_request += 1
        request = self._versions_request
        self._loading_versions = True
        self._versions_available = False
        self.version_spinner.show()
        self.version_combo.setEnabled(False)
        self.version_field.set_error(None)

        def loaded(versions: list[str]) -> None:
            if request != self._versions_request:
                return
            self._loading_versions = False
            self._versions_available = True
            self.version_spinner.hide()
            self.version_combo.clear()
            self.version_combo.addItems(versions)
            if self.version_combo.findText(self._saved_version) < 0:
                self.version_combo.addItem(self._saved_version)
            self.version_combo.setCurrentText(self._saved_version)
            self.version_field.set_error(None)
            self.refresh()

        def failed(_error: Exception) -> None:
            if request != self._versions_request:
                return
            self._loading_versions = False
            self._versions_available = False
            self.version_spinner.hide()
            self.version_field.set_error(_("Can't load the versions list"))
            self.refresh()

        run_blocking(sm.get_versions, self.server.config.server_type,
                     on_success=loaded, on_error=failed, show_errors=False)

    # -------------------------------------------------------------- lifecycle

    def refresh(self) -> None:
        super().refresh()
        busy = sm.is_busy(self.server)
        self.save_button.setEnabled(not busy)
        self.delete_button.setEnabled(not busy)
        can_change = (self._versions_available and not self._loading_versions and not busy
                      and self.server.state is ServerState.STOPPED)
        self.version_combo.setEnabled(can_change)
        self.version_combo.setToolTip(_(
            "Choose another Minecraft version for this server. The server must "
            "be stopped: worlds, addons and config files are kept, and a backup "
            "is created first.") if can_change else _("Stop the server to change its version."))
        reason = backup_actions.backup_block_reason(self.server)
        self.export_button.setEnabled(reason is None)
        self.export_button.setToolTip(reason or "")
        self._update_tracking_note()
        self.managed_note.setVisible(sm.manages_query_keys(self.server, "server.properties"))
        clone_reason = sm.clone_block_reason(self.server)
        self.clone_button.setEnabled(clone_reason is None)
        self.clone_button.setToolTip(clone_reason or "")

    def _refresh_discord_status(self) -> None:
        """Show whether the bot is online, connecting or failed."""
        status = discord_bot.manager.status(self.server)
        detail = status.detail
        if status.state == "online":
            base = _("Bot online as {name}", name=detail) if detail else _("Bot online")
            if status.commands == "ready":
                text = base + " · " + _("/info ready")
            elif status.commands == "failed":
                text = base + " · " + _(
                    "/info is not registered: enable User Install with the "
                    "applications.commands scope in the Discord Developer Portal.")
            elif status.commands == "syncing":
                text = base + " · " + _("Registering /info…")
            else:
                text = base
        elif status.state == "error":
            text = _("Bot offline · {detail}", detail=detail) if detail else _("Bot offline")
        elif status.state == "connecting":
            text = detail or _("Connecting to Discord…")
        else:
            text = _("Bot offline · {detail}", detail=detail) if detail else _("Bot offline")
        if self.discord_status.text() != text:
            self.discord_status.setText(text)
        if status.state == "error":
            role = "error"
        elif status.state == "online" and status.commands == "failed":
            role = "warning"
        else:
            role = "caption"
        if self.discord_status.property("role") != role:
            self.discord_status.setProperty("role", role)
            repolish(self.discord_status)

    def _set_discord_token_locked(self, locked: bool) -> None:
        has_saved = bool(self._saved_discord_token)
        self.discord_token.setReadOnly(locked)
        self.discord_token.setEnabled(not locked or has_saved)
        self.confirm_token.setVisible(not locked)
        self.edit_token.setVisible(locked and has_saved)
        self.remove_token.setVisible(not locked or has_saved)
        if locked and has_saved:
            self.discord_token.setPlaceholderText(_("Token saved (encrypted)"))

    def _confirm_discord_token(self) -> None:
        """Save the pasted token right away and (re)start the bot.

        Users expect the check mark to apply the token; waiting for the page
        Save button used to leave the bot offline even though the field looked
        confirmed.
        """
        token = self.discord_token.text().strip()
        if not discord_bot.looks_like_token(token):
            self.discord_status.setText(_(
                "That doesn't look like a bot token. Copy it again from the "
                "Discord Developer Portal."))
            self.discord_status.setProperty("role", "error")
            repolish(self.discord_status)
            self.discord_token.setFocus()
            return
        if token != self._saved_discord_token:
            discord_bot.set_token(self.server, token)
            self._saved_discord_token = token
            self._saved_control_password = discord_bot.get_password(self.server)
            self._set_control_password_locked(True)
            run_task(discord_bot.manager.reload(self.server), show_errors=False)
            self._refresh_discord_status()
        self._set_discord_token_locked(True)

    def _edit_discord_token(self) -> None:
        self._set_discord_token_locked(False)
        self.discord_token.setFocus()
        self.discord_token.end(False)

    def _remove_discord_token(self) -> None:
        if self._saved_discord_token:
            discord_bot.set_token(self.server, "")
            self._saved_discord_token = ""
            run_task(discord_bot.manager.reload(self.server), show_errors=False)
            self._refresh_discord_status()
        self.discord_token.setReadOnly(False)
        self.discord_token.setEnabled(True)
        self.discord_token.clear()
        self._set_discord_token_locked(False)
        self.discord_token.setFocus()
        self._saved_control_password = ""
        self.control_password.clear()
        self._set_control_password_locked(False)

    def _refresh_control_password(self) -> None:
        self._saved_control_password = discord_bot.get_password(self.server)
        if not self.control_password.isReadOnly():
            return
        self.control_password.setText(self._saved_control_password)

    def _set_control_password_locked(self, locked: bool) -> None:
        has_saved = bool(self._saved_control_password)
        self.control_password.setReadOnly(locked)
        self.control_password.setEnabled(not locked or has_saved)
        self.confirm_password.setVisible(not locked)
        self.edit_password.setVisible(locked and has_saved)
        if locked:
            self.control_password.setText(self._saved_control_password)
        self.control_password.setPlaceholderText(
            _("4-digit password") if not locked else _("Password saved"))

    def _confirm_control_password(self) -> None:
        value = self.control_password.text().strip()
        if not discord_bot.is_password_valid(value):
            self.control_password.setFocus()
            self.discord_status.setText(_("The control password must be 4 digits."))
            self.discord_status.setProperty("role", "error")
            repolish(self.discord_status)
            return
        if value != self._saved_control_password:
            discord_bot.set_password(self.server, value)
            self._saved_control_password = value
        self._set_control_password_locked(True)

    def _edit_control_password(self) -> None:
        self._set_control_password_locked(False)
        self.control_password.setReadOnly(False)
        self.control_password.setEnabled(True)
        self.control_password.setFocus()
        self.control_password.end(False)

    def _update_tracking_note(self, *_args) -> None:
        # Compared with what the running server uses, also after saving
        applied = players.uses_query(self.server.id)
        if applied is None:
            applied = sm.player_tracking_enabled(self.server)
        changed = self.player_tracking.isChecked() != applied
        self.tracking_note.setVisible(changed and self.server.is_active)

    def save(self) -> None:
        error = validate_name(self.name.widget.text())
        self.name.set_error(error)
        if error:
            return

        new_version = self.version
        if new_version != self._saved_version:
            if not self.version_combo.isEnabled():
                message = _("Stop the server to change its version.")
            elif not self._versions_available or (self.versions
                                                  and new_version not in self.versions):
                message = _("Choose a version from the list")
            else:
                message = None
            if message is not None:
                self.version_field.set_error(message)
                return
            self.version_field.set_error(None)
            dialog = ChangeServerVersionDialog(self, self.server, new_version)
            dialog.accepted.connect(lambda: self._apply(new_version))
            dialog.open()
            return
        self._apply(None)

    def _apply(self, version: str | None) -> None:
        """Persist the settings, reinstalling the jar when ``version`` changed."""
        self._save_properties()
        name = self.name.widget.text()
        policy = self.auto_backup.currentData()
        auto_start = self.auto_start.isChecked()
        tracking = self.player_tracking.isChecked()
        craftip_enabled = self.craftip_enabled.isChecked()
        token = self.discord_token.text().strip()
        token_changed = token != self._saved_discord_token

        def done(_result) -> None:
            self._saved_policy = policy
            self._saved_auto_start = auto_start
            self._saved_player_tracking = tracking
            self._saved_craftip = craftip_enabled
            if token_changed:
                discord_bot.set_token(self.server, token)
                self._saved_discord_token = token
                self._set_discord_token_locked(bool(token))
                run_task(discord_bot.manager.reload(self.server), show_errors=False)
                self._refresh_discord_status()
            if version is not None:
                self._saved_version = version
                self.version_field.set_error(None)
            self.refresh()
            self.saved.emit()

        if version is not None:
            coroutine = sm.save_server_settings(
                self.server, name, self.ram.value(), version,
                policy if policy != self._saved_policy else None,
                auto_start if auto_start != self._saved_auto_start else None,
                tracking if tracking != self._saved_player_tracking else None,
                craftip_enabled if craftip_enabled != self._saved_craftip else None,
            )
            run_task(
                coroutine,
                progress=_("Changing the version of server '{name}'", name=self.server.name),
                success=_("Version and settings saved!"),
                disable=[self.save_button, self.version_combo],
                on_success=done,
            )
            return
        run_blocking(
            sm.update_server, self.server, name, self.ram.value(),
            policy if policy != self._saved_policy else None,
            auto_start if auto_start != self._saved_auto_start else None,
            tracking if tracking != self._saved_player_tracking else None,
            craftip_enabled if craftip_enabled != self._saved_craftip else None,
            progress=_("Saving settings of server '{name}'", name=self.server.name),
            success=_("Settings saved!"),
            disable=[self.save_button],
            on_success=done,
        )

    def export(self) -> None:
        path = self._choose_export_path(self, self.server)
        if path:
            backup_actions.export(self.server, path, [self.export_button])
