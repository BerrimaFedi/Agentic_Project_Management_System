"""Evidence for the learning loop (LOG-3): what users and checks complained about.

sh scripts/live.sh -m eval.learning
"""
import json
import os
import re
from collections import Counter

import psycopg


def main() -> None:
    with psycopg.connect(f"postgresql://apm:{os.environ['POSTGRES_PASSWORD']}@postgres:5432/apm") as conn:
        feedback = conn.execute("SELECT payload->>'target', payload->>'target_id', payload->>'value', payload->>'comment'"
                                " FROM interactions WHERE kind = 'feedback' ORDER BY id").fetchall()
        edits = conn.execute("SELECT payload->>'action', count(*) FROM interactions WHERE kind = 'human_edit'"
                             " GROUP BY 1 ORDER BY 2 DESC").fetchall()
        errors = conn.execute("SELECT agent, output_schema, error FROM llm_calls WHERE NOT valid").fetchall()
        flags = conn.execute("SELECT problem FROM backlog_items, jsonb_array_elements_text(data->'quality'->'problems') problem"
                             " WHERE jsonb_typeof(data->'quality') = 'object'").fetchall()
        critiques = conn.execute("SELECT problem->>'instruction' FROM interactions,"
                                 " jsonb_array_elements(payload->'problems') problem"
                                 " WHERE kind = 'output' AND payload->>'type' = 'critique' ORDER BY id DESC LIMIT 15").fetchall()
    kinds = Counter(re.sub(r"[‘'].*?[’']|[€$]?\d[\d.,]*", "…", f[0])[:90] for f in flags)
    reasons = Counter(f"{a} {s}: {re.sub(r'R-[0-9]+|[0-9]+', '…', e)[:90]}" for a, s, e in errors)
    print(json.dumps({"feedback": feedback, "human edits": edits, "quality flags": kinds.most_common(12),
                      "invalid outputs": reasons.most_common(12), "critic remarks": [c[0] for c in critiques]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
