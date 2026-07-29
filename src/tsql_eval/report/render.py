"""Static HTML report for a run record.

The report's first job is to make a mock run *impossible to mistake* for a real
one. When ``accuracy_source`` / ``usage_source`` are synthetic, the page opens
with a full-width banner stating that EX and cost measure nothing about any
model and may not be quoted — rendered before any number, not as a footnote.
This is the same discipline project 1's val-vs-test framing needed and did not
have.

Self-contained: inline CSS, no external assets, so a run's report travels with
its ``runs/<id>/`` directory.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

_CSS = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { font: 15px/1.5 -apple-system, system-ui, sans-serif; margin: 0;
       padding: 0 0 4rem; color: #1a1a1a; background: #fafafa; }
@media (prefers-color-scheme: dark) {
  body { color: #e8e8e8; background: #161616; }
  td, th { border-color: #333 !important; }
  .card { background: #1f1f1f !important; }
}
.wrap { max-width: 1100px; margin: 0 auto; padding: 0 1.25rem; }
.banner { background: #7a1420; color: #fff; padding: 1.1rem 1.25rem;
          border-bottom: 4px solid #f4c542; }
.banner .wrap { display: flex; gap: 1rem; align-items: baseline; }
.banner b { font-size: 1.15rem; letter-spacing: .02em; }
.banner span { opacity: .95; }
h1 { font-size: 1.5rem; margin: 1.5rem 0 .25rem; }
.sub { color: #777; margin: 0 0 1.5rem; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px,1fr));
        gap: .75rem; margin: 1rem 0 1.75rem; }
.card { background: #fff; border: 1px solid #e2e2e2; border-radius: 8px;
        padding: .85rem 1rem; }
.card .k { font-size: .72rem; text-transform: uppercase; letter-spacing: .05em;
           color: #888; }
.card .v { font-size: 1.35rem; font-weight: 600; margin-top: .15rem; }
.card.synthetic { border-color: #f4c542; border-width: 2px; }
.card.synthetic .v { color: #b8860b; }
.tag { display: inline-block; font-size: .72rem; padding: .1rem .45rem;
       border-radius: 999px; background: #eee; color: #444; }
@media (prefers-color-scheme: dark) { .tag { background:#333; color:#ccc; } }
table { border-collapse: collapse; width: 100%; font-size: 13.5px; margin-top:.5rem;}
th, td { border: 1px solid #e2e2e2; padding: .35rem .5rem; text-align: left;
         vertical-align: top; }
th { background: rgba(128,128,128,.08); position: sticky; top: 0; }
.ex1 { color: #2e7d32; font-weight: 600; }
.ex0 { color: #c62828; font-weight: 600; }
code { font: 12px/1.4 ui-monospace, Menlo, monospace; word-break: break-word; }
.section { margin-top: 2rem; }
.pill { font-size:.72rem; padding:.08rem .4rem; border-radius:4px; background:#eee;}
.pill.muted { color:#666; font-style: italic; }
"""


def _banner(record: dict[str, Any]) -> str:
    if record.get("quotable", True):
        return ""
    return (
        '<div class="banner"><div class="wrap">'
        "<b>SYNTHETIC RUN — NOT QUOTABLE</b>"
        f"<span>accuracy_source = <code>{html.escape(record['accuracy_source'])}</code> · "
        f"usage_source = <code>{html.escape(record['usage_source'])}</code>. "
        f"{html.escape(record['guard_note'])}</span>"
        "</div></div>"
    )


def _card(k: str, v: str, synthetic: bool = False) -> str:
    cls = "card synthetic" if synthetic else "card"
    tag = '<span class="tag">synthetic</span> ' if synthetic else ""
    return f'<div class="{cls}"><div class="k">{tag}{html.escape(k)}</div><div class="v">{html.escape(v)}</div></div>'


def _kv_table(title: str, d: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
        for k, v in d.items()
    )
    return f'<div class="section"><h3>{html.escape(title)}</h3><table>{rows}</table></div>'


