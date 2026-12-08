"""Local player records: vanilla JSON files and console commands."""

import asyncio
import json

import pytest

from breeze_core.files import read_config_file, write_config_file

from breeze.core import player_records, server_manager


class FakeServer:
    """Minimal server object exposing what player_records needs."""

    def __init__(self, root, *, active=False, state="stopped"):
        self.server_dir = root
        self.id = "srv"
        self.is_active = active
        self.state = state

    def config_file_path(self, name):
        return self.server_dir / name

    def read_config(self, name):
        return read_config_file(self.config_file_path(name))

    def write_config(self, name, data):
        path = self.config_file_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_config_file(path, data)

    def read_properties(self):
        path = self.config_file_path("server.properties")
        return read_config_file(path) if path.is_file() else {}

    def write_properties(self, values):
        self.write_config("server.properties", values)


def dump_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_whitelist_property_variants_and_preserves_other_keys(tmp_path):
    server = FakeServer(tmp_path)
    assert not player_records.whitelist_enabled(server)  # no key: vanilla default

    server.write_properties({"motd": "Hi", "whitelist": "TRUE", "white-list": "false"})
    assert player_records.whitelist_enabled(server)  # modern key wins

    server.write_properties({"motd": "Hi", "white-list": "true", "online-mode": "false"})
    assert player_records.whitelist_enabled(server)  # legacy key still understood

    player_records.set_whitelist_enabled(server, False)
    properties = server.read_properties()
    assert properties == {"motd": "Hi", "white-list": "false", "online-mode": "false"}
    assert "whitelist" not in properties

    player_records.set_whitelist_enabled(server, True)
    assert server.read_properties()["white-list"] == "true"
    assert server.read_properties()["motd"] == "Hi"

    server.write_properties({"motd": "Hi", "whitelist": "false"})
    player_records.set_whitelist_enabled(server, True)
    assert server.read_properties() == {"motd": "Hi", "whitelist": "true"}


def test_offline_uuid_skips_crafatar_and_is_resolved_by_name(tmp_path):
    """Offline-mode v3 UUIDs have no Crafatar face: the UI must look up the name."""
    server = FakeServer(tmp_path)
    offline = "b50ad385-829d-3141-a216-7e7d7539ba7f"  # v3, derived from the name
    dump_json(server.server_dir / "usercache.json", [
        {"uuid": offline, "name": "Alex"}])

    [record] = player_records.list_players(server)

    assert player_records.is_offline_uuid(offline)
    assert not player_records.is_offline_uuid(
        "8667ba71-b85a-4004-af54-457a9734eed7")  # Mojang v4
    assert record.uuid == offline
    assert record.avatar_url is None


def test_list_players_merges_files_and_online_names(tmp_path):
    server = FakeServer(tmp_path)
    dump_json(server.server_dir / "usercache.json", [
        {"uuid": "0123456789ABCDEF0123456789ABCDEF", "name": "Alex", "expires": "2030-01-01"},
    ])
    dump_json(server.server_dir / "whitelist.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Steve", "extra": 1},
    ])
    dump_json(server.server_dir / "ops.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "steve", "level": 4},
    ])
    dump_json(server.server_dir / "banned-players.json", ["Creeper"])

    records = player_records.list_players(server, ("STEVE", "Newbie"))
    assert [record.name for record in records] == ["Alex", "Creeper", "Newbie", "Steve"]

    alex = records[0]
    assert alex.uuid == "01234567-89AB-CDEF-0123-456789ABCDEF"
    assert alex.avatar_url == (
        "https://crafatar.com/avatars/01234567-89AB-CDEF-0123-456789ABCDEF?size=64&overlay")
    assert not alex.online and not alex.op and not alex.whitelisted and not alex.banned

    steve = records[3]
    assert steve.online and steve.op and steve.whitelisted
    assert not steve.banned
    assert steve.uuid == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    creeper = records[1]
    assert creeper.banned and creeper.uuid is None and creeper.avatar_url is None
    newbie = records[2]
    assert newbie.online and newbie.uuid is None and newbie.avatar_url is None

    assert player_records.list_players(server) == sorted(
        player_records.list_players(server), key=lambda r: r.name.casefold())


def test_validation_of_names_and_addresses():
    assert player_records.validate_name("  Steve_1 ") == "Steve_1"
    for bad in ("", "too-long-player-name", "bad-name", "with.dot", "has space"):
        with pytest.raises(ValueError, match="Player name"):
            player_records.validate_name(bad)

    for good in ("1.2.3.4", "2001:db8::1", "10.0.0.0/8", "192.168.1.0/24"):
        assert player_records.validate_address(good) == good
    for bad in ("", "999.999.999.999", "not-an-ip", "10.0.0.0/33"):
        with pytest.raises(ValueError, match="IP address"):
            player_records.validate_address(bad)


