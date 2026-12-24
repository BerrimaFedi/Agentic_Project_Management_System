PROJECT BRIEF

Agentic Project Management System

From a client specification to a Scrum product backlog and tickets

| Item | Details |
|---|---|
| Team size | 4–5 students |
| Duration | 6 weeks (six one-week sprints) |
| Milestones | Inception review (end of week 1), mid-term demo (end of week 3), final defence (end of week 6) |
| Priorities | M = Mandatory (needed to pass) · S = Recommended (needed for a high grade) · C = Bonus |

## 1. Overview

Turning a client’s requirements specification (cahier des charges) into a product backlog is slow, manual work, and missing or unclear requirements are often found too late.

The goal of this project is to build an agentic AI system that reads a client specification, analyses it, asks the user about unclear points, and produces a Scrum product backlog. The backlog is then published as structured tickets in Jira (or GitHub Issues) through MCP, after a human has approved it. The system supports several users, keeps memory per user and per thread, is fully observable, and saves every interaction so that it can be improved over time.

## 2. Learning Objectives

- Design a multi-step agentic workflow with LangGraph and Deep Agents.

- Build a RAG pipeline and ground the outputs on retrieved documents.

- Produce reliable structured outputs validated by Pydantic schemas.

- Connect an agent to an external tool through MCP, with human approval.

- Implement multi-user memory, observability and a learning loop.

- Apply Scrum as the working method of the team.

## 3. Technical Stack

The project must use the open-source LangChain ecosystem. Other open-source tools may be added if their choice is justified in the report.

| Component | Use in the project |
|---|---|
| LangChain (incl. langchain-community, langchain-mcp-adapters) | Models, tools, retrievers, structured output, MCP tools as LangChain tools |
| LangGraph | Agent graph, state, checkpointing (short-term memory), Store (long-term memory), interrupts for human approval |
| Deep Agents (deepagents) | Planning, sub-agents and skills for long multi-step tasks |
| LangServe (or FastAPI) | REST and streaming endpoints for the agents |
| Langfuse (self-hosted) | Tracing, sessions, prompt versions, datasets, evaluations, feedback scores |
| LangSmith | Optional, for debugging during development only |
| PostgreSQL + pgvector, Redis | Checkpoints, long-term memory, interaction log, vector search, sessions |
| Docker Compose | The whole system must start with a single docker compose up |

- Models: the system must work with open-weight models run locally (for example with Ollama). A hosted model may also be used if the team has access to one. Token usage must be measured and model choices justified.

- Language: Python 3.11+, with pinned package versions.

- Data: only public, invented or anonymised data. No personal data and no confidential documents.

## 4. Functional Requirements

### 4.1 Specification Ingestion

| ID | Requirement | Priority |
|---|---|---|
| ING-1 | Upload a specification as PDF, DOCX or Markdown. | M |
| ING-2 | Parse it keeping its structure (headings, numbered sections, tables), split it into chunks by section and index them per project. | M |
| ING-3 | Specifications may be written in French or English; the backlog language is configurable (English by default). | S |
| ING-4 | Import a specification from Confluence or another source through MCP. | C |

### 4.2 Analysis and Reflection

| ID | Requirement | Priority |
|---|---|---|
| ANA-1 | Extract a project profile: goals, users and personas, functional and non-functional requirements, constraints, out-of-scope items. Each requirement gets an identifier. | M |
| ANA-2 | Detect ambiguities, contradictions and missing information, and produce a list of clarification questions. | M |
| ANA-3 | Reflection loop: a Critic agent reviews the analysis against a checklist and the Analyst agent improves it, with a maximum number of iterations. | M |
| ANA-4 | The user answers the clarification questions in the chat (human in the loop); the answers are used in the next steps. | M |
| ANA-5 | The user can ask questions about the specification and get answers that cite its sections. | S |

### 4.3 Scrum Knowledge Base (RAG)

| ID | Requirement | Priority |
|---|---|---|
| RAG-1 | The team builds a knowledge base of Scrum and project-management guidelines (user stories, INVEST, Gherkin acceptance criteria, Definition of Ready and Done, story splitting, estimation, prioritisation) from openly licensed sources or texts written by the team. Licences are listed in the report. | M |
| RAG-2 | The agents retrieve these guidelines when analysing and generating, and the outputs say which guidelines were used. | M |
| RAG-3 | Hybrid search (vectors + keywords) with re-ranking, and an evaluation of retrieval quality. | S |
| RAG-4 | Documents can be added, updated and re-indexed without restarting the system. | S |

