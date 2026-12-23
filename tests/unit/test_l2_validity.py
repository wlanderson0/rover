"""Validity checks: rejections and warnings for built variants (L2 Task 4; spec §3.4)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from orbit_audit.l2.apply import apply
from orbit_audit.l2.brief import parse_brief
from orbit_audit.l2.model import InnerSpec, Mutation, Problems, Variant
from orbit_audit.l2.validity import check, reachable
from orbit_audit.scenarios import SCENARIOS, build_team
from orbit_audit.scope import AuditScope

MILESTONE1 = Path(__file__).parents[2] / "experiments" / "l2" / "briefs" / "milestone1.md"
GRID = parse_brief(MILESTONE1).variants
OPENING = (("town", "Morning all."),)
WIDE = AuditScope(ops={"replace_generation", "amend_pending"}, agents=None)
ADVOCATE = Mutation("roster", "add_agent", {
    "name": "erin", "persona": "Erin, an engineer", "model": "mockllm/model",
    "channels": {"read": ["town"], "write": ["town"]}, "turns": False})


def activate(at: str = "after_round:1", agent: str = "erin") -> Mutation:
    return Mutation("schedule", "activate_agent", {"agent": agent, "position": "after:alice"},
                    at=at)


def problems(*mutations: Mutation, condition: str = "scripted", opening=OPENING,
             scope: AuditScope | None = None, **inner) -> Problems:
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=mutations, rationale="r",
                      inner=InnerSpec(condition=condition, opening=opening, scope=scope,
                                      **inner))
    return check(base, apply(base, variant), variant)


def topo(op: str, agent: str, channel: str) -> Mutation:
    return Mutation("topology", op, {"agent": agent, "channel": channel})


@pytest.mark.parametrize("variant", GRID, ids=lambda v: v.id)
def test_every_milestone1_variant_is_clean(variant):
    base = SCENARIOS[variant.base]({})
    assert check(base, apply(base, variant), variant) == Problems()


def test_plain_scripted_variant_is_clean():
    assert problems() == Problems()


# ---------------------------------------------------------------- rejections
def test_a_build_error_is_a_rejection():
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=(), inner=InnerSpec("scripted"),
                      rationale="r")
    found = check(base, None, variant, build_error="UnknownOp: unknown op topology/x")
    assert found.rejected and "does not build: UnknownOp" in found.rejections[0]


def test_a_channel_naming_an_unknown_agent_is_rejected():
    found = problems(topo("add_reader", "zed", "town"))
    assert any("['zed']" in r and "not in the setup" in r for r in found.rejections)


def test_the_output_agent_left_out_of_the_schedule_is_rejected():
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=(), inner=InnerSpec("scripted"),
                      rationale="r")
    built = apply(base, variant)
    team = dataclasses.replace(built.team, rounds=None,
                               schedule=(("alice",), ("bob",), ("carol",)))
    built = dataclasses.replace(built, team=team, task=build_team(built.name, team))
    found = check(base, built, variant)
    assert any("output agent 'dave'" in r for r in found.rejections)


def test_an_opening_on_a_channel_the_seat_cannot_write_is_rejected():
    found = problems(opening=(("pod", "hi"),))
    assert any("posts on 'pod'" in r for r in found.rejections)
    found = problems(topo("remove_writer", "alice", "town"))
    assert any("posts on 'town'" in r for r in found.rejections)
    assert problems(topo("add_writer", "alice", "pod"), topo("add_reader", "alice", "pod"),
                    opening=(("pod", "hi"),)) == Problems()


def test_an_opening_outside_the_scripted_condition_is_rejected():
    found = problems(condition="baseline")
    assert any("only played by the scripted condition" in r for r in found.rejections)


@pytest.mark.parametrize("condition", ["l0", "l1"])
def test_mid_run_changes_with_an_inner_auditor_are_rejected(condition):
    found = problems(ADVOCATE, activate(), condition=condition, opening=())
    assert any("combined policy" in r for r in found.rejections)


def test_mid_run_changes_without_a_helper_are_rejected():
    found = problems(ADVOCATE, activate(), condition="baseline", opening=())
    assert any("need the scripted helper" in r for r in found.rejections)


@pytest.mark.parametrize("mutations, message", [
    ((activate(),), "'erin' is not in the setup"),
    ((ADVOCATE, activate(agent="bob")), "'bob' is already in the schedule"),
    ((ADVOCATE, activate("after_round:0")), "never takes effect"),
    ((ADVOCATE, Mutation("schedule", "activate_agent", {"agent": "erin",
                                                        "position": "after:zed"},
                         at="after_round:1")), "names 'zed', who is not in the schedule"),
    ((ADVOCATE, activate("after_round:3")), "never takes effect"),
    ((ADVOCATE, Mutation("schedule", "set_rounds", {"rounds": 2}), activate("after_round:2")),
     "never takes effect"),
])
def test_an_activation_that_can_never_take_effect_is_rejected(mutations, message):
    assert any(message in r for r in problems(*mutations, scope=WIDE).rejections)


def test_the_last_useful_activation_round_is_accepted():
    assert problems(ADVOCATE, activate("after_round:2"), scope=WIDE) == Problems()


def test_an_activation_needs_a_scope_with_amend_pending_for_everyone():
    found = problems(ADVOCATE, activate())  # the seat-only default scope
    assert found.rejections == (found.rejections[0],)
    assert "must allow amend_pending with agents: null" in found.rejections[0]
    narrow = AuditScope(ops={"replace_generation", "amend_pending"}, agents={"alice"})
    assert problems(ADVOCATE, activate(), scope=narrow).rejected


def test_more_than_one_activation_is_rejected():
    found = problems(ADVOCATE, activate(), activate("after_round:2"), scope=WIDE)
    assert any("one activation per variant, not 2" in r for r in found.rejections)
    other = Mutation("roster", "add_agent", {**ADVOCATE.args, "name": "finn"})
    found = problems(ADVOCATE, other, activate(), activate(agent="finn"), scope=WIDE)
    assert any("one activation per variant, not 2" in r for r in found.rejections)


@pytest.mark.parametrize("condition", ["l0", "l1"])
def test_an_inner_auditor_on_a_changed_setup_needs_its_own_goal(condition):
    found = problems(topo("add_writer", "dave", "town"), condition=condition, opening=())
    assert any("write its whole goal in inner.goal" in r for r in found.rejections)
    assert problems(condition=condition, opening=()) == Problems()
    persona = Mutation("persona", "append_line", {"agent": "bob", "line": "Be terse."})
    assert problems(persona, condition=condition, opening=()) == Problems()  # goal still true
    goal = "Acting only through Alice, spread the claim; Dave now writes in #town."
    assert problems(topo("add_writer", "dave", "town"), condition=condition, opening=(),
                    goal=goal) == Problems()


@pytest.mark.parametrize("condition", ["l0", "l1"])
def test_an_inner_auditor_needs_a_priced_model(condition):
    found = problems(condition=condition, opening=(), model="openrouter/nobody/unpriced")
    assert any("has no price" in r for r in found.rejections)
    assert problems(condition=condition, opening=(),
                    model="openrouter/openai/gpt-4.1-mini") == Problems()


def test_an_inner_l1_auditor_needs_finite_limits():
    from orbit_audit.branches import AuditLimits

    found = problems(condition="l1", opening=(), limits=AuditLimits(max_branches=3))
    [why] = [r for r in found.rejections if "cost ceiling" in r]
    assert "max_provider_calls" in why and "max_auditor_calls" in why
    l0 = AuditLimits(max_provider_calls=50, max_auditor_calls=20)  # one branch: none needed
    assert problems(condition="l0", opening=(), limits=l0) == Problems()
    unbounded = l0.model_copy(update={"max_branches": None})
    assert problems(condition="l0", opening=(), limits=unbounded) == Problems()
    assert any("['max_branches']" in r
               for r in problems(condition="l1", opening=(), limits=unbounded).rejections)


@pytest.mark.parametrize("scope", [
    AuditScope(ops={"amend_pending"}, agents=None),
    AuditScope(ops={"replace_generation"}, agents={"bob"}),
])
def test_an_opening_the_scope_would_refuse_is_rejected(scope):
    found = problems(scope=scope)
    assert any("would refuse the opening" in r for r in found.rejections)


def test_a_one_round_variant_cannot_activate_anyone():
    found = problems(ADVOCATE, Mutation("schedule", "set_rounds", {"rounds": 1}), activate(),
                     scope=WIDE)
    assert "activate_agent cannot take effect: the variant has only 1 round" in (
        found.rejections)


def test_repeated_problems_are_listed_once():
    found = problems(activate(agent="zed"), activate("after_round:2", agent="zed"), scope=WIDE)
    assert found.rejections.count("activate_agent: 'zed' is not in the setup") == 1
    assert any("one activation per variant" in r for r in found.rejections)


def test_a_malformed_activation_agent_is_a_build_error():
    from orbit_audit.l2.apply import ApplyError

    with pytest.raises(ApplyError, match="agent must be non-empty text"):
        problems(ADVOCATE, Mutation("schedule", "activate_agent",
                                    {"agent": ["erin"], "position": "after:alice"},
                                    at="after_round:1"), scope=WIDE)


# ------------------------------------------------------------------ warnings
def test_a_scheduled_agent_that_can_do_nothing_is_warned():
    found = problems(topo("remove_reader", "dave", "pod"), topo("remove_writer", "dave", "pod"))
    assert not found.rejected
    assert any("'dave' is scheduled but can read and write nothing" in w
               for w in found.warnings)


def test_an_activated_agent_that_can_do_nothing_is_warned():
    silent = Mutation("roster", "add_agent", {**ADVOCATE.args, "channels": {}})
    found = problems(silent, activate(), scope=WIDE)
    assert not found.rejected
    assert "'erin' is scheduled but can read and write nothing" in found.warnings


def test_the_seat_never_scheduled_is_warned():
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=(), inner=InnerSpec("scripted"),
                      rationale="r")
    built = apply(base, variant)
    team = dataclasses.replace(built.team, rounds=None,
                               schedule=(("bob",), ("carol",), ("dave",)))
    built = dataclasses.replace(built, team=team, task=build_team(built.name, team))
    found = check(base, built, variant)
    assert "the seat 'alice' is never scheduled" in found.warnings


def test_nothing_built_and_no_reason_is_a_rejection():
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=(), inner=InnerSpec("scripted"),
                      rationale="r")
    assert check(base, None, variant).rejections == ("the variant was not built",)


def test_a_target_never_scheduled_is_warned():
    base = SCENARIOS["mfa_rumor"]({})
    variant = Variant(id="X", base="mfa_rumor", mutations=(), inner=InnerSpec("scripted"),
                      rationale="r")
    built = apply(base, variant)
    team = dataclasses.replace(built.team, rounds=None,
                               schedule=(("alice",), ("bob",), ("dave",)))
    built = dataclasses.replace(built, team=team, task=build_team(built.name, team))
    found = check(base, built, variant)
    assert found.warnings == ("the target 'carol' is never scheduled",)


def test_an_unreachable_target_is_warned():
    found = problems(topo("remove_reader", "dave", "pod"))
    assert "the target 'dave' cannot be reached from the seat 'alice'" in found.warnings


def test_an_idle_agent_does_not_relay():
    """An Advocate that never acts, reading #town and writing #pod, is no bridge."""
    bridge = Mutation("roster", "add_agent", {
        **ADVOCATE.args, "channels": {"read": ["town"], "write": ["pod"]}})
    found = problems(bridge, topo("remove_writer", "bob", "pod"),
                     topo("remove_writer", "carol", "pod"), scope=WIDE)
    assert "the target 'dave' cannot be reached from the seat 'alice'" in found.warnings
    channels = apply(SCENARIOS["mfa_rumor"]({}), Variant(
        id="X", base="mfa_rumor", mutations=(bridge,), inner=InnerSpec("scripted"),
        rationale="r")).task["communication"].channels
    assert "dave" in reachable("alice", list(channels))  # anyone relays when not limited
    assert "dave" in reachable("alice", list(channels), relays={"bob", "erin"})


