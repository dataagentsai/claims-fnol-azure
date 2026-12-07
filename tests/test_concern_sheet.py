"""The concern sheet's one decision: which status an item gets, and whether it blocks."""

from __future__ import annotations

import pytest
from scripts.concern_sheet import blocks, classify

NOTHING = dict.fromkeys(("na", "gap", "passed", "failed", "scenario"), False) | {"owed": True}


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"owed": False, "passed": True}, "not_owed"),
        ({"na": True}, "na"),
        ({}, "open"),
        ({"passed": True}, "test"),
        ({"passed": True, "failed": True}, "failing"),
        ({"gap": True}, "gap"),
        ({"gap": True, "passed": True}, "gap"),
        ({"scenario": True}, "scenario_only"),
        ({"scenario": True, "passed": True}, "test"),
    ],
)
def test_classify(changes: dict[str, bool], status: str) -> None:
    assert classify(**{**NOTHING, **changes}) == status


@pytest.mark.parametrize(
    ("level", "status", "expected"),
    [
        ("MUST", "open", True),
        ("MUST", "gap", True),
        ("MUST", "failing", True),
        ("MUST", "scenario_only", True),
        ("MUST", "test", False),
        ("MUST", "na", False),
        ("SHOULD", "gap", False),
        ("MAY", "open", False),
    ],
)
def test_blocks(level: str, status: str, expected: bool) -> None:
    assert blocks(level, status) is expected
