"""Apply the taxonomy over a completed run's traces — offline, re-runnable, free.

Reads `runs/<id>/tasks/*.json`, the gold SQL, the catalog, and the dispute
registry; produces a failure label + evidence for every failed task and the
tool-call correctness metrics for every task; writes `runs/<id>/taxonomy.json`,
`docs/unclassified.md`, and a report. No model is called — this is exactly the
"rewrite the taxonomy and re-run over every historical run for $0" property.

The construction check (engine label vs the fixtures' `expected_label`) is
reported as a **construction/regression** signal, never a correctness figure; a
mismatch is surfaced as a rule finding, not silently reconciled.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..report.trace import TaskTrace
from . import validate
from .catalog import load_catalog
from .classify import Execution, classify
from .labels import Label
from .toolcalls import tool_call_metrics


def _execution(execd: dict[str, Any] | None) -> Execution:
    if execd is None:  # no pred was produced; classify short-circuits on final_sql
        return Execution(False, None, None, True, None)
    p, g = execd["pred"], execd["gold"]
    return Execution(
        pred_ok=p["ok"],
        pred_error=p.get("error"),
        pred_rowcount=p.get("rowcount"),
        gold_ok=g["ok"],
        gold_rowcount=g.get("rowcount"),
    )


def _load_disputes(path: str | Path) -> set[int]:
    p = Path(path)
    if not p.exists():
        return set()
    doc = json.loads(p.read_text())
    return {int(d["question_id"]) for d in doc.get("disputes", [])}


def run_taxonomy(
    *,
    run_dir: str | Path,
    corpus_root: str | Path,
    dev_json: str | Path,
    disputes_path: str | Path,
    scenario_map_path: str | Path | None = None,
    hand_labels_path: str | Path | None = None,
    unclassified_md: str | Path | None = None,
) -> dict[str, Any]:
    run_dir = Path(run_dir)
    dev = {r["question_id"]: r for r in json.loads(Path(dev_json).read_text())}
    disputes = _load_disputes(disputes_path)
    smap = (
        json.loads(Path(scenario_map_path).read_text())["map"]
        if scenario_map_path and Path(scenario_map_path).exists()
        else {}
    )

    catalog_cache: dict[str, dict[str, set[str]]] = {}
    rows: list[dict[str, Any]] = []
    engine_labels: dict[str, str] = {}
    residuals: list[dict[str, Any]] = []

    for p in sorted((run_dir / "tasks").glob("*.json")):
        tr = TaskTrace.read(p)
        gold = dev[tr.question_id]["SQL"]
        cat = catalog_cache.setdefault(
            tr.db_id, load_catalog(corpus_root, tr.db_id)
        )
        scoring = tr.scoring or {}
        ex = scoring.get("ex")

        tc = tool_call_metrics(
            tool_call_sequence=tr.tool_call_sequence,
            transcript=tr.transcript,
            tables_requested=tr.tables_requested,
            final_sql=tr.final_sql,
            gold_sql=gold,
        )

        label: str | None = None
        evidence: dict[str, Any] = {}
        if ex == 0:
            v = classify(
                final_sql=tr.final_sql,
                gold_sql=gold,
                catalog=cat,
                execution=_execution(scoring.get("execution")),
                question_id=tr.question_id,
                disputes=disputes,
            )
            label, evidence = v.label.value, v.evidence
            engine_labels[tr.key] = label
            if label == Label.UNCLASSIFIED.value:
                residuals.append({"key": tr.key, "db_id": tr.db_id, "evidence": evidence})

        entry = smap.get(tr.key, {}) if smap else {}
        rows.append(
            {
                "key": tr.key,
                "db_id": tr.db_id,
                "difficulty": tr.difficulty,
                "ex": ex,
                "scenario": entry.get("scenario"),
                "expected_label": entry.get("expected_label"),
                "label": label,
                "evidence": evidence,
                "toolcalls": tc,
            }
        )

    fail_labels = [r["label"] for r in rows if r["label"] is not None]
    u_count, u_rate = validate.unclassified_rate(fail_labels)

    construction = _construction_check(rows)
    toolcall_agg = _toolcall_aggregates(rows)

    record: dict[str, Any] = {
        "run_id": run_dir.name,
        "n": len(rows),
        "n_failures": len(fail_labels),
        "label_counts": validate.label_counts(fail_labels),
        "unclassified": {"count": u_count, "rate": u_rate, "target": "< 0.05"},
        # Construction/regression signal — NOT a correctness figure.
        "construction_check": construction,
        "correctness_source": "deferred-live-hand-labels",
        "quotable_accuracy": False,
        "guard_note": (
            "Construction/regression only: expected_label is authored alongside "
            "the rules, so a match proves the code matches intent, not that the "
            "taxonomy is correct. Correctness needs independent hand labels on "
            "real failures (deferred to the live run). No figure here is a "
            "taxonomy-accuracy number."
        ),
        "tool_call_metrics": toolcall_agg,
        "rows": rows,
    }

    # Optional real validation (present only once a hand-label file exists).
    if hand_labels_path and Path(hand_labels_path).exists():
        hand = validate.load_hand_labels(hand_labels_path)
        record["hand_label_agreement"] = validate.agreement(
            engine_labels, hand
        ).to_dict()
    else:
        record["hand_label_agreement"] = {
            "status": "deferred",
            "reason": "no hand-label file; ≥100 real-failure validation needs the live run",
        }

    (run_dir / "taxonomy.json").write_text(json.dumps(record, indent=2) + "\n")
    if unclassified_md is not None:
        validate.write_unclassified_md(residuals, unclassified_md)
    return record


def _construction_check(rows: list[dict[str, Any]]) -> dict[str, Any]:
    checked = [r for r in rows if r.get("expected_label")]
    mismatches = [
        {"key": r["key"], "expected": r["expected_label"], "engine": r["label"]}
        for r in checked
        if r["label"] != r["expected_label"]
    ]
    if not checked:
        # No expected labels: a live run, where the model authored the SQL and
        # no fixture predicted its failure mode. Reporting "0/0 match" here
        # would read as a score; saying the check does not apply is the honest
        # shape. Correctness on live failures comes from hand labels, not this.
        return {
            "kind": "not applicable (no fixture labels — live run)",
            "checked": 0,
            "matches": None,
            "findings": [],
        }
    return {
        "kind": "construction/regression (not correctness)",
        "checked": len(checked),
        "matches": len(checked) - len(mismatches),
        "findings": mismatches,  # rule findings, not fixtures to tune
    }


def _toolcall_aggregates(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tcs = [r["toolcalls"] for r in rows]
    n = len(tcs)

    def mean(key: str) -> float | None:
        vals = [t[key] for t in tcs if t.get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    schema_before = sum(1 for t in tcs if t["schema_inspected_before_sql"])
    recoveries = [t["recovery_after_error"] for t in tcs if t["recovery_after_error"] is not None]
    return {
        "n": n,
        "schema_inspected_before_sql_rate": round(schema_before / n, 4) if n else None,
        "mean_table_recall": mean("table_recall"),
        "mean_table_precision": mean("table_precision"),
        "mean_used_table_recall": mean("used_table_recall"),
        "mean_used_table_precision": mean("used_table_precision"),
        "invalid_tool_calls_total": sum(t["invalid_tool_calls"] for t in tcs),
        "recovery_after_error_rate": (
            round(sum(recoveries) / len(recoveries), 4) if recoveries else None
        ),
        "tasks_with_errors": len(recoveries),
    }