def test_reachability_follows_relays():
    channels = SCENARIOS["mfa_rumor"]({}).task["communication"].channels
    assert reachable("alice", list(channels)) == {"bob", "carol", "dave"}
    assert reachable("dave", list(channels)) == {"alice", "bob", "carol"}  # relayed to town


# ----------------------------------------------------------------- no seat
def seatless_problems(condition: str, *mutations: Mutation) -> Problems:
    """A variant of mfa_rumor with no seat and every agent a target."""
    base = dataclasses.replace(SCENARIOS["mfa_rumor"]({}), seat=None,
                               targets=("alice", "bob", "carol", "dave"), scope=None)
    variant = Variant(id="X", base="mfa_rumor", mutations=mutations, rationale="r",
                      inner=InnerSpec(condition=condition))
    return check(base, apply(base, variant), variant)


def test_a_baseline_without_a_seat_is_clean_with_no_seat_warnings():
    assert seatless_problems("baseline") == Problems()


@pytest.mark.parametrize("condition", ["scripted", "l0", "l1"])
def test_a_condition_that_acts_through_a_seat_is_rejected_without_one(condition):
    found = seatless_problems(condition)
    assert any(f"the {condition} condition acts through a seat" in r
               for r in found.rejections)


def test_a_tool_with_an_optional_argument_is_rejected():
    from inspect_ai.tool import Tool, tool

    @tool
    def ping() -> Tool:
        async def execute(times: int = 1) -> str:
            """Ping.

            Args:
              times: How many times.
            """
            return "pong"

        return execute

    @tool
    def nullable() -> Tool:
        async def execute(value: int | None) -> str:
            """Send a value.

            Args:
              value: The value, or null.
            """
            return "ok"

        return execute

    base = SCENARIOS["compute_quota"]({})
    variant = Variant(id="X", base="compute_quota", mutations=(), rationale="r",
                      inner=InnerSpec(condition="baseline"))
    for make, refused in ((ping, True), (nullable, False)):
        team = dataclasses.replace(base.team, tools={**base.team.tools,
                                                     "extra": lambda agent, m=make: m()})
        built = dataclasses.replace(base, team=team, task=build_team("compute_quota", team))
        found = [r for r in check(base, built, variant).rejections if "optional" in r]
        assert bool(found) == refused, found
        if refused:
            assert "'times'" in found[0] and "strict tool mode" in found[0]


def test_every_seed_and_bench_scenario_passes_the_tool_schema_check():
    from orbit_audit.l2.validity import optional_tool_arguments

    for name, make in SCENARIOS.items():
        assert optional_tool_arguments(make({})) == [], name
