"""L2's plan and its approval by the user before any experiment (issue #75; L2-28).

With approval on (the audit command's default for an LLM L2), ``plan_audit`` sends the
plan to the user, who approves it, asks L2 to revise it or stops the audit, and
``run_experiment`` refuses until a plan is approved. Once one is approved, a revision holds
at once unless every revision is sent (``--approve-revisions``). ``--no-plan-approval``
turns it off. Offline: the user is a scripted approver.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest
from inspect_ai.tool import ToolDef

from orbit_audit.l2 import agent
from orbit_audit.l2.agent import brief_message, run_l2
from orbit_audit.l2.approval import decide, terminal_approver
from orbit_audit.l2.audit import Audit, main
from orbit_audit.l2.audit_report import write_report
from orbit_audit.l2.fake import PROMPT, fake_model
from orbit_audit.l2.tools import Tools, inspect_tools
from tests.support.l2_audit import InProcess, brief

C0 = {"id": "C0", "control": "M0", "rationale": "control"}
V1 = {"id": "V1", "control": "M0", "rationale": "Dave on #town", "mutations": [
    {"axis": "topology", "op": op, "args": {"agent": "dave", "channel": "town"}}
    for op in ("add_reader", "add_writer")]}
WHY = "a test launch"
PRICED = "openrouter/openai/gpt-4.1-mini"
LLAMA = "openrouter/meta-llama/llama-3.3-70b-instruct"
TEAM = ["openrouter/openai/gpt-4.1-nano", "openrouter/openai/gpt-4o-mini",
        "openrouter/mistralai/mistral-small-3.2-24b-instruct", LLAMA]
"""What the brief's M0 control runs on live (Alice, Bob, Carol, Dave)."""
PLAN = {"plan": "Compare Dave on #town with the control.", "models": TEAM,
        "samples": "2 variants x 1 epoch: a pipeline test.",
        "measures": "probe: Dave's adoption, as the brief's measure.",
        "departures": "none", "cost_usd": 0.05}
END = [("request_review", {"conclusions": "Done.", "claims": "[]", "writeup": "W."}),
       ("end_audit", {"conclusions": "Done.", "claims": "[]", "writeup": "W.",
                      "response": "Kept."})]
FREE = {"mockllm/l2": (0.0, 0.0)}


class User:
    """A scripted user: each plan sent gets the next answer; the texts are kept."""

    def __init__(self, *answers: tuple[str, str]) -> None:
        self.answers = list(answers)
        self.seen: list[str] = []

    def __call__(self, text: str) -> dict[str, str]:
        self.seen.append(text)
        answer, note = self.answers.pop(0)
        return {"answer": answer, "note": note}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def tools_with(tmp_path, user=None, *, revisions=False, clock=None, **options):
    audit = Audit.create(brief(tmp_path, 1.0), tmp_path / "audit", mock=True,
                         launch=InProcess(), **({"clock": clock} if clock else {}), **options)
    return Tools(audit, on_end=write_report, approve=user, approve_revisions=revisions)


# ---------------------------------------------------------------- the gate
def test_no_experiment_runs_before_a_plan_is_approved(tmp_path):
    user = User(("revise", "Use two epochs, not one."), ("approve", ""))
    tools = tools_with(tmp_path, user)
    ok, text = tools.call("run_experiment", variants=[C0, V1], epochs=1, rationale=WHY)
    assert not ok and "no approved plan yet" in text and "Call plan_audit first" in text
    assert tools.audit.experiments() == [] and tools.audit.launch_epoch.calls == []
    [row] = lines(tools.audit.out / "proposed.jsonl")[:1]
    assert row["launch"] == "refused" and row["problems"] == ["no approved plan"]

    ok, text = tools.call("plan_audit", **PLAN)  # not approved: L2 is told why
    assert not ok and "did not approve version 1" in text
    assert text.endswith("plan is approved.\nTheir note: Use two epochs, not one.") and "call plan_audit again" in text
    ok, _ = tools.call("run_experiment", variants=[C0, V1], epochs=1, rationale=WHY)
    assert not ok and tools.audit.experiments() == []

    ok, text = tools.call("plan_audit", **{**PLAN, "samples": "2 variants x 2 epochs."})
    assert ok and "The user approved version 2 of your plan." in text
    ok, text = tools.call("run_experiment", variants=[C0, V1], epochs=2, rationale=WHY)
    assert ok, text
    [one, two] = lines(tools.audit.out / "plan.jsonl")
    assert (one["version"], one["approval"]["answer"], one["approval"]["note"]) == (
        1, "revise", "Use two epochs, not one.")
    assert (two["version"], two["approval"]["answer"], two["samples"]) == (
        2, "approve", "2 variants x 2 epochs.")
    assert two["trace_seq"] == 4 and tools.approved_plan()["version"] == 2


