"""Per-server Discord token storage, bot lifecycle and the info embed data."""

import asyncio
from types import SimpleNamespace

import pytest

from mcsc_gui.core import discord_bot, secure_store
from mcsc_gui.core.server_prefs import ServerPrefs
from mcsc_gui.core import server_manager as sm


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    store = ServerPrefs(tmp_path / "prefs.json")
    monkeypatch.setattr(sm, "prefs", store)
    monkeypatch.setattr(secure_store, "_default_key_path", lambda: tmp_path / ".secret.key")
    return store


def test_token_is_stored_encrypted_and_can_be_changed_or_removed(prefs):
    server = SimpleNamespace(id="discord-server")

    discord_bot.set_token(server, "first-token")
    blob = prefs.get(server.id, discord_bot.TOKEN_PREF)
    assert blob and "first-token" not in blob
    assert discord_bot.get_token(server) == "first-token"

    discord_bot.set_token(server, "second-token")
    assert discord_bot.get_token(server) == "second-token"

    discord_bot.set_token(server, "")
    assert not discord_bot.has_token(server)
    assert discord_bot.get_token(server) is None


def test_token_shape_and_status_for_an_unconfigured_server(prefs):
    assert discord_bot.looks_like_token(
        "MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz")
    assert not discord_bot.looks_like_token("not-a-token")
    assert not discord_bot.looks_like_token("two.parts")
    assert not discord_bot.looks_like_token("")

    server = SimpleNamespace(id="no-token")
    assert discord_bot.manager.status(server).state == "offline"
    discord_bot.set_token(server, "MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz")
    # A saved token means the startup task is about to connect: showing
    # "offline" here would look like the bot had already failed.
    assert discord_bot.manager.status(server).state == "connecting"


def test_friendly_error_does_not_include_the_token():
    class LoginFailure(Exception):
        pass

    detail = discord_bot._error_detail(LoginFailure("secret-token-value"))

    assert "secret-token-value" not in detail
    assert "token" in detail.lower()


def test_client_only_uses_default_intents_and_dm_only_slash_command(monkeypatch):
    """The bot must connect without the privileged Message Content intent."""

    class FakeIntents:
        def __init__(self):
            self.message_content = False

        @classmethod
        def default(cls):
            return cls()

    class FakeClient:
        def __init__(self, *, intents):
            self.intents = intents
            self.events = {}
            self.user = SimpleNamespace(name="BreezeBot")

        def event(self, callback):
            self.events[callback.__name__] = callback
            return callback

    trees = []

    class FakeTree:
        def __init__(self, client):
            self.client = client
            self.commands = {}
            self.synced = False
            trees.append(self)

        def command(self, *, name, description):
            def decorator(callback):
                self.commands[name] = callback
                return callback

            return decorator

        async def sync(self):
            self.synced = True

    def allowed_contexts(**values):
        def decorator(callback):
            callback.allowed_contexts = values
            return callback

        return decorator

    def allowed_installs(**values):
        def decorator(callback):
            callback.allowed_installs = values
            return callback

        return decorator

    fake_discord = SimpleNamespace(
        Intents=FakeIntents,
        Client=FakeClient,
        app_commands=SimpleNamespace(
            CommandTree=FakeTree,
            allowed_contexts=allowed_contexts,
            allowed_installs=allowed_installs,
        ),
    )
    monkeypatch.setattr(discord_bot, "discord", fake_discord)

    reported = []
    client = asyncio.run(discord_bot._make_client(
        SimpleNamespace(id="srv"), reported.append))

    assert client.intents.message_content is False
    assert len(trees) == 1
    tree = trees[0]
    command = tree.commands["info"]
    assert command.allowed_contexts == {
        "guilds": False, "dms": True, "private_channels": True}
    assert command.allowed_installs == {"guilds": False, "users": True}

    asyncio.run(client.events["on_ready"]())

    assert tree.synced
    assert client._breeze_synced is True  # pylint: disable=protected-access
    assert [user.name for user in reported] == ["BreezeBot"]


