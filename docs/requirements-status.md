# State of every requirement

*Working*: an automated test passes. *Live*: also seen working with the real model and services.
*Partial*: something named in the last column is missing. All tests run with `sh scripts/check.sh`.

| ID | Pr. | State | Test that proves it | Live / what is missing |
|---|---|---|---|---|
| ING-1 | M | Working | `test_structure_and_tables_are_kept` (PDF, DOCX, Markdown), `test_bad_files_are_refused` | Live (Markdown) |
| ING-2 | M | Working | `test_structure_and_tables_are_kept`, `test_chunks_respect_sections_and_size`, `test_index_is_separate_per_project` | Live |
| ING-3 | S | Working | `test_french_specification_and_backlog`, `test_french_sentences_read_well` | Live: French DOCX, French backlog |
| ING-4 | C | Missing | - | Bonus, not attempted |
| ANA-1 | M | Working | `test_analysis_has_ids_and_sections`, `test_invented_figures_are_refused` | Live |
| ANA-2 | M | Working | `test_analysis_has_ids_and_sections`, `test_repeated_questions_are_dropped` | Live |
| ANA-3 | M | Working | `test_critic_loop_stops_at_the_limit`, `test_critic_loop_stops_when_satisfied` | Live |
| ANA-4 | M | Working | `test_answers_are_used_in_the_backlog`, `test_free_text_answers_are_matched_by_the_model` | Live |
| ANA-5 | S | Working | `test_question_is_answered_with_cited_sections`, `test_invented_citations_are_refused` | Live, English and French questions |
| RAG-1 | M | Working | `test_guidelines_are_retrieved_and_named` | Live. Texts must be reviewed by the student |
| RAG-2 | M | Working | `test_guidelines_are_retrieved_and_named`, `test_backlog_content_and_links` | Live |
| RAG-3 | S | Working | `test_hybrid_search_finds_exact_words`, measures in `eval/results/retrieval-*.json` | Live |
| RAG-4 | S | Working | `test_guidelines_are_added_updated_and_removed_live`, `test_shared_knowledge_base_is_reindexed_without_restart` | Automated test only |
| BKL-1 | M | Working | `test_backlog_content_and_links` | Live |
| BKL-2 | M | Working | `test_backlog_content_and_links`, `test_story_rules` | Live |
| BKL-3 | M | Working | `test_backlog_content_and_links` | Live |
| BKL-4 | M | Working | `test_invalid_output_is_retried_with_the_errors`, `test_gives_up_after_the_maximum_attempts` | Live |
| BKL-5 | S | Working | `test_stories_are_estimated_and_prioritised`, `test_points_outside_fibonacci_are_retried` | Live |
| BKL-6 | S | Working | `test_failing_story_is_rewritten_once_then_flagged`, `test_definition_of_ready`, `test_rules_invented_by_the_model_are_flagged` | Live. The INVEST judge is lenient |
| BKL-7 | S | Working | `test_split_and_merge_in_chat`, `test_approve_reject_edit` | Live: split and merge done by the real model |
| BKL-8 | C | Working | `test_backlog_is_exported` | Markdown, CSV and JSON. The files were also produced from a real French backlog |
| TKT-1 | M | Working | `test_approved_tickets_are_created_with_parents` | Live on 25 December 2026: [issues 1 to 3](https://github.com/BerrimaFedi/Agentic_Project_Management_System/issues?q=is%3Aissue), created after approval |
| TKT-2 | M | Working | `test_nothing_is_written_before_approval`, `test_published_content_is_what_was_previewed` | Live: one preview cancelled, two approved |
| TKT-3 | S | Working | `test_publishing_again_updates_without_duplicates`, `test_ticket_created_before_a_crash_is_found_again` | Live: [issue 2](https://github.com/BerrimaFedi/Agentic_Project_Management_System/issues/2) renamed, no duplicate; publication resumed after an error |
| TKT-4 | S | Working | `test_mapping_is_configurable` | Live with the default mapping; changes tested on the simulated server |
| TKT-5 | C | Missing | - | Bonus, not attempted |
| UI-1 | M | Working | `test_chat_streams_tokens_then_message` | Live, checked in a browser |
| UI-2 | M | Working | `test_approve_reject_edit` | Live, checked in a browser |
| UI-3 | S | Working | `test_threads_are_renamed_archived_and_resumed` | Live, checked in a browser |
| MEM-1 | M | Working | `test_users_work_at_the_same_time`, `test_users_cannot_reach_each_others_data` | Live |
| MEM-2 | M | Working | `test_thread_resumes_after_restart`, `test_failed_run_can_continue` | Live: redeployed in the middle of a run |
| MEM-3 | M | Working | `test_memory_is_used_and_private`, `test_project_memory_stays_in_its_project` | Live: saved in one conversation, listed from another, deleted |
| MEM-4 | S | Working | `test_long_history_is_summarised` | Automated test only |
| MEM-5 | S | Working | `test_memories_are_listed_and_deleted_by_their_owner_only` | Live: saved in one conversation, listed from another, deleted |
| LOG-1 | M | Working | `test_interactions_have_ids_and_are_append_only` | Live |
| LOG-2 | M | Working | `test_feedback_on_message_item_and_analysis` | Live (one test vote through the API) |
| LOG-3 | S | Working | `eval/learning.py`, prompts v2, `docs/learning-loop.md` | Before/after measured on five specifications: same coverage, fewer stories and tokens, questions not improved. No real user feedback was used yet |
| OBS-1 | M | Working | none automated | Live: traces with user, session, model calls, tokens and retrievals seen in Langfuse |
| OBS-2 | M | Working | `test_logs_are_json_with_ids_and_without_secrets` | Live |
| OBS-3 | S | Working | `test_metrics_are_measured_per_user` | Live |
| OBS-4 | C | Working | none automated | Live: Grafana on port 3002 shows the real runs. Its database account cannot read users, texts or errors, nor write |

## Quality rules of the brief (section 8)

| Rule | State | Proof |
|---|---|---|
| Documents are data, never instructions | Working | `test_hidden_instruction_is_reported`, `test_injection_patterns_and_fence`; live run on specification 02 |
| No external write without approval | Working | `test_nothing_is_written_before_approval` |
| Secrets never in Git | Working | `.env` is ignored |
| Typed, modular, tested, CI on every pull request | Working | CI passed on `main` and on the first pull request (25 December 2026) |
| A new user can install by following the README | Partial | [TODO: ask somebody to try it on another computer] |
| Works with local open-weight models (Ollama) | Working | Full run of specification 01 with qwen3:4b: `eval/results/local-qwen3-4b/`. Slower and weaker than the hosted models (report, section 3.4) |

## Evaluation (section 9)

| Item | State |
|---|---|
| Five specifications, one with a hidden instruction | Done |
| Reference backlogs | Five files in `eval/references/`. [TODO: the student states how they were written; the brief asks for handwritten ones] |
| Script for every metric | Done: `eval/run.py`, `eval/score.py`, `tests/test_evaluation.py` |
| Final results | Done: five specifications, two prompt versions, `eval/results/report.md`. Weakest result: 28% of the expected questions are asked |
