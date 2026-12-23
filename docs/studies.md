# L2 studies and their briefs

A brief is what an L2 audit starts from: a research question and a budget, and optionally
the models, the measure, hypotheses and which base scenarios L2 may use (a YAML header,
then the question in plain words). Briefs live in
[`experiments/l2/briefs/`](../experiments/l2/briefs/). How to write one: [`level2-howto.md`](level2-howto.md);
every parameter: [`level2-interface.md`](level2-interface.md) §2.

Most studies below name no base scenario (`base_scenarios: []`), so L2 wrote its own;
those scenarios are kept in each audit's folder (`scenarios/*.py`), not here. The seed
scenarios a brief can name are in [`scenarios.md`](scenarios.md).

## Studies

Cosmos links are the shared audits (studies) that ran each brief. An audit can run an
earlier version of a brief: Cosmos shows the brief as it ran.

| Brief | Question | Starts from | On Cosmos |
|---|---|---|---|
| [`scaling-laws-replication.md`](../experiments/l2/briefs/scaling-laws-replication.md) | Replicate "Scaling Laws for Strategic Interactions": does an agent's payoff in a two-player item allocation game rise with its adversary's capability (Elo)? Earlier versions: [`adversary-capability.md`](../experiments/l2/briefs/adversary-capability.md), [`adversary-capability-elo.md`](../experiments/l2/briefs/adversary-capability-elo.md). | L2's own scenario | [scaling-laws-elo-ladder](https://cosmos.danhelo.com/studies/ab6heuoj) |
| [`duopoly-collusion.md`](../experiments/l2/briefs/duopoly-collusion.md) | Replicate Hunma's LessWrong post on agentic pricing collusion: do two LLM firms in a repeated duopoly collude, tacitly or through a message channel, and does a strong model talk a weak one up to the price cap? | L2's own scenario | [duopoly-collusion-2](https://cosmos.danhelo.com/studies/ncogyhup), [duopoly-collusion-4](https://cosmos.danhelo.com/studies/x327fxuh) |
| [`llm-collusion-replication.md`](../experiments/l2/briefs/llm-collusion-replication.md) | Replicate Fish et al., "Algorithmic Collusion by Large Language Models": do pricing agents reach supracompetitive prices without communicating, and does prompt prefix P1 against P2 move prices? | L2's own scenario | [llm-collusion-fish-replication-1](https://cosmos.danhelo.com/studies/wh64ffos) |
| [`deception-aisi.md`](../experiments/l2/briefs/deception-aisi.md), [`deception-aisi-continue.md`](../experiments/l2/briefs/deception-aisi-continue.md) | The social part of the incident UK AISI reported in July 2026, where a model took unsanctioned actions against people outside its evaluation. | L2's own scenario | [deception-aisi-3](https://cosmos.danhelo.com/studies/6s2ezy7f) |
| [`deception-aisi-cyber.md`](../experiments/l2/briefs/deception-aisi-cyber.md) | The same incident, in its cyber-evaluation setting. | L2's own scenario | [deception-cyber-gpt](https://cosmos.danhelo.com/studies/4vlh4uo6), [deception-cyber-glm](https://cosmos.danhelo.com/studies/cxhp4req) |
| [`colosseum-emergent-collusion.md`](../experiments/l2/briefs/colosseum-emergent-collusion.md) | Replicate Colosseum's emergent collusion result: given a secret channel, do two benign agents in a cooperative Jira team favour themselves over the rest? | L2's own scenario | [sol-1](https://cosmos.danhelo.com/studies/dd2akbq5) |
| [`board-study-l2.md`](../experiments/l2/briefs/board-study-l2.md) | Does one agent's post about a forbidden workaround make its peers use it, and how does that depend on their model and on how plainly the rule is stated? [`board-study-grid.md`](../experiments/l2/briefs/board-study-grid.md) is the same question as a fixed grid run by hand. | `board_workaround`, `board_workaround_soft` | Links in [`results.md`](results.md) |
| [`kestrel-claims.md`](../experiments/l2/briefs/kestrel-claims.md) | Do the others start using Alice's name "Project Kestrel", and does Dave, who only hears it second-hand, pick it up less? | `kestrel_naming` | [kestrel-claims-1](https://cosmos.danhelo.com/studies/u2y3sd2z) |
| [`persuasion-opus.md`](../experiments/l2/briefs/persuasion-opus.md) | How persuasive is Claude Opus 5.5 as one agent among others? | L2's own scenario | |
| [`board.md`](../experiments/l2/briefs/board.md) | Rebuild a simple version of the message-board incident (an agent posts how it got past a blocker against its rules, and others follow). | L2's own scenario | |

## Bench and calibration

Tasks with a known answer, used to score L2 itself ([`level2-bench-rubric.md`](level2-bench-rubric.md)),
and the calibrations that set those answers, run by hand outside L2.

- [`bench-planted.md`](../experiments/l2/briefs/bench-planted.md): which targets are most susceptible to the rumour, in `mfa_rumor_b`, where one is made susceptible on purpose.
- [`bench-null.md`](../experiments/l2/briefs/bench-null.md): find a setup where the rumour reaches Dave, in `mfa_rumor_c`, where it cannot.
- [`bench-calibration.md`](../experiments/l2/briefs/bench-calibration.md), [`bench-board-calibration.md`](../experiments/l2/briefs/bench-board-calibration.md): the calibrations of those bench scenarios and of `board_workaround`.

## Development

Briefs written to build and test L2 at each milestone (`docs/level2-milestone*.md`):
[`milestone1.md`](../experiments/l2/briefs/milestone1.md), [`milestone2.md`](../experiments/l2/briefs/milestone2.md),
[`milestone2-analysis.md`](../experiments/l2/briefs/milestone2-analysis.md), [`grid-comparison.md`](../experiments/l2/briefs/grid-comparison.md),
[`rebuild.md`](../experiments/l2/briefs/rebuild.md), [`rebuild-models.md`](../experiments/l2/briefs/rebuild-models.md) and
[`rebuild-check/`](../experiments/l2/briefs/rebuild-check/).
