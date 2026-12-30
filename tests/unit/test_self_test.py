"""The check that a packaged app runs on itself: `CircuitCanvas --self-test REPORT`."""

import json

import pytest

from circuitcanvas import app, self_test
from circuitcanvas.solver import native


def _run(tmp_path) -> tuple[int, dict]:
    path = tmp_path / "report.json"
    code = app.main(["CircuitCanvas", "--self-test", str(path)])
    return code, json.loads(path.read_text(encoding="utf-8"))


def test_every_circuit_matches_its_formula(tmp_path) -> None:
    code, report = _run(tmp_path)

    assert code == 0 and report["passed"]
    assert report["backend"] == ("SciPy" if native._kernel is None else "Rust")
    assert len(report["checks"]) == 4
    assert all(check["passed"] for check in report["checks"])


def test_it_names_the_fallback_when_rust_is_missing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(native, "_kernel", None)

    code, report = _run(tmp_path)

    assert code == 0 and report["backend"] == "SciPy"


def test_the_circuits_reach_every_rust_function(tmp_path, monkeypatch) -> None:
    if native._kernel is None:
        pytest.skip("Rust solver not built or disabled")
    called = set()

    def spy(name: str):
        real = getattr(native, name)

        def run(*args):
            called.add(name)
            return real(*args)

        return run

    names = {"integrate", "integrate_sparse", "adaptive"}
    for name in names:
        monkeypatch.setattr(native, name, spy(name))

    _run(tmp_path)

    assert called == names


def test_a_wrong_answer_fails(tmp_path, monkeypatch) -> None:
    real = self_test.simulate
    monkeypatch.setattr(self_test, "simulate", lambda snapshot: _shifted(real(snapshot)))

    code, report = _run(tmp_path)

    assert code == 1 and not report["passed"]


def test_a_crash_is_written_to_the_report(tmp_path, monkeypatch) -> None:
    def broken(snapshot):
        raise OSError("library not loaded")

    monkeypatch.setattr(self_test, "simulate", broken)

    code, report = _run(tmp_path)

    assert code == 1 and not report["passed"]
    assert "library not loaded" in report["error"]


def _shifted(result):
    from dataclasses import replace

    branches = {
        name: replace(branch, voltage=branch.voltage + 0.1)
        for name, branch in result.branches.items()
    }
    return replace(result, branches=branches)
