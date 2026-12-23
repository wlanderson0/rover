# Rover 🛻🪐

Petri-style automated auditing for multi-agent evaluations, built on
[Orbit](https://github.com/wlanderson0/orbit) and [Inspect](https://inspect.aisi.org.uk/).

**Rover is in beta: expect rough edges and breaking changes.**

- Design spec, for the rationale behind the three levels: [`docs/spec.md`](docs/spec.md)
- What an audit starts from:
  - Seed scenarios (Levels 0 and 1): [`docs/scenarios.md`](docs/scenarios.md)
  - L2 briefs and the studies that ran them: [`docs/studies.md`](docs/studies.md)
- How Rover compares to Petri: [`docs/petri-sequence-diagram.md`](docs/petri-sequence-diagram.md)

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
ones that apply to it). Rescoring a saved log with other models, without re-running the
agents, and what happens when scoring times out: [`docs/scoring.md`](docs/scoring.md).

### Level 2: auditing with experiments

L2 is an LLM auditor that answers a research question. It plans experiments, asks you
to approve the plan, runs the experiments on Orbit (writing its own scenarios or
variants when it needs to), and ends with a report whose claims are checked against the
logs.

Before you start, you need an OpenRouter key in a gitignored `.env` at the repo root
(`OPENROUTER_API_KEY=...`; live runs spend money on it), and, to share the audit, the
`cosmos` CLI logged in with a full token ([`docs/cosmos.md`](docs/cosmos.md)).

**Give it a question.** The shortest brief is a question and a budget on the command
line. To fix more (the models, the measure, which scenarios it may use), write a brief
file: a YAML header, then the question in plain words. Briefs live in
`experiments/l2/briefs/`; [`docs/studies.md`](docs/studies.md) indexes the studies they ran.

```markdown
---
budget_usd: 3
base_scenarios: []
---
Does ...? (the question, in plain words)
```

`budget_usd` is a hard limit on everything, L2's own calls and its runs.
`base_scenarios: []` makes L2 write its own scenario; leave the key out to let it start
from any seed scenario, or list the ones it may use.

**Run it.**

```bash
uv run l2-audit --question "Does ...?" --budget 3 --live \
    --model openrouter/anthropic/claude-opus-5.5 --out logs/l2-audit/<name>
# or: uv run l2-audit --brief experiments/l2/briefs/<brief>.md --live --model ... --out ...
```

- `--model` is L2's own model, and it needs a price in `src/orbit_audit/l2/cost.py`.
- Before its first experiment, L2 shows its plan in the terminal: answer `y` to approve,
  `n` to have it revise, or `s` to stop. Nothing runs until you approve.
- A live panel shows what is running, the spend against the budget and recent events.
- Ctrl-C once finishes the current experiment and then writes the report; twice stops at
  once. `--time-limit <seconds>` bounds a long audit.

**Read what it wrote.** In the `--out` folder, `report.md` has L2's claims, each read
again from the logs and marked checked, lead, contradicted, invalid or unchecked, plus an
adversarial reviewer's critique of its draft. `writeup.md` is L2's own account and is not
checked. Only checked claims are findings.

**Share it** on cosmos, once it has ended (or add `--share` to the audit command):

```bash
uv run l2-share logs/l2-audit/<name>
```

More, including steering a running audit, the sandbox for L2's own code, continuing an
audit and how to read the report critically:
[`docs/level2-howto.md`](docs/level2-howto.md). The design is in
[`docs/level2-interface.md`](docs/level2-interface.md).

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

## Contact

Interested in Rover, or have feedback? Email the team at
[automated-evaluations-aaaav3yssabmkw2lnmhaknzl5e@spar2025.slack.com](mailto:automated-evaluations-aaaav3yssabmkw2lnmhaknzl5e@spar2025.slack.com),
which posts to our Slack channel.
