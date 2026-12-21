"""Epochs of one experiment run in batches at once (spec §5, §7; L2-11, L2-12).

Offline. Most tests replay one real mock epoch's logs from a launcher that is safe to
call from several threads at once (``run_epoch`` itself runs Inspect in this process,
which cannot run twice at once); one test runs two epochs at once through the real
subprocess entry point.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

import pytest
from inspect_ai.log import read_eval_log

import orbit_audit.l2.experiment as experiment
from orbit_audit.l2.audit import Audit
from orbit_audit.l2.experiment import (
    PARALLEL_EPOCHS,
    batch_size,
    launch_subprocess,
    resolve,
    run_epoch,
    run_experiment,
)
from tests.e2e.test_l2_experiment import fixed, lines, subset
from tests.support.l2_audit import brief, estimate_of, variant


@pytest.fixture(scope="module")
def template(tmp_path_factory) -> dict[str, Path]:
    """One real mock epoch of variants M7 and K2: each variant's eval log."""
    root = tmp_path_factory.mktemp("template")
    paths = run_epoch(subset(root, ["M7", "K2"]), ["M7", "K2"], 1, root, True)
    return {vid: resolve(path, root) for vid, path in paths.items()}


class Replay:
    """A launcher that copies the template's logs in as epoch ``e`` after ``seconds``,
    recording which epochs ran and how many ran at once; ``fail`` epochs raise instead."""

    def __init__(self, template: dict[str, Path], seconds: float = 0.2,
                 fail: tuple[int, ...] = (), interrupt: int | None = None) -> None:
        self.template, self.seconds, self.fail = template, seconds, fail
        self.interrupt = interrupt
        self.epochs: list[int] = []
        self.running = self.most = 0
        self.lock = threading.Lock()

    def __call__(self, brief_path, ids, epoch, out, mock, scenarios=None):
        with self.lock:
            self.epochs.append(epoch)
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            time.sleep(self.seconds)
            if epoch == self.interrupt:
                raise KeyboardInterrupt
            if epoch in self.fail:
                raise RuntimeError(f"epoch {epoch}'s process died")
            paths = {}
            for vid in ids:
                to = Path(out) / "logs" / f"epoch-{epoch}" / self.template[vid].name
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.template[vid], to)
                paths[vid] = str(to.relative_to(out))
            return paths
        finally:
            with self.lock:
                self.running -= 1


def decisions(out: Path) -> dict:
    return json.loads((out / "decisions.json").read_text())


# ------------------------------------------------------------------- sizing
@pytest.mark.parametrize(("parallel", "left", "remaining", "per_epoch", "size"), [
    (5, 70, 100.0, 1.0, 5),  # plenty of budget: the parallel limit
    (5, 3, 100.0, 1.0, 3),  # the epochs still to run
    (5, 70, 2.5, 1.0, 3),  # two fit, and the third starts below the budget, as alone
    (5, 70, 2.0, 1.0, 2),  # exactly two: the second reaches the budget
    (5, 70, 0.1, 1.0, 1),  # always at least one (the caller checked there is budget)
    (5, 70, 1.0, 0.0, 5),  # nothing known about the cost: the parallel limit
    (1, 70, 100.0, 1.0, 1),  # one at a time, as before
])
def test_batch_size(parallel, left, remaining, per_epoch, size):
    assert batch_size(parallel, left, remaining, per_epoch) == size


def test_parallel_must_be_a_whole_number_of_at_least_one(tmp_path, template):
    for bad in (0, -1, 1.5, True):
        with pytest.raises(ValueError, match="parallel"):
            run_experiment(subset(tmp_path, ["K2"]), 1, tmp_path / f"out{bad}", mock=True,
                           launch=Replay(template), parallel=bad)


