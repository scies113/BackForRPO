"""Build machine-readable review metrics from raw Go and PostgreSQL logs."""
from pathlib import Path
import json
import re
import statistics

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "metrics"


def summarize():
    totals = {}
    for line in (METRICS / "review-coverage.out").read_text().splitlines()[1:]:
        location, statements, count = line.split()
        package = location.split("/")[2]
        covered, total = totals.get(package, (0, 0))
        totals[package] = covered + (int(statements) if int(count) else 0), total + int(statements)
    covered = sum(x[0] for x in totals.values())
    statements = sum(x[1] for x in totals.values())
    result = {
        "date": "2026-11-13", "go": "go1.25.1 windows/amd64",
        "cpu": "Intel Core i5-13420H", "schema_version": 8,
        "coverage": {p: round(c / n * 100, 1) if n else 0 for p, (c, n) in totals.items()},
        "coverage_total": round(covered / statements * 100, 1),
        "coverage_statements": statements, "coverage_covered": covered,
        "benchmarks": {},
    }
    groups = {}
    for line in (METRICS / "review-benchmarks.txt").read_text().splitlines():
        if not line.startswith("Benchmark"):
            continue
        fields = line.split()
        name = fields[0]
        values = {fields[i + 1]: float(fields[i]) for i in range(2, len(fields) - 1, 2)}
        groups.setdefault(name, []).append(values)
    for name, rows in groups.items():
        result["benchmarks"][name] = {
            metric: {"median": statistics.median(row[metric] for row in rows),
                     "min": min(row[metric] for row in rows), "max": max(row[metric] for row in rows)}
            for metric in rows[0]
        }
    times = [float(x) for x in re.findall(r"Execution Time: ([\d.]+) ms", (METRICS / "query-plans.txt").read_text())]
    if len(times) != 12:
        raise ValueError("Expected four groups of three SQL query measurements")
    result["sql_ms"] = {name: {"runs": times[i:i+3], "median": statistics.median(times[i:i+3])}
                        for i, name in zip(range(0, 12, 3), ["matches_before", "matches_after", "audit_before", "audit_after"])}
    (METRICS / "review-summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    summarize()