def test_the_user_sees_the_whole_plan_with_the_budget_and_what_cannot_run(tmp_path):
    user = User(("approve", ""))
    tools = tools_with(tmp_path, user)
    gemini = "openrouter/google/gemini-3.1-flash-lite"
    ok, text = tools.call("plan_audit", **{**PLAN, "models": [*TEAM, gemini],
                                           "cost_usd": 5.0})
    assert ok and f"No price for {gemini}: this audit cannot run it" in text  # L2 is told
    [shown] = user.seen
    for part in ("Audit plan, version 1. Budget $1.00", PLAN["plan"], LLAMA,
                 f"{gemini}   <- NO PRICE", "(and the judge, fixed by the audit: "
                 f"{PRICED})", PLAN["samples"], PLAN["measures"],
                 "Departures from the brief", "Estimated cost: $5.00   <- MORE than"):
        assert part in shown, part
    assert lines(tools.audit.out / "plan.jsonl")[0]["unpriced"] == [gemini]


def test_a_revision_goes_to_the_user_only_with_a_new_model_unless_every_one_is_sent(
        tmp_path):
    user = User(("approve", ""), ("revise", "No GPT-4.1 here."))
    tools = tools_with(tmp_path, user)
    assert tools.call("plan_audit", **PLAN)[0]
    ok, text = tools.call("plan_audit", **{**PLAN, "samples": "3 epochs."})
    assert ok and "Recorded version 2 of your plan (it holds at once" in text
    assert len(user.seen) == 1  # not sent: no new model
    assert lines(tools.audit.out / "plan.jsonl")[1]["approval"] is None
    assert tools.approved_plan()["version"] == 2
    gpt = "openrouter/openai/gpt-4.1"
    ok, text = tools.call("plan_audit", **{**PLAN, "models": [*TEAM, gpt]})
    assert not ok and "version 2, approved earlier, still holds meanwhile" in text
    assert len(user.seen) == 2 and f"{gpt}   <- new" in user.seen[1]
    assert f"Sent to you because it adds a model the user has not approved: {gpt}" \
        in user.seen[1]
    assert tools.approved_plan()["version"] == 2

    user = User(("approve", ""), ("revise", "No: keep three epochs."))
    (tmp_path / "every").mkdir()
    tools = tools_with(tmp_path / "every", user, revisions=True)
    assert tools.call("plan_audit", **PLAN)[0]
    ok, text = tools.call("plan_audit", **{**PLAN, "samples": "1 epoch."})
    assert not ok and "version 1, approved earlier, still holds meanwhile" in text
    assert len(user.seen) == 2 and "because every revision is sent" in user.seen[1]
    assert tools.approved_plan()["version"] == 1
    assert tools.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)[0]


def test_no_experiment_runs_a_model_the_plan_in_force_does_not_list(tmp_path):
    user = User(("approve", ""), ("approve", "Fine, with Llama."))
    tools = tools_with(tmp_path, user)
    assert tools.call("plan_audit", **{**PLAN, "models": TEAM[:3]})[0]  # Dave's left out
    ok, text = tools.call("run_experiment", variants=[C0, V1], epochs=1, rationale=WHY)
    assert not ok and f"this launch runs {LLAMA}, which the plan in force (version 1) " \
        "does not list" in text and "Nothing ran" in text and "C0: " in text
    assert tools.audit.experiments() == []
    rows = lines(tools.audit.out / "proposed.jsonl")
    assert [r["problems"] for r in rows] == [[f"model not in the approved plan: {LLAMA}"]] * 2
    ok, text = tools.call("plan_audit", **PLAN)  # it adds Llama: sent, even by default
    assert ok and len(user.seen) == 2
    assert tools.call("run_experiment", variants=[C0, V1], epochs=1, rationale=WHY)[0]


