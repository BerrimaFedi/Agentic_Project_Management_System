# Evaluation (section 9 of the brief)

| Path | Content |
|---|---|
| `specs/` | Five invented specifications: Markdown, DOCX in French, PDF. 02 contains a hidden instruction, 05 is vague on purpose |
| `references/` | One reference backlog per specification: expected stories and expected questions |
| `results/` | Raw outputs, scores and `report.md` |

## 1. The references

Each file in `references/` contains the stories a good backlog must contain, and the questions a good
analyst must ask. To change one, do it **before** opening `results/`. Only files with `status: ready` are scored.

## 2. Run (uses the model quota)

```
sh scripts/live.sh -m eval.run v1        # about 5 minutes per specification with the free quota
```

Then set `PROMPT_VERSION=v2` in `.env`, run `docker compose up -d app`, and run again with `v2`. Specifications already done are
skipped: after a quota error, start the same command again. To repeat one, delete its file in `results/v1/`.

## 3. Score

```
sh scripts/live.sh -m eval.score v1 v2   # writes results/report.md, two model calls per specification
```

The matches found between references and stories are saved in `results/<version>/*.matches.txt`: check them by hand, a model
judged them. That judge was checked too: `eval/judge_check.py` compares it with matches made by reading, see `results/judge-check.json`.

## Other commands, without model quota

```
sh scripts/live.sh -m eval.retrieval     # quality of each search mode
sh scripts/live.sh -m eval.learning      # evidence for the next prompt version
```
