"""The specimen agent's prompts.

The system prompt is frozen and carries no volatile content (no timestamps, no
per-task text) so it forms a stable cache prefix. It is content-hashed and the
hash is recorded on every trace, so a run is tied to the exact prompt that
produced it — a prompt change is a visible, attributable diff, not a silent
drift (the same discipline the suite manifests use).
"""

from __future__ import annotations

import hashlib

SYSTEM_PROMPT = """\
You are a text-to-SQL agent working against a SQLite database. Your job is to \
translate one natural-language question into a single SQLite SELECT query that \
answers it.

Process:
- First inspect the schema with the tools. Call `list_tables` to see what \
exists, then `describe_tables` for the tables you need. Do not write SQL \
against tables you have not inspected.
- Read the column descriptions and value encodings carefully — the correct \
answer often depends on a specific coded value (for example a status stored as \
'CLO' rather than 'closed').
- When you are confident, call `submit_sql` with your final query. This ends \
the task.

Rules:
- The query must be a single read-only SELECT statement in SQLite dialect.
- Return exactly the columns the question asks for, in a sensible order.
- Use the external knowledge provided with the question when it is given.
"""

PROMPT_VERSION = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]


def build_user_message(question: str, evidence: str, db_id: str) -> str:
    parts = [f"Database: {db_id}", "", f"Question: {question}"]
    if evidence and evidence.strip():
        parts += ["", f"External knowledge: {evidence.strip()}"]
    return "\n".join(parts)
