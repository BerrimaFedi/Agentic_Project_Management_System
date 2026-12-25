# Architecture

## Services

```mermaid
flowchart LR
    user([User's browser])
    subgraph compose[docker compose]
        app[App<br/>FastAPI + LangGraph<br/>port 8080]
        mcp[GitHub MCP server<br/>started by the app, stdio]
        pg[(PostgreSQL + pgvector<br/>checkpoints, memory, vectors,<br/>backlog, interactions)]
        redis[(Redis<br/>login sessions, run locks)]
        lf[Langfuse web + worker<br/>port 3001]
        lfdata[(ClickHouse, MinIO)]
        ollama[Ollama<br/>optional profile]
        grafana[Grafana<br/>port 3002]
    end
    llm[Hosted model<br/>Groq, OpenAI or Anthropic]
    github[GitHub Issues]

    user -->|HTTP and event stream| app
    app --> pg
    app --> redis
    app -->|traces, scores| lf
    lf --> lfdata
    lf --> pg
    lf --> redis
    app -->|LLM_PROVIDER in .env| llm
    app -.-> ollama
    user --> grafana
    grafana -->|figures only, read-only account| pg
    app -->|only after approval| mcp --> github
```

## The graph behind every conversation

Source: `app/agents/workflow.py`. Every box is a checkpoint: a run can stop after any of them and continue later.

```mermaid
flowchart TD
    start([Message or button]) --> chat[Orchestrator<br/>Deep Agents]
    chat -->|answer, edit, question| done([End])
    chat --> extract
    chat --> plan
    chat --> preview

    subgraph Analysis
        extract[Analyst<br/>one part at a time] --> critic[Critic<br/>6-point checklist]
        critic -->|problems, at most 2 reviews| refine[Analyst<br/>corrects] --> critic
        critic -->|good enough| save1[Save analysis]
        save1 --> clarify{{User answers<br/>interrupt}} --> answers[Record answers]
        answers -->|questions left| clarify
    end

    subgraph Backlog
        plan[Plan epics,<br/>enablers, spikes] --> stories[Stories<br/>one epic at a time] --> gate[Quality gate<br/>INVEST + Definition of Ready]
        gate -->|failing, once| rewrite[Rewrite] --> gate
        gate --> save2[Save backlog]
    end

    subgraph Publication
        preview[Build the preview] --> approval{{User approves<br/>interrupt}} --> publish[Publish through MCP]
    end

    answers --> done
    save2 --> done
    publish --> done
```

The user reviews, edits, approves or rejects items between *Save backlog* and *Build the preview*.

## Agents

| Agent of the brief | Where | Model (Groq) | Writes outside the system? |
|---|---|---|---|
| Orchestrator | `agents/orchestrator.py`, Deep Agents | openai/gpt-oss-20b | No |
| Specification expert (sub-agent) | `agents/expert.py` | openai/gpt-oss-20b | No |
| Ingestion | `ingestion/`, `rag/index.py` | none, plain code | No |
| Analyst | `agents/analyst.py` | openai/gpt-oss-120b | No |
| Critic | `agents/analyst.py`, `agents/quality.py` | openai/gpt-oss-20b | No |
| Clarification (human) | node `clarify` | none | No |
| Backlog Generator | `agents/backlog.py`, `agents/editing.py` | openai/gpt-oss-120b | No |
| Approval (human) | node `approval` | none | No |
| Ticketing | `agents/ticketing.py` | none, plain code | **Yes, the only one** |

## Data

```mermaid
erDiagram
    users ||--o{ projects : owns
    users ||--o{ threads : has
    projects ||--o{ threads : contains
    projects ||--o{ documents : has
    documents ||--o{ chunks : "is split into"
    projects ||--o{ analyses : has
    analyses ||--o{ clarifications : asks
    projects ||--o{ backlog_items : has
    backlog_items ||--o{ backlog_items : "parent of"
    projects ||--o{ retired_tickets : "must close"
```

`interactions` (append-only), `llm_calls` and `runs` have no foreign key: they are journals that carry the user, session,
thread, project and trace identifiers. LangGraph manages its own tables for checkpoints and for the memory store.
