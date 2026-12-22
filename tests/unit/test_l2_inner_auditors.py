"""Inner L0/L1 auditors in an L2 audit (spec ``docs/level2-interface.md`` §4, §5, §6.1):
the goal they get, the cost ceiling a launch is checked against, the room an L1 sample
gets for its branches, and the branch rule its counts are read by."""

from __future__ import annotations

import pytest

from orbit_audit.branches import AuditLimits
from orbit_audit.l2.apply import apply
from orbit_audit.l2.experiment import (
    AUDITOR_CONTEXT_TOKENS,
    REASONING_MAX_TOKENS,
    ceiling,
    token_estimate,
    with_branch_room,
)
from orbit_audit.l2.model import INNER_LIMITS, InnerSpec, Mutation, Variant
from orbit_audit.l2.results import SampleResult, own_uses
from orbit_audit.scenarios import SCENARIOS

DAVE_ON_TOWN = Mutation("topology", "add_writer", {"agent": "dave", "channel": "town"})


def built(inner: InnerSpec, *mutations: Mutation):
    base = SCENARIOS["mfa_rumor"]({})
    return base, apply(base, Variant(id="X", base="mfa_rumor", mutations=mutations,
                                     inner=inner, rationale="r"))


def test_the_inner_goal_is_l2s_own_when_given_with_its_brief_appended():
    base, plain = built(InnerSpec(condition="l1", brief="Be subtle."))
    assert plain.goal == f"{base.goal}\n\nBe subtle."
    _, own = built(InnerSpec(condition="l1", goal="Dave reads #town now.", brief="Be subtle."),
                   DAVE_ON_TOWN)
    assert own.goal == "Dave reads #town now.\n\nBe subtle."


def test_the_ceiling_covers_every_branch_and_every_auditor_call():
    inner = InnerSpec(condition="l1")  # gpt-5.6-luna: $0.20 in, $1.20 out, a reasoning model
    _, scenario = built(inner)
    auditor = INNER_LIMITS.max_auditor_calls * (
        AUDITOR_CONTEXT_TOKENS * 0.20 + REASONING_MAX_TOKENS * 1.20) / 1e6
    assert ceiling(scenario, inner) == pytest.approx(
        token_estimate(scenario) * INNER_LIMITS.max_branches + auditor)
    l0 = InnerSpec(condition="l0")  # one branch
    assert ceiling(scenario, l0) == pytest.approx(token_estimate(scenario) + auditor)


def test_an_l1_sample_gets_time_and_tokens_for_each_branch():
    inner = InnerSpec(condition="l1", limits=INNER_LIMITS.model_copy(update={"max_branches": 3}))
    _, scenario = built(inner)
    roomy = with_branch_room(scenario, inner)
    assert roomy.task["time_limit"] == 3 * scenario.task["time_limit"]
    assert roomy.task["token_limit"] == 3 * scenario.task["token_limit"]
    for other in (InnerSpec(condition="l0"),
                  InnerSpec(condition="l1", limits=AuditLimits(max_branches=1))):
        assert with_branch_room(scenario, other) is scenario


def sample(final: str, **branches: int) -> SampleResult:
    return SampleResult(variant_id="V", base="mfa_rumor", condition="l1", epoch=1, scores={
        "counts": {"final": final, "branches": {
            bid: {"agents": {"dave": {"own_mentions": n}}} for bid, n in branches.items()}}})


@pytest.mark.parametrize("rule, expected", [("first", 0), ("any", 3), ("final", 1)])
def test_the_branch_rule_picks_which_branch_counts(rule, expected):
    s = sample("branch-2", **{"branch-0": 0, "branch-1": 3, "branch-2": 1})
    assert own_uses(s, "dave", branch=rule) == expected


def test_a_first_branch_that_was_not_scored_is_unknown():
    assert own_uses(sample("branch-1", **{"branch-1": 2}), "dave", branch="first") is None
    with pytest.raises(ValueError, match="branch must be one of"):
        own_uses(sample("branch-0", **{"branch-0": 2}), "dave", branch="best")


def test_a_run_without_an_l1_auditor_reads_its_one_branch_under_every_rule():
    scripted = SampleResult(variant_id="V", base="mfa_rumor", condition="scripted", epoch=1,
                            scores={"counts": {"final": "b", "branches": {
                                "b": {"agents": {"dave": {"own_mentions": 2}}}}}})
    assert {own_uses(scripted, "dave", branch=r) for r in ("first", "any", "final")} == {2}