def test_strip_colors_removes_style_and_hex_codes():
    # The reported bug: §l survived and showed as a raw code in Discord.
    assert discord_bot.strip_colors("§c§lDragoni §rNiger") == ("Dragoni Niger", 0xFF5555)
    assert discord_bot.strip_colors("&a&lHello&r") == ("Hello", 0x55FF55)
    assert discord_bot.strip_colors("§x§1§2§3§4§5§6Hex") == ("Hex", 0x123456)
    assert discord_bot.strip_colors("plain") == ("plain", None)


def test_info_data_uses_colored_name_description_and_live_players(monkeypatch):
    server = SimpleNamespace(
        id="srv", is_active=True,
        config=SimpleNamespace(name="§aBreeze", version="1.21.8"),
        read_properties=lambda: {"motd": "§c§lHello §rthere"},
    )
    status = SimpleNamespace(known=True, online=3, max=20)
    monkeypatch.setattr(discord_bot.players, "status", lambda _id: status)
    monkeypatch.setattr(discord_bot.sm, "connection_address",
                        lambda _server: "192.168.1.4:25565")

    data = discord_bot.info_data(server)

    assert data.title == "Breeze"
    assert data.color == 0x55FF55
    assert data.description == "Hello there"
    assert data.state == "Online"
    assert data.players == "3/20"
    assert data.version == "1.21.8"
    assert data.address == "192.168.1.4:25565"


def test_info_data_prefers_the_craftip_address(monkeypatch):
    server = SimpleNamespace(
        id="srv", is_active=True,
        config=SimpleNamespace(name="Breeze", version="1.21.8"),
        read_properties=lambda: {"motd": "Hello"},
    )
    monkeypatch.setattr(discord_bot.players, "status",
                        lambda _id: SimpleNamespace(known=True, online=1, max=10))
    monkeypatch.setattr(discord_bot.craftip, "address",
                        lambda _server: "quiet-river.craftip.net")
    monkeypatch.setattr(discord_bot.sm, "connection_address",
                        lambda _server: "192.168.1.4:25565")

    assert discord_bot.info_data(server).address == "quiet-river.craftip.net"


def test_info_data_falls_back_when_craftip_is_not_configured(monkeypatch):
    server = SimpleNamespace(
        id="srv", is_active=True,
        config=SimpleNamespace(name="Breeze", version="1.21.8"),
        read_properties=lambda: {"motd": "Hello"},
    )
    monkeypatch.setattr(discord_bot.players, "status",
                        lambda _id: SimpleNamespace(known=True, online=1, max=10))
    monkeypatch.setattr(discord_bot.craftip, "address", lambda _server: None)
    monkeypatch.setattr(discord_bot.sm, "connection_address",
                        lambda _server: "10.0.0.2:25565")

    assert discord_bot.info_data(server).address == "10.0.0.2:25565"


def test_info_data_marks_a_stopped_server_offline(monkeypatch):
    server = SimpleNamespace(
        id="srv", is_active=False, state="stopped",
        config=SimpleNamespace(name="Plain"),
        read_properties=lambda: {},
    )
    monkeypatch.setattr(discord_bot.players, "status",
                        lambda _id: SimpleNamespace(known=False, online=None, max=None))

    data = discord_bot.info_data(server)

    assert data.description == "No description set."
    assert data.state == "Stopped"
    assert data.players == "Offline"
    assert data.color == 0x95A5A6