### 4.4 Backlog Generation

| ID | Requirement | Priority |
|---|---|---|
| BKL-1 | Generate epics, user stories and sub-tasks, plus technical enablers and spikes for unknowns. | M |
| BKL-2 | Stories follow the format “As a <persona>, I want <goal> so that <benefit>” and have at least two acceptance criteria in Given / When / Then form, including a negative case where relevant. | M |
| BKL-3 | Every item is linked to the requirement and section of the specification it comes from. | M |
| BKL-4 | The backlog is produced as structured output validated by a Pydantic schema; invalid output is retried automatically. | M |
| BKL-5 | Stories are estimated in story points (Fibonacci) and prioritised (MoSCoW), with a short justification. | S |
| BKL-6 | Quality gate: each story is checked against INVEST and the Definition of Ready; failing stories are rewritten or flagged. | S |
| BKL-7 | The user can edit the backlog in the chat (“split story 4”, “merge 2 and 3”) or in the interface. | S |
| BKL-8 | Export the backlog to JSON, CSV or Markdown. | C |

### 4.5 Ticket Publication

| ID | Requirement | Priority |
|---|---|---|
| TKT-1 | Publish the backlog as tickets in Jira (free plan) or GitHub Issues through an MCP server. | M |
| TKT-2 | Before any ticket is created or changed, the system shows a preview and waits for explicit approval by the user (LangGraph interrupt). | M |
| TKT-3 | Publishing again updates existing tickets instead of creating duplicates. | S |
| TKT-4 | Field mapping (issue types, priority, story points, labels, parent epic) is configurable. | S |
| TKT-5 | Support a second ticketing system. | C |

### 4.6 User Interface

| ID | Requirement | Priority |
|---|---|---|
| UI-1 | Web chat with streaming answers, file upload and display of the agent’s progress. | M |
| UI-2 | Backlog view (tree or table) with approve, reject and edit actions. | M |
| UI-3 | List of the user’s threads, which can be renamed, resumed and archived. | S |

## 5. Suggested Architecture

This is a starting point; the team may choose another design if it justifies it in the report.

| Agent / step | Role |
|---|---|
| Orchestrator | Plans the work, delegates to the other agents and manages approvals (Deep Agents). |
| Ingestion | Parses, chunks and indexes the specification. |
| Analyst | Builds the project profile and the list of requirements. |
| Critic | Reviews the analysis and the backlog against checklists from the knowledge base. |
| Clarification (human) | Asks the user the open questions and records the answers. |
| Backlog Generator | Writes epics, stories, acceptance criteria, estimates and priorities. |
| Approval (human) | Shows the ticket preview and waits for approval. |
| Ticketing | Creates or updates the tickets through MCP. |

## 6. Users, Memory and Interaction Logging

| ID | Requirement | Priority |
|---|---|---|
| MEM-1 | Several users can log in and use the system at the same time; each user has their own threads (conversations) and sessions. | M |
| MEM-2 | Short-term memory: the state of each thread is saved with the LangGraph checkpointer; a thread can be resumed after a restart or after waiting for a human approval. | M |
| MEM-3 | Long-term memory: preferences and project facts are stored in the LangGraph Store, in namespaces per user and per project. One user can never see another user’s private memory. | M |
| MEM-4 | Long histories are summarised so that prompts stay within the model’s context limit. | S |
| MEM-5 | Users can view and delete their own memories. | S |
| LOG-1 | Every interaction is saved in an append-only interaction store: user messages, agent messages, tool calls and results, generated outputs, approvals, human edits and feedback, with user, session, thread and trace identifiers. | M |
| LOG-2 | Users can give feedback (thumbs up/down and a comment) on any answer or output. | M |
| LOG-3 | Learning loop: the saved interactions and feedback are used to improve the system (for example a new prompt version, better examples, an updated knowledge base). The team measures the result before and after the change. | S |

## 7. Observability and Logging

| ID | Requirement | Priority |
|---|---|---|
| OBS-1 | Every run is traced in Langfuse, grouped by session and user, with LLM calls, tool calls and retrievals. | M |
| OBS-2 | Structured logs (JSON) with the same identifiers as the traces. No secrets or personal data in logs. | M |
| OBS-3 | Key metrics are measured: latency, errors, token usage per run and per agent, and user feedback. | S |
| OBS-4 | A dashboard (Langfuse or Grafana) shows these metrics. | C |

