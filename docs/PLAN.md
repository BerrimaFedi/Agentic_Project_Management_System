# Plan

Source of truth: [brief.md](brief.md). M = mandatory, S = recommended, C = bonus.
A phase starts only when every test of the previous phase passes.

## Phase A - Mandatory

| Step | Requirements | What is built | Proven by |
|---|---|---|---|
| A1 Foundation | MEM-1, MEM-2, OBS-1, OBS-2, LOG-1, UI-1 (chat) | Login, Redis sessions, threads, Postgres checkpointer, Langfuse, JSON logs, append-only store | `test_auth`, `test_threads`, `test_logging`, `test_interactions` |
| A2 Ingestion and RAG | ING-1, ING-2, RAG-1, RAG-2, UI-1 (upload) | PDF/DOCX/Markdown parser, section chunks, pgvector index, Scrum guidelines | `test_ingestion`, `test_rag` |
| A3 Analysis | ANA-1, ANA-2, ANA-3, ANA-4 | Analyst, Critic loop, clarification interrupt | `test_analysis` |
| A4 Backlog | BKL-1, BKL-2, BKL-3, BKL-4, UI-2 | Epic plan, stories per epic, validation with retry, tree view | `test_backlog` |
| A5 Tickets | TKT-1, TKT-2 | GitHub MCP server, preview, approval interrupt | `test_publish` + one real publication |
| A6 Memory and feedback | MEM-3, LOG-2 | LangGraph Store namespaces, thumbs and comment | `test_memory`, `test_feedback` |
| A7 Quality | Section 8 | CI, README, `.env.example`, end-to-end test | CI, `test_e2e` |

## Phase B - Recommended (in this order)

BKL-5 estimates, BKL-6 quality gate, BKL-7 edits in chat, TKT-3 update without duplicates,
TKT-4 field mapping, UI-3 thread list, ANA-5 questions with citations, RAG-3 hybrid search and
re-ranking, RAG-4 re-index live, ING-3 French/English, OBS-3 metrics, MEM-4 summarised history,
MEM-5 view and delete memories, LOG-3 learning loop.

## Phase C - Evaluation (section 9)

Five specifications (one with a hidden instruction), empty reference templates written by hand by
the student, one script for every metric, then a before/after comparison.

## Phase D - Documents (section 12)

Architecture diagram, report draft, video script, slide outline, 30 defence questions.

## Phase E - Bonus

BKL-8 export, then OBS-4 dashboard. Not planned: ING-4, TKT-5.

## Design decisions

| Decision | Reason |
|---|---|
| One explicit LangGraph graph per thread; Deep Agents is the chat orchestrator node | Approval and the critic loop must be guaranteed by code, not by a model's choice |
| Only the publish node holds the MCP write tools | An injected instruction cannot reach GitHub |
| The model returns references (`C3`, `R-004`, `G2`); code checks them | Traceability cannot be invented |
| Groq models split by role, with pacing | The free tier measured on 2026-12-24 allows 8,000 tokens/min and 100 requests/day per model |
| Embeddings run locally (fastembed, multilingual, Apache-2.0) | No key, no cost, French and English |
| pdfplumber instead of PyMuPDF | MIT instead of AGPL |
| FastAPI instead of LangServe | The brief allows either; SSE and interrupts need custom endpoints |
| langchain-community is not used | No component needs it |
