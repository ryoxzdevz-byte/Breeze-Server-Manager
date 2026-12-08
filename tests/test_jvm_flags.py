"""Launch flags: keep an idle server close to 1 GB instead of the whole Xmx."""

from pathlib import Path

from breeze_core import ForgeServer, PaperServer, ServerConfig, ServerType
from breeze_core.servers.base import LOW_MEMORY_JVM_FLAGS


def _config(tmp_path: Path, ram_gb: int):
    config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=ram_gb)
    config.path = tmp_path / "server"
    config.path.mkdir(parents=True, exist_ok=True)
    return config


def test_paper_reserves_one_gb_and_uses_low_memory_gc(tmp_path):
    command = PaperServer(_config(tmp_path, 8)).build_command()
    assert command[:4] == ["java", "-Xmx8G", "-Xms1G", "-XX:+UseG1GC"]
    assert "-XX:+AlwaysPreTouch" not in command
    for flag in LOW_MEMORY_JVM_FLAGS:
        assert flag in command
    assert command[-1] == "nogui"
    assert command[-2].endswith("server.jar")


def test_small_heap_never_gets_a_larger_start_heap(tmp_path):
    command = PaperServer(_config(tmp_path, 1)).build_command()
    assert command[1:3] == ["-Xmx1G", "-Xms1G"]


def test_user_flags_override_the_defaults(tmp_path):
    config = _config(tmp_path, 4)
    config.jvm_args = ["-XX:MaxGCPauseMillis=500", "-Dcustom=1"]
    command = PaperServer(config).build_command()
    assert command.index("-XX:MaxGCPauseMillis=500") > command.index(
        "-XX:MaxGCPauseMillis=200")
    assert "-Dcustom=1" in command


def test_forge_keeps_the_argument_files_and_low_memory_flags(tmp_path):
    config = _config(tmp_path, 6)
    config.server_type = ServerType.FORGE
    installed = config.path / "server"
    (installed / "user_jvm_args.txt").parent.mkdir(parents=True, exist_ok=True)
    (installed / "user_jvm_args.txt").write_text("-Dforge=1\n", encoding="utf-8")
    args_dir = (installed / "libraries" / "net" / "minecraftforge" / "forge"
                / "1.21.4")
    args_dir.mkdir(parents=True, exist_ok=True)
    for name in ("win_args.txt", "unix_args.txt"):
        (args_dir / name).write_text(
            "--mainClass net.minecraft.server.MinecraftServer\n",
            encoding="utf-8")
    command = ForgeServer(config).build_command()
    assert command[:3] == ["java", "@user_jvm_args.txt", "-Xmx6G"]
    assert command[3] == "-Xms1G"
    assert "-XX:+UseG1GC" in command
    assert command[-1] == "nogui"
