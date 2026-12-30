import numpy as np
from PySide6.QtCore import Qt

from circuitcanvas.solver.results import BranchResult
from circuitcanvas.ui.analysis_panel import AnalysisPanel


def test_plot_and_table_use_the_same_samples(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 0.01, 5)
    branch = BranchResult(
        voltage=np.linspace(0.0, 5.0, 5),
        current=np.linspace(0.1, 0.0, 5),
        power=np.linspace(0.0, 0.2, 5),
        energy=np.linspace(0.0, 1e-3, 5),
    )

    panel.set_branch("C1", time, branch)
    x, voltage = panel.voltage_curve.getData()
    current_x, current = panel.current_curve.getData()

    np.testing.assert_allclose(x, time)
    np.testing.assert_allclose(voltage, branch.voltage)
    np.testing.assert_allclose(current_x, time)
    np.testing.assert_allclose(current, branch.current)
    assert (
        panel.table_model.data(panel.table_model.index(3, 1), Qt.ItemDataRole.DisplayRole)
        == "3.75 V"
    )


def test_dragging_the_time_cursor_emits_the_nearest_sample(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 0.01, 5)
    zeros = np.zeros(5)
    panel.set_branch("R1", time, BranchResult(zeros, zeros, zeros, zeros))

    with qtbot.waitSignal(panel.cursor_index_changed) as signal:
        panel.cursors[0].setValue(0.0049)

    assert signal.args == [2]
    assert panel.cursors[1].value() == time[2]


def test_voltage_and_current_have_their_own_plots_on_one_time_axis(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)

    assert panel.voltage_curve in panel.voltage_plot.items
    assert panel.current_curve in panel.current_plot.items
    linked = panel.current_plot.getViewBox().linkedView(panel.current_plot.getViewBox().XAxis)
    assert linked is panel.voltage_plot.getViewBox()


def test_placeholder_replaces_stale_graphs(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 0.01, 5)
    ones = np.ones(5)
    panel.set_branch("R1", time, BranchResult(ones, ones, ones, ones))
    assert not panel.showing_placeholder

    panel.show_placeholder("Graphs appear here once the circuit is complete.")

    assert panel.showing_placeholder
    assert panel.voltage_curve.getData()[0] is None or len(panel.voltage_curve.getData()[0]) == 0


def test_vertical_axis_keeps_zero_off_the_edge_and_metrics_say_at_end(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 0.01, 5)
    branch = BranchResult(
        voltage=np.linspace(0.0, 10.0, 5),
        current=np.linspace(0.1, 0.0, 5),
        power=np.zeros(5),
        energy=np.zeros(5),
    )

    panel.set_branch("C1", time, branch)

    low, high = panel.voltage_plot.viewRange()[1]
    assert low < -1.0 and high > 11.0
    assert "Voltage at end 10 V" in panel.metrics.text()
    assert "Final" not in panel.metrics.text()


def test_stale_graphs_are_dimmed_until_new_data_arrives(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 0.01, 5)
    zeros = np.zeros(5)
    panel.set_branch("R1", time, BranchResult(zeros, zeros, zeros, zeros))

    panel.set_stale("Recalculating…")

    assert panel.is_stale
    assert panel.metrics.text() == "Recalculating…"
    panel.set_branch("R1", time, BranchResult(zeros, zeros, zeros, zeros))
    assert not panel.is_stale


def test_dimming_is_drawn_by_the_plots_themselves(qtbot) -> None:
    # A widget effect leaves an OpenGL plot blank, so the plots must not have one.
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    panel.resize(600, 400)
    panel.show()
    time = np.linspace(0.0, 0.01, 5)
    zeros = np.zeros(5)
    panel.set_branch("R1", time, BranchResult(zeros, zeros, zeros, zeros))

    def corner() -> str:
        return panel.plots.grab().toImage().pixelColor(4, 4).name()

    fresh = corner()
    panel.set_stale("Recalculating…")

    assert panel.plots.graphicsEffect() is None
    assert corner() == "#d6d6d6"
    panel.set_branch("R1", time, BranchResult(zeros, zeros, zeros, zeros))
    assert corner() == fresh == "#ffffff"


def test_switching_views_catches_up_to_the_last_sample(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0.0, 1.0, 41)
    panel.set_branch("R1", time, BranchResult(time, time, time, time))

    panel.set_cursor_index(7)
    panel.table_button.click()
    assert panel.table.currentIndex().row() == 7
    panel.set_cursor_index(30)
    panel.graphs_button.click()
    assert all(cursor.value() == time[30] for cursor in panel.cursors)


def test_cursor_snaps_to_nearest_sample_including_endpoints_and_ties(qtbot) -> None:
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.array([0.0, 1.0, 3.0, 7.0])
    panel.set_branch("R1", time, BranchResult(time, time, time, time))
    seen = []
    panel.cursor_index_changed.connect(seen.append)

    for position in (-5.0, 2.0, 2.1, 99.0):
        panel.cursors[0].setValue(position)

    assert seen == [0, 1, 2, 3]


def test_downsampling_preserves_raw_samples_and_skips_uneven_grids(qtbot):
    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.linspace(0, 1, 20001)
    voltage = np.zeros_like(time)
    voltage[120] = 10
    branch = BranchResult(voltage, voltage, voltage, voltage)
    panel.set_branch("R1", time, branch)
    assert panel.voltage_curve.opts["autoDownsample"]
    assert panel.table_model.rowCount() == len(time)
    assert panel.voltage_curve.getOriginalDataset()[1][120] == 10
    panel.set_branch("R1", time**2, branch)
    assert not panel.voltage_curve.opts["autoDownsample"]


def test_playback_tracks_simulated_time_on_uneven_grid(monkeypatch):
    from circuitcanvas.ui import playback

    player = playback.PlaybackController()
    times = np.array([0, 0.01, 0.02, 0.1, 0.9, 1.0])
    player.set_timeline(samples=len(times), duration=1, times=times)
    monkeypatch.setattr(playback, "monotonic", lambda: 0.0)
    player.seek(0)
    monkeypatch.setattr(playback, "monotonic", lambda: 3.0)
    player._tick()
    assert player.index == 3
    monkeypatch.setattr(playback, "monotonic", lambda: 6.01)
    player._tick()
    assert player.index == 5
