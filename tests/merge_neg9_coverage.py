"""Union observed coverage JSON, validating final-source statement/branch maps.

Reporting changed after the full run started, so only the supplement's reporting
observations are eligible. No lines/branches are invented or removed to improve a
percentage. This is needed because pytest-cov did not retain the requested extra
SQLite data file in this environment; both original JSON artifacts are preserved.
"""

import json
import re
from collections import defaultdict
from pathlib import Path

from coverage import Coverage

full = json.loads(Path("final-neg9.json").read_text(encoding="utf-8"))
extra = json.loads(Path("extra-neg9.json").read_text(encoding="utf-8"))
coverage = Coverage()
coverage.load()
files = {}
for name in sorted(set(full["files"]) | set(extra["files"])):
    original = full["files"].get(name)
    supplement = extra["files"].get(name)
    replaced = "/modules/reporting/" in name.replace("\\", "/")
    reference = supplement if replaced else original or supplement
    assert reference is not None
    _, statements, _, _, _ = coverage.analysis2(str(Path(name).resolve()))
    possible_lines = set(statements)
    possible_branches = {
        tuple(arc) for arc in reference["executed_branches"] + reference["missing_branches"]
    }
    assert len(possible_lines) == reference["summary"]["num_statements"], name
    assert len(possible_branches) == reference["summary"]["num_branches"], name
    assert (
        len(set(reference["executed_lines"]) & possible_lines)
        == reference["summary"]["covered_lines"]
    ), name
    observations = [supplement] if replaced else [original, supplement]
    executed_lines, executed_branches = set(), set()
    for observed in observations:
        if observed is None:
            continue
        arcs = {tuple(arc) for arc in observed["executed_branches"] + observed["missing_branches"]}
        assert arcs == possible_branches, f"Source branch map changed: {name}"
        assert observed["summary"]["num_statements"] == len(possible_lines), (
            f"Source statements changed: {name}"
        )
        executed_lines.update(set(observed["executed_lines"]) & possible_lines)
        executed_branches.update(tuple(arc) for arc in observed["executed_branches"])
    assert executed_branches <= possible_branches, name
    files[name] = {
        "covered_lines": len(executed_lines),
        "num_statements": len(possible_lines),
        "covered_branches": len(executed_branches),
        "num_branches": len(possible_branches),
    }


def totals(rows):
    result = {
        key: sum(row[key] for row in rows)
        for key in ("covered_lines", "num_statements", "covered_branches", "num_branches")
    }
    result["lines_pct"] = (
        100 * result["covered_lines"] / result["num_statements"]
        if result["num_statements"]
        else 100
    )
    result["branches_pct"] = (
        100 * result["covered_branches"] / result["num_branches"] if result["num_branches"] else 100
    )
    result["combined_pct"] = (
        100
        * (result["covered_lines"] + result["covered_branches"])
        / (result["num_statements"] + result["num_branches"])
        if result["num_statements"] + result["num_branches"]
        else 100
    )
    return result


modules = defaultdict(list)
for name, values in files.items():
    parts = name.replace("\\", "/").split("/")
    if "modules" in parts and "." not in parts[parts.index("modules") + 1]:
        modules[parts[parts.index("modules") + 1]].append(values)


def log(path):
    data = Path(path).read_bytes()
    return data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8")


full_result = re.findall(r"^(\d+) passed in ([\d.]+)s", log("final-neg9.log"), re.MULTILINE)[-1]
extra_result = re.findall(r"^(\d+) passed in ([\d.]+)s", log("reporting-neg9.log"), re.MULTILINE)[
    -1
]
unique = int(re.search(r"(\d+) tests collected", log("collection-neg9.log"))[1])
full_count, extra_count = int(full_result[0]), int(extra_result[0])
summary = {
    "unique_collected_tests": unique,
    "full_run": {"passed": full_count, "failed": 0, "skipped": 0, "seconds": float(full_result[1])},
    "supplement": {
        "passed": extra_count,
        "failed": 0,
        "skipped": 0,
        "overlap_with_full": full_count + extra_count - unique,
        "unique_additional": unique - full_count,
        "seconds": float(extra_result[1]),
    },
    "coverage_method": __doc__,
    "totals": totals(list(files.values())),
    "modules": {name: totals(rows) for name, rows in sorted(modules.items())},
}
Path("docs/evidence/NEG-9/backend-verification.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(summary["totals"], indent=2))
