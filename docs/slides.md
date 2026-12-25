# Defence slides: outline

20 minutes of presentation and live demo, then 10 minutes of questions. 12 slides, about 11 minutes of talk and 9 of demo.

| # | Slide | Time | On the slide | What to say |
|---|---|---|---|---|
| 1 | Title | 0:20 | Title, name [TODO], supervisor [TODO], date [TODO] | Who you are |
| 2 | The problem | 0:50 | "Specification to backlog: slow, and gaps are found too late" + one contradictory sentence from specification 02: "Passes are not refundable. A visitor may cancel within 14 days and is refunded." | Ask the audience what they would develop |
| 3 | The answer | 0:40 | Upload, analyse, ask, generate, approve, publish | One sentence per step |
| 4 | Three principles | 1:00 | The model proposes, the code verifies. Nothing leaves without a human. Everything is recorded | They answer most of the questions that follow |
| 5 | Architecture | 1:30 | First diagram of `architecture.md` | Follow one request through the services |
| 6 | The graph | 1:30 | Second diagram | Show the two loops and the two interrupts |
| 7 | **Live demo** | 9:00 | Only the word "Demo" | See below |
| 8 | Reliable outputs | 1:00 | "The Analyst invented a 5 EUR penalty" then the check that refuses it | A real failure and its correction |
| 9 | Retrieval | 0:50 | Table of the five searches | The first re-ranker made results worse; measuring showed it |
| 10 | Evaluation | 1:20 | Expected questions asked 28%, reference stories covered 75%, valid outputs 96% then 100% after retries, invented figures 0% | Begin with the weakest result |
| 11 | Learning loop | 0:50 | Evidence, change, before/after on 03-05: coverage 70% to 74%, questions 24% to 24%, tokens -17% | What improved, what did not |
| 12 | Limits and next steps | 0:40 | Lenient judge, small evaluation set, one developer, free quota | Finish with what you learned [TODO] |

## Demo plan

A full run takes 4 to 6 minutes with the free quota: **do not generate a backlog from zero in front of the jury.**

Prepare the day before: one project "ready to analyse", one with its backlog generated, one already published to the test repository.

1. (1:30) Upload specification 02. Show the warning about the hidden instruction. Start the analysis and let it run.
2. (1:30) Second project: show the questions and one answer in the chat.
3. (2:00) Backlog: open a story, its criteria, its source section, its quality flags. Write "split story 4" in the chat.
4. (2:00) Approve two items, ask for the publication, read the preview, approve. Open GitHub.
5. (1:00) Edit a title and publish again: the ticket is updated, there is no duplicate.
6. (1:00) Langfuse: open the trace of the analysis started in step 1.

**Plan B:** the demo video, open in another tab. Check the quota one hour before (`docker compose logs app | grep rate_limited`).
