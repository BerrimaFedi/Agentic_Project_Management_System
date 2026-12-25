# Agentic Project Management System

Reads a client specification, analyses it, asks about unclear points, writes a Scrum backlog and,
after your approval, publishes it to GitHub Issues.

## Requirements

- Docker Desktop (or Docker Engine) with at least 8 GB of memory and 10 GB of free disk space
- Python 3.11+ only to generate the secrets (or fill in `.env` by hand)
- One of: a Groq key (free at console.groq.com), an OpenAI or Anthropic key, or a local model with Ollama

## Install and start

```
python scripts/init_env.py        # creates .env and its random secrets
# edit .env: set GROQ_API_KEY, and GITHUB_REPO + GITHUB_TOKEN to publish tickets
docker compose up -d --build
```

The first start downloads about 800 MB of search models and can take several minutes.

| Address | What |
|---|---|
| http://localhost:8080 | The application. Create an account on the first screen |
| http://localhost:8080/docs | REST API |
| http://localhost:3001 | Langfuse. User `admin@apm.local`, password `LANGFUSE_ADMIN_PASSWORD` in `.env` |
| http://localhost:3002 | Grafana dashboard: tokens, latency, errors, feedback. User `admin`, password `GRAFANA_PASSWORD` in `.env` |

## Use

1. Create a project and upload a specification (PDF, DOCX or Markdown).
2. Press **Analyse specification**. The Analyst extracts requirements and the Critic reviews them.
3. Answer the questions in the chat (`Q1: ...`), or write `skip`.
4. Press **Generate backlog**, then review, edit, approve or reject items in the **Backlog** tab. It can be exported to Markdown, CSV or JSON.
5. Press **Prepare tickets**, read the preview, and approve it. Only then are issues created or updated.

In the chat you can also write, for example, `split story 4`, `merge 2 and 3`, `what does the specification say about
refunds?` or `remember that we use two-week sprints`. The side panel lets you add your own
guidelines, change the ticket fields and delete memories. The **Usage** tab shows tokens, latency and errors.

A run that stops (restart, quota, network) keeps its progress: press **Continue**.

## Local model with Ollama

Set in `.env`:

```
LLM_PROVIDER=ollama
COMPOSE_PROFILES=ollama
LLM_TOKENS_PER_MINUTE=0
MODEL_ORCHESTRATOR=qwen3:4b
MODEL_ANALYST=qwen3:4b
MODEL_CRITIC=qwen3:4b
MODEL_BACKLOG=qwen3:4b
MODEL_FALLBACKS=
```

Then `docker compose up -d` and `docker compose exec ollama ollama pull qwen3:4b` (2.5 GB). If the download stops, run it again: it resumes.

With an NVIDIA card, add these two lines to `.env`. On a 4 GB card we measured 33 tokens per second, against 5 on the processor alone:

```
COMPOSE_FILE=docker-compose.yml,docker-compose.gpu.yml
COMPOSE_PATH_SEPARATOR=,
```

`docker compose exec ollama ollama ps` must show `100% GPU`. A model split between the card and the processor was 100 times slower.

## GitHub token

Create a fine-grained token limited to one test repository, with **Issues: read and write** and nothing else.

## Development

```
sh scripts/check.sh               # lint, types and all tests, in containers, without using any model quota
docker compose logs -f app        # JSON logs with user, session, thread and trace identifiers
```

After changing `requirements*.in`, regenerate the lock files with `uv pip compile`.
The same checks run on every pull request (`.github/workflows/ci.yml`).

## Structure

```
app/agents/      workflow (the graph), orchestrator, analyst and critic, backlog, ticketing
app/ingestion/   parsing and chunking
app/rag/         embeddings, index and search
app/api/         REST and streaming endpoints
app/prompts/     versioned prompts
app/web/         interface
kb/              Scrum guidelines and their licences
eval/            evaluation specifications, references and scripts
docs/            brief, plan, architecture, report and defence documents
```

## Security

- Uploaded documents are data: they are fenced in prompts, suspicious sentences are shown to the user, and the
  agents that read them have no tool that writes outside the system.
- The GitHub token is only used by the publication step that follows the approval.
- Ports are open on this computer only. For a server, put HTTPS in front and set `COOKIE_SECURE=true`.
