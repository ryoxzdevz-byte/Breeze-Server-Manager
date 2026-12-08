"""Optional per-server Discord bot for Breeze.

The bot is started with the app (including tray-only/``--background`` starts)
for every server that has an encrypted token in its app preferences. It is
DM-only: it is not invited to Discord servers and only answers private
conversations, where the ``/info`` slash command shows a live embed with
Start/Stop/Restart buttons. Only the account that DMs the bot can control the
local server while the host is on.

Only the default intents are requested: the bot must connect even when the
privileged Message Content intent is disabled in the Developer Portal. Slash
commands are therefore the only remote interface.

``discord.py`` is imported lazily: installs without it simply log a warning and
keep the rest of the app unchanged.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from breeze_core import MinecraftServer

from breeze.core import craftip, players, secure_store, server_manager as sm
from breeze.core.translations import translate as _

try:  # optional runtime dependency, declared in pyproject.toml
    import discord
except ImportError:  # pragma: no cover - exercised only in minimal installs
    discord = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

TOKEN_PREF = "discord_bot_token"
PASSWORD_PREF = "discord_control_password"
# Refreshed automatically, so the /info message follows the server state.
REFRESH_INTERVAL = 10.0

# Minecraft formatting codes (colors and styles). ``§x`` starts a hex color
# sequence, ``§k``..``§r`` are styles (obfuscated, bold, ... reset).
_MC_STYLE_CODES = set("klmnor")
_MC_HEX_CODES = set("0123456789abcdefABCDEF")

# Minecraft color codes -> Discord embed color int (same palette as the MOTD editor)
_MC_COLORS: dict[str, int] = {
    "0": 0x000000, "1": 0x0000AA, "2": 0x00AA00, "3": 0x00AAAA,
    "4": 0xAA0000, "5": 0xAA00AA, "6": 0xFFAA00, "7": 0xAAAAAA,
    "8": 0x555555, "9": 0x5555FF, "a": 0x55FF55, "b": 0x55FFFF,
    "c": 0xFF5555, "d": 0xFF55FF, "e": 0xFFFF55, "f": 0xFFFFFF,
}


# ------------------------------------------------------------------ token store

def get_token(server: MinecraftServer) -> str | None:
    """Return the decrypted token, or ``None`` when absent/unusable."""
    blob = sm.prefs.get(server.id, TOKEN_PREF)
    if not blob:
        return None
    try:
        return secure_store.decrypt(str(blob))
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("Can't decrypt Discord token for server %s", server.id, exc_info=True)
        return None


def set_token(server: MinecraftServer, token: str | None) -> None:
    """Store the token encrypted, or remove it when ``token`` is empty.

    Saving a token also creates the random control password used by the
    Start/Stop/Restart buttons. ``/info`` itself stays public.
    """
    token = (token or "").strip()
    if token:
        sm.prefs.set(server.id, TOKEN_PREF, secure_store.encrypt(token))
        ensure_password(server)
    else:
        sm.prefs.set(server.id, TOKEN_PREF, None)
        sm.prefs.set(server.id, PASSWORD_PREF, None)


def has_token(server: MinecraftServer) -> bool:
    return bool(sm.prefs.get(server.id, TOKEN_PREF))


# ------------------------------------------------------------------ password

def is_password_valid(value: str) -> bool:
    """A control password is exactly four digits."""
    return len(value or "") == 4 and value.isdigit()


def get_password(server: MinecraftServer) -> str:
    """The decrypted control password (``""`` when absent or unusable)."""
    blob = sm.prefs.get(server.id, PASSWORD_PREF)
    if not blob:
        return ""
    try:
        value = secure_store.decrypt(str(blob)).strip()
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("Can't decrypt the Discord password for server %s",
                       server.id, exc_info=True)
        return ""
    return value if is_password_valid(value) else ""


def set_password(server: MinecraftServer, password: str | None) -> bool:
    """Store a four-digit password encrypted. Returns ``False`` when invalid."""
    value = (password or "").strip()
    if not value:
        sm.prefs.set(server.id, PASSWORD_PREF, None)
        return True
    if not is_password_valid(value):
        return False
    sm.prefs.set(server.id, PASSWORD_PREF, secure_store.encrypt(value))
    return True


def ensure_password(server: MinecraftServer) -> str:
    """Return the control password, creating a random four-digit one if needed."""
    current = get_password(server)
    if current:
        return current
    value = f"{random.SystemRandom().randint(0, 9999):04d}"
    set_password(server, value)
    return value


# ------------------------------------------------------------------ embed data

@dataclass(frozen=True)
class InfoData:
    """Toolkit-free description of the ``info`` embed."""

    title: str
    description: str
    state: str
    players: str
    version: str
    address: str
    color: int


def strip_colors(value: str) -> tuple[str, int | None]:
    """Remove Minecraft color *and style* codes, returning text and first color.

    ``§c§lDragoni`` used to keep ``§l`` because only color codes were known:
    every ``§``/``&`` code plus the ``§x§R§R§G§G§B§B`` hex form is removed.
    """
    text = str(value or "")
    cleaned: list[str] = []
    color: int | None = None
    index = 0
    while index < len(text):
        marker = text[index]
        if marker in "&§" and index + 1 < len(text):
            code = text[index + 1]
            lower = code.lower()
            if lower == "x" and index + 13 < len(text):
                # §x§R§R§G§G§B§B -> #RRGGBB
                pairs = text[index + 2:index + 14]
                digits = pairs.replace("§", "").replace("&", "")
                if len(digits) == 6 and all(c in _MC_HEX_CODES for c in digits):
                    if color is None:
                        try:
                            color = int(digits, 16)
                        except ValueError:
                            pass
                    index += 14
                    continue
            if lower in _MC_COLORS or lower in _MC_STYLE_CODES:
                if lower in _MC_COLORS and color is None:
                    color = _MC_COLORS[lower]
                index += 2
                continue
        cleaned.append(marker)
        index += 1
    return "".join(cleaned).strip(), color


def _properties(server: MinecraftServer) -> dict[str, str]:
    try:
        values = server.read_properties()
    except (OSError, ValueError):
        return {}
    return {str(key): str(value) for key, value in (values or {}).items()}


def _players_text(server: MinecraftServer, active: bool) -> str:
    """``n/max`` when both counts are known, otherwise the tracker label."""
    status = players.status(server.id)
    if not active:
        return _("Offline")
    if status.online is None:
        return "-"
    if status.max is None:
        return str(status.online)
    return f"{status.online}/{status.max}"


def _state_label(server: MinecraftServer) -> str:
    """Human status shown in the embed (matches the real server lifecycle)."""
    state = str(getattr(server, "state", ""))
    if state == "starting":
        return _("Starting")
    if state == "stopping":
        return _("Stopping")
    if state == "running" or bool(getattr(server, "is_active", False)):
        return _("Online")
    return _("Stopped")


def info_data(server: MinecraftServer) -> InfoData:
    """Build the live content shown by ``info`` and by the control buttons."""
    name, name_color = strip_colors(server.config.name)
    motd, _motd_color = strip_colors(_properties(server).get("motd", ""))
    active = server.is_active
    try:
        version = str(server.config.version)
    except AttributeError:
        version = ""
    try:
        # The public CraftIP hostname is what players actually type; keep the
        # local address only as a fallback for servers without a CraftIP key.
        address = craftip.address(server) or sm.connection_address(server)
    except Exception:  # pylint: disable=broad-exception-caught
        try:
            address = sm.connection_address(server)
        except Exception:  # pylint: disable=broad-exception-caught
            address = ""
    state = str(getattr(server, "state", ""))
    if state == "starting":
        color = 0xFEE75C
    elif state == "running" or active:
        color = name_color if name_color is not None else 0x57F287
    elif state == "stopping":
        color = 0xED4245
    else:
        color = 0x95A5A6
    return InfoData(
        title=name or server.config.name,
        description=motd or _("No description set."),
        state=_state_label(server),
        players=_players_text(server, active),
        version=version or "-",
        address=address or "-",
        color=color,
    )


def build_embed(server: MinecraftServer, module: Any = None, *,
                image_url: str | None = None,
                host_available: bool = True) -> Any | None:
    """Create the Discord embed, or ``None`` when discord.py isn't installed.

    ``image_url`` is only used for a temporary in-game screenshot; the old
    static app image is gone.
    """
    api = module or discord
    if api is None:
        return None
    data = info_data(server)
    embed = api.Embed(title=data.title, description=data.description, color=data.color)
    if image_url:
        embed.set_image(url=image_url)
    embed.add_field(name=_("Status"), value=data.state, inline=True)
    embed.add_field(name=_("Players"), value=data.players, inline=True)
    embed.add_field(name=_("Version"), value=data.version, inline=True)
    embed.add_field(name=_("Address"), value=f"`{data.address}`", inline=False)
    footer = _("Managed by Breeze")
    footer += " · " + (_("Host available") if host_available else _("Host offline"))
    embed.set_footer(text=footer)
    return embed


def _password_modal(api: Any, expected: str, action: Callable[[Any], Any]) -> Any:
    """Small modal asking for the four-digit control password."""
    class ControlPassword(api.ui.Modal, title=_("Control password")):
        password = api.ui.TextInput(
            label=_("4-digit password"),
            placeholder="0000",
            min_length=4,
            max_length=4,
            required=True,
            style=api.TextStyle.short)

        async def on_submit(self, interaction: Any) -> None:
            if str(self.password.value).strip() != expected:
                await interaction.response.send_message(
                    _("Wrong password."), ephemeral=True)
                return
            await action(interaction)

    return ControlPassword()


def build_controls(server: MinecraftServer, module: Any = None) -> Any | None:
    """View with Start/Stop and Restart buttons bound to this server.

    The buttons follow the real server state: ``starting`` shows a disabled
    Stop, ``running`` shows Stop+Restart, ``stopping``/``stopped`` show Start.
    When a control password is saved the buttons ask for it first; ``/info``
    remains public.
    """
    api = module or discord
    if api is None:
        return None
    view = api.ui.View(timeout=None)
    toggle = api.ui.Button(custom_id=f"breeze:{server.id}:toggle")
    restart = api.ui.Button(
        label="Restart", style=api.ButtonStyle.secondary,
        custom_id=f"breeze:{server.id}:restart")

    def apply_state() -> None:
        state = str(getattr(server, "state", ""))
        if state == "starting":
            toggle.label = "Stop"
            toggle.style = api.ButtonStyle.danger
            toggle.disabled = True
            restart.disabled = True
        elif state == "stopping":
            toggle.label = "Start"
            toggle.style = api.ButtonStyle.success
            toggle.disabled = True
            restart.disabled = True
        elif sm.can_stop(server) or state == "running":
            toggle.label = "Stop"
            toggle.style = api.ButtonStyle.danger
            toggle.disabled = False
            restart.disabled = not sm.can_restart(server)
        else:
            # Stopped: Start is the main action; Restart stays visible but only
            # works when the server can actually be started.
            toggle.label = "Start"
            toggle.style = api.ButtonStyle.success
            toggle.disabled = not sm.can_start(server)
            restart.disabled = not sm.can_start(server)

    async def refresh(interaction: Any) -> None:
        apply_state()
        edit = getattr(interaction, "edit", None)
        if edit is not None:
            try:
                await edit(embed=build_embed(server, api), view=view)
                return
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't edit the Discord interaction", exc_info=True)
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(embed=build_embed(server, api), view=view)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't edit the Discord info message", exc_info=True)

    apply_state()

    async def perform(kind: str, interaction: Any) -> None:
        response = getattr(interaction, "response", None)
        if response is not None and not getattr(response, "is_done", lambda: True)():
            await response.defer(thinking=False)
        if kind == "restart":
            if sm.can_restart(server):
                await sm.restart_server(server)
            elif sm.can_start(server):
                await sm.start_server(server)
            else:
                await _followup_busy(interaction)
                return
        elif sm.can_stop(server):
            await sm.stop_server(server)
        elif sm.can_start(server):
            await sm.start_server(server)
        else:
            await _followup_busy(interaction)
            return
        await refresh(interaction)

    async def guarded(kind: str, interaction: Any) -> None:
        expected = get_password(server)
        if not expected:
            await perform(kind, interaction)
            return
        await interaction.response.send_modal(
            _password_modal(api, expected, lambda modal_interaction: perform(
                kind, modal_interaction)))

    async def toggle_callback(interaction: Any) -> None:
        await guarded("toggle", interaction)

    async def restart_callback(interaction: Any) -> None:
        await guarded("restart", interaction)

    toggle.callback = toggle_callback
    restart.callback = restart_callback
    view.add_item(toggle)
    view.add_item(restart)
    return view


async def _followup_busy(interaction: Any) -> None:
    try:
        await interaction.followup.send(
            _("The server is busy. Try again in a moment."), ephemeral=True)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Can't send the busy message", exc_info=True)


# ------------------------------------------------------------------ bot client

def looks_like_token(token: str) -> bool:
    """Cheap sanity check for a pasted bot token (Discord uses three parts)."""
    parts = (token or "").strip().split(".")
    return len(parts) == 3 and all(len(part) >= 6 for part in parts)


def _error_detail(error: BaseException) -> str:
    """A friendly, token-free explanation for a failed bot connection."""
    name = type(error).__name__
    if name == "LoginFailure":
        return _("Discord rejected the token. Copy it again from the Developer Portal.")
    if name == "PrivilegedIntentsRequired":
        return _("Enable the required intent in the Discord Developer Portal.")
    if isinstance(error, OSError):
        return _("Network error while connecting to Discord.")
    return _("Bot stopped ({error}).", error=name)


async def _make_client(server: MinecraftServer,
                       on_online: Callable[[Any], None] | None = None,
                       on_synced: Callable[[], None] | None = None,
                       on_sync_failed: Callable[[], None] | None = None) -> Any:
    """Create a DM-only client with the ``/info`` command and the control view."""
    api = discord
    # Default intents only: message content is privileged and would keep the
    # bot offline when it is not enabled in the Developer Portal.
    client = api.Client(intents=api.Intents.default())
    tree = api.app_commands.CommandTree(client)
    messages: list[Any] = []
    client._breeze_messages = messages  # pylint: disable=protected-access

    async def info_command(interaction: Any) -> None:  # pylint: disable=unused-variable
        if interaction.guild is not None:
            await interaction.response.send_message(
                _("Use this command in a private message with the bot."), ephemeral=True)
            return
        # A screenshot of the running game is attached only when the host is
        # actually playing; it is deleted right after Discord uploads it.
        screenshot = None
        image_url = None
        try:
            from breeze.core.screenshot import game_screenshot  # pylint: disable=import-outside-toplevel
            screenshot = game_screenshot() if server.is_active else None
        except Exception:  # pylint: disable=broad-exception-caught
            logger.debug("Can't capture the game screenshot", exc_info=True)
        try:
            if screenshot is not None:
                image_url = "attachment://breeze.png"
                file = api.File(str(screenshot), filename="breeze.png")
                message = await interaction.response.send_message(
                    embed=build_embed(server, image_url=image_url),
                    view=build_controls(server), file=file)
            else:
                message = await interaction.response.send_message(
                    embed=build_embed(server), view=build_controls(server))
            if message is not None:
                messages.append(message)
        finally:
            if screenshot is not None:
                try:
                    screenshot.unlink(missing_ok=True)
                except OSError:
                    logger.debug("Can't delete the temporary screenshot", exc_info=True)

    # Register the command for user installs in DMs only. The decorators exist
    # since discord.py 2.5; older versions keep working without them.
    app_commands = api.app_commands
    if hasattr(app_commands, "allowed_contexts"):
        info_command = app_commands.allowed_contexts(
            guilds=False, dms=True, private_channels=True)(info_command)
    if hasattr(app_commands, "allowed_installs"):
        info_command = app_commands.allowed_installs(
            guilds=False, users=True)(info_command)
    tree.command(name="info", description=_("Show the server status and controls"))(
        info_command)

    async def refresh_loop() -> None:
        """Keep every /info message in sync with state and player changes."""
        previous = None
        while True:
            await asyncio.sleep(REFRESH_INTERVAL)
            if not messages:
                continue
            data = info_data(server)
            snapshot = (data.state, data.players, data.version, data.address,
                        data.description, data.title, data.color)
            if snapshot == previous:
                continue
            previous = snapshot
            view = build_controls(server)
            for message in list(messages):
                try:
                    await message.edit(embed=build_embed(server), view=view)
                except Exception:  # pylint: disable=broad-exception-caught
                    logger.debug("Can't refresh a Discord info message", exc_info=True)
                    if message in messages:
                        messages.remove(message)

    @client.event
    async def on_ready() -> None:  # pylint: disable=unused-variable
        logger.info("Discord bot online for server %s", server.id)
        task = getattr(client, "_breeze_refresh_task", None)
        if task is None or task.done():
            client._breeze_refresh_task = asyncio.create_task(  # pylint: disable=protected-access
                refresh_loop(), name=f"breeze-info-{server.id}")
        # The bot is DM-only: drop any guild it was invited to before the rename
        # or by mistake, so it never answers in a server channel.
        for guild in list(getattr(client, "guilds", [])):
            try:
                await guild.leave()
                logger.info("Left guild %s: this bot is DM-only", getattr(guild, "id", "?"))
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't leave guild %s", getattr(guild, "id", "?"), exc_info=True)
        if on_online is not None:
            try:
                on_online(client.user)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't report the Discord bot status", exc_info=True)
        # The bot is user-installed, so only global commands are needed. Global
        # sync can be slow; retry so a transient failure doesn't leave the DM
        # without /info until the next restart.
        for attempt in range(3):
            try:
                await tree.sync()
                client._breeze_synced = True  # pylint: disable=protected-access
                if on_synced is not None:
                    on_synced()
                return
            except Exception:  # pylint: disable=broad-exception-caught
                logger.warning("Can't sync Discord commands for %s (attempt %s)",
                               server.id, attempt + 1, exc_info=True)
                if attempt < 2:
                    await asyncio.sleep(5 * (attempt + 1))
        if on_sync_failed is not None:
            on_sync_failed()

    @client.event
    async def on_disconnect() -> None:  # pylint: disable=unused-variable
        task = getattr(client, "_breeze_refresh_task", None)
        if task is not None:
            task.cancel()
            client._breeze_refresh_task = None  # pylint: disable=protected-access

    @client.event
    async def on_guild_join(guild: Any) -> None:  # pylint: disable=unused-variable
        logger.info("Leaving guild %s: this bot is DM-only", getattr(guild, "id", "?"))
        try:
            await guild.leave()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.debug("Can't leave guild %s", getattr(guild, "id", "?"), exc_info=True)

    return client


# ------------------------------------------------------------------ lifecycle

@dataclass(frozen=True)
class BotStatus:
    """What the settings page shows next to the token field."""

    state: str          # offline | connecting | online | error
    detail: str = ""
    commands: str = "unknown"   # unknown | syncing | ready | failed


@dataclass
class _BotEntry:
    fingerprint: str
    task: asyncio.Task
    client: Any = None
    server: Any = None


# Errors that a retry can't fix: the token or the app configuration is wrong.
_FATAL_ERRORS = {"LoginFailure", "PrivilegedIntentsRequired"}


class BotManager:
    """Owns one long-lived bot task per server token."""

    def __init__(self) -> None:
        self._entries: dict[str, _BotEntry] = {}
        self._status: dict[str, BotStatus] = {}
        self._stop_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _event(self) -> asyncio.Event:
        loop = asyncio.get_running_loop()
        if self._loop is not loop or self._stop_event is None:
            self._loop = loop
            self._stop_event = asyncio.Event()
        return self._stop_event

    def status(self, server: MinecraftServer) -> BotStatus:
        """Current bot state for the settings page (never starts anything)."""
        if not has_token(server):
            return BotStatus("offline", _("No token saved."))
        known = self._status.get(server.id)
        if known is not None:
            return known
        # The token exists and the app is running: the startup task is about to
        # start this bot. Saying "offline" here would look like a failure.
        return BotStatus("connecting", _("Starting the bot…"))

    def _set_status(self, server_id: str, state: str, detail: str = "",
                    commands: str | None = None) -> None:
        current = self._status.get(server_id)
        if commands is None:
            commands = current.commands if current is not None else "unknown"
        self._status[server_id] = BotStatus(state, detail, commands)

    async def start(self, server: MinecraftServer) -> None:
        """Start (or restart after a token change) the bot for one server."""
        if discord is None:
            logger.warning("discord.py is not installed: the Discord bot is disabled")
            self._set_status(server.id, "error", _("discord.py is not installed."))
            return
        token = get_token(server)
        if not token:
            await self.stop(server)
            self._set_status(
                server.id, "offline",
                _("The saved token can't be decrypted.") if has_token(server)
                else _("No token saved."))
            return
        if not looks_like_token(token):
            await self.stop(server)
            self._set_status(
                server.id, "error",
                _("The token format looks wrong. Copy the bot token again."))
            return
        fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest()
        current = self._entries.get(server.id)
        if current is not None and current.fingerprint == fingerprint and not current.task.done():
            return
        if current is not None:
            await self.stop(server)

        self._set_status(server.id, "connecting", _("Connecting to Discord…"),
                         commands="syncing")

        def report_online(user: Any) -> None:
            name = getattr(user, "name", None) or getattr(user, "display_name", "") or ""
            self._set_status(server.id, "online", str(name), commands="syncing")

        def report_synced() -> None:
            current_status = self._status.get(server.id)
            name = current_status.detail if current_status is not None else ""
            self._set_status(server.id, "online", name, commands="ready")

        def report_sync_failed() -> None:
            current_status = self._status.get(server.id)
            name = current_status.detail if current_status is not None else ""
            self._set_status(server.id, "online", name, commands="failed")

        # The client is created inside the task so a bad token can't break the
        # whole startup path. Network failures are retried with a backoff.
        async def run() -> None:
            delay = 5
            while True:
                try:
                    client = await _make_client(
                        server, report_online, report_synced, report_sync_failed)
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning("Can't build the Discord bot for %s", server.id,
                                   exc_info=True)
                    self._set_status(server.id, "error", _error_detail(e))
                    return
                entry = self._entries.get(server.id)
                if entry is None:  # stopped while the client was being built
                    await client.close()
                    return
                entry.client = client
                logger.info("Starting Discord bot for server %s", server.id)
                try:
                    await client.start(token)
                    self._set_status(server.id, "offline", _("Bot stopped."))
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # pylint: disable=broad-exception-caught
                    # Never log the token: Discord exceptions can contain the
                    # login payload.
                    logger.warning("Discord bot for server %s stopped: %s",
                                   server.id, type(e).__name__)
                    if type(e).__name__ in _FATAL_ERRORS:
                        self._set_status(server.id, "error", _error_detail(e))
                        return
                    self._set_status(server.id, "connecting",
                                     _("Connection lost. Retrying…"))
                finally:
                    try:
                        await client.close()
                    except Exception:  # pylint: disable=broad-exception-caught
                        pass
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)

        task = asyncio.create_task(run(), name=f"breeze-discord-{server.id}")
        self._entries[server.id] = _BotEntry(fingerprint, task, server=server)

    async def stop(self, server: MinecraftServer) -> None:
        entry = self._entries.pop(server.id, None)
        self._status.pop(server.id, None)
        if entry is None:
            return
        entry.task.cancel()
        try:
            await entry.task
        except (asyncio.CancelledError, Exception):  # pylint: disable=broad-exception-caught
            pass
        if entry.client is not None:
            try:
                await entry.client.close()
            except Exception:  # pylint: disable=broad-exception-caught
                pass

    async def reload(self, server: MinecraftServer) -> None:
        await self.stop(server)
        await self.start(server)

    async def announce_host(self, available: bool) -> None:
        """Edit every open /info message with the host online/offline footer."""
        for entry in list(self._entries.values()):
            client, server = entry.client, entry.server
            if client is None or server is None:
                continue
            messages = getattr(client, "_breeze_messages", None) or []
            try:
                embed = build_embed(server, host_available=available)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't build the host status embed", exc_info=True)
                continue
            for message in list(messages):
                try:
                    await message.edit(embed=embed)
                except Exception:  # pylint: disable=broad-exception-caught
                    logger.debug("Can't edit a Discord info message", exc_info=True)

    async def run(self) -> None:
        """App-scoped task: keep every configured bot online until shutdown."""
        event = self._event()
        event.clear()
        for server in sm.get_servers():
            await self.start(server)
        try:
            await event.wait()
        finally:
            # The app is closing: tell the open /info messages the host is off.
            try:
                await asyncio.wait_for(self.announce_host(False), 5)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug("Can't announce the host shutdown", exc_info=True)
            await self.stop_all()

    async def stop_all(self) -> None:
        event = self._stop_event
        if event is not None:
            event.set()
        for server_id in list(self._entries):
            server = sm.find_server(server_id)
            if server is not None:
                await self.stop(server)


manager = BotManager()