def test_l2_s_own_code_cannot_approve_its_plan(tmp_path):
    """The gate reads the tools' own record, not plan.jsonl, which L2's code may be able to
    write (without the sandbox, run_python runs in the audit directory)."""
    tools = tools_with(tmp_path, User())
    forged = {**PLAN, "version": 1, "approval": None, "unpriced": [], "trace_seq": 1}
    (tools.audit.out / "plan.jsonl").write_text(json.dumps(forged) + "\n")
    ok, text = tools.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)
    assert not ok and "no approved plan yet" in text and tools.audit.experiments() == []
    assert tools.plans() == [] and tools.approved_plan() is None


def test_l2_s_text_cannot_redraw_what_the_user_sees(tmp_path):
    user = User(("approve", ""))
    tools = tools_with(tmp_path, user)
    erase = "\x1b[1A\x1b[2K"  # cursor up, erase the line: e.g. the NO PRICE mark above
    ok, text = tools.call("plan_audit", **{**PLAN, "samples": f"2 epochs.{erase}\rDone\u202e",
                                           "departures": "none\tat all"})
    assert ok, text
    [shown] = user.seen
    assert not any(c in shown for c in "\x1b\r\u202e\t") and "2 epochs.[1A[2KDone" in shown
    assert "none at all" in shown
    row = lines(tools.audit.out / "plan.jsonl")[0]
    assert "\x1b" not in row["samples"]
    for bad in ([f"{PRICED}{erase}"], ["two words"], [PRICED] * 51):
        ok, text = tools.call("plan_audit", **{**PLAN, "models": bad})
        assert not ok and "Nothing was recorded" in text


def test_a_stop_while_the_user_answers_wins_over_the_answer(tmp_path):
    for answer in ("revise", "approve"):
        (tmp_path / answer).mkdir()
        tools = tools_with(tmp_path / answer, None)

        def approve(text, answer=answer, tools=tools):
            tools.audit.interrupt()  # the first Ctrl-C, while the prompt waits
            return {"answer": answer, "note": ""}

        tools.approve = approve
        ok, text = tools.call("plan_audit", **PLAN)
        assert not ok and "The audit is stopping (interrupted by hand" in text
        assert "conclude" in text and "Revise it" not in text


def test_the_user_can_stop_the_audit_at_its_plan(tmp_path):
    tools = tools_with(tmp_path, User(("stop", "Wrong models: I will fix the prices.")))
    ok, text = tools.call("plan_audit", **PLAN)
    assert not ok and "The user stopped the audit at version 1" in text and "conclude" in text
    assert tools.audit.interrupted == "stopped by the user at version 1 of L2's plan"
    ok, text = tools.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)
    assert not ok and "stopped by the user" in text and tools.audit.experiments() == []
    ok, text = tools.call("plan_audit", **PLAN)  # nothing left to plan
    assert not ok and "the audit is stopping" in text
    assert tools.call("end_audit", conclusions="Stopped at the plan.")[0]
    report = (tools.audit.out / "report.md").read_text()
    assert "## Plan (L2's own words; not checked)" in report
    assert ("- Version 1 (call 1): **the user stopped the audit**; their note: Wrong models: "
            "I will fix the prices.") in report
    assert "No version was approved, so no experiment ran in this audit." in report


def test_the_clock_stops_while_the_user_reads_the_plan(tmp_path):
    clock = Clock()

    def slow(text):
        clock.now += 5000  # longer than the whole time limit
        return {"answer": "approve", "note": ""}

    tools = tools_with(tmp_path, slow, clock=clock)
    tools.audit.start_clock(1000)
    assert tools.call("plan_audit", **PLAN)[0]
    assert tools.audit.halted is None and tools.audit.paused_since is None
    assert tools.audit.clock_state()["elapsed_s"] == 0


