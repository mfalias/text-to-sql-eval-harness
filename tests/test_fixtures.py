"""The committed mock fixtures: every scenario loads and binds to a real task.

These are durable data the taxonomy relies on, so they get the same
tamper/consistency discipline as the suite manifests.
"""

from __future__ import annotations

import json
from pathlib import Path

from tsql_eval.corpus.suites import read_manifest
from tsql_eval.providers.mock import Scenario

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "mock_smoke"
SEVEN = {
    "correct",
    "hallucinated-table-recovered",
    "hallucinated-column",
    "malformed-sql",
    "wrong-but-valid",
    "turn-cap",
    "rate-limit-retry",
}


def test_scenario_map_covers_smoke_and_all_seven():
    smap = json.loads((FIXTURES / "scenario_map.json").read_text())
    _, tasks = read_manifest(ROOT / "suites" / "smoke.json")
    task_keys = {t.key for t in tasks}

    mapped = smap["map"]
    assert set(mapped.keys()) == task_keys  # every task bound, none extra
    assert set(smap["scenario_counts"]) == SEVEN  # all seven branches present


def test_every_fixture_loads_and_matches_its_key():
    smap = json.loads((FIXTURES / "scenario_map.json").read_text())["map"]
    for task_key, entry in smap.items():
        scen = Scenario.load(FIXTURES / entry["fixture"])
        assert scen.task_key == task_key
        assert scen.name == entry["scenario"] and scen.name in SEVEN
        assert scen.turns, f"{task_key} has no turns"
        # Every turn has content and usage the mock/cost path relies on.
        for turn in scen.turns:
            assert turn["content"]
            assert "usage" in turn
