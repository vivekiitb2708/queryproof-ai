"""Plain-text view of a diff report."""


def _cell(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, dict):
        return value["$decimal"]
    return repr(value) if isinstance(value, str) else str(value)


def _table(columns, rows) -> str:
    grid = [[str(c) for c in columns], *([_cell(v) for v in row] for row in rows)]
    widths = [max(map(len, column)) for column in zip(*grid)]
    lines = ["  " + "  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in grid]
    lines.insert(1, "  " + "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def _answer(title: str, answer: dict) -> str:
    if "error" in answer:
        return f"{title}: error: {answer['error']}"
    if not answer["rows"]:
        return f"{title}: no rows"
    return f"{title}:\n{_table(answer['columns'], answer['rows'])}"


def render_text(report: dict) -> str:
    parts = [f"{report['verdict']}: {report['message']}"]
    example = report.get("counterexample")
    if example:
        used = [t for t in example["tables"] if t["rows"]]
        empty = [t["name"] for t in example["tables"] if not t["rows"]]
        parts.append("With this data:")
        parts += [f"{t['name']}\n{_table(t['columns'], t['rows'])}" for t in used]
        if example.get("parameters"):
            parts.append("With " + ", ".join(f"${n} = {_cell(v)}" for n, v in enumerate(example["parameters"], 1)))
        if empty:
            parts.append("Empty tables: " + ", ".join(empty))
        parts += [_answer("Old query returns", example["old"]), _answer("New query returns", example["new"])]
    notes = list(report.get("assumptions", ()))
    if report.get("column_names_differ") and report["verdict"] in ("PASS", "INCONCLUSIVE"):
        notes.append("The column names differ. This was not counted as a difference.")
    if report["verdict"] == "PASS" and report.get("datasets_unstable"):
        notes.append(f"{report['datasets_unstable']} databases were skipped because the SQL leaves row order open.")
    if report.get("datasets_failed"):
        notes.append(f"{report['datasets_failed']} databases were skipped because the old query stopped with an error on them.")
    if "time_zone" in report:
        notes.append(f"Session time zone {report['time_zone']}, collation {report['collation']}.")
    if "engine" in report:
        notes.append(f"{report['engine']}, seed {report['seed']}, up to {report['max_rows_per_table']} rows per table, "
                     f"row order {'checked' if report['order_checked'] else 'ignored'}.")
        notes.append(report["scope"])
    if notes:
        parts.append("\n".join("Note: " + n for n in notes))
    return "\n\n".join(parts)