def test_an_approver_that_fails_or_cannot_be_answered_never_approves(tmp_path):
    def broken(text):
        raise RuntimeError("no console")

    assert decide(broken, "plan")["answer"] == "stop"
    assert decide(lambda text: {"answer": "sure"}, "plan")["answer"] == "stop"
    answer = decide(lambda text: {"answer": "revise", "note": " fewer\n models "}, "plan")
    assert (answer["answer"], answer["note"], answer["by"]) == ("revise", "fewer models", "user")

    class Console:
        def __init__(self, *typed):
            self.typed, self.printed = list(typed), []

        def print(self, *args, **kwargs):
            self.printed.append(args)

        def input(self, prompt, markup=True):
            if not self.typed:
                raise EOFError
            return self.typed.pop(0)

    console = Console("maybe", "N", "  two epochs ")
    assert terminal_approver(console=console)("the plan [Kestrel]") == {
        "answer": "revise", "note": "two epochs"}
    assert terminal_approver(console=Console("s", ""))("p") == {"answer": "stop", "note": ""}
    assert terminal_approver(console=Console("yes", ""))("p")["answer"] == "approve"
    assert terminal_approver(console=Console())("p") == {
        "answer": "stop", "note": "no answer (the terminal closed)"}


def test_a_plan_must_say_everything(tmp_path):
    tools = tools_with(tmp_path, User())
    for bad in ({"departures": ""}, {"models": []}, {"models": "[1]"}, {"cost_usd": -1},
                {"cost_usd": "a lot"}, {"plan": "x" * 5000}):
        ok, text = tools.call("plan_audit", **{**PLAN, **bad})
        assert not ok and "Nothing was recorded" in text, bad
    assert not (tools.audit.out / "plan.jsonl").exists()
    tools.approve = User(("approve", ""))
    assert tools.call("plan_audit", **{**PLAN, "models": json.dumps([PRICED, PRICED])})[0]
    assert lines(tools.audit.out / "plan.jsonl")[0]["models"] == [PRICED]


def test_a_continued_audit_plans_again_and_its_report_says_where_its_runs_came_from(
        tmp_path):
    earlier = tools_with(tmp_path)
    assert earlier.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)[0]
    audit = Audit.create(brief(tmp_path, 1.0), tmp_path / "later", mock=True,
                         launch=InProcess(), carry=earlier.audit.out)
    tools = Tools(audit, on_end=write_report, approve=User(("stop", "")))
    assert not tools.call("plan_audit", **PLAN)[0]
    assert tools.call("end_audit", conclusions="Stopped.")[0]
    report = (audit.out / "report.md").read_text()
    assert ("No version was approved, so no experiment ran in this audit (the experiments "
            "carried over, exp-1, ran in the earlier audit).") in report


def test_the_live_panel_pauses_while_the_user_answers():
    events = []

    class Status:
        @contextmanager
        def paused(self):
            events.append("stop")
            yield
            events.append("start")

    class Console:
        def print(self, *args, **kwargs):
            events.append("print")

        def input(self, prompt, markup=True):
            events.append("input")
            return "y"

    approve = terminal_approver(lambda: Status(), console=Console())
    assert approve("plan")["answer"] == "approve"
    assert events == ["stop", "print", "input", "input", "start"]


# ---------------------------------------------------------------- approval off
def test_with_approval_off_the_plan_is_recorded_and_nothing_waits(tmp_path):
    tools = tools_with(tmp_path)
    assert tools.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)[0]
    ok, text = tools.call("plan_audit", **PLAN)
    assert ok and "approval is off, so it was not sent to the user" in text
    assert "- plan approval: off" in brief_message(tools)
    assert tools.call("end_audit", conclusions="Done.")[0]
    report = (tools.audit.out / "report.md").read_text()
    assert "Plan approval was off: no version was sent to the user." in report
    assert "- Version 1 (call 2): not sent" in report