def test_mutations_round_trip_and_preserve_unknown_fields(tmp_path):
    server = FakeServer(tmp_path)
    dump_json(server.server_dir / "usercache.json", [
        {"uuid": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "name": "Alex"}])
    dump_json(server.server_dir / "whitelist.json", [
        {"uuid": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "name": "Old", "custom": 7}])

    player_records.add_whitelist(server, "Alex")
    player_records.add_whitelist(server, "alex")  # no duplicate
    whitelist = load_json(server.server_dir / "whitelist.json")
    assert [entry["name"] for entry in whitelist] == ["Old", "Alex"]
    assert whitelist[1] == {"uuid": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "name": "Alex"}
    assert whitelist[0]["custom"] == 7

    player_records.grant_op(server, "Alex")
    assert load_json(server.server_dir / "ops.json") == [{
        "uuid": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "name": "Alex", "level": 4,
        "bypassesPlayerLimit": False}]

    player_records.ban_player(server, "Alex", "griefing")
    assert load_json(server.server_dir / "banned-players.json") == [{
        "uuid": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "name": "Alex", "reason": "griefing"}]

    player_records.ban_ip(server, "10.0.0.0/8", "range ban")
    assert load_json(server.server_dir / "banned-ips.json") == [{
        "ip": "10.0.0.0/8", "reason": "range ban"}]

    records = {record.name: record for record in player_records.list_players(server)}
    assert records["Alex"].op and records["Alex"].whitelisted and records["Alex"].banned
    assert records["Old"].whitelisted

    player_records.revoke_op(server, "Alex")
    player_records.unban_player(server, "Alex")
    player_records.unban_ip(server, "10.0.0.0/8")
    player_records.remove_whitelist(server, "OLD")
    records = {record.name: record for record in player_records.list_players(server)}
    assert not records["Alex"].op and not records["Alex"].banned
    assert "Old" not in records  # no other list mentions the removed player
    assert load_json(server.server_dir / "whitelist.json") == [{
        "uuid": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "name": "Alex"}]

    with pytest.raises(ValueError, match="Player name"):
        player_records.add_whitelist(server, "bad-name")
    with pytest.raises(ValueError, match="IP address"):
        player_records.ban_ip(server, "not-an-ip")


def test_run_player_action_sends_commands_while_active(monkeypatch, tmp_path):
    calls = []

    async def fake_send(server, command):
        calls.append((server, command))

    monkeypatch.setattr(server_manager, "send_command", fake_send)
    server = FakeServer(tmp_path, active=True)
    asyncio.run(player_records.run_player_action(server, "add_whitelist", "Steve"))
    asyncio.run(player_records.run_player_action(server, "grant_op", "Alex"))
    asyncio.run(player_records.run_player_action(server, "ban_player", "Creeper", "bye"))
    asyncio.run(player_records.run_player_action(server, "ban_ip", "Steve", "range ban"))
    asyncio.run(player_records.run_player_action(server, "remove_whitelist", "Old"))
    asyncio.run(player_records.run_player_action(server, "unban_player", "Creeper"))
    asyncio.run(player_records.run_player_action(server, "unban_ip", "10.0.0.0/8"))

    assert [command for _server, command in calls] == [
        "whitelist add Steve",
        "op Alex",
        "ban Creeper bye",
        "ban-ip Steve range ban",
        "whitelist remove Old",
        "pardon Creeper",
        "pardon-ip 10.0.0.0/8",
    ]
    assert all(item[0] is server for item in calls)
    assert not (tmp_path / "whitelist.json").exists()  # never write files of a live server

    starting = FakeServer(tmp_path / "starting", state="running")
    asyncio.run(player_records.run_player_action(starting, "grant_op", "Alex"))
    assert calls[-1] == (starting, "op Alex")


def test_run_player_action_writes_files_when_stopped(monkeypatch, tmp_path):
    server = FakeServer(tmp_path)
    asyncio.run(player_records.run_player_action(server, "add_whitelist", "Steve"))
    assert [entry["name"] for entry in load_json(tmp_path / "whitelist.json")] == ["Steve"]

    with pytest.raises(ValueError, match="Unknown player action"):
        asyncio.run(player_records.run_player_action(server, "nope", "Steve"))
    with pytest.raises(ValueError, match="Player name"):
        asyncio.run(player_records.run_player_action(server, "grant_op", "bad-name"))

    # A name can be sent to a running server (vanilla resolves it), but a direct
    # banned-ips.json write needs an explicit address.
    with pytest.raises(ValueError, match="IP address"):
        asyncio.run(player_records.run_player_action(server, "ban_ip", "Steve"))
