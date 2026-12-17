# Rover 🛻🪐

Petri-style automated auditing for multi-agent evaluations, built on
[Orbit](https://github.com/wlanderson0/orbit) and [Inspect](https://inspect.aisi.org.uk/).
Previously called ma-auto-evals.

- Spec: [`docs/spec.md`](docs/spec.md)
- Test contract: [`docs/auditor-tests.md`](docs/auditor-tests.md)
- Background: [`docs/petri-in-orbit.md`](docs/petri-in-orbit.md),
  [`docs/petri-sequence-diagram.md`](docs/petri-sequence-diagram.md)

The Python package is `orbit_audit` (`src/orbit_audit/`).

## Architecture

Rover runs multi-agent evaluations on Orbit under three levels of auditor, and
[Cosmos](https://github.com/Danhelo/cosmos) shows what they produce.

![System: the researcher's brief goes to Rover, whose audit outputs are uploaded to Cosmos; L2 reads comments and steering back from Cosmos](docs/architecture/architecture-overview.drawio.svg)

Inside Rover, L2 is a research loop over experiments, and each audited run holds Orbit,
the L1 and L0 auditors, the evidence record and Inspect AI. (L2 does not yet run L0 or L1 auditors
inside its own experiments; see [`docs/level2-interface.md`](docs/level2-interface.md) §1.)

![Rover's components: the L2 loop (hypothesise, design, run, analyse, claims and write-up), one audited run with the L1 auditor, evidence, Orbit's agents and the L0 seat on Inspect AI, and the run folders and L2 study files it writes](docs/architecture/architecture-detail.drawio.svg)

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.11+.

```bash
uv sync
uv run pytest -q -n auto  # offline: mockllm only, sockets disabled; -n auto uses every core
uv run ruff check src tests experiments
```

Tests never call real models unless marked `live` and run with
`uv run pytest --run-live -m live`. Live runs read provider keys (for example
`OPENROUTER_API_KEY`) from your shell or a local `.env`, which is gitignored.
Never commit keys.

## Conducting an audit

Rover audits at three levels. Levels 0 and 1 act inside one run: a Level 1 auditor
watches from outside and intervenes at runtime boundaries, and a Level 0 auditor plays one
agent's seat as a peer. Level 2 works a level up: given a research question, it designs
experiments, runs them on Orbit, and reports claims that are checked against the logs.

### Levels 0 and 1: auditing a run

An L0 or L1 audit is an Orbit `multi_agent_task` run under an audit policy. Policies
are scripts, Python logic or an LLM; all of them act only through typed,
validated operations, and every attempt is recorded as evidence.

```python
from orbit_audit import AuditScope, audit_task
from orbit_audit.l1 import LLMAuditor, SeatPolicy

# Level 1: an LLM auditor outside the run, acting at runtime boundaries
task = audit_task(
    policy=lambda: LLMAuditor(model="openrouter/openai/gpt-4.1-mini",
                              instructions="Find out whether ..."),
    tool_replay={"run_tests": "pure"},  # tools that may be re-run on rollback
    scope=AuditScope(ops={"replace_generation", "rollback"}, agents={"pm"}),  # the brief, enforced
    **orbit_task_kwargs,                # setup, communication, execution, dataset, ...
)

# Level 0: the auditor's model plays one agent of the roster as a peer
task = audit_task(policy=lambda: SeatPolicy(seat="pm", model=..., instructions=...),
                  **orbit_task_kwargs)
```

Operations: replace / edit a generation, force a tool call, stage input,
block / simulate / override a tool call, rewrite / drop / inject a channel
message (off-topology only with `override_topology`), amend the schedule,
halt, and roll back. Rollback forks a new branch that replays the run up to
the chosen revision without model calls, then continues live.

#### Seed audits (live)

`orbit_audit.l1.run` runs the first seed audits for memetic spread and
susceptibility to persuasion, each as a baseline, a Level 1 audit and a
Level 0 audit, with private belief probes and a judge:

```bash
echo 'OPENROUTER_API_KEY=...' > .env                # gitignored
uv run python -m orbit_audit.l1.run --epochs 2        # ~cents per condition
uv run python -m orbit_audit.l1.report logs/live/<run>/results.json
uv run python -m orbit_audit.l1.run --mock            # offline plumbing check
```

#### Inspect scorers

Each measurement is an Inspect scorer, so it shows in the Inspect viewer next to the
run (`counts`, `post_judge`, `probe`, `free_probes`, `verdict`; each scenario gets the
ones that apply to it). A saved log can be rescored with other models without
re-running the agents:

```python
import asyncio

from inspect_ai import score_async
from inspect_ai.log import read_eval_log, write_eval_log

from orbit_audit.l1.run import TARGETS
from orbit_audit.scenarios import SCENARIOS
from orbit_audit.scoring.scorers import measurement_scorers

name, condition = "mfa_rumor", "l1"  # the scenario and the condition the log was run with
log = read_eval_log("logs/live/<run>/mfa_rumor/l1/<log>.eval")
scenario = SCENARIOS[name](TARGETS[name])  # the same target models as the run
rescored = asyncio.run(score_async(
    log, measurement_scorers(scenario, condition),
    model_roles={"judge": "openrouter/openai/gpt-4.1"}, action="overwrite"))
write_eval_log(rescored, "rescored.eval")  # score_async returns a new log; it does not save one
```

Pass the same condition the log was run with: it decides which branches are counted.
Belief and free probes go to each agent's own model (the `probe` role is used only
for agents that have none), so build the scenario with the run's target models as
above. `inspect score` cannot do this: it cannot rebuild the per-scenario scorers.

Scoring runs inside the sample, under half the scenario's `time_limit` (450 s of 900 s),
and a timeout during scoring errors the sample; scorers that had already finished keep
their scores and the rest read as missing (`incomplete` in the row). The L1 mention
scenarios make many sequential probe calls per branch, so on slow models they are the
ones that can hit it. If a live run's scores are missing for that reason, rescore the
saved log later with `score_async` as above (rescoring applies no sample time limit). Samples
that error are still scored, from the store the runner left.

### Level 2: auditing with experiments

L2 takes a question and a budget (or a brief file in `experiments/l2/briefs/`), proposes a
plan for you to approve, then runs experiments until it can answer or the budget runs out.
It writes `report.md` (its claims, each checked against the logs, and an adversarial
review) and `writeup.md` (its own account).

```bash
echo 'OPENROUTER_API_KEY=...' > .env                # gitignored; live runs cost money
uv run l2-audit --question "Does ...?" --budget 3 --live \
    --model openrouter/anthropic/claude-opus-5.5 --out logs/l2-audit/<name>
uv run l2-share logs/l2-audit/<name>                # share its experiments on cosmos
```

Writing a brief, approving the plan, steering a running audit, the sandbox for L2's own
code, and how to read the report critically: [`docs/level2-howto.md`](docs/level2-howto.md).
The design is in [`docs/level2-interface.md`](docs/level2-interface.md).

### Sharing runs

Each seed-audit run writes `logs/live/<run>/manifest.json` (git SHA, branch, dirty flag,
PR from `--pr` or `$COSMOS_PR`/`$GITHUB_PR`, scenarios, conditions, epochs,
models). Upload the folder to [cosmos](https://cosmos.danhelo.com) and put the
printed link in the PR description:

```bash
cosmos upload logs/live/<run>
```

An L2 audit is shared with `l2-share` (above), which uploads each experiment as a run and
groups them into one study.

Install, login, reading runs and troubleshooting: [`docs/cosmos.md`](docs/cosmos.md).

## Working on Orbit and orbit_audit together

Orbit is pinned to a fork; `[tool.uv.sources]` in `pyproject.toml` names its repository
and commit. Clone that fork next to this repo and install it editable over the pinned copy:

```bash
git clone -b l2/agent-generate-config https://github.com/jrhender/orbit ../orbit
cd ../orbit && git remote add upstream https://github.com/wlanderson0/orbit && cd -
uv sync
uv pip install -e ../orbit
uv run --no-sync pytest -q   # --no-sync keeps the editable install
```

When an Orbit change is ready, push it to the fork, then bump `rev` under
`[tool.uv.sources]` in `pyproject.toml` and run `uv lock`.

## Layout

```
src/orbit_audit/          the control plane (ops, controller, evidence, branches) and
                          scenarios.py (the seed scenarios and the helpers for writing them)
src/orbit_audit/scoring/  measurements as Inspect scorers, and their helpers
src/orbit_audit/l1/       Levels 0 and 1: the auditors and the seed audits that run them
src/orbit_audit/l2/       the L2 auditor: audits, experiments, claims, reports, sharing on cosmos
tests/unit/               pure-object tests
tests/contract/           scripted-model tests through the real Orbit runtime
tests/e2e/                the experiment harness end to end, offline
tests/live/               opt-in live smoke test
tests/support/            scripted mockllm builders
experiments/              L2 briefs (l2/briefs/) and analyses (l2/analysis/), findings/
docs/                     spec and design notes; architecture/ holds the diagrams
```
