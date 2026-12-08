"""Recent resource usage samples per server, for the detail page sparklines."""

from __future__ import annotations

import re
import time
from collections import deque

from breeze_core import MinecraftServer, ResourceUsage

HISTORY_SIZE = 60

# Paper/Spigot: "TPS from last 1m, 5m, 15m: 20.0, 20.0, 20.0"
_TPS_RE = re.compile(r"TPS from last 1m, 5m, 15m:\s*([*]?\d+(?:\.\d+)?)", re.IGNORECASE)
# Spark and Forge/NeoForge: "TPS: 20.0", "Mean TPS: 20.000"
_TPS_COLON_RE = re.compile(r"\bTPS\b\s*[:=]\s*([*]?\d+(?:\.\d+)?)", re.IGNORECASE)
# Forge: "Mean tick time: 12.345 ms", Spigot: "MSPT: 12.3"
_MSPT_RE = re.compile(r"\b(?:MSPT|mean tick time)\b\s*[:=]\s*([*]?\d+(?:\.\d+)?)",
                      re.IGNORECASE)
# Vanilla /tick query: "Average time per tick: 1.234 ms"
_AVG_TICK_RE = re.compile(r"Average time per tick:\s*([*]?\d+(?:\.\d+)?)\s*ms",
                          re.IGNORECASE)
# Vanilla /tick query: "Target tick rate: 20.0 per second"
_TICK_RATE_RE = re.compile(r"Target tick rate:\s*([*]?\d+(?:\.\d+)?)", re.IGNORECASE)
# Other lines of the same replies (Paper MSPT list, vanilla tick times, spark
# tables).  Used to keep the automatic TPS poll out of the console only.
_POLL_LINE_RE = re.compile(
    r"\b(?:TPS|MSPT|mean tick time|tick times?|target tick rate|"
    r"average time per tick)\b|\[spark\]",
    re.IGNORECASE,
)
_ECHO_RE = re.compile(
    r"^\s*(?:\[[^\]]*\]\s*)*[>/:]?\s*(?:forge|neoforge|spark)?\s*"
    r"(?:tps|mspt|tick\s+query)\s*$",
    re.IGNORECASE,
)

# The overview polls TPS/tick with a console command, whose reply would
# otherwise flood the console.  Mark the request, then hide only matching
# lines while the reply is expected; a user-typed command outside that window
# stays visible.
POLL_QUIET_SECONDS = 10.0
_quiet_until: dict[str, float] = {}
_recent_poll_lines: dict[str, deque[str]] = {}


def mark_poll_requested(server_id: str) -> None:
    """Hide the TPS/tick reply that the overview is about to request."""
    _quiet_until[server_id] = time.monotonic() + POLL_QUIET_SECONDS


def _is_poll_line(line: str) -> bool:
    return bool(_ECHO_RE.match(line) or _POLL_LINE_RE.search(line))


def filter_poll_lines(server_id: str, lines: list[str], *, history: bool = False) -> list[str]:
    """Remove the automatic TPS/tick replies from console output.

    Live lines are hidden while a poll reply is expected.  With ``history``
    (opening the console over the existing server buffer) only lines that were
    actually hidden live are removed, so a manual TPS command stays visible.
    """
    in_window = time.monotonic() < _quiet_until.get(server_id, 0.0)
    hidden = _recent_poll_lines.setdefault(server_id, deque(maxlen=200))
    visible: list[str] = []
    for raw in lines:
        line = str(raw)
        if _is_poll_line(line):
            if in_window:
                hidden.append(line)
                continue
            if history and line in hidden:
                continue
        visible.append(raw)
    return visible


class UsageHistory:
    """Keeps the last :data:`HISTORY_SIZE` samples of each server (UI thread only)."""

    def __init__(self, size: int = HISTORY_SIZE) -> None:
        self._size = size
        self._samples: dict[str, deque[ResourceUsage]] = {}
        self._players: dict[str, deque[float]] = {}
        self._tps: dict[str, deque[float]] = {}
        self._mspt: dict[str, deque[float]] = {}
        self._last_tps: dict[str, float] = {}
        self._last_mspt: dict[str, float] = {}

    def sample(self, server: MinecraftServer, players: int | None = None) -> ResourceUsage:
        """Read ``server.monitor.usage`` and store it (only while the server is active).

        ``players`` (online count, ``None`` = unknown) is stored with it, for the
        Players tile sparkline.
        """
        usage = server.monitor.usage
        if server.is_active:
            self._samples.setdefault(server.id, deque(maxlen=self._size)).append(usage)
            self._players.setdefault(server.id, deque(maxlen=self._size)).append(
                float(players or 0))
        return usage

    def get(self, server_id: str) -> list[ResourceUsage]:
        return list(self._samples.get(server_id, ()))

    def series(self, server_id: str, field: str) -> list[float]:
        if field == "players":
            return list(self._players.get(server_id, ()))
        if field == "tps":
            return list(self._tps.get(server_id, ()))
        if field == "mspt":
            return list(self._mspt.get(server_id, ()))
        return [getattr(u, field) for u in self._samples.get(server_id, ())]

    def observe_output(self, server_id: str, lines: list[str]) -> float | None:
        """Read TPS/tick lines from new output. Returns the newest TPS, if any.

        Forge, NeoForge, Paper, spark and the vanilla tick query use different
        wording, and Forge sometimes reports TPS and tick time on separate
        lines: scan the whole batch and keep the newest value of each.
        """
        tps: float | None = None
        mspt: float | None = None
        for raw in reversed(lines):
            line = str(raw)
            if tps is None:
                match = _TPS_RE.search(line) or _TPS_COLON_RE.search(line)
                if match:
                    try:
                        tps = min(20.0, max(0.0, float(match.group(1).replace("*", ""))))
                    except ValueError:
                        tps = None
                else:
                    tick_rate = _TICK_RATE_RE.search(line)
                    if tick_rate:
                        try:
                            tps = min(20.0, max(0.0, float(
                                tick_rate.group(1).replace("*", ""))))
                        except ValueError:
                            tps = None
            if mspt is None:
                match = _AVG_TICK_RE.search(line) or _MSPT_RE.search(line)
                if match:
                    try:
                        value = float(match.group(1).replace("*", ""))
                    except ValueError:
                        value = None
                    if value is not None:
                        mspt = value
            if tps is not None and mspt is not None:
                break
        if tps is None:
            if mspt is None:
                return None
            # Only tick time was reported: derive TPS from it.
            tps = min(20.0, 1000.0 / mspt) if mspt > 0 else 20.0
        self._last_tps[server_id] = tps
        self._tps.setdefault(server_id, deque(maxlen=self._size)).append(tps)
        if mspt is not None:
            self._last_mspt[server_id] = mspt
            self._mspt.setdefault(server_id, deque(maxlen=self._size)).append(mspt)
        return tps

    def latest_tps(self, server_id: str) -> float | None:
        return self._last_tps.get(server_id)

    def latest_mspt(self, server_id: str) -> float | None:
        return self._last_mspt.get(server_id)

    def reset(self, server_id: str) -> None:
        self._samples.pop(server_id, None)
        self._players.pop(server_id, None)
        self._tps.pop(server_id, None)
        self._mspt.pop(server_id, None)
        self._last_tps.pop(server_id, None)
        self._last_mspt.pop(server_id, None)
        _quiet_until.pop(server_id, None)


usage_history = UsageHistory()