def _scenario_cell(scenario: str | None) -> str:
    """`scenario` is a mock-only field and is None on every live run.

    Added 2026-07-29 after the first live run crashed here: `html.escape(None)`
    raises, so the renderer died *after* the API calls had been paid for. The
    run record survived only because it is now written before the report — see
    the durability note in docs/agent.md. A live run has no fixture behind a
    task, and saying so is more honest than inventing a placeholder scenario.
    """
    if scenario is None:
        return "<span class='pill muted'>live</span>"
    return f"<span class='pill'>{html.escape(scenario)}</span>"


def _rows_table(rows: list[dict[str, Any]], synthetic: bool = True) -> str:
    head = (
        "<tr><th>task</th><th>db</th><th>difficulty</th><th>scenario</th>"
        "<th>EX*</th><th>stop</th><th>rounds</th>"
        "<th>tokens (in/out)</th><th>$*</th><th>reason</th></tr>"
    )
    body = []
    for r in rows:
        u = r["usage"]
        exc = "ex1" if r["ex"] == 1 else "ex0"
        body.append(
            "<tr>"
            f"<td>{html.escape(r['key'])}</td>"
            f"<td>{html.escape(r['db_id'])}</td>"
            f"<td>{html.escape(r['difficulty'])}</td>"
            f"<td>{_scenario_cell(r['scenario'])}</td>"
            f"<td class='{exc}'>{r['ex']}</td>"
            f"<td>{html.escape(r['stop_condition'])}</td>"
            f"<td>{r['n_rounds']}</td>"
            f"<td>{u['input_tokens']}/{u['output_tokens']}</td>"
            f"<td>{r['cost_usd']:.5f}</td>"
            f"<td><code>{html.escape(r['reason'])}</code></td>"
            "</tr>"
        )
    tag = (
        '<span class="tag">EX* and $* are synthetic</span>'
        if synthetic
        else "<span class='tag'>measured</span>"
    )
    return (
        f'<div class="section"><h3>Per-task {tag}</h3>'
        f"<table>{head}{''.join(body)}</table></div>"
    )


def render_run(record: dict[str, Any], out_path: str | Path) -> Path:
    synth = not record.get("quotable", True)
    cards = [
        _card("suite", f"{record['suite']} (n={record['n']})"),
        _card("provider", record["provider"]),
        _card("model", record["model"]),
        _card("thinking", record["thinking"] + " (no-thinking floor)"),
        _card(
            "EX",
            f"{record['ex_sum']}/{record.get('tasks_attempted', record['n'])} "
            f"= {record['ex_rate']}",
            synth,
        ),
        _card("cost USD", f"${record['cost_usd']:.4f}", synth),
        _card("cache", f"{record['cache']['hits']} hit / {record['cache']['misses']} miss"),
        _card("pricing epoch", record["pricing_epoch"]),
        # `quotable` now depends on this, so it belongs on the face of the
        # report rather than only in the JSON.
        _card(
            "termination",
            f"{record.get('termination', {}).get('reason', 'unknown')}"
            f" ({record.get('tasks_attempted', record['n'])}/{record['n']} tasks)",
            record.get("termination", {}).get("reason") != "completed",
        ),
    ]
    body = f"""{_banner(record)}
<div class="wrap">
  <h1>Run {html.escape(record['run_id'])}</h1>
  <p class="sub">prompt {html.escape(record['prompt_version'])} ·
     agent {html.escape(record['agent_version'])} ·
     manifest {html.escape(record['manifest_sha256'][:12])} ·
     turn cap {record['turn_cap']}</p>
  <div class="grid">{''.join(cards)}</div>
  {_kv_table('Scenario counts', record['scenario_counts'])}
  {_kv_table('Stop conditions', record['stop_conditions'])}
  {_kv_table('Usage totals' + (' (synthetic)' if synth else ' (measured)'), record['usage_totals'])}
  {_kv_table('Rate applied', record['rate'])}
  {_rows_table(record['rows'], synthetic=synth)}
</div>"""

    doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(record['run_id'])} — tsql-eval run</title>"
        f"<style>{_CSS}</style></head><body>{body}</body></html>"
    )
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc)
    return path