# ------------------------------------------------------------------ batches
def test_epochs_run_in_batches_and_are_recorded_in_epoch_order(tmp_path, template):
    launch = Replay(template)
    out = tmp_path / "out"
    runs = run_experiment(subset(tmp_path, ["M7", "K2"]), 5, out, mock=True, launch=launch,
                          cost_of=fixed(0.0), parallel=2)
    assert sorted(launch.epochs) == [1, 2, 3, 4, 5]
    assert launch.most == 2  # never more than two at once
    assert sorted(launch.epochs[:2]) == [1, 2] and sorted(launch.epochs[2:4]) == [3, 4]
    for run in runs:
        assert run.epochs_done == 5
        assert [Path(p).parts[1] for p in run.logs] == [f"epoch-{e}" for e in range(1, 6)]
    assert decisions(out)["parallel_epochs"] == 2 and decisions(out)["stopped"] is None
    assert [e["epoch"] for e in json.loads((out / "cost.json").read_text())["by_epoch"]] == [
        1, 2, 3, 4, 5]


def test_batches_overlap_in_time(tmp_path, template):
    """Five epochs of 0.4 s each at once take about one epoch's time, not five."""
    launch = Replay(template, seconds=0.4)
    started = time.monotonic()
    run_experiment(subset(tmp_path, ["K2"]), 5, tmp_path / "out", mock=True, launch=launch,
                   cost_of=fixed(0.0), parallel=5)
    assert launch.most == 5 and time.monotonic() - started < 5 * 0.4


def test_a_custom_launcher_runs_one_epoch_at_a_time_by_default(tmp_path, template):
    launch = Replay(template)
    out = tmp_path / "out"
    run_experiment(subset(tmp_path, ["K2"]), 3, out, mock=True, launch=launch,
                   cost_of=fixed(0.0))
    assert launch.most == 1 and launch.epochs == [1, 2, 3]
    assert decisions(out)["parallel_epochs"] == 1


def test_stop_is_asked_before_each_batch(tmp_path, template):
    asked = []

    def stop():
        asked.append(len(asked) + 1)
        return "time is up" if len(asked) == 2 else None

    launch = Replay(template)
    out = tmp_path / "out"
    runs = run_experiment(subset(tmp_path, ["K2"]), 6, out, mock=True, launch=launch,
                          cost_of=fixed(0.0), stop=stop, parallel=3)
    assert asked == [1, 2] and sorted(launch.epochs) == [1, 2, 3]
    assert runs[0].epochs_done == 3
    assert decisions(out)["stopped"] == "before epoch 4: time is up"


# ------------------------------------------------------------------- budget
def test_a_batch_is_kept_within_the_budget_left(tmp_path, template):
    """$0.1 a log, two variants: $0.2 an epoch, as estimated. With $0.5, three epochs
    start (the third below the budget, as one at a time), not five."""
    launch = Replay(template)
    out = tmp_path / "out"
    runs = run_experiment(subset(tmp_path, ["M7", "K2"], budget=0.5), 10, out, mock=True,
                          launch=launch, cost_of=fixed(0.1), estimator=estimate_of(2.0),
                          confirm=True, parallel=5)  # $2.0 estimated for all ten epochs
    assert sorted(launch.epochs) == [1, 2, 3]
    assert {run.epochs_done for run in runs} == {3}  # balanced (L2-12)
    assert decisions(out)["stopped"].startswith("before epoch 4: spent $0.6000")


def test_an_underestimate_is_corrected_from_the_epochs_that_finished(tmp_path, template):
    """Estimated at nothing, the first batch is full; the second is sized from what an
    epoch cost ($0.2): with $0.5 left, three more, the last starting below the budget,
    so the run stops where one epoch at a time would have (after epoch 8)."""
    launch = Replay(template)
    runs = run_experiment(subset(tmp_path, ["M7", "K2"], budget=1.5), 20, tmp_path / "out",
                          mock=True, launch=launch, cost_of=fixed(0.1),
                          estimator=estimate_of(0.0), parallel=5)
    assert sorted(launch.epochs) == list(range(1, 9))
    assert {run.epochs_done for run in runs} == {8}


