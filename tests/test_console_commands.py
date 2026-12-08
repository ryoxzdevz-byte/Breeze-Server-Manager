"""Console shortcuts are translated to the command each server type understands."""

from breeze_core import ServerType

from breeze.core.server_manager import console_command


def test_spigot_family_keeps_the_native_tps_command():
    for kind in (ServerType.PAPER, ServerType.PURPUR, ServerType.SPIGOT,
                 ServerType.PUFFERFISH, ServerType.LEAVES, ServerType.FOLIA,
                 ServerType.CRAFTBUKKIT):
        assert console_command(kind, "tps") == "tps"
        assert console_command(kind, "/mspt") == "mspt"


def test_forge_and_neoforge_use_their_own_tps_command():
    assert console_command(ServerType.FORGE, "tps") == "forge tps"
    assert console_command(ServerType.MOHIST, "/tps") == "forge tps"
    assert console_command(ServerType.MAGMA, "mspt") == "forge tps"
    assert console_command(ServerType.NEOFORGE, "tick") == "neoforge tps"


def test_vanilla_tick_query_and_other_forks_use_spark():
    assert console_command(ServerType.VANILLA, "tick") == "tick query"
    assert console_command(ServerType.VANILLA, "tps") == "spark tps"
    assert console_command(ServerType.FABRIC, "tps") == "spark tps"
    assert console_command(ServerType.QUILT, "tick") == "spark tps"


def test_other_commands_and_empty_text_are_untouched():
    assert console_command(ServerType.FORGE, "say hello") == "say hello"
    assert console_command(ServerType.PAPER, "") == ""
    assert console_command(999, "tps") == "tps"


def test_a_tick_argument_does_not_leak_into_a_translated_command():
    assert console_command(ServerType.NEOFORGE, "tick query") == "neoforge tps"
    assert console_command(ServerType.PAPER, "tps") == "tps"