def _tax_rows_table(rows: list[dict[str, Any]]) -> str:
    head = (
        "<tr><th>task</th><th>db</th><th>difficulty</th><th>EX</th>"
        "<th>engine label</th><th>expected*</th><th>schema 1st</th>"
        "<th>tbl rec/prec</th><th>evidence</th></tr>"
    )
    body = []
    for r in rows:
        tc = r["toolcalls"]
        label = r["label"] or "—"
        exp = r["expected_label"] or "—"
        mism = (
            r["expected_label"] and r["label"] and r["label"] != r["expected_label"]
        )
        lab_cls = "ex0" if mism else ""
        ev = html.escape(str(r["evidence"]))[:220] if r["evidence"] else ""
        body.append(
            "<tr>"
            f"<td>{html.escape(r['key'])}</td>"
            f"<td>{html.escape(r['db_id'])}</td>"
            f"<td>{html.escape(r['difficulty'])}</td>"
            f"<td>{r['ex']}</td>"
            f"<td class='{lab_cls}'>{html.escape(label)}</td>"
            f"<td>{html.escape(exp)}</td>"
            f"<td>{'yes' if tc['schema_inspected_before_sql'] else 'no'}</td>"
            f"<td>{tc['table_recall']}/{tc['table_precision']}</td>"
            f"<td><code>{ev}</code></td>"
            "</tr>"
        )
    return f'<div class="section"><h3>Per-task labels + tool-call metrics</h3><table>{head}{"".join(body)}</table></div>'


def render_taxonomy(record: dict[str, Any], out_path: str | Path) -> Path:
    cc = record["construction_check"]
    banner = (
        '<div class="banner"><div class="wrap">'
        "<b>CONSTRUCTION / REGRESSION — NOT A CORRECTNESS FIGURE</b>"
        f"<span>{html.escape(record['guard_note'])}</span>"
        "</div></div>"
    )
    findings = cc["findings"]
    findings_html = (
        "<p>No mismatches.</p>"
        if not findings
        else "<table><tr><th>task</th><th>expected</th><th>engine</th></tr>"
        + "".join(
            f"<tr><td>{html.escape(f['key'])}</td><td>{html.escape(str(f['expected']))}</td>"
            f"<td class='ex0'>{html.escape(str(f['engine']))}</td></tr>"
            for f in findings
        )
        + "</table>"
    )
    tcm = record["tool_call_metrics"]
    cards = [
        _card("tasks", str(record["n"])),
        _card("failures", str(record["n_failures"])),
        _card("unclassified", f"{record['unclassified']['count']} ({record['unclassified']['rate']})"),
        _card("construction*", f"{cc['matches']}/{cc['checked']} match", True),
        _card("schema-first", str(tcm["schema_inspected_before_sql_rate"])),
        _card("mean tbl recall", str(tcm["mean_table_recall"])),
        _card("recovery rate", str(tcm["recovery_after_error_rate"])),
        _card("hand-label", str(record["hand_label_agreement"].get("status", "present"))),
    ]
    body = f"""{banner}
<div class="wrap">
  <h1>Taxonomy — {html.escape(record['run_id'])}</h1>
  <p class="sub">rule-based, offline; construction/regression signal only —
     correctness is deferred to live hand-labelled failures.</p>
  <div class="grid">{''.join(cards)}</div>
  {_kv_table('Failure label counts', record['label_counts'])}
  {_kv_table('Tool-call metrics', tcm)}
  <div class="section"><h3>Construction findings
    <span class="tag">rule findings, not fixtures to tune</span></h3>{findings_html}</div>
  {_tax_rows_table(record['rows'])}
</div>"""
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(record['run_id'])} — taxonomy</title>"
        f"<style>{_CSS}</style></head><body>{body}</body></html>"
    )
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc)
    return path