## 8. Quality Requirements

- Content coming from documents, tickets or code is treated as data, never as instructions to the agents (prompt-injection protection).

- No action that writes to an external system happens without the human approval required by this brief.

- Secrets are kept in environment variables, never in Git.

- Code is typed, modular and tested; tests run in CI on every pull request.

- A new user can install and run the system by following the README.

## 9. Evaluation of the System

Each team builds its own evaluation set of at least five specifications (written by the team or found in public sources), each with a backlog written by hand as a reference. At least one specification should contain a hidden instruction addressed to AI tools, to test prompt-injection protection.

The team measures and reports at least: the share of valid structured outputs, the share of reference stories covered, the share of stories passing INVEST, traceability, the quality of the clarification questions, how much users edit the backlog before approving it, and token usage and time per specification. Results are reported honestly, including failures.

## 10. Six-Week Plan

| Week | Goals | Milestone |
|---|---|---|
| Week 1 | Analyse this brief, write the team backlog, design the architecture, set up the repository, CI and Docker Compose (PostgreSQL, Redis, Langfuse), first agent traced in Langfuse. | Inception review |
| Week 2 | Specification ingestion and indexing, knowledge base, chat with threads, login. |  |
| Week 3 | Analyst, Critic reflection loop, clarification with the user. | Mid-term demo |
| Week 4 | Backlog generation with structured output, estimation and priorities, backlog view. |  |
| Week 5 | Ticket publication through MCP with preview and approval, long-term memory, interaction store, feedback. |  |
| Week 6 | Evaluation, learning-loop experiment, fixes, report and demo video. | Final defence |

## 11. Team Organisation

- Teams of 4–5 students. Each team chooses its roles (for example Scrum Master, agent lead, data/RAG lead, integration lead, quality and observability lead). Every member writes code and must be able to explain the whole system.

- The team works in Scrum with six one-week sprints: planning on the first day, demo and retrospective on the last day, a short daily stand-up and a weekly meeting with the supervisor.

- The team keeps its own product backlog and sprint board (Jira, GitHub Projects or Taiga) and a written Definition of Done.

- One Git repository, protected main branch, pull requests reviewed by another team member.

## 12. Deliverables

| Deliverable | Due | Content |
|---|---|---|
| Inception review | End of week 1 | Team backlog, architecture diagram, technology choices, running skeleton |
| Mid-term demo | End of week 3 | Live demo of the first agents with traces in Langfuse |
| Source code | End of week 6 | Git repository with README, docker-compose.yml, .env.example, tests and CI |
| Evaluation results | End of week 6 | Evaluation set, results tables and the before/after comparison of the learning loop |
| Technical report | End of week 6 | 15–25 pages: analysis, architecture and choices, implementation, evaluation, Scrum process, limits and ethics, declaration of AI tool use |
| Demo video | End of week 6 | 5–8 minutes showing the complete scenario |
| Defence | End of week 6 | 20-minute presentation and live demo, then 10 minutes of questions |

## 13. Grading

| Criterion | Weight |
|---|---|
| Mandatory features working end to end | 25% |
| Agentic architecture and code quality | 15% |
| RAG quality | 10% |
| Memory, interaction logging and learning loop | 15% |
| Observability and logging | 10% |
| Scrum process and teamwork | 10% |
| Technical report | 10% |
| Demo and defence | 5% |
| Bonus (C requirements and extras) | up to +10% |

## 14. Rules

- All Mandatory (M) requirements must work to pass the project.

- AI coding assistants are allowed; their use must be declared in the report.

- Open-source code may be reused if its licence allows it and the source is cited. Copying another team’s work is not allowed.

- Every student must understand and be able to explain the code submitted by the team. Grades may be adjusted for each student based on Git history, peer evaluation and the defence.

## 15. Glossary

| Term | Meaning |
|---|---|
| Agentic AI | An AI system that plans, uses tools and takes several steps to reach a goal. |
| RAG | Retrieval-Augmented Generation: answers grounded on retrieved documents. |
| MCP | Model Context Protocol: a standard way to connect AI applications to tools and data. |
| Human in the loop | A person validates or corrects the agent at defined steps. |
| INVEST | Independent, Negotiable, Valuable, Estimable, Small, Testable: quality criteria for user stories. |
| Gherkin | Given / When / Then format for acceptance criteria. |
