"""The FNOL concern sheet: every AHC capability and AAC obligation, with its evidence.

    .venv/bin/python -m pytest -q --junitxml=/some/junit.xml
    .venv/bin/python scripts/concern_sheet.py /some/junit.xml

Writes docs/CONCERNS.html. No status is typed by hand. What is owed, what the
profile says and what the tests tag are read through the gates' own functions
(clean-ai-engineering/tools/gates.py), so the sheet and the gates cannot differ
on those.

It is stricter than the harness gate in one way: an accepted gap is not
coverage, so a required item left as a gap blocks "production grade".
"""

# One report script, mostly HTML: line length and function size are not checked here.
# ruff: noqa: E501, C901, PLR0912, PLR0915

from __future__ import annotations

import datetime as dt
import html
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
GATES_PY = REPO.parent / "clean-ai-engineering" / "tools" / "gates.py"

# status -> (label, does it block a required item)
STATUSES: dict[str, tuple[str, bool]] = {
    "failing": ("Test failing", True),
    "open": ("No answer", True),
    "gap": ("Recorded gap", True),
    "scenario_only": ("Old scenario run only", True),
    "test": ("Test passes (local)", False),
    "na": ("Not applicable", False),
    "not_owed": ("Not owed by this agent", False),
}


def classify(*, owed: bool, na: bool, gap: bool, passed: bool, failed: bool, scenario: bool) -> str:
    """One status for one item. A recorded gap wins over a passing test: the
    profile says the concern is not met, whatever a tagged test covers."""
    if not owed:
        return "not_owed"
    if na:
        return "na"
    if failed:
        return "failing"
    if gap:
        return "gap"
    if passed:
        return "test"
    return "scenario_only" if scenario else "open"


def blocks(level: str, status: str) -> bool:
    return level == "MUST" and STATUSES[status][1]


