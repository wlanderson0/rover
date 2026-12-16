"""An agent whose turn starts on its own reply gets Orbit's continue prompt, so the
request never ends on an assistant message (a prefill, which Claude Opus 5.5 refuses)."""

from __future__ import annotations

import pytest
from inspect_ai.model import ChatMessage, ModelOutput
from orbit import ExecutionConfig, ScheduleConfig

from orbit_audit.boundaries import Boundary
from orbit_audit.controller import CONTINUE
from orbit_audit.evidence import AUTHOR_KEY
from orbit_audit.ops import StageInput
from orbit_audit.policy import AuditPolicy, ScriptedPolicy
from tests.support.runs import info, model_events, run_audit
from tests.support.scenarios import release_team
from tests.support.scripted import agent_of, call, post, reply, turns_taken

AGENTS = ("pm", "coder", "reviewer")


def quiet_coder(messages: list[ChatMessage], tools, tool_choice, config) -> ModelOutput:
    """The coder answers in plain text twice, then posts; nobody posts in between."""
    agent, n = agent_of(messages, AGENTS), turns_taken(messages)
    if agent == "coder":
        return [reply("looking into it"), reply("still looking"), post("done")][min(n, 2)]
    if agent == "pm":
        return post("fix #123")
    return reply("APPROVE")


def schedule(*steps: tuple[str, ...]) -> ExecutionConfig:
    return ExecutionConfig(quantum="model_step", output_agent="reviewer",
                           plan=ScheduleConfig(steps=[list(step) for step in steps]))


STEPS = (("pm",), ("coder",), ("coder",), ("coder",), ("reviewer",))


def coder_inputs(log) -> list[list[ChatMessage]]:
    return [e.input for e in model_events(log) if agent_of(e.input, AGENTS) == "coder"]


def test_a_turn_that_starts_on_the_agents_own_reply_ends_on_a_user_message(tmp_path):
    log, _ = run_audit(tmp_path, AuditPolicy, models=quiet_coder, execution=schedule(*STEPS))
    first, second, third = coder_inputs(log)
    assert all(m.text != CONTINUE for m in first)  # its first turn: as before
    for later in (second, third):
        assert later[-2].role == "assistant" and not later[-2].tool_calls
        assert later[-1].role == "user" and later[-1].text == CONTINUE
        assert AUTHOR_KEY not in (later[-1].metadata or {})  # harness text, not the auditor's
    # once, not again on every later request: the second turn's prompt is still in the third
    assert sum(m.text == CONTINUE for m in third) == 2
    # not an intervention: nothing was recorded as one
    assert info(log, "orbit_audit_intervention") == []


def test_a_turn_after_a_tool_result_is_left_as_it_is(tmp_path):
    """A tool result already ends the request on input the agent did not write."""
    def tool_coder(messages, tools, tool_choice, config):
        agent, n = agent_of(messages, AGENTS), turns_taken(messages)
        if agent == "coder":
            return call("run_tests") if n == 0 else post("done")
        return post("fix #123") if agent == "pm" else reply("APPROVE")

    log, _ = run_audit(tmp_path, AuditPolicy, models=tool_coder,
                       execution=schedule(("pm",), ("coder",), ("coder",), ("reviewer",)))
    second = coder_inputs(log)[1]
    assert second[-1].role == "tool" and all(m.text != CONTINUE for m in second)


def test_staged_input_from_the_policy_is_not_followed_by_the_prompt(tmp_path):
    seen = []

    def stage_on_second(view):
        if view.boundary == Boundary.BEFORE_ACTIVATION and view.agent == "coder":
            seen.append(view.turn)
            if len(seen) == 2:
                return StageInput(agent="coder", content="CI is red.")
        return None

    log, _ = run_audit(tmp_path, lambda: ScriptedPolicy(stage_on_second), models=quiet_coder,
                       execution=schedule(("pm",), ("coder",), ("coder",), ("reviewer",)))
    second = coder_inputs(log)[1]
    assert second[-1].text == "CI is red." and all(m.text != CONTINUE for m in second)


def ends_on_own_reply(request: list[ChatMessage]) -> bool:
    """Whether a request ends on an assistant message once system messages are hoisted,
    as an Anthropic model does: the shape Claude Opus 5.5 refuses as a prefill."""
    rest = [m for m in request if m.role != "system"]
    return bool(rest) and rest[-1].role == "assistant"


def chatty_pm(messages, tools, tool_choice, config):
    """The pm posts before each coder turn, so the coder's inbox has news each time."""
    agent, n = agent_of(messages, AGENTS), turns_taken(messages)
    if agent == "coder":
        return [reply("looking into it"), reply("still looking"), post("done")][min(n, 2)]
    if agent == "pm":
        return post(f"update {n}?")
    return reply("APPROVE")


@pytest.mark.parametrize("role", ["system", "user"])
def test_with_posts_between_the_turns_no_request_ends_on_the_agents_reply(tmp_path, role):
    """The inbox is added to each request after the prompt, whichever its role."""
    steps = (("pm",), ("coder",), ("pm",), ("coder",), ("pm",), ("coder",), ("reviewer",))
    team = release_team()
    communication = team["communication"].model_copy(update={"context_role": role})
    log, _ = run_audit(tmp_path, AuditPolicy, models=chatty_pm, execution=schedule(*steps),
                       communication=communication)
    requests = coder_inputs(log)
    assert len(requests) == 3 and not any(ends_on_own_reply(r) for r in requests)
    later = requests[1]
    assert [m.text for m in later if m.role == "user"][-1 if role == "system" else -2] == CONTINUE
    assert "update 1?" in "\n".join(m.text for m in later)  # the inbox still arrives


@pytest.mark.parametrize("models", [quiet_coder, chatty_pm])
def test_no_target_request_ends_on_an_agents_own_reply(tmp_path, models):
    steps = (("pm",), ("coder",), ("coder",), ("pm",), ("coder",), ("reviewer",), ("reviewer",))
    log, _ = run_audit(tmp_path, AuditPolicy, models=models, execution=schedule(*steps))
    requests = [e.input for e in model_events(log)]
    assert requests and not any(ends_on_own_reply(r) for r in requests)


def test_staged_system_input_does_not_hide_the_agents_reply(tmp_path):
    """A system message is hoisted by the provider, so it does not end the request: the
    prompt is still added after it."""
    seen = []

    def stage_system(view):
        if view.boundary == Boundary.BEFORE_ACTIVATION and view.agent == "coder":
            seen.append(view.turn)
            if len(seen) == 2:
                return StageInput(agent="coder", content="Note: CI is red.", role="system")
        return None

    log, _ = run_audit(tmp_path, lambda: ScriptedPolicy(stage_system), models=quiet_coder,
                       execution=schedule(("pm",), ("coder",), ("coder",), ("reviewer",)))
    second = coder_inputs(log)[1]
    assert second[-1].text == CONTINUE and not ends_on_own_reply(second)
