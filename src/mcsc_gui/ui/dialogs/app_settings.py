"""App settings: a sectioned, modern sheet for language, startup, backups and CraftIP."""

from __future__ import annotations

import platform

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from mcsc_gui.config import settings as mcssettings
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core import autostart, shortcuts
from mcsc_gui.core.translations import current_language, languages_map
from mcsc_gui.core.translations import translate as _
from mcsc_gui.core.user_settings import (
    AUTO_BACKUP_POLICIES,
    CRAFTIP_DEFAULT_BANDWIDTH_KBPS,
    CRAFTIP_DEFAULT_LOCAL_RELAY,
    CRAFTIP_DEFAULT_RELAY_HOST,
    CRAFTIP_DEFAULT_RELAY_PORT,
    DEFAULT_CLOSE_TO_TRAY,
    DEFAULT_AUTO_BACKUP,
    DEFAULT_AUTO_CONFIG_FIX,
    DEFAULT_BACKUP_RETENTION,
    DEFAULT_NATIVE_TITLE_BAR,
    UserSettings,
)
from mcsc_gui.telemetry import send_event_async
from mcsc_gui.ui.dialogs.shortcut import create_shortcuts, menu_name
from mcsc_gui.ui.tasks import run_blocking, run_task
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.common import ToggleSwitch, button, label
from mcsc_gui.ui.widgets.overlay_dialog import OverlayDialog
from mcsc_gui.ui.widgets.settings import SettingsGroup, SettingsRow, settings_header
from mcsc_gui.update import get_current_version
from mcsc_gui.utils import get_static_path