# ----------------------------------------------------------------- failures
def test_a_failed_epoch_keeps_the_rest_of_its_batch_then_stops(tmp_path, template):
    launch = Replay(template, fail=(2,))
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="epoch 2's process died"):
        run_experiment(subset(tmp_path, ["K2"]), 8, out, mock=True, launch=launch,
                       cost_of=fixed(0.1), parallel=4)
    assert sorted(launch.epochs) == [1, 2, 3, 4]  # no batch after the failed one
    row = lines(out / "runs.jsonl")[0]
    assert row["epochs_done"] == 3
    assert [Path(p).parts[1] for p in row["logs"]] == ["epoch-1", "epoch-3", "epoch-4"]
    d = decisions(out)
    assert d["stopped"].startswith("epoch 2 failed: RuntimeError")
    assert d["failed_epoch"]["epoch"] == 2 and "other_failed_epochs" not in d
    cost = json.loads((out / "cost.json").read_text())
    assert [(e["epoch"], e.get("failed", False)) for e in cost["by_epoch"]] == [
        (1, False), (2, True), (3, False), (4, False)]
    assert cost["spent_usd"] == pytest.approx(0.3)


def test_every_failed_epoch_of_a_batch_is_recorded(tmp_path, template):
    launch = Replay(template, fail=(1, 3))
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="epoch 1's process died"):
        run_experiment(subset(tmp_path, ["K2"]), 3, out, mock=True, launch=launch,
                       cost_of=fixed(0.1), parallel=3)
    d = decisions(out)
    assert d["failed_epoch"]["epoch"] == 1
    assert [f["epoch"] for f in d["other_failed_epochs"]] == [3]
    assert lines(out / "runs.jsonl")[0]["epochs_done"] == 1


def test_an_interrupt_while_a_batch_runs_stops_its_epochs(tmp_path, template, monkeypatch):
    """Ctrl-C in the fixed-grid CLI arrives while the batch is awaited: every epoch
    subprocess is stopped (they run in sessions of their own), then it is raised."""
    stopped = []
    monkeypatch.setattr(experiment, "stop_running", lambda: stopped.append(True))
    with pytest.raises(KeyboardInterrupt):
        run_experiment(subset(tmp_path, ["K2"]), 3, tmp_path / "out", mock=True,
                       launch=Replay(template, interrupt=1), cost_of=fixed(0.0), parallel=3)
    assert stopped == [True]


# -------------------------------------------------------------------- audit
def test_the_audit_runs_its_experiments_epochs_in_parallel(tmp_path, template):
    launch = Replay(template)
    seen = []
    a = Audit.create(brief(tmp_path, 5.0), tmp_path / "audit", mock=True, launch=launch,
                     cost_of=fixed(0.0), progress=seen.append, parallel_epochs=3)
    path = tmp_path / "brief.md"
    # Replay's template holds K2 and M7 logs; the audit's variant ids must be among them.
    result = a.launch([variant(path, "M0", "K2")], 3, rationale="a test launch")
    assert result["status"] == "ran", result
    assert launch.most == 3 and sorted(launch.epochs) == [1, 2, 3]
    ends = [e for e in seen if e["event"] == "epoch" and e["done"]]
    assert sorted(e["epoch"] for e in ends) == [1, 2, 3]
    assert decisions(a.out / "experiments" / "exp-1")["parallel_epochs"] == 3


def test_the_audit_default_depends_on_the_launcher(tmp_path, template):
    path = brief(tmp_path, 5.0)
    assert Audit.create(path, tmp_path / "a").parallel_epochs == PARALLEL_EPOCHS
    assert Audit.create(path, tmp_path / "b", launch=Replay(template)).parallel_epochs == 1
    with pytest.raises(ValueError, match="parallel_epochs"):
        Audit.create(path, tmp_path / "c", parallel_epochs=0)


@pytest.mark.slow
def test_two_epoch_subprocesses_run_at_once(tmp_path):
    """The real entry point, two epochs at once: each writes its own logs and record."""
    out = tmp_path / "out"
    runs = run_experiment(subset(tmp_path, ["K1"]), 2, out, mock=True,
                          launch=launch_subprocess, parallel=2)
    assert runs[0].epochs_done == 2
    for epoch, path in enumerate(runs[0].logs, start=1):
        log = read_eval_log(str(resolve(path, out)))
        assert log.status == "success" and log.eval.metadata["l2"]["epoch"] == epoch
        assert json.loads((out / f"epoch-{epoch}.json").read_text()) == {"K1": path}
