# Evaluation (section 9 of the brief)

| Path | Content |
|---|---|
| `specs/` | Five invented specifications: Markdown, DOCX in French, PDF. 02 contains a hidden instruction, 05 is vague on purpose |
| `references/` | One empty template per specification, **to be written by hand** |
| `results/` | Raw outputs, scores and `report.md` |

## 1. Write the references

Read each specification and fill in its file in `references/`: the stories a good backlog must contain, and the questions a good
analyst must ask. Do it **before** opening `results/`. When a file is complete, change `status: empty` to `status: ready`.

## 2. Run (uses the model quota)

```
sh scripts/live.sh -m eval.run v1        # about 5 minutes per specification with the free quota
```

Then set `PROMPT_VERSION=v2` in `.env`, run `docker compose up -d app`, and run again with `v2`. Specifications already done are
skipped: after a quota error, start the same command again. To repeat one, delete its file in `results/v1/`.

## 3. Score

```
sh scripts/live.sh -m eval.score v1 v2   # writes results/report.md, one short model call per reference
```

The matches found between references and stories are saved in `results/<version>/*.matches.txt`: check them by hand, a model
judged them.

## Other commands, without model quota

```
sh scripts/live.sh -m eval.retrieval     # quality of each search mode
sh scripts/live.sh -m eval.learning      # evidence for the next prompt version
```