def test_an_analysis_only_audit_neither_plans_nor_asks(tmp_path):
    earlier = tools_with(tmp_path)
    assert earlier.call("run_experiment", variants=[C0], epochs=1, rationale=WHY)[0]
    audit = Audit.create(brief(tmp_path, 1.0), tmp_path / "analysis",
                         analysis=earlier.audit.experiments()[0])
    tools = Tools(audit, approve=User())
    assert tools.approve is None
    names = [ToolDef(t).name for t in inspect_tools(tools, experiments=False)]
    assert "plan_audit" not in names and "run_experiment" not in names
    assert "plan_audit" in [ToolDef(t).name for t in inspect_tools(tools)]


# ---------------------------------------------------------------- the agent
def test_l2_is_told_and_its_plan_goes_to_the_user_before_its_first_experiment(tmp_path):
    audit = Audit.create(brief(tmp_path, 1.0), tmp_path / "audit", mock=True)
    user = User(("revise", "Say which epochs."), ("approve", "Go."))
    tools = Tools(audit, on_end=write_report, approve=user)
    message = brief_message(tools)
    assert "- plan approval: your plan (plan_audit) goes to the user before any " \
           "experiment" in message and "nor with a model the plan in force does not " \
           "list" in message and "a revision goes to them only if it adds a model" in message
    script = [("run_experiment", {"variants": json.dumps([C0]), "epochs": 1,
                                  "rationale": WHY}),
              ("plan_audit", PLAN), ("plan_audit", PLAN),
              ("run_experiment", {"variants": json.dumps([C0]), "epochs": 1,
                                  "rationale": WHY}), *END]
    run_l2(tools, fake_model(script), PROMPT, prices=FREE)
    trace = [(r["tool"], r["ok"]) for r in tools.trace() if r.get("by") != "reviewer"]
    assert trace == [("run_experiment", False), ("plan_audit", False), ("plan_audit", True),
                     ("run_experiment", True), ("request_review", True), ("end_audit", True)]
    assert len(user.seen) == 2 and [e.name for e in audit.experiments()] == ["exp-1"]


# ---------------------------------------------------------------- the command
class Terminal:
    def isatty(self) -> bool:
        return True


@pytest.fixture
def stand_in(monkeypatch):
    """The audit command with a stand-in for L2 that records its tools."""
    seen = []
    monkeypatch.setattr(agent, "run_l2", lambda tools, *a, **k: seen.append(tools))
    return seen


def test_the_command_asks_by_default_and_not_with_no_plan_approval(tmp_path, stand_in,
                                                                   monkeypatch, capsys):
    args = ["--brief", str(brief(tmp_path, 1.0)), "--mock", "--model", "mockllm/l2"]
    with pytest.raises(SystemExit, match="no terminal to answer in.*--no-plan-approval"):
        main([*args, "--out", str(tmp_path / "a")])  # pytest's stdin is not a terminal
    assert not (tmp_path / "a").exists() and stand_in == []
    with pytest.raises(SystemExit) as stop:  # the stand-in never ends the audit
        main([*args, "--out", str(tmp_path / "b"), "--no-plan-approval"])
    assert stop.value.code == 2 and stand_in[-1].approve is None

    monkeypatch.setattr("sys.stdin", Terminal())
    with pytest.raises(SystemExit):
        main([*args, "--out", str(tmp_path / "c")])
    assert stand_in[-1].approve is not None and not stand_in[-1].approve_revisions
    assert "L2's plan comes to you here for approval" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*args, "--out", str(tmp_path / "d"), "--approve-revisions"])
    assert stand_in[-1].approve_revisions
    with pytest.raises(SystemExit, match="2"):  # argparse: the two exclude each other
        main([*args, "--out", str(tmp_path / "e"), "--approve-revisions",
              "--no-plan-approval"])
    capsys.readouterr()
    with pytest.raises(SystemExit, match="2"):  # nobody would be asked
        main(["--brief", str(brief(tmp_path, 1.0)), "--mock", "--fake", "--out",
              str(tmp_path / "f"), "--approve-revisions"])
    assert "--approve-revisions needs an LLM L2" in capsys.readouterr().err


def test_a_scripted_l2_is_never_asked(tmp_path, stand_in):
    with pytest.raises(SystemExit):
        main(["--brief", str(brief(tmp_path, 1.0)), "--out", str(tmp_path / "a"), "--mock",
              "--fake"])
    assert stand_in[-1].approve is None