def load_gates() -> Any:
    spec = importlib.util.spec_from_file_location("gates", GATES_PY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["gates"] = module
    spec.loader.exec_module(module)
    return module


def scenario_ids(path: Path) -> set[str]:
    """Ids discharged by passing scenarios in the last behaviour report."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("passed") is True:
                found.update(node.get("discharges") or [])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    if path.exists():
        walk(json.loads(path.read_text()))
    return found


def rows(junit: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    g = load_gates()
    cfg = g.load_yaml(REPO / "gates.yaml")
    profile = g.resolve_profile(REPO / cfg["profile"])
    aoas = g.load_yaml((REPO / cfg["aoas"]).resolve())
    conformance = aoas.get("conformance") or {}
    shapes = sorted(
        set(conformance.get("archetypes") or [])
        | set((profile.get("subject") or {}).get("archetypes") or [])
    )
    catalog = g.catalog_entries()
    owed_ahc = {c["id"] for c in g.owed_capabilities(shapes)}
    gaps = {x["capability"]: x for x in profile.get("accepted_gaps") or []}
    na = {x["capability"]: x for x in profile.get("not_applicable") or []}
    excluded = {x["id"]: x for x in (conformance.get("aac") or {}).get("excluded") or []}
    passed, failed, tests = g.junit_evidence(junit)
    behaviour = REPO / "reports" / "gates" / "behaviour.json"
    scenarios = scenario_ids(behaviour)
    layers = cfg["structure"]["layers"]

    out: list[dict[str, Any]] = []
    for cid, entry in sorted(catalog.items()):
        if entry.get("status") == "withdrawn":
            continue
        ahc = cid.startswith("AHC-")
        if ahc:
            owed = cid in owed_ahc
            not_applicable = cid in na and bool(entry.get("applies_when"))
            reason = (na.get(cid) or gaps.get(cid) or {}).get("reason", "")
        else:
            owed = bool(set(entry.get("archetypes") or []) & set(shapes))
            not_applicable = cid in excluded
            reason = (excluded.get(cid) or gaps.get(cid) or {}).get("reason", "")
        status = classify(
            owed=owed,
            na=not_applicable,
            gap=cid in gaps,
            passed=cid in passed,
            failed=cid in failed,
            scenario=cid in scenarios,
        )
        where = []
        for layer in entry.get("layers") or []:
            value = layers.get(layer)
            for item in value if isinstance(value, list) else [value]:
                if item:
                    where.append(f"{layer} {str(item).split('src/')[-1]}")
        review = str((gaps.get(cid) or {}).get("review", ""))
        out.append(
            {
                "id": cid,
                "catalog": "AHC" if ahc else "AAC",
                "title": " ".join(str(entry.get("title", "")).split()),
                "level": entry.get("level", ""),
                "area": entry.get("concern") or entry.get("dimension") or "",
                "status": status,
                "where": where,
                "tests": sorted(passed.get(cid, set()) | failed.get(cid, set())),
                "reason": " ".join(str(reason).split()) if status in ("gap", "na") else "",
                "review": review,
            }
        )
    # AHC says which AAC obligations a capability serves. Shown as a lead for
    # whoever closes the row, never counted as proof of the obligation.
    proven = {r["id"] for r in out if r["status"] == "test"}
    for r in out:
        r["related"] = sorted(
            i for i in proven if r["id"] in (catalog[i].get("discharges") or [])
        ) if r["catalog"] == "AAC" and r["status"] in ("open", "scenario_only") else []
    meta = {"shapes": shapes, "tests": tests, "behaviour": behaviour}
    return out, meta


def render(items: list[dict[str, Any]], meta: dict[str, Any], today: str) -> str:
    esc = html.escape
    owed = [r for r in items if r["status"] != "not_owed"]
    blocking = [r for r in items if blocks(r["level"], r["status"])]
    overdue = [r for r in items if r["status"] == "gap" and r["review"] and r["review"] < today]

    summary = []
    for name in ("AHC", "AAC"):
        mine = [r for r in owed if r["catalog"] == name]
        for level in ("MUST", "SHOULD", "MAY"):
            counts = Counter(r["status"] for r in mine if r["level"] == level)
            if counts:
                cells = "".join(f"<td>{counts.get(s, 0)}</td>" for s in STATUSES if s != "not_owed")
                summary.append(f"<tr><td>{name}</td><td>{level}</td><td>{sum(counts.values())}</td>{cells}</tr>")
    heads = "".join(f"<th>{label}</th>" for s, (label, _) in STATUSES.items() if s != "not_owed")

    order = list(STATUSES)
    rank = {"MUST": 0, "SHOULD": 1, "MAY": 2}
    body = []
    for r in sorted(items, key=lambda r: (order.index(r["status"]), rank.get(r["level"], 3), r["id"])):
        proof = r["reason"]
        if r["review"] and r["status"] == "gap":
            proof += f" (review {r['review']}{', overdue' if r['review'] < today else ''})"
        if r["related"]:
            proof += f"Related AHC items with a passing test (not counted): {', '.join(r['related'])}"
        tests = ""
        if r["tests"]:
            names = "<br>".join(esc(t) for t in r["tests"])
            tests = f"<details><summary>{len(r['tests'])} tagged test(s)</summary>{names}</details>"
        azure = "" if r["status"] in ("na", "not_owed") else "Not checked"
        body.append(
            f'<tr class="{r["status"]}" data-s="{r["status"]}" data-l="{r["level"]}" data-c="{r["catalog"]}">'
            f"<td>{r['id']}</td><td>{esc(r['title'])}<small>{esc(r['area'])}</small></td>"
            f"<td>{r['level']}</td><td><b>{STATUSES[r['status']][0]}</b></td>"
            f"<td>{'<br>'.join(esc(w) for w in r['where'])}</td>"
            f"<td>{esc(proof)}{tests}</td><td>{azure}</td></tr>"
        )

    def options(values: list[tuple[str, str]]) -> str:
        return '<option value="">All</option>' + "".join(f'<option value="{v}">{t}</option>' for v, t in values)

    verdict = "No" if blocking else "Not yet shown"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>FNOL concern sheet</title>
<style>
body{{background:#fff;color:#1a1a1a;font:14px/1.5 system-ui,sans-serif;margin:24px;max-width:1400px}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}
td,th{{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f5f5f5}} small{{display:block;color:#666}}
.verdict{{border-left:6px solid #b42318;padding:8px 14px;background:#fef3f2}}
tr.failing td:nth-child(4),tr.open td:nth-child(4),tr.gap td:nth-child(4),tr.scenario_only td:nth-child(4){{color:#b42318}}
tr.test td:nth-child(4){{color:#067647}} tr.na,tr.not_owed{{color:#777}}
details{{color:#555;font-size:12px}} select{{margin-right:16px}}
</style>
<h1>FNOL concern sheet</h1>
<p>Motor claims agent, current Azure binding (pattern 12). Built {today} by
<code>scripts/concern_sheet.py</code>. Agent shapes: {", ".join(meta["shapes"])}.</p>
<div class="verdict"><b>Production grade: {verdict}.</b>
{len(blocking)} required (MUST) items are not covered. {len(overdue)} recorded gaps are past their review date.</div>
<h2>What this sheet does and does not show</h2>
<ul>
<li>"Test passes (local)" means a test tagged with the item passed on a Mac ({meta["tests"]} tests read).
Nobody has yet reviewed whether each test really checks its item.</li>
<li>Nothing here was checked on live Azure.</li>
<li>"No answer" means no test names the item and the profile says nothing. The agent may still do it.</li>
<li>"Where" is the module for the item's layer. It is not proof that the module meets the item.</li>
<li>"Old scenario run only" means the only evidence is the scenario report saved earlier, which was not re-run.</li>
<li>AAC items are counted by agent shape. Items owed only because of how something is graded
(the AAC mechanism rule) are not added, so the AAC list of owed items may be short.</li>
</ul>
<h2>Owed items</h2>
<table><tr><th>Catalog</th><th>Level</th><th>Owed</th>{heads}</tr>{"".join(summary)}</table>
<h2>All {len(items)} items</h2>
<p>Status <select id="s">{options([(k, v[0]) for k, v in STATUSES.items()])}</select>
Level <select id="l">{options([(v, v) for v in ("MUST", "SHOULD", "MAY")])}</select>
Catalog <select id="c">{options([(v, v) for v in ("AHC", "AAC")])}</select>
<span id="n"></span></p>
<table id="t"><tr><th>ID</th><th>Concern</th><th>Level</th><th>Status</th><th>Where</th>
<th>Evidence or reason</th><th>On Azure</th></tr>{"".join(body)}</table>
<script>
const f=()=>{{let n=0;for(const r of document.querySelectorAll('#t tr[data-s]')){{
const ok=['s','l','c'].every(k=>{{const v=document.getElementById(k).value;return !v||r.dataset[k]===v}});
r.hidden=!ok;if(ok)n++}}document.getElementById('n').textContent=n+' shown'}};
for(const k of ['s','l','c'])document.getElementById(k).onchange=f;f();
</script></html>
"""


def main() -> None:
    items, meta = rows(Path(sys.argv[1]))
    today = dt.date.today().isoformat()
    (REPO / "docs" / "CONCERNS.html").write_text(render(items, meta, today))
    for name in ("AHC", "AAC"):
        mine = [r for r in items if r["catalog"] == name]
        print(name, len(mine), "items")
        for level in ("MUST", "SHOULD", "MAY"):
            print(" ", level, dict(Counter(r["status"] for r in mine if r["level"] == level)))
    print("blocking", sum(blocks(r["level"], r["status"]) for r in items))
    print("overdue gaps", sum(r["status"] == "gap" and "" < r["review"] < today for r in items))
    unanswered = [r for r in items if r["catalog"] == "AAC" and r["status"] == "open"]
    print("AAC unanswered", len(unanswered), "of which with related AHC test", sum(bool(r["related"]) for r in unanswered))
    for r in items:
        if blocks(r["level"], r["status"]):
            print(r["id"], r["status"], r["title"])


if __name__ == "__main__":
    main()
