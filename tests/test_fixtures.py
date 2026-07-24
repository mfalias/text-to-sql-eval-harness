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

PASSING = {"correct", "rate-limit-retry", "hallucinated-table-recovered"}
FAILING = {
    "hallucinated-column",
    "syntax-error",
    "hallucinated-table",
    "empty-result",
    "bad-join",
    "wrong-aggregation",
    "wrong-filter",
    "turn-cap",
}
ALL_SCENARIOS = PASSING | FAILING


def test_scenario_map_covers_smoke_and_every_scenario():
    smap = json.loads((FIXTURES / "scenario_map.json").read_text())
    _, tasks = read_manifest(ROOT / "suites" / "smoke.json")
    task_keys = {t.key for t in tasks}

    mapped = smap["map"]
    assert set(mapped.keys()) == task_keys  # every task bound, none extra
    # Every scenario in the map is a known one, and all are represented.
    present = set(smap["scenario_counts"])
    assert present <= ALL_SCENARIOS
    assert present == ALL_SCENARIOS  # construction covers all 11 scenarios


def test_every_fixture_loads_and_expected_label_matches_scenario_kind():
    smap = json.loads((FIXTURES / "scenario_map.json").read_text())["map"]
    for task_key, entry in smap.items():
        scen = Scenario.load(FIXTURES / entry["fixture"])
        assert scen.task_key == task_key
        assert scen.name == entry["scenario"] and scen.name in ALL_SCENARIOS
        assert scen.turns, f"{task_key} has no turns"
        for turn in scen.turns:
            assert turn["content"]
            assert "usage" in turn
        # Failing scenarios carry an expected_label oracle; passing ones do not.
        if entry["scenario"] in FAILING:
            assert entry["expected_label"], f"{task_key} missing expected_label"
        else:
            assert entry["expected_label"] is None