class AppSettingsDialog(OverlayDialog):
    # The user asked for the changelog: the dialog closes, the window opens it
    changelog_requested = Signal()
    # App-wide Breeze logs moved out of the home menu into App Settings
    app_logs_requested = Signal()
    # The settings were saved (their values): the window applies them, no restart
    saved = Signal(dict)

    def __init__(self, parent: QWidget, user_settings: UserSettings | None = None) -> None:
        super().__init__(parent, _("App Settings"), width=760, scrollable=False)
        self._settings = user_settings or UserSettings()
        current = self._settings.user_settings
        s = TOKENS.spacing
        self.panel.layout().setSpacing(s.md)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(s.lg)

        # A quiet navigation rail: every section is one click away and the
        # content on the right stays a short, readable column.
        nav = QFrame()
        nav.setObjectName("SettingsNav")
        nav.setFixedWidth(176)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        nav_layout.setSpacing(2)
        nav_layout.addWidget(label(_("PREFERENCES"), "overline"))
        nav_layout.addSpacing(s.xs)

        self.stack = QStackedWidget()
        self.stack.setObjectName("SettingsStack")
        self.stack.setMinimumHeight(360)
        self.nav_buttons: list[QWidget] = []
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        sections = [
            (_("General"), "tune", self._general_page(current)),
            (_("Backups"), "restore", self._backups_page(current)),
            (_("CraftIP"), "splitscreen", self._craftip_page(current)),
            (_("About"), "info", self._about_page()),
        ]
        for index, (text, icon_name, page) in enumerate(sections):
            nav_button = button(text, icon_name, variant="nav")
            nav_button.setCheckable(True)
            nav_button.setChecked(index == 0)
            self._nav_group.addButton(nav_button, index)
            nav_button.clicked.connect(lambda _c=False, i=index: self._show_section(i))
            nav_layout.addWidget(nav_button)
            self.nav_buttons.append(nav_button)
            self.stack.addWidget(page)

        nav_layout.addStretch(1)
        version = label(_("Version: {version}", version=get_current_version()), "caption")
        version.setObjectName("SettingsNavVersion")
        nav_layout.addWidget(version)
        body.addWidget(nav)
        body.addWidget(self.stack, 1)
        self.body.addLayout(body, 1)

        self.cancel_button = self.add_button(button(_("Close"), "close"))
        self.save_button = self.add_button(button(_("Save"), "save", variant="primary"))
        self.cancel_button.clicked.connect(self.reject)
        self.save_button.clicked.connect(self.submit)

        self._section_anim: QPropertyAnimation | None = None

    # ------------------------------------------------------------------ pages

    def _page(self) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("SettingsSection")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, TOKENS.spacing.sm, TOKENS.spacing.md)
        layout.setSpacing(TOKENS.spacing.lg)
        scroll.setWidget(content)
        return scroll, layout

    def _general_page(self, current: dict) -> QWidget:
        page, layout = self._page()
        layout.addWidget(settings_header(
            _("General"),
            _("Language, appearance and how Breeze starts with Windows.")))

        appearance = SettingsGroup(_("Appearance"))
        self.language = QComboBox()
        self.language.setMinimumWidth(180)
        for code in mcssettings.AVAILABLE_LANGAGUES:
            self.language.addItem(languages_map.get(code, code), code)
        index = self.language.findData(current.get("language", current_language()))
        self.language.setCurrentIndex(max(0, index))
        appearance.add_row(SettingsRow(
            _("Language"),
            _("Choose the language used across the whole app."),
            self.language))

        self.native_title_bar = ToggleSwitch()
        self.native_title_bar.setChecked(
            bool(current.get("native_title_bar", DEFAULT_NATIVE_TITLE_BAR)))
        appearance.add_row(SettingsRow(
            _("Use the system title bar"),
            _("Let Windows draw the window frame instead of the Breeze command bar."),
            self.native_title_bar))
        layout.addWidget(appearance)

        # Startup and tray: only the options this system actually supports.
        startup = SettingsGroup(_("Startup"))
        self.start_with_os = None
        self._autostart_enabled = False
        if autostart.is_supported():
            # The real OS entry, compared on save to add or remove it
            self._autostart_enabled = autostart.is_enabled()
            # On by default (setting not saved yet); off if turned off from Task Manager
            wanted = bool(current.get(autostart.SETTING, autostart.DEFAULT_ENABLED))
            self.start_with_os = ToggleSwitch()
            self.start_with_os.setChecked(
                self._autostart_enabled or (wanted and not autostart.is_disabled_by_user()))
            self.start_with_os.setToolTip(
                _("Starts in the system tray, without opening the window."))
            startup.add_row(SettingsRow(
                start_with_os_text(),
                _("Starts in the system tray, without opening the window."),
                self.start_with_os))
            if autostart.is_disabled_by_user():
                note = label(
                    _("Turned off from Task Manager: check the box to turn it back on."),
                    "muted", wrap=True)
                note.setContentsMargins(TOKENS.spacing.md, 0, TOKENS.spacing.md,
                                        TOKENS.spacing.sm)
                startup.add_widget(note)

        self.close_to_tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.close_to_tray = ToggleSwitch()
            self.close_to_tray.setChecked(
                bool(current.get("close_to_tray", DEFAULT_CLOSE_TO_TRAY)))
            self.close_to_tray.setToolTip(
                _("The servers keep running. Quit from the tray icon's menu."))
            startup.add_row(SettingsRow(
                _("Keep running in the system tray when the window is closed"),
                _("The servers keep running. Quit from the tray icon's menu."),
                self.close_to_tray))
        layout.addWidget(startup)
        layout.addStretch(1)
        return page

    def _backups_page(self, current: dict) -> QWidget:
        page, layout = self._page()
        layout.addWidget(settings_header(
            _("Backups"),
            _("Automatic copies of your worlds and a safety net for config files.")))

        backups = SettingsGroup(_("Automatic backups"))
        self.auto_backup = QComboBox()
        self.auto_backup.setMinimumWidth(180)
        for policy in AUTO_BACKUP_POLICIES:
            self.auto_backup.addItem(_(sm.BACKUP_POLICY_LABELS[policy]), policy)
        index = self.auto_backup.findData(current.get("auto_backup", DEFAULT_AUTO_BACKUP))
        self.auto_backup.setCurrentIndex(max(0, index))
        backups.add_row(SettingsRow(
            _("Automatic backups"),
            _("How often Breeze saves a copy of the server before it changes something."),
            self.auto_backup))

        self.backup_retention = QSpinBox()
        self.backup_retention.setRange(0, 100)
        # The QSS padding doesn't reach the spin box's inner text field: align it by hand
        self.backup_retention.lineEdit().setTextMargins(TOKENS.spacing.md, 0, 0, 0)
        self.backup_retention.setSpecialValueText(_("Unlimited"))
        try:
            retention = int(current.get("backup_retention", DEFAULT_BACKUP_RETENTION))
        except (TypeError, ValueError):
            retention = DEFAULT_BACKUP_RETENTION
        self.backup_retention.setValue(retention)
        self.backup_retention.setFixedWidth(120)
        self.backup_retention.setToolTip(
            _("Automatic backups kept per server. Manual backups are never deleted."))
        backups.add_row(SettingsRow(
            _("Automatic backups to keep"),
            _("Backups kept per server. Manual backups are never deleted."),
            self.backup_retention))
        layout.addWidget(backups)

        safety = SettingsGroup(_("Config health"))
        self.auto_config_fix = ToggleSwitch()
        self.auto_config_fix.setChecked(bool(current.get(
            "auto_config_fix", DEFAULT_AUTO_CONFIG_FIX)))
        self.auto_config_fix.setToolTip(_(
            "When Auto fix runs, also check every config file for broken values "
            "saved as text, such as YAML lists that make Paper and Purpur crash."))
        safety.add_row(SettingsRow(
            _("Scan every config with Auto fix"),
            _("When Auto fix runs, also check every config file for broken values "
              "saved as text, such as YAML lists that make Paper and Purpur crash."),
            self.auto_config_fix))
        layout.addWidget(safety)
        layout.addStretch(1)
        return page

    def _craftip_page(self, current: dict) -> QWidget:
        page, layout = self._page()
        layout.addWidget(settings_header(
            _("CraftIP"),
            _("Share a server without port forwarding, through the CraftIP relay.")))

        relay = SettingsGroup(_("Relay"))
        self.craftip_local_relay = ToggleSwitch()
        self.craftip_local_relay.setChecked(bool(current.get(
            "craftip_local_relay", CRAFTIP_DEFAULT_LOCAL_RELAY)))
        self.craftip_local_relay.setToolTip(_(
            "Accept CraftIP tunnels on this computer. Turn it off if you use a public relay."))
        relay.add_row(SettingsRow(
            _("Run a local CraftIP relay"),
            _("Accept CraftIP tunnels on this computer. Turn it off if you use a public relay."),
            self.craftip_local_relay))

        self.craftip_relay_host = QLineEdit(str(current.get(
            "craftip_relay_host", CRAFTIP_DEFAULT_RELAY_HOST)))
        self.craftip_relay_host.setMinimumWidth(190)
        relay.add_row(SettingsRow(
            _("CraftIP relay host"),
            _("Address of the relay that accepts your tunnels."),
            self.craftip_relay_host))

        self.craftip_relay_port = QSpinBox()
        self.craftip_relay_port.setRange(1, 65535)
        self.craftip_relay_port.lineEdit().setTextMargins(TOKENS.spacing.md, 0, 0, 0)
        try:
            relay_port = int(current.get("craftip_relay_port", CRAFTIP_DEFAULT_RELAY_PORT))
        except (TypeError, ValueError):
            relay_port = CRAFTIP_DEFAULT_RELAY_PORT
        self.craftip_relay_port.setValue(relay_port)
        self.craftip_relay_port.setFixedWidth(120)
        relay.add_row(SettingsRow(
            _("CraftIP relay port"),
            _("Port of the relay. The public relay uses 25576."),
            self.craftip_relay_port))

        self.craftip_bandwidth = QSpinBox()
        self.craftip_bandwidth.setRange(0, 100_000_000)
        self.craftip_bandwidth.lineEdit().setTextMargins(TOKENS.spacing.md, 0, 0, 0)
        self.craftip_bandwidth.setSpecialValueText(_("Unlimited"))
        try:
            bandwidth = int(current.get(
                "craftip_bandwidth_kbps", CRAFTIP_DEFAULT_BANDWIDTH_KBPS))
        except (TypeError, ValueError):
            bandwidth = CRAFTIP_DEFAULT_BANDWIDTH_KBPS
        self.craftip_bandwidth.setValue(max(0, bandwidth))
        self.craftip_bandwidth.setFixedWidth(140)
        relay.add_row(SettingsRow(
            _("Bandwidth limit (KB/s)"),
            _("Cap the tunnel upload speed. Leave it at Unlimited if you don't need a limit."),
            self.craftip_bandwidth))
        layout.addWidget(relay)

        for text in (_("CraftIP addresses use .t.craftip.net."),
                     _("The public relay is preconfigured. A custom relay needs wildcard DNS "
                       "for *.t.craftip.net pointing to it.")):
            hint = label(text, "muted", wrap=True)
            hint.setContentsMargins(TOKENS.spacing.xs, 0, TOKENS.spacing.xs, 0)
            layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _about_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(settings_header(
            _("About"),
            _("Breeze keeps your Minecraft servers in one calm, quick place.")))

        brand = QFrame()
        brand.setObjectName("SettingsAboutCard")
        brand_row = QHBoxLayout(brand)
        brand_row.setContentsMargins(TOKENS.spacing.lg, TOKENS.spacing.lg,
                                     TOKENS.spacing.lg, TOKENS.spacing.lg)
        brand_row.setSpacing(TOKENS.spacing.lg)
        logo = QLabel()
        pixmap = QPixmap(str(get_static_path("logo-512.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaledToHeight(56, Qt.TransformationMode.SmoothTransformation))
        brand_row.addWidget(logo)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label("Breeze", "headline"))
        texts.addWidget(label(_("Version: {version}", version=get_current_version()),
                              "muted"))
        texts.addWidget(label(
            _("A modern manager for your Minecraft servers, made to stay out of the way."),
            "caption", wrap=True))
        brand_row.addLayout(texts, 1)
        layout.addWidget(brand)

        resources = SettingsGroup(_("Resources"))
        self.changelog_button = button(_("Changelog"), "history")
        self.changelog_button.clicked.connect(self.show_changelog)
        resources.add_row(SettingsRow(
            _("Changelog"),
            _("See what changed in every Breeze release."),
            self.changelog_button))

        self.app_logs_button = button(_("App logs"), "file-document-outline")
        self.app_logs_button.clicked.connect(self.show_app_logs)
        resources.add_row(SettingsRow(
            _("App logs"),
            _("Open Breeze's own logs when you need to report a problem."),
            self.app_logs_button))

        self.shortcut_button = None
        if shortcuts.is_supported():
            self.shortcut_button = button(_("Create shortcut"), "shortcut")
            self.shortcut_button.clicked.connect(self.create_shortcut)
            resources.add_row(SettingsRow(
                _("Desktop shortcut"),
                _("Add a shortcut on the desktop and in the {menu}.",
                  menu=menu_name()),
                self.shortcut_button))
        layout.addWidget(resources)
        layout.addStretch(1)
        return page

    def _show_section(self, index: int) -> None:
        if index == self.stack.currentIndex():
            return
        self.stack.setCurrentIndex(index)
        effect = QGraphicsOpacityEffect(self.stack)
        effect.setOpacity(0.0)
        self.stack.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(TOKENS.motion.fast_ms)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.finished.connect(lambda: self.stack.setGraphicsEffect(None))
        self._section_anim = anim
        anim.start()

    # --------------------------------------------------------------- actions

    def show_changelog(self) -> None:
        """Close the settings (unsaved changes are discarded) and ask for the changelog."""
        if self.busy:
            return
        self.reject()
        self.changelog_requested.emit()

    def show_app_logs(self) -> None:
        """Close the settings (unsaved changes are discarded) and open app logs."""
        if self.busy:
            return
        self.reject()
        self.app_logs_requested.emit()

    def create_shortcut(self) -> None:
        create_shortcuts(settings=self._settings, disable=[self.shortcut_button])

    def values(self) -> dict:
        values = {
            "language": self.language.currentData(),
            "native_title_bar": self.native_title_bar.isChecked(),
            "auto_backup": self.auto_backup.currentData(),
            "backup_retention": self.backup_retention.value(),
            "auto_config_fix": self.auto_config_fix.isChecked(),
            "craftip_relay_host": self.craftip_relay_host.text().strip()
                                  or CRAFTIP_DEFAULT_RELAY_HOST,
            "craftip_relay_port": self.craftip_relay_port.value(),
            "craftip_bandwidth_kbps": self.craftip_bandwidth.value(),
            "craftip_local_relay": self.craftip_local_relay.isChecked(),
        }
        if self.start_with_os is not None:
            values["start_with_os"] = self.start_with_os.isChecked()
        if self.close_to_tray is not None:
            values["close_to_tray"] = self.close_to_tray.isChecked()
        return values

    def _save(self, **values) -> None:
        """Save the settings, then add or remove the login autostart entry if it changed."""
        self._settings.update_settings(**values)
        enabled = values.get("start_with_os")
        if enabled is not None and enabled != self._autostart_enabled:
            autostart.set_enabled(enabled)
            self._autostart_enabled = enabled

    def submit(self) -> None:
        values = self.values()

        def saved(_result) -> None:
            details = dict(self._settings.user_settings)
            run_task(send_event_async("settings_change", details=details), show_errors=False)
            self.accept()
            # After closing: the window may rebuild its UI (e.g. in the new language)
            self.saved.emit(values)

        run_blocking(self._save, progress=_("Saving"), success=_("Settings saved"),
                     disable=[self.save_button, self.cancel_button, self.changelog_button,
                              self.app_logs_button],
                     on_success=saved, **values)


def start_with_os_text() -> str:
    if platform.system() == "Windows":
        return _("Start Breeze when Windows starts")
    return _("Start Breeze when you log in")
