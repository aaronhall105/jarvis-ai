"""Render honest staging coverage; missing/failed scenarios never become green."""

from __future__ import annotations
import html
from tools.supervised_development_staging import SCENARIOS


def summary(results):
    by_id = {}
    for row in results:
        name = row.get("scenario")
        if name not in SCENARIOS or name in by_id:
            raise ValueError("duplicate_or_unknown_scenario_report")
        by_id[name] = row
    rows = []
    for name in SCENARIOS:
        record = by_id.get(name, {"status": "NOT_RUN"})
        events = record.get("events", [])
        failed = next(
            (e for e in events if e.get("event") == "assertion" and e.get("passed") is not True),
            None,
        )
        final = events[-1] if events else {}
        reason = (failed or {}).get("name") or final.get("error") or record.get("error") or ""
        rows.append(
            {
                "scenario": name,
                "status": record["status"],
                "failure": str(reason)[-4000:],
                "seconds": final.get("elapsed_seconds"),
                "assertions": final.get("assertion_count", 0),
            }
        )
    return {
        "status": "PASS" if all(r["status"] == "PASS" for r in rows) else "BLOCKED",
        "passed": sum(r["status"] == "PASS" for r in rows),
        "required": len(SCENARIOS),
        "scenarios": rows,
        "actual_provider_spend_usd": 0,
        "cost_note": "Fixture ledger amounts are simulated; production spending is untouched.",
        "authority": "Isolated replica evidence only. No merge, production signing, release, or deployment authority.",
    }


def render(results, *, overall_status=None, overall_error=""):
    value = summary(results)
    if overall_status is not None and overall_status != "PASS":
        value["status"] = "BLOCKED"
    e = lambda v: html.escape(str(v), quote=True)
    rows = "".join(
        "<tr><td>"
        + e(r["scenario"].replace("_", " "))
        + "</td><td>"
        + e(r["status"])
        + "</td><td>"
        + e(r["seconds"] if r["seconds"] is not None else "—")
        + "</td><td><pre>"
        + e(r["failure"])
        + "</pre></td></tr>"
        for r in value["scenarios"]
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Jarvis staging qualification</title><style>body{font:1rem/1.5 system-ui;max-width:90rem;margin:2rem auto;padding:1rem;background:#f8fafc;color:#172033}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.7rem;border:1px solid #aab4c4;vertical-align:top}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0}caption{text-align:left;font-weight:bold;padding:1rem 0}</style>"
        "<main><h1>Jarvis staging: "
        + e(value["status"])
        + "</h1><pre>"
        + e(overall_error)
        + "</pre><p>"
        + e(value["passed"])
        + " of 21 scenarios passed. Actual model spending: $0.</p>"
        "<p>"
        + e(value["cost_note"])
        + "</p><p>"
        + e(value["authority"])
        + "</p><table><caption>Qualification coverage</caption>"
        '<thead><tr><th scope="col">Scenario</th><th scope="col">Status</th><th scope="col">Seconds</th><th scope="col">Failure detail</th></tr></thead><tbody>'
        + rows
        + "</tbody></table></main></html>"
    )
