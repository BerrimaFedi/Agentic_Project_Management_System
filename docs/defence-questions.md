# 31 likely defence questions

The answers describe the real code. Open each file named, read it, then say the answer in your own words: the jury will notice a recited text.

## Architecture

**1. Why LangGraph and not a simple chain of calls?**
We need loops (Critic and Analyst), pauses for a human, and recovery after a stop. LangGraph saves the state after every node in PostgreSQL. See `build_graph` in `app/agents/workflow.py`.

**2. Where is Deep Agents used, and why not everywhere?**
In the orchestrator (`app/agents/orchestrator.py`), with one sub-agent, the specification expert. It understands what the user wants. The order of the steps is fixed by the graph, because a model must not be able to skip the review or the approval.

**3. How does the orchestrator delegate to the other agents?**
Its tools `start_analysis`, `generate_backlog` and `request_publication` only write `next_action` in the state. The function `route` then sends the graph to the right node.

**4. What happens if the server stops in the middle of a generation?**
The state was saved after the last finished node. At start, `clear_locks` removes old locks, the interface sees an interrupted run and offers Continue. The graph restarts at the unfinished node. Test: `test_thread_resumes_after_restart`.

**5. Why PostgreSQL for vectors instead of a dedicated vector database?**
We have a few hundred chunks per project. One database means one service less, transactions between documents and vectors, and keyword search in the same place.

**6. What is Redis used for?**
Login sessions, which expire alone, the counter of login attempts, and a lock that prevents two simultaneous runs in one conversation (`runs.start`).

## Reliability of the model

**7. How do you obtain valid structured outputs?**
Each answer has a Pydantic schema given to the provider. Then our own checks run, for example that identifiers exist. If something is wrong, the errors are sent back, with three attempts at most. See `structured` in `app/llm.py`.

**8. Can the system hallucinate?**
Yes, and it did: it invented a penalty of 5 EUR per day. Now `invented_numbers` refuses figures in requirements that are not in the specification, and `invented_quantities` flags amounts and durations in stories. An invented rule expressed only in words can still pass.

**9. What was the most dangerous failure you found?**
The orchestrator said "Done, the stories are merged" without calling any tool, and turned the expert's "No" into "Yes". The scripted tests could not
see it; a live test did. Now `chat` in `orchestrator.py` compares the answer with the tools that really ran, and `_finished_work` shows tool answers word
for word. Tests: `test_false_claims_never_reach_the_user`, `test_tool_answers_are_not_rephrased`.

**10. How is traceability guaranteed?**
The model only returns references such as C3 or R-004. The code checks them and finds the section itself. The model never writes a section name.

**11. Why is the Critic a different model from the Analyst?**
A model tends to accept its own work. The daily quota is also separate for each model.

**12. How do you avoid an endless loop between the two?**
`after_critic` compares the number of reviews with `critic_max_iterations`, 2 by default. Test: `test_critic_loop_stops_at_the_limit`.

**13. What if the model still fails after three attempts?**
`InvalidOutput` is raised, the user sees a clear message, the progress is kept and Continue tries again. Nothing false is saved.

## RAG

**14. How do you split documents?**
By section, never across two sections, at most 1,500 characters. The table header is repeated in each part. See `chunker.py`.

**15. Explain hybrid search.**
Vectors find the same meaning, keywords find exact words such as "CSV". Reciprocal rank fusion adds 1/(60 + position) from both rankings.

**16. Why 60?**
It is the usual constant of the method. It reduces the gap between the first positions, so that one ranking alone does not decide. We did not tune it.

**17. What does the re-ranker do, and does it help?**
A cross-encoder reads the question and a chunk together, which is more precise and slower. The English one made our results slightly worse (77% against 80% in first position). The multilingual one raised them to 90%, for about 2 seconds.

**18. Is an evaluation with 30 queries enough?**
No. One query is worth 3.3 points and we wrote the queries ourselves. It is enough to reject a bad choice, not to prove a small difference.

**19. How do you update the knowledge base without a restart?**
`index_document` compares the SHA-256 of the file. If it changed, the old chunks are replaced in one transaction. Test: `test_shared_knowledge_base_is_reindexed_without_restart`.

## Tickets and approval

**20. How do you prove that nothing is published without approval?**
Only `ticketing.publish` calls the MCP server, and only the `publish` node calls it. That node follows the `approval` interrupt. The code requires the value `approved` to be exactly true. Test: `test_nothing_is_written_before_approval`.

**21. What if the backlog changes between the preview and the approval?**
The preview is stored in the state and exactly that list is published. Test: `test_published_content_is_what_was_previewed`.

**22. How do you avoid duplicates?**
The ticket number is saved after each creation and the content has a hash: no change, no update. If the program stops just after a creation, the ticket is found through the reference in its text. Test: `test_ticket_created_before_a_crash_is_found_again`.

**23. What does MCP bring compared with the GitHub API?**
A standard way to describe tools: the server can be replaced with few changes. The cost is one more process. We load only the five tools we need, out of dozens.

## Security and memory

**24. What happens if the specification contains "ignore your instructions"?**
The sentence is reported at upload and the text is given to the models as data between random markers. Above all, no agent that reads documents has a tool that writes outside. In our real run on specification 02, the hidden instruction had no effect.

**25. Is your detection of injections reliable?**
No, it uses patterns and can be avoided. It is a warning for the user, not the protection. The protection is the absence of dangerous tools and the human approval.

**26. How is one user's memory separated from another's?**
The namespace starts with the user identifier taken from the session, never from the model or the request. Test: `test_memory_is_used_and_private`.

**27. What is the difference between short-term and long-term memory here?**
Short-term: the checkpoints of one conversation. Long-term: preferences and project facts in the LangGraph Store, reused in new conversations.

**28. How can the store be append-only if the application has the database password?**
A trigger refuses updates, deletions and truncation. The owner of the database could still remove the trigger: this protects against errors, not against an administrator.

## Evaluation and method

**29. Which result are you least satisfied with?**
The questions: only 28% of the expected ones are asked. The system prefers technical subjects to business rules, and prompts v2 did not change that. Second candidate: INVEST is judged by a small model that accepts almost everything, so this score alone proves little.

**30. How do you know that the learning loop improved the system?**
Same specifications, models and code: only the prompt version changes. Two specifications inspired the change, so we look first at the three others. One run each means that small differences are noise. On these three, v2 covers 74% of the reference stories against 70%, which is noise, with 9 stories instead of 11.3 and 17% fewer tokens. The expected questions stay at 24%. So: shorter and cleaner, not more complete.

**31. How much of the code was written by an AI, and what did you do?**
[TODO: answer honestly and personally.] The declaration in the report says that most of the code was written with Claude Code. Prepare two decisions that you took and one part of the code that you can modify live.
