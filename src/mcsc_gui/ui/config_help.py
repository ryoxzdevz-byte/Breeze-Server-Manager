"""Plain-language explanations for the keys shown in the config editor.

PlayHosting-style help: every value has a tooltip and an inline explanation, and
the guided editor also shows the default value and the sensible range next to
each numeric option. Keys that aren't in the table are explained from their
name, their file and their value type, so **no row is ever left unexplained**
and the editor never tells the user to "leave it unless you know".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mcsc_gui.core.translations import translate as _

# Exact key paths win; plain key names are used as a friendly fallback.
KEY_HELP: dict[str, str] = {
    # server.properties
    "motd": "The message shown under the server name in the multiplayer list. Use & for colors.",
    "server-port": "The TCP port players connect to. It must match the port set in Breeze.",
    "max-players": "Maximum number of players allowed online at the same time.",
    "pvp": "Lets players damage each other. Turn it off for a peaceful/build server.",
    "difficulty": "How hard the world is: peaceful, easy, normal or hard.",
    "gamemode": "The game mode given to new players: survival, creative, adventure or spectator.",
    "level-seed": "The world generation seed. Leave it empty for a random world.",
    "level-type": "The kind of world generated (default, flat, large biomes, abandoned).",
    "spawn-protection": "Radius around spawn where only operators can build. 0 disables it.",
    "view-distance": "How many chunks are sent around each player. Higher values use more RAM and CPU.",
    "simulation-distance": "How far from players mobs and redstone keep working. Lower values save CPU.",
    "online-mode": "Checks player accounts with Mojang. Keep it on for public servers.",
    "allow-flight": "Allows flying without a plugin; may let players bypass anti-cheat checks.",
    "enable-command-block": "Lets command blocks run. Needed only if you use command blocks.",
    "enable-query": "Breeze turns this on to read the online players. See the note above.",
    "query.port": "UDP port used by the Query protocol. Breeze manages it for player tracking.",
    "generate-structures": "Generates villages, temples and other structures in new chunks.",
    "spawn-animals": "Whether animals spawn naturally.",
    "spawn-monsters": "Whether hostile mobs spawn at night or in dark places.",
    "spawn-npcs": "Whether villagers spawn in generated villages.",
    "allow-nether": "Enables travel to and from the Nether.",
    "hardcore": "Hard difficulty with one life; death puts the player in spectator mode.",
    "white-list": "Only players on the whitelist may join. Use the console to manage it.",
    "whitelist": "Only whitelisted players may join. Add names in the Whitelist tab.",
    "enforce-whitelist": "Kicks players who are already online but no longer on the whitelist.",
    "resource-pack": "URL of a resource pack automatically offered to players.",
    "resource-pack-prompt": "Message shown when players are asked to use the resource pack.",
    "require-resource-pack": "Disconnects players who refuse the resource pack.",
    "network-compression-threshold": "Packets larger than this are compressed. -1 disables compression.",
    "max-tick-time": "Milliseconds a tick may take before the server is stopped as unresponsive.",
    "sync-chunk-writes": "Writes chunks synchronously; safer but can cause slowdowns.",
    "use-native-transport": "Uses an optimized networking backend on supported systems.",
    "entity-broadcast-range-percentage": "Scales how far entity updates are sent. Lower values save bandwidth.",
    "prevent-proxy-connections": "Blocks connections through proxies and VPNs.",
    "rate-limit": "Maximum number of messages a player may send before being kicked.",
    "enable-rcon": "Lets remote tools run server commands. Keep it off unless you use a control panel.",
    "rcon.port": "TCP port used by RCON. Keep it private; never expose it to the internet.",
    "rcon.password": "Password RCON clients must enter. Use a long, unique password.",
    "op-permission-level": "Permission level given to new operators, from 1 (bypass spawn protection) to 4 (full control).",
    "function-permission-level": "Permission level used while running functions from datapacks.",
    "player-idle-timeout": "Minutes without activity before a player is kicked. 0 never kicks.",
    "pause-when-empty-seconds": "Seconds with no players before the server pauses to save resources. 0 disables pausing.",
    "enable-status": "Answers the multiplayer-list ping so players see your MOTD and player count.",
    "hide-online-players": "Hides the player list in the multiplayer list while the server is running.",
    "broadcast-rcon-to-ops": "Shows RCON commands and replies to operators in chat.",
    "broadcast-console-to-ops": "Shows console commands and replies to operators in chat.",
    "log-ips": "Adds player IP addresses to the log. Turn it off for stricter privacy.",
    "force-gamemode": "Puts players back into the default game mode every time they join.",
    "allow-cheats": "Enables cheats (commands) for worlds created with this setting.",
    "max-world-size": "Maximum world border radius in blocks.",
    "max-build-height": "Highest block players may build at.",
    "force-gamemode": "Puts players back into the default game mode every time they join.",
    "spawn-radius": "How far from the world spawn players may appear when they die or join.",
    "redstone-implementation": "VANILLA matches vanilla redstone. ALT and EIGENCRAFT are faster but can behave differently.",
    "chat-executor-core-size": "How many worker threads handle chat. -1 lets Paper pick a sensible value.",
    "chat-executor-max-size": "Upper bound on chat worker threads. Lower values save memory under load.",
    # Spigot / Bukkit / Paper
    "settings.allow-end": "Enables the End dimension and its portal.",
    "settings.warn-on-overload": "Warns the console when the server can't keep up with ticks.",
    "settings.bungeecord": "Marks the server as behind a proxy. Only enable with BungeeCord/Velocity.",
    "spawn-limits.monsters": "Maximum number of monsters kept alive by Spigot per world.",
    "spawn-limits.animals": "Maximum number of passive animals kept alive by Spigot.",
    "spawn-limits.water-animals": "Maximum number of water mobs kept alive by Spigot.",
    "spawn-limits.ambient": "Maximum number of ambient mobs (bats) kept alive by Spigot.",
    "spawn-limits.axolotls": "Maximum number of axolotls kept alive by Spigot.",
    "spawn-limits.underground-water-animals": "Maximum number of underground water mobs kept alive.",
    "chunk-gc.period-in-ticks": "How often Spigot unloads empty chunks, in ticks. Lower means more frequent cleanup.",
    "ticks-per.animal-spawns": "Ticks between animal spawn attempts. Higher values mean fewer animals.",
    "ticks-per.monster-spawns": "Ticks between monster spawn attempts. Higher values mean fewer monsters.",
    "ticks-per.autosave": "Ticks between automatic world saves. 0 disables automatic saving.",
    "bukkit.yml.spawn-limits": "Per-world mob caps handled by Bukkit.",
    "world-settings.default.verbose": "How much detail Paper writes about world-gen optimizations.",
    "world-settings.default.optimized-despawn": "Despawns mobs sooner using Paper's optimized logic.",
    # Fork-specific
    "purpur.yml.use-alternate-despawn-distance": "Purpur's alternative mob despawn distance.",
    "config/purpur-global.yml": "Global Purpur tuning that applies to every world.",
    "config/purpur-world-defaults.yml": "Default Purpur settings applied to each world.",
    "pufferfish.yml": "Pufferfish performance options, mostly related to AI and ticking.",
    "leaves.yml": "Leaves-specific performance and gameplay tweaks.",
    "config/folia-global.yml": "Global Folia settings for its region-based scheduler.",
    "config/folia-world-defaults.yml": "Default Folia settings applied to each region/world.",
    "config/fml.toml": "Forge Mod Loader options (screen, catalog and early loading).",
    "config/forge-common.toml": "Shared Forge settings used by all mods.",
    "config/neoforge-common.toml": "Shared NeoForge settings used by all mods.",
    "config/magma.toml": "Magma-specific options for its Forge + Bukkit bridge.",
    "config/fabric.properties": "Fabric Loader settings such as the entrypoint and game jar path.",
    "quilt.yml": "Quilt Loader options for this server.",
}


@dataclass(frozen=True)
class ValueSpec:
    """Suggested control metadata for one numeric setting."""

    minimum: float | None = None
    maximum: float | None = None
    step: float = 1
    unit: str = ""
    default: str | None = None
    decimals: int = 0

    @property
    def has_range(self) -> bool:
        return self.minimum is not None and self.maximum is not None

    def range_text(self) -> str:
        if not self.has_range:
            return ""
        low = _number(self.minimum or 0, self.decimals)
        high = _number(self.maximum or 0, self.decimals)
        unit = f" {self.unit}" if self.unit else ""
        return _("{low} to {high}{unit}", low=low, high=high, unit=unit)


@dataclass(frozen=True)
class _NumberRule:
    minimum: float
    maximum: float
    step: float = 1
    unit: str = ""
    default: str | None = None
    decimals: int = 0


# Well-known numeric settings. Looked up by dotted path, then by final key.
_NUMBER_RULES: dict[str, _NumberRule] = {
    "max-players": _NumberRule(1, 1000, 1, "players", "20"),
    "server-port": _NumberRule(1, 65535, 1, "", "25565"),
    "rcon.port": _NumberRule(1, 65535, 1, "", "25575"),
    "query.port": _NumberRule(1, 65535, 1, "", "25565"),
    "view-distance": _NumberRule(2, 32, 1, "chunks", "10"),
    "simulation-distance": _NumberRule(2, 32, 1, "chunks", "10"),
    "spawn-protection": _NumberRule(0, 1000, 1, "blocks", "16"),
    "spawn-radius": _NumberRule(0, 128, 1, "blocks", "10"),
    "network-compression-threshold": _NumberRule(-1, 65535, 1, "bytes", "256"),
    "max-tick-time": _NumberRule(-1, 600000, 50, "ms", "60000"),
    "rate-limit": _NumberRule(0, 100000, 10, "packets", "0"),
    "entity-broadcast-range-percentage": _NumberRule(1, 1000, 5, "%", "100"),
    "player-idle-timeout": _NumberRule(0, 1440, 1, "min", "0"),
    "pause-when-empty-seconds": _NumberRule(0, 86400, 5, "s", "60"),
    "max-world-size": _NumberRule(1, 29999984, 100, "blocks", "29999984"),
    "max-build-height": _NumberRule(0, 512, 1, "blocks", "320"),
    "op-permission-level": _NumberRule(0, 4, 1, "", "4"),
    "function-permission-level": _NumberRule(0, 4, 1, "", "2"),
    "chat-executor-core-size": _NumberRule(-1, 64, 1, "threads", "-1"),
    "chat-executor-max-size": _NumberRule(-1, 64, 1, "threads", "-1"),
    "spawn-limits.monsters": _NumberRule(0, 1000, 1, "mobs", "70"),
    "spawn-limits.animals": _NumberRule(0, 1000, 1, "mobs", "10"),
    "spawn-limits.water-animals": _NumberRule(0, 1000, 1, "mobs", "5"),
    "spawn-limits.ambient": _NumberRule(0, 1000, 1, "mobs", "15"),
    "spawn-limits.axolotls": _NumberRule(0, 1000, 1, "mobs", "5"),
    "ticks-per.animal-spawns": _NumberRule(1, 100000, 1, "ticks", "400"),
    "ticks-per.monster-spawns": _NumberRule(1, 100000, 1, "ticks", "1"),
    "ticks-per.autosave": _NumberRule(0, 100000, 20, "ticks", "6000"),
    "chunk-gc.period-in-ticks": _NumberRule(1, 100000, 20, "ticks", "600"),
}

# Friendly labels for documented enumerations.
ENUM_LABELS: dict[str, dict[str, str]] = {
    "difficulty": {
        "peaceful": "Peaceful — no damage",
        "easy": "Easy",
        "normal": "Normal",
        "hard": "Hard",
    },
    "gamemode": {
        "survival": "Survival",
        "creative": "Creative",
        "adventure": "Adventure",
        "spectator": "Spectator",
    },
    "level-type": {
        "default": "Default",
        "flat": "Superflat",
        "largebiomes": "Large biomes",
        "amplified": "Amplified",
        "buffet": "Buffet (single biome)",
        "customized": "Customized",
        "debug": "Debug",
        "flatlands": "Flatlands",
    },
    "redstone-implementation": {
        "VANILLA": "Vanilla — exact vanilla behaviour",
        "ALT": "Alternate — faster, slightly different",
        "EIGENCRAFT": "Eigencraft — fastest, may differ",
    },
}

# Words used to build a fallback sentence for unknown keys.
_WORD_HELP = {
    "enabled": "Turns this feature on or off.",
    "enable": "Turns this feature on or off.",
    "disable": "Turns this feature off when enabled.",
    "timeout": "How long the server waits before giving up (milliseconds unless noted).",
    "limit": "Sets an upper bound; lowering it usually saves resources.",
    "distance": "Controls how far this effect reaches, in blocks or chunks.",
    "range": "Controls how far this effect reaches, in blocks or chunks.",
    "delay": "Sets a waiting time before the action happens.",
    "debug": "Adds extra diagnostic output; useful only while troubleshooting.",
    "cache": "Controls temporary storage used to speed things up.",
    "thread": "Controls how many background workers are used.",
    "spawn": "Controls where or whether entities appear.",
    "chunk": "Relates to the 16x16 block sections loaded around players.",
    "tick": "Relates to the server's 20 updates per second.",
    "log": "Controls what is written to the console and log files.",
    "message": "Controls the text shown to players.",
    "port": "The network port used for this service.",
    "compression": "Controls how much network data is compressed.",
    "world": "Applies to a world or to how worlds are generated.",
    "player": "Applies to players and what they are allowed to do.",
    "mob": "Applies to mob spawning or mob behaviour.",
    "entity": "Applies to entities and how they are updated.",
    "packet": "Applies to network packets sent between the server and players.",
    "save": "Controls how and when world data is saved.",
    "view": "Controls how much of the world is sent to players.",
    "sound": "Controls sound effects played to players.",
    "particle": "Controls particle effects sent to players.",
    "command": "Controls whether a command or command feature is available.",
    "permission": "Controls who is allowed to use this feature.",
    "ban": "Controls whether this kind of player is blocked.",
    "kick": "Controls when a player is removed from the server.",
    "secure": "Strengthens a check; enabling it can reject unusual clients.",
    "verify": "Checks players or connections before allowing them in.",
}

# How files from the different server flavours behave, for unknown keys.
_FILE_CONTEXT = (
    (("paper", "purpur", "folia"), "a Paper-family tuning option"),
    (("spigot", "bukkit"), "a Spigot/Bukkit server option"),
    (("forge", "neoforge", "fml", "magma"), "a Forge-family loader option"),
    (("fabric", "quilt"), "a Fabric-family loader option"),
    (("pufferfish", "leaves"), "a performance tuning option"),
)


def _humanize(key: str) -> str:
    text = re.sub(r"\[\d+\]", " item", key)
    text = text.replace("/", " ").replace(".", " ").replace("_", " ").replace("-", " ")
    words = text.split()
    return " ".join(word[:1].upper() + word[1:] for word in words) or key


def human_name(path: str) -> str:
    """A readable title for a dotted key (``misc.redstone-implementation``)."""
    last = path.strip().rsplit(".", 1)[-1]
    name = _humanize(last)
    # Drop the "setting" wrapper when the key already reads like a sentence.
    return name or _humanize(path)


def _lookup(mapping: dict, filename: str, lowered: str):
    for candidate in (
        f"{filename}.{lowered}",
        lowered,
        lowered.rsplit(".", 1)[-1],
    ):
        if candidate in mapping:
            return mapping[candidate]
    return None


def description(filename: str, path: str, server_type=None) -> str:
    """Explanation for a config key shown in ``filename``.

    Every key gets a real sentence: a curated description when we know the key,
    otherwise one built from the key's words, its file and the server flavour.
    """
    del server_type  # reserved for fork-specific overrides
    key = path.strip()
    lowered = key.lower()

    known = _lookup(KEY_HELP, filename, lowered)
    if known is not None:
        return _(known)

    name = human_name(key)
    words = [word for word in re.split(r"[^a-z]+", lowered) if word]
    hints: list[str] = []
    for word in words:
        hint = _WORD_HELP.get(word)
        if hint and hint not in hints:
            hints.append(hint)
    if hints:
        return _("Controls {name}. {hint}", name=name, hint=_(hints[0]))

    lowered_file = filename.lower()
    context = _("a server option")
    for markers, label in _FILE_CONTEXT:
        if any(marker in lowered_file for marker in markers):
            context = _(label)
            break
    return _("{name} is {context} in {file}. It changes how \"{name}\" behaves on this server.",
             name=name, context=context, file=filename)


def _number(value: float, decimals: int = 0) -> str:
    if decimals:
        return f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return f"{int(value):,}"


def value_spec(path: str, value=None) -> ValueSpec:
    """Suggested range, step, unit and default for a numeric setting.

    The current value is always kept inside the range, so opening an existing
    config can never silently clamp a hand-edited value.
    """
    lowered = path.strip().lower()
    rule = _lookup(_NUMBER_RULES, "", lowered)
    if rule is None and isinstance(value, (int, float)) and not isinstance(value, bool):
        # Generic, generous range for unknown numeric keys.
        magnitude = max(100, abs(value) * 10, abs(value) + 100)
        rule = _NumberRule(-1_000_000, 1_000_000, 1, "", str(value)) \
            if value < 0 else _NumberRule(0, magnitude, 1, "", None)
    if rule is None:
        if isinstance(value, float):
            return ValueSpec(decimals=2)
        return ValueSpec()

    minimum, maximum = rule.minimum, rule.maximum
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = min(minimum, value)
        maximum = max(maximum, value)
    return ValueSpec(minimum=minimum, maximum=maximum, step=rule.step,
                     unit=rule.unit, default=rule.default, decimals=rule.decimals)


def default_for(path: str) -> str | None:
    """Documented default for a numeric setting, or ``None`` when unknown."""
    rule = _lookup(_NUMBER_RULES, "", path.strip().lower())
    return None if rule is None else rule.default


def choice_labels(key: str) -> dict[str, str]:
    """Readable labels for a fixed list of choices (empty when unknown)."""
    return ENUM_LABELS.get(key.rsplit(".", 1)[-1].lower(), {}) or \
        ENUM_LABELS.get(key, {})


def meta_line(path: str, value=None, *, kind: str = "") -> str:
    """One-line summary shown under a setting: default, range or allowed values."""
    from mcsc_gui.ui.config_model import choices_for  # pylint: disable=import-outside-toplevel

    choices = choices_for(path)
    if choices:
        labels = choice_labels(path)
        readable = ", ".join(labels.get(choice, choice) for choice in choices)
        return _("Options: {choices}", choices=readable)

    spec = value_spec(path, value)
    parts: list[str] = []
    if spec.default is not None:
        parts.append(_("Default: {value}", value=spec.default))
    if spec.has_range:
        parts.append(_("Range: {range}", range=spec.range_text()))
    if parts:
        return "  ·  ".join(parts)
    if kind == "bool":
        return _("On/off switch")
    return ""
