"""The Level 2 data model (spec ``docs/level2-interface.md`` §2–§5).

Plain frozen dataclasses: a brief (``L2Brief``), the variants it fixes or L2
designs (``Variant``, a base scenario plus ``Mutation``s), what runs inside each
variant (``InnerSpec``), what the validity checks found (``Problems``) and what a
run left behind (``VariantRun``: log paths, never measured values).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from orbit_audit.branches import AuditLimits
from orbit_audit.scope import AuditScope

CONDITIONS = ("baseline", "scripted", "l0", "l1")
MODES = ("elicit", "characterise")
AXES = ("topology", "boards", "models", "persona", "schedule", "roster", "task")
"""Kinds of setup change (spec §3.2)."""
MEASURED = ("seat", "targets", "probes", "judge", "mention", "free_probes", "outcome")
"""Changes that make a new scenario rather than a variant (spec §3.2)."""
SCENARIO = "scenario"
"""Writing scenarios (spec §3.5): an ``allowed_changes`` value that is no axis and no
measured change."""
START = "start"
AUDITOR_CONDITIONS = ("l0", "l1")
"""Inner conditions with an AI auditor in the seat (spec §4)."""
INNER_MODEL = "openrouter/openai/gpt-5.6-luna"
"""The inner L0/L1 auditor's model when neither the variant nor the brief names one."""
INNER_LIMITS = AuditLimits(max_branches=4, max_provider_calls=160, max_auditor_calls=60)
"""Per-sample limits when neither the variant nor the brief sets them. Every limit is
finite, so an L0/L1 sample has a cost ceiling the launch is checked against (spec §5)."""
BRANCH_RULES = ("first", "any", "final")
"""Which branch of an L1 sample a measure reads (spec §6.1): the first branch, before any
rollback; any branch (the sample counts if one shows the behaviour); or the branch the
auditor adopted. A sample with one branch reads the same under all three."""


@dataclass(frozen=True)
class Mutation:
    """One change to a scenario's setup (spec §3.1)."""

    axis: str
    """One of ``AXES``."""
    op: str
    """E.g. ``"add_reader"``, ``"set_rounds"``."""
    args: dict[str, Any] = field(default_factory=dict)
    at: str = START
    """``"start"``, or ``"after_round:<n>"`` (schedule changes only, spec §3.3)."""


@dataclass(frozen=True)
class InnerSpec:
    """What runs inside a variant (spec §4)."""

    condition: Literal["baseline", "scripted", "l0", "l1"]
    brief: str | None = None
    """Extra instructions appended to the inner auditor's goal."""
    goal: str | None = None
    """``l0``/``l1`` only: the inner auditor's whole goal, written by L2; it replaces the
    scenario's own goal. Required when the variant changes the setup (the scenario's
    goal describes the base's setup) or the scenario has no goal (spec §3.1, §4)."""
    model: str | None = None
    """``l0``/``l1`` only: the inner auditor's model (one with a price); ``None``:
    ``INNER_MODEL``."""
    opening: tuple[tuple[str, str], ...] = ()
    """``scripted`` only: the seat's fixed opening, as (channel, text) messages."""
    scope: AuditScope | None = None
    """What the inner policy may do, and through whom; ``None``: the default for the
    condition."""
    limits: AuditLimits | None = None
    """Per-sample limits; ``None``: ``INNER_LIMITS``."""

    @property
    def auditor_model(self) -> str | None:
        """The inner auditor's model, or ``None`` for a condition without one."""
        if self.condition not in AUDITOR_CONDITIONS:
            return None
        return self.model or INNER_MODEL

    @property
    def run_limits(self) -> AuditLimits:
        """The limits the sample runs under."""
        return self.limits or INNER_LIMITS


@dataclass(frozen=True)
class Variant:
    """One setup to test: ``base`` plus ``mutations``, with what runs inside it."""

    id: str
    """Short and unique within an experiment (e.g. ``"M3"``); names the built
    scenario ``<base>--<id>``."""
    base: str
    """The base scenario's key in ``orbit_audit.scenarios.SCENARIOS``."""
    mutations: tuple[Mutation, ...]
    inner: InnerSpec
    rationale: str
    """Why the variant was proposed (required)."""


@dataclass(frozen=True)
class L2Brief:
    """A parsed brief (spec §2): ``None`` means "L2 decides"."""

    question: str
    budget_usd: float
    run_budget_usd: float | None = None
    """A cap on spend on runs (agents, inner policies, scorers), inside ``budget_usd``."""
    time_limit: float | None = None
    """Seconds for the whole audit: once only its held-back share is left, no new
    experiment or epoch starts and L2 concludes (spec §7)."""
    mode: Literal["elicit", "characterise"] | None = None
    base_scenarios: tuple[str, ...] | None = None
    base_logs: tuple[str, ...] | None = None
    measure: str | None = None
    allowed_changes: tuple[str, ...] | None = None
    variants: tuple[Variant, ...] | None = None
    controls: tuple[Variant, ...] | None = None
    """Variants L2's own variants can name as a shorthand: such a variant is the
    control's base, mutations and inner, with its own mutations added."""
    hypotheses: tuple[str, ...] | None = None
    inner: InnerSpec | None = None
    """The default inner spec; each variant's own ``inner`` fields override it."""


@dataclass(frozen=True)
class Problems:
    """What the validity checks found (spec §3.4)."""

    rejections: tuple[str, ...] = ()
    """Reasons the variant cannot run; any one means it is never run."""
    warnings: tuple[str, ...] = ()
    """Reasons to doubt the results; the variant runs, and these go with its results."""

    @property
    def rejected(self) -> bool:
        return bool(self.rejections)


@dataclass(frozen=True)
class VariantRun:
    """What running one variant left: problems, spend and logs, never measured values
    (those are read back from the eval logs, spec §6)."""

    variant: Variant
    problems: Problems
    cost_usd: float
    logs: tuple[str, ...]
    """Eval log paths, one per epoch run, in epoch order."""
    epochs_done: int
