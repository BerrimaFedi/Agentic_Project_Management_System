# Learning loop: prompts v1 to v2 (LOG-3)

## 1. Evidence

Collected with `sh scripts/live.sh -m eval.learning`, which reads the saved interactions, invalid outputs and quality
flags, and by reading the first two backlogs generated with prompts v1 (specifications 01 and 02).
**No user feedback had been given yet**: this first loop uses saved outputs and automatic checks only.
[TODO: after using the system yourself, give thumbs up or down with comments, run the command again and plan a v3.]

| What was seen with v1 | Example |
|---|---|
| Stories written for the machine, not for a user | 01-S5 "As a System...", 01-S7 "As a System..." |
| Stories about the project itself, not the product | 01-S12 "Track project spending against the 6,000 EUR budget", 01-S13 "Provide a project timeline to ensure 3-month delivery" |
| A refusal written as a story | 02-S14 "I want to attempt to cancel a used or expired pass so that the system enforces the no-refund policy" |
| A quality level written as a user story | 02-S3 "process up to 500 orders per minute" |
| Rules nobody asked for | 02-S8 a daily limit on ticket re-issue, 02-S4 "within 1 second" |

## 2. Change

`app/prompts/v2/epics.md` and `app/prompts/v2/stories.md` changed. Every other prompt falls back to v1, except `expert.md`,
which answers questions in the chat and plays no part in the comparison below.

- The persona must be one of the personas of the profile. Automatic actions are told from the side of who benefits.
- Budget, deadline and suppliers are not product work. Speed, load and security go to enablers.
- A refusal is a negative criterion of the main story.
- No rule, delay or limit that the client did not give.

The examples inside the new prompts come from other domains, not from the evaluation specifications.
See the exact difference with `git diff --no-index app/prompts/v1/stories.md app/prompts/v2/stories.md`.

## 3. Measure

Same specifications, same models, same code, questions always skipped. Only `PROMPT_VERSION` changes.
Specifications 01 and 02 inspired the change, so an improvement there is expected. The fair test is on 03, 04 and 05.
"Same code" has one exception: small corrections were made between the runs of the two days (see section 5.5 of the report).

### Final result

| Average | v1, all five | v2, all five | v1, only 03-05 | v2, only 03-05 |
|---|---|---|---|---|
| Reference stories covered | 76% | 75% | 70% | 74% |
| Expected questions asked | 28% | 28% | 24% | 24% |
| Valid outputs, first attempt | 91% | 96% | 88% | 97% |
| Stories without any quality flag | 98% | 100% | 98% | 100% |
| Stories with an invented figure | 2% | 0% | 2% | 0% |
| Stories per specification | 12.6 | 9.6 | 11.3 | 9.0 |
| Tokens per specification | 34,597 | 29,375 | 32,814 | 27,214 |

**Improved:** fewer stories that no client asked for, and 15% fewer tokens (17% on 03-05), for the same coverage. On 04, v1 wrote two login stories (S7, S8), a speed story
(S13) and an availability story (S17); v2 wrote none of these.
**Not improved:** the questions, which v2 did not touch. **Worse on one point:** on 04, v2 has no story for a customer who reports a fault, and it
invented a need (S11, customers ordering spare parts).
**Decision:** v2 stays the default, for its shorter and cleaner backlogs. A v3 should work on the questions: more business rules, fewer technical subjects.

### The pilot, on the two specifications that inspired the change

Pilot of 25 December 2026, one run per version on specifications 01 and 02 (averages):

| Measure | v1 | v2 |
|---|---|---|
| Stories written for a real user role | 97% | 100% |
| Stories with an invented figure | 3% | 0% |
| Stories without any quality flag | 97% | 100% |
| Functional requirements covered by a story | 100% | 100% |
| Stories passing INVEST (judged by the Critic) | 100% | 100% |
| Valid outputs at the first attempt | 97% | 95% |
| Stories per specification | 14.5 | 10.5 |
| Tokens per specification | 37,273 | 32,616 |

One story out of 29 explains each of the first three differences, so the figures alone prove little. Reading the 50 stories shows more:

| Problem | v1 | v2 |
|---|---|---|
| Story "As a System" | 1 | 0 |
| Story about the project's own budget or hosting | 2 | 0 |
| Refusal or quality level written as a story | 2 | 0 |
| Same story written twice | 2 | 0 |
| Limit written as its own story (01-S5, 02-S2) | 1 | 2, **not improved** |

This reading was done by the assistant that wrote the prompts. [TODO: read the stories in `eval/results/` yourself, *after* writing your references, and
correct these counts.]
Elapsed times are not compared, because other tests used the same quota during the v2 runs.

## 4. A second improvement, in the code

With v1, 5 of the first 11 backlog calls were invalid on the first attempt; in 4 of them the model wrapped its answer in the
schema's own structure. Groq's strict decoding (`strict=True` in `app/llm.py`) forces the schema. In the first full run after this
change, 13 of 13 outputs were valid on the first attempt. This change is active for both prompt versions, so it does not
affect the comparison above.
