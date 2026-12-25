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

RESULTS

## 4. A second improvement, in the code

With v1, 5 of the first 11 backlog calls were invalid on the first attempt; in 4 of them the model wrapped its answer in the
schema's own structure. Groq's strict decoding (`strict=True` in `app/llm.py`) forces the schema. In the first full run after this
change, 13 of 13 outputs were valid on the first attempt. This change is active for both prompt versions, so it does not
affect the comparison above.
