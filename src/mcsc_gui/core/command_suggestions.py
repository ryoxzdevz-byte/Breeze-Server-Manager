"""Console command suggestions (Minecraft + common plugin/mod commands)."""

from __future__ import annotations

BASE_COMMANDS = [
    "/help", "/list", "/say", "/msg ", "/tell ", "/w ",
    "/op ", "/deop ", "/kick ", "/ban ", "/ban-ip ", "/pardon ", "/pardon-ip ",
    "/whitelist add ", "/whitelist remove ", "/whitelist list", "/whitelist on", "/whitelist off",
    "/gamemode survival ", "/gamemode creative ", "/gamemode adventure ", "/gamemode spectator ",
    "/difficulty peaceful", "/difficulty easy", "/difficulty normal", "/difficulty hard",
    "/time set day", "/time set night", "/time set noon", "/time set midnight",
    "/weather clear", "/weather rain", "/weather thunder",
    "/give ", "/tp ", "/teleport ", "/seed", "/setworldspawn",
    "/save-all", "/save-off", "/save-on", "/stop",
    "/tps", "/mspt", "/perf", "/spark healthreport", "/spark tps",
    "/chunky start", "/chunky pause", "/chunky continue", "/chunky cancel",
    "/chunky radius ", "/chunky shape circle", "/chunky shape square",
]


def suggestions(server=None) -> list[str]:
    cmds = list(BASE_COMMANDS)
    # Add online player names for common commands
    try:
        from mcsc_gui.core import players  # pylint: disable=import-outside-toplevel
        if server is not None:
            st = players.status(server.id)
            for name in st.names:
                cmds.append(f"/give {name} ")
                cmds.append(f"/op {name}")
                cmds.append(f"/kick {name} ")
                cmds.append(f"/ban {name} ")
                cmds.append(f"/tp {name} ")
                cmds.append(f"/msg {name} ")
                cmds.append(f"/whitelist add {name}")
    except Exception:  # pylint: disable=broad-exception-caught
        pass
    # Deduplicate preserving order
    seen = set()
    out = []
    for c in cmds:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out