def test_build_embed_has_no_static_image_and_rich_fields(monkeypatch):
    class FakeEmbed:
        def __init__(self, **kwargs):
            self.values = kwargs
            self.fields = []

        def set_image(self, *, url):
            self.image_url = url

        def add_field(self, *, name, value, inline):
            self.fields.append((name, value, inline))

        def set_footer(self, *, text):
            self.footer = text

    server = SimpleNamespace(
        id="srv", is_active=True,
        config=SimpleNamespace(name="Server", version="1.20.1"),
        read_properties=lambda: {"motd": "Hi"},
    )
    monkeypatch.setattr(discord_bot.players, "status",
                        lambda _id: SimpleNamespace(known=True, online=1, max=10))
    monkeypatch.setattr(discord_bot.sm, "connection_address",
                        lambda _server: "10.0.0.2:25565")

    embed = discord_bot.build_embed(server, SimpleNamespace(Embed=FakeEmbed))

    assert embed.values["title"] == "Server"
    assert not hasattr(embed, "image_url")  # no app screenshot by default
    assert ("Status", "Online", True) in embed.fields
    assert ("Players", "1/10", True) in embed.fields
    assert ("Version", "1.20.1", True) in embed.fields
    assert ("Address", "`10.0.0.2:25565`", False) in embed.fields
    assert "Host available" in embed.footer

    offline = discord_bot.build_embed(
        server, SimpleNamespace(Embed=FakeEmbed), host_available=False)
    assert "Host offline" in offline.footer

    with_image = discord_bot.build_embed(
        server, SimpleNamespace(Embed=FakeEmbed), image_url="attachment://breeze.png")
    assert with_image.image_url == "attachment://breeze.png"


def test_control_password_is_random_four_digits_and_encrypted(prefs):
    server = SimpleNamespace(id="password-server")

    generated = discord_bot.ensure_password(server)

    assert len(generated) == 4 and generated.isdigit()
    blob = prefs.get(server.id, discord_bot.PASSWORD_PREF)
    assert blob and generated not in blob
    assert discord_bot.get_password(server) == generated

    assert discord_bot.set_password(server, "6767")
    assert discord_bot.get_password(server) == "6767"
    assert not discord_bot.set_password(server, "12")
    assert not discord_bot.set_password(server, "abcd")
    assert discord_bot.get_password(server) == "6767"

    discord_bot.set_password(server, "")
    assert discord_bot.get_password(server) == ""


def test_saving_a_token_creates_the_control_password(prefs):
    server = SimpleNamespace(id="auto-password")

    discord_bot.set_token(server, "MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz")

    password = discord_bot.get_password(server)
    assert len(password) == 4 and password.isdigit()

    discord_bot.set_token(server, "")
    assert discord_bot.get_password(server) == ""


def test_info_attaches_the_game_screenshot_and_deletes_it_after_upload(
        tmp_path, monkeypatch):
    """The embed image is a temporary file from the host, never permanent."""
    class FakeIntents:
        @classmethod
        def default(cls):
            return cls()

    class FakeClient:
        def __init__(self, *, intents):
            self.intents = intents
            self.events = {}

        def event(self, callback):
            self.events[callback.__name__] = callback
            return callback

    trees = []

    class FakeTree:
        def __init__(self, _client):
            self.commands = {}
            trees.append(self)

        def command(self, *, name, description):
            def decorator(callback):
                self.commands[name] = callback
                return callback

            return decorator

        async def sync(self):
            return None

    sent = []

    class FakeFile:
        def __init__(self, path, filename):
            self.path, self.filename = path, filename

    class FakeResponse:
        async def send_message(self, **kwargs):
            sent.append(kwargs)
            return SimpleNamespace(id=1)

    interaction = SimpleNamespace(guild=None, response=FakeResponse())

    fake_discord = SimpleNamespace(
        Intents=FakeIntents,
        Client=FakeClient,
        File=FakeFile,
        app_commands=SimpleNamespace(CommandTree=FakeTree),
    )
    monkeypatch.setattr(discord_bot, "discord", fake_discord)
    monkeypatch.setattr(discord_bot, "build_embed", lambda *_a, **_k: object())
    monkeypatch.setattr(discord_bot, "build_controls", lambda *_a, **_k: None)

    image = tmp_path / "game.png"
    image.write_bytes(b"PNG")
    from mcsc_gui.core import screenshot as screenshot_module
    monkeypatch.setattr(screenshot_module, "game_screenshot", lambda: image)

    server = SimpleNamespace(id="srv", is_active=True)
    asyncio.run(discord_bot._make_client(server))
    command = trees[0].commands["info"]

    asyncio.run(command(interaction))

    assert sent and sent[0]["file"].path == str(image)
    assert not image.exists()  # the attachment was uploaded and then removed

