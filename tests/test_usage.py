"""TPS/mspt parsing from the different server families."""

from mcsc_gui.ui import usage
from mcsc_gui.ui.usage import UsageHistory


def test_forge_tps_line_fills_tps_and_tick_time():
    history = UsageHistory()

    tps = history.observe_output("srv", [
        "[12:00:00] [Server thread/INFO]: Overall: Mean tick time: 0.413 ms. "
        "Mean TPS: 20.000",
    ])

    assert tps == 20.0
    assert history.latest_tps("srv") == 20.0
    assert history.latest_mspt("srv") == 0.413


def test_forge_tps_and_tick_time_on_separate_lines_are_both_kept():
    history = UsageHistory()

    history.observe_output("srv", [
        "[12:00:00] [Server thread/INFO]: Mean TPS: 19.500",
        "[12:00:00] [Server thread/INFO]: Mean tick time: 51.282 ms",
    ])

    assert history.latest_tps("srv") == 19.5
    assert history.latest_mspt("srv") == 51.282


def test_only_tick_time_derives_the_tps():
    history = UsageHistory()

    tps = history.observe_output("srv", ["Mean tick time: 25.0 ms"])

    assert tps == 20.0  # capped at the vanilla maximum
    assert history.latest_mspt("srv") == 25.0


def test_newest_tps_line_wins_within_a_batch():
    history = UsageHistory()

    history.observe_output("srv", [
        "TPS from last 1m, 5m, 15m: 12.3, 15.0, 18.0",
        "TPS from last 1m, 5m, 15m: 19.8, 19.9, 20.0",
    ])

    assert history.latest_tps("srv") == 19.8


def test_automatic_poll_replies_are_hidden_from_the_console():
    server_id = "poll-hide"
    usage.mark_poll_requested(server_id)
    lines = [
        "[12:00:00] [Server thread/INFO]: Preparing spawn area: 12%",
        "[12:00:00] [Server thread/INFO]: forge tps",
        "Overall: Mean tick time: 0.413 ms. Mean TPS: 20.000",
        "Dim minecraft:overworld: Mean tick time: 0.5 ms. Mean TPS: 20.000",
    ]

    assert usage.filter_poll_lines(server_id, lines) == [lines[0]]
    # Opening the console later filters the same lines out of the buffer.
    assert usage.filter_poll_lines(server_id, lines, history=True) == [lines[0]]


def test_manual_tps_output_stays_visible_outside_a_poll():
    server_id = "poll-manual"
    line = "TPS from last 1m, 5m, 15m: 20.0, 20.0, 20.0"

    assert usage.filter_poll_lines(server_id, [line]) == [line]


def test_poll_filter_keeps_unrelated_output():
    server_id = "poll-unrelated"
    usage.mark_poll_requested(server_id)
    lines = ["[12:00:00] [Server thread/INFO]: <Steve> hello", "Done (1.2s)! For help, type help"]

    assert usage.filter_poll_lines(server_id, lines) == lines
