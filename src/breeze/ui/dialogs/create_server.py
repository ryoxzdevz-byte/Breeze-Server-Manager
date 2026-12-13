"""New server dialog (US3): a four-step wizard."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from breeze_core import MinecraftServer, suggested_ram_gb, total_ram_gb

from breeze.core import craftip
from breeze.core import server_manager as sm
from breeze.core.translations import translate as _
from breeze.ui.dialogs.fields import Field, name_field, validate_name
from breeze.ui.tasks import run_blocking, run_task
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.common import button, label, separator
from breeze.ui.widgets.overlay_dialog import OverlayDialog
from breeze.ui.widgets.ram_slider import RamSlider
from breeze.ui.widgets.spinner import Spinner

EULA_URL = "https://aka.ms/MinecraftEULA"

STEP_BASICS = 0
STEP_SOFTWARE = 1
STEP_CRAFTIP = 2
STEP_REVIEW = 3
STEP_COUNT = 4


class CreateServerDialog(OverlayDialog):
    """Create a server in steps: identity, software, CraftIP, then review.

    The close button (top right) and Esc cancel at any point. Back never loses
    the values already entered, and Create only appears on the last step.
    """

    created = Signal(str)  # server_id

    def __init__(self, parent: QWidget,
                 load_versions: Callable[[int], list[str]] = sm.get_versions) -> None:
        super().__init__(parent, _("New Server"), width=600)
        self._load_versions = load_versions
        self._versions_request = 0
        self._loading = False
        self._step = -1
        self._step_anim: QPropertyAnimation | None = None
        self._progress_anim: QPropertyAnimation | None = None
        self._step_titles = (
            _("Basics"), _("Software"), _("CraftIP"), _("Review"),
        )
        s = TOKENS.spacing

        # ---------------------------------------------------------- step header
        self.step_progress = QProgressBar(self.panel)
        self.step_progress.setObjectName("WizardProgress")
        self.step_progress.setRange(0, 100)
        self.step_progress.setTextVisible(False)
        self.step_progress.setFixedHeight(3)
        self.step_progress.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.step_progress.setAccessibleName(_("Progress"))
        self.body.addWidget(self.step_progress)

        header = QHBoxLayout()
        header.setSpacing(s.sm)
        self.step_kicker = label("", "mono")
        self.step_kicker.setObjectName("WizardStepKicker")
        header.addWidget(self.step_kicker)
        self.step_title = label("", "headline")
        self.step_title.setObjectName("WizardTitle")
        self.step_title.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.step_title, 1)
        self.body.addLayout(header)

        self.stack = QStackedWidget(self.panel)
        self.stack.setObjectName("WizardStack")
        self.body.addWidget(self.stack, 1)

        # --------------------------------------------------------- shared widgets
        self.name = name_field()
        self.ram = RamSlider(total_ram_gb(), suggested_ram_gb(), suggested_ram_gb())
        defaults = craftip.global_config()

        self.type_combo = QComboBox()
        for value, text in sm.SERVER_TYPES.items():
            self.type_combo.addItem(text, value)
        self.type_field = Field(_("Server Type"), self.type_combo)

        version_box = QWidget()
        version_layout = QHBoxLayout(version_box)
        version_layout.setContentsMargins(0, 0, 0, 0)
        version_layout.setSpacing(s.sm)
        self.version_combo = QComboBox()
        self.version_combo.setEditable(True)
        self.version_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.version_combo.lineEdit().setPlaceholderText(_("Search version"))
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

        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(25565)
        self.port.lineEdit().setTextMargins(s.md, 0, 0, 0)
        self.port_field = Field(_("Port"), self.port)

        self.craftip_enabled = QCheckBox(_("Enable CraftIP tunnel"))
        self.craftip_enabled.setToolTip(_(
            "Players connect with the CraftIP address shown on the server overview."))
        self.craftip_relay_host = QLineEdit(defaults.relay_host)
        self.craftip_relay_host.setPlaceholderText(defaults.relay_host)
        self.craftip_relay_host_field = Field(_("Relay host"), self.craftip_relay_host)
        self.craftip_relay_port = QSpinBox()
        self.craftip_relay_port.setRange(1, 65535)
        self.craftip_relay_port.setValue(defaults.relay_port)
        self.craftip_relay_port.lineEdit().setTextMargins(s.md, 0, 0, 0)
        self.craftip_relay_port_field = Field(_("Relay port"), self.craftip_relay_port)
        self.craftip_bandwidth = QSpinBox()
        self.craftip_bandwidth.setRange(0, 100_000_000)
        self.craftip_bandwidth.setValue(defaults.bandwidth_kbps)
        self.craftip_bandwidth.setSpecialValueText(_("Unlimited"))
        self.craftip_bandwidth.lineEdit().setTextMargins(s.md, 0, 0, 0)
        self.craftip_bandwidth_field = Field(
            _("Bandwidth limit (KB/s)"), self.craftip_bandwidth)
        self.craftip_fields = [
            self.craftip_relay_host_field,
            self.craftip_relay_port_field,
            self.craftip_bandwidth_field,
        ]

        self.eula = QCheckBox(_("Accept EULA (Required)"))
        self.eula_hint = label(_("Accept the EULA to create the server."), "error", wrap=True)
        self.eula_hint.hide()

        # ------------------------------------------------------------ step pages
        self.stack.addWidget(self._basics_page())
        self.stack.addWidget(self._software_page())
        self.stack.addWidget(self._craftip_page())
        self.stack.addWidget(self._review_page())

        # -------------------------------------------------------------- footer
        self.back_button = button(_("Back"), "arrow_back", variant="ghost")
        self.next_button = button(_("Continue"), "arrow-right", variant="primary")
        self.create_button = button(_("Create"), "add", variant="primary")
        self.buttons.insertWidget(0, self.back_button)
        self.buttons.addWidget(self.next_button)
        self.buttons.addWidget(self.create_button)
        self.create_button.setVisible(False)
        self.back_button.clicked.connect(self.go_back)
        self.next_button.clicked.connect(self.go_next)
        self.create_button.clicked.connect(self.submit)

        self._form_widgets = [
            self.name.widget, self.ram, self.type_combo, self.version_combo,
            self.port, self.craftip_enabled, self.craftip_relay_host,
            self.craftip_relay_port, self.craftip_bandwidth, self.eula,
            self.back_button, self.next_button, self.create_button,
        ]

        self.type_combo.currentIndexChanged.connect(self.reload_versions)
        self.type_combo.currentIndexChanged.connect(self._refresh_review)
        self.version_combo.currentTextChanged.connect(self._refresh_review)
        self.name.widget.textChanged.connect(self._refresh_review)
        self.ram.valueChanged.connect(self._refresh_review)
        self.port.valueChanged.connect(self._refresh_review)
        self.craftip_enabled.toggled.connect(self._update_craftip_fields)
        self.craftip_enabled.toggled.connect(self._refresh_review)
        self.eula.toggled.connect(self._update_create_enabled)
        self.eula.toggled.connect(self._refresh_review)

        self._update_craftip_fields(self.craftip_enabled.isChecked())
        self._update_create_enabled()
        self.reload_versions()
        self._go_to(STEP_BASICS, animate=False)

    # -------------------------------------------------------------- page builders

    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.spacing.md)
        return page, layout

    def _basics_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(label(
            _("Give the server a name and choose how much memory it can use. "
              "Both can be changed later."), "muted", wrap=True))
        layout.addWidget(self.name)
        layout.addWidget(separator())
        layout.addWidget(self.ram)
        layout.addStretch(1)
        return page

    def _software_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(label(
            _("Pick the server software, the version and the port players will use."),
            "muted", wrap=True))

        row = QHBoxLayout()
        row.setSpacing(TOKENS.spacing.md)
        row.addWidget(self.type_field, 1)
        row.addWidget(self.version_field, 1)
        layout.addLayout(row)

        port_row = QHBoxLayout()
        port_row.setSpacing(TOKENS.spacing.md)
        port_row.addWidget(self.port_field, 1)
        port_row.addStretch(1)
        layout.addLayout(port_row)
        layout.addWidget(label(
            _("Port 25565 is the Minecraft default. Change it only if another "
              "server already uses it."), "muted", wrap=True))
        layout.addWidget(label(
            _("Java is not bundled. Install the Java version your server software "
              "expects."), "muted", wrap=True))
        layout.addStretch(1)
        return page

    def _craftip_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(label(
            _("CraftIP gives the running server a stable address. Leave it off if "
              "you plan to forward the port yourself."), "muted", wrap=True))
        layout.addWidget(self.craftip_enabled)

        self.craftip_group = QFrame()
        self.craftip_group.setObjectName("WizardGroup")
        group = QVBoxLayout(self.craftip_group)
        group.setContentsMargins(
            TOKENS.spacing.md, TOKENS.spacing.md, TOKENS.spacing.md, TOKENS.spacing.md)
        group.setSpacing(TOKENS.spacing.md)
        relay_row = QHBoxLayout()
        relay_row.setSpacing(TOKENS.spacing.md)
        relay_row.addWidget(self.craftip_relay_host_field, 1)
        relay_row.addWidget(self.craftip_relay_port_field, 1)
        group.addLayout(relay_row)
        group.addWidget(self.craftip_bandwidth_field)
        group.addWidget(label(
            _("CraftIP addresses use .t.craftip.net."), "muted", wrap=True))
        group.addWidget(label(
            _("The CraftIP address is generated as soon as the server is created."),
            "muted", wrap=True))
        layout.addWidget(self.craftip_group)
        layout.addStretch(1)
        return page

    def _review_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(label(
            _("Check the details, accept the EULA and create the server."),
            "muted", wrap=True))

        summary = QFrame()
        summary.setObjectName("WizardSummary")
        rows = QVBoxLayout(summary)
        rows.setContentsMargins(
            TOKENS.spacing.md, TOKENS.spacing.sm, TOKENS.spacing.md, TOKENS.spacing.sm)
        rows.setSpacing(TOKENS.spacing.xs)
        self.summary_name = self._summary_row(rows, _("Name"))
        self.summary_ram = self._summary_row(rows, _("RAM"))
        self.summary_software = self._summary_row(rows, _("Software"))
        self.summary_version = self._summary_row(rows, _("Version"))
        self.summary_port = self._summary_row(rows, _("Port"))
        self.summary_craftip = self._summary_row(rows, _("CraftIP"))
        layout.addWidget(summary)

        eula_row = QHBoxLayout()
        eula_row.setSpacing(TOKENS.spacing.sm)
        eula_row.addWidget(self.eula)
        link = label(
            f'<a href="{EULA_URL}" style="color:{TOKENS.palette.text}">'
            f'{_("Read the EULA")}</a>', "caption")
        link.setOpenExternalLinks(True)
        eula_row.addWidget(link)
        eula_row.addStretch(1)
        layout.addLayout(eula_row)
        layout.addWidget(self.eula_hint)
        layout.addWidget(label(
            _("The server files are downloaded when you press Create."),
            "muted", wrap=True))
        layout.addStretch(1)
        return page

    @staticmethod
    def _summary_row(rows: QVBoxLayout, caption: str) -> QLabel:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(TOKENS.spacing.md)
        key = label(caption, "muted")
        key.setObjectName("WizardSummaryKey")
        value = label("", "mono")
        value.setObjectName("WizardSummaryValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(key)
        line.addWidget(value, 1)
        rows.addWidget(row)
        return value

    # ----------------------------------------------------------------- versions

    @property
    def server_type(self) -> int:
        return int(self.type_combo.currentData())

    @property
    def version(self) -> str:
        return self.version_combo.currentText().strip()

    @property
    def versions(self) -> list[str]:
        return [self.version_combo.itemText(i) for i in range(self.version_combo.count())]

    @property
    def loading(self) -> bool:
        return self._loading

    @property
    def step(self) -> int:
        return self._step

    def reload_versions(self) -> None:
        """Reload the version list for the selected type (the chosen version resets)."""
        self._versions_request += 1
        request = self._versions_request
        self._set_loading(True)
        self.version_combo.clear()
        self.version_field.set_error(None)

        def loaded(versions: list[str]) -> None:
            if request != self._versions_request:
                return  # a newer request is running
            self._set_loading(False)
            self.version_combo.addItems(versions)
            self.version_combo.setCurrentIndex(0 if versions else -1)
            if not versions:
                self.version_field.set_error(_("Can't load the versions list"))

        def failed(_error: Exception) -> None:
            if request == self._versions_request:
                self._set_loading(False)
                self.version_field.set_error(_("Can't load the versions list"))

        run_blocking(self._load_versions, self.server_type, on_success=loaded,
                     on_error=failed, show_errors=False)

    def _set_loading(self, loading: bool) -> None:
        self._loading = loading
        self.version_spinner.setVisible(loading)
        self.version_combo.setEnabled(not loading and not self.busy)
        self.version_combo.lineEdit().setPlaceholderText(
            _("Loading versions…") if loading else _("Search version")
        )
        self._update_create_enabled()

    # ---------------------------------------------------------------- navigation

    def go_back(self) -> None:
        if not self.busy and self._step > STEP_BASICS:
            self._go_to(self._step - 1)

    def go_next(self) -> None:
        if self.busy:
            return
        if self._step >= STEP_REVIEW:
            self.submit()
            return
        if self._validate_step(self._step):
            self._go_to(self._step + 1)

    def _validate_step(self, step: int) -> bool:
        if step == STEP_BASICS:
            error = validate_name(self.name.widget.text())
            self.name.set_error(error)
            if error:
                self.name.widget.setFocus()
            return error is None
        if step == STEP_SOFTWARE:
            version_error = None
            if self._loading:
                version_error = _("Can't load the versions list")
            elif not self.version:
                version_error = _("Server version can't be empty")
            elif self.versions and self.version not in self.versions:
                version_error = _("Select a version from the list")
            self.version_field.set_error(version_error)
            if version_error:
                self.version_combo.setFocus()
            return version_error is None
        if step == STEP_CRAFTIP:
            host_error = None
            if self.craftip_enabled.isChecked() and not self.craftip_relay_host.text().strip():
                host_error = _("Relay host can't be empty")
            self.craftip_relay_host_field.set_error(host_error)
            if host_error:
                self.craftip_relay_host.setFocus()
            return host_error is None
        return True

    def _go_to(self, step: int, *, animate: bool = True) -> None:
        step = max(STEP_BASICS, min(STEP_REVIEW, step))
        self._step = step
        self.stack.setCurrentIndex(step)
        self.step_kicker.setText(_("Step {current} of {total}",
                                   current=step + 1, total=STEP_COUNT))
        self.step_title.setText(self._step_titles[step])
        self._refresh_review()
        self._sync_nav()
        if self.scroll is not None:
            self.scroll.verticalScrollBar().setValue(0)
        if animate:
            self._animate_progress()
            self._animate_page(self.stack.currentWidget())
        else:
            self.step_progress.setValue(self._progress_value())

    def _progress_value(self) -> int:
        return round((self._step + 1) * 100 / STEP_COUNT)

    def _animate_progress(self) -> None:
        if self._progress_anim is not None:
            self._progress_anim.stop()
        anim = QPropertyAnimation(self.step_progress, b"value", self)
        anim.setDuration(TOKENS.motion.normal_ms)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(self.step_progress.value())
        anim.setEndValue(self._progress_value())
        self._progress_anim = anim
        anim.start()

    def _animate_page(self, page: QWidget) -> None:
        if self._step_anim is not None:
            self._step_anim.stop()
        effect = QGraphicsOpacityEffect(page)
        effect.setOpacity(0.0)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(TOKENS.motion.normal_ms + 40)
        anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def finished() -> None:
            if self._step_anim is anim:
                self._step_anim = None
            page.setGraphicsEffect(None)
            anim.deleteLater()

        anim.finished.connect(finished)
        self._step_anim = anim
        anim.start()

    # -------------------------------------------------------------------- state

    def _sync_nav(self) -> None:
        on_review = self._step == STEP_REVIEW
        self.back_button.setVisible(self._step > STEP_BASICS)
        self.next_button.setVisible(not on_review)
        self.create_button.setVisible(on_review)
        self.back_button.setEnabled(not self.busy)
        self.next_button.setEnabled(not self.busy and not self._loading)
        self.create_button.setEnabled(
            self.eula.isChecked() and not self._loading and not self.busy)
        self.next_button.setDefault(not on_review)
        self.create_button.setDefault(on_review)

    def _update_create_enabled(self) -> None:
        self._sync_nav()

    def _update_craftip_fields(self, enabled: bool | None = None) -> None:
        if enabled is None:
            enabled = self.craftip_enabled.isChecked()
        for field in self.craftip_fields:
            field.setEnabled(bool(enabled) and not self.busy)
        if not enabled:
            self.craftip_relay_host_field.set_error(None)

    def _refresh_review(self) -> None:
        if not hasattr(self, "summary_name"):
            return
        name = self.name.widget.text().strip()
        self.summary_name.setText(name or _("Not set"))
        self.summary_ram.setText(f"{self.ram.value()} GB")
        self.summary_software.setText(self.type_combo.currentText())
        self.summary_version.setText(self.version or _("Not set"))
        self.summary_port.setText(str(self.port.value()))
        self.summary_craftip.setText(
            _("On · assigned on create") if self.craftip_enabled.isChecked() else _("Off"))
        self.eula_hint.setVisible(self._step == STEP_REVIEW and not self.eula.isChecked())

    # ------------------------------------------------------------------- submit

    def validate(self) -> bool:
        name_error = validate_name(self.name.widget.text())
        self.name.set_error(name_error)
        version_error = None
        if not self.version:
            version_error = _("Server version can't be empty")
        elif self.versions and self.version not in self.versions:
            version_error = _("Select a version from the list")
        self.version_field.set_error(version_error)

        host_error = None
        if self.craftip_enabled.isChecked() and not self.craftip_relay_host.text().strip():
            host_error = _("Relay host can't be empty")
        self.craftip_relay_host_field.set_error(host_error)
        return name_error is None and version_error is None and host_error is None

    def _create_options(self) -> dict:
        """Non-default create options, so the plain create call stays unchanged."""
        options: dict = {}
        port = self.port.value()
        if port != 25565:
            options["port"] = port
        if self.craftip_enabled.isChecked():
            options.update(
                craftip_enabled=True,
                craftip_relay_host=self.craftip_relay_host.text().strip(),
                craftip_relay_port=self.craftip_relay_port.value(),
                craftip_bandwidth_kbps=self.craftip_bandwidth.value(),
            )
        return options

    def submit(self) -> None:
        if self.busy or not self.eula.isChecked() or not self.validate():
            return
        name = self.name.widget.text().strip()
        self.set_busy(True)
        for widget in self._form_widgets:
            widget.setEnabled(False)
        self._sync_nav()

        def done(server: MinecraftServer) -> None:
            self.set_busy(False)
            self.created.emit(server.id)
            self.accept()

        def failed(_error: Exception) -> None:
            # Keep the dialog open with the entered data
            self.set_busy(False)
            for widget in self._form_widgets:
                widget.setEnabled(True)
            self._update_craftip_fields()
            self._sync_nav()

        run_task(
            sm.create_server(name=name, version=self.version, server_type=self.server_type,
                             ram_gb=self.ram.value(), accept_eula=self.eula.isChecked(),
                             **self._create_options()),
            progress=_("Creating server {name}", name=name),
            success=_("Server created!"),
            on_success=done,
            on_error=failed,
        )
