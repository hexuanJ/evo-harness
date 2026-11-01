from __future__ import annotations

import re
from typing import Any


class GraphVerifierError(ValueError):
    """Raised when a verifier check specification is invalid."""


def resolve_state_path(context: dict[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = context
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _length(value: Any) -> int:
    if isinstance(value, (str, list, tuple, dict)):
        return len(value)
    raise GraphVerifierError(f"value has no length: {type(value).__name__}")


def evaluate_check(context: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    name = str(check.get("name") or check.get("path") or "check")
    path = str(check.get("path", ""))
    op = str(check.get("op", "exists"))
    expected = check.get("value")

    def result(passed: bool, details: str) -> dict[str, Any]:
        return {
            "name": name,
            "path": path,
            "op": op,
            "passed": passed,
            "details": details,
        }

    if not path:
        return result(False, "check path is empty")

    found, value = resolve_state_path(context, path)
    if not found:
        return result(False, "path not found")

    if op == "exists":
        passed = value is not None and value != ""
        return result(passed, f"value={value!r}")

    if op == "equals":
        passed = value == expected
        return result(passed, f"expected={expected!r}, actual={value!r}")

    if op == "not_equals":
        passed = value != expected
        return result(passed, f"not-expected={expected!r}, actual={value!r}")

    if op == "contains":
        if not isinstance(value, (str, list, tuple, dict)):
            return result(False, f"type {type(value).__name__} does not support contains")
        passed = expected in value
        return result(passed, f"expected-in={expected!r}, actual={value!r}")

    if op == "not_contains":
        if not isinstance(value, (str, list, tuple, dict)):
            return result(False, f"type {type(value).__name__} does not support not_contains")
        passed = expected not in value
        return result(passed, f"not-expected-in={expected!r}, actual={value!r}")

    if op in {"len_equals", "len_gte", "len_lte"}:
        actual_length = _length(value)
        if op == "len_equals":
            passed = actual_length == expected
        elif op == "len_gte":
            passed = actual_length >= expected
        else:
            passed = actual_length <= expected
        return result(passed, f"expected length={expected}, actual length={actual_length}")

    if op == "regex":
        passed = isinstance(value, str) and re.search(str(expected), value) is not None
        return result(passed, f"pattern={expected!r}, actual={value!r}")

    return result(False, f"unknown op: {op}")


def run_verifier_checks(
    context: dict[str, Any],
    checks: list[dict[str, Any]],
) -> dict[str, Any]:
    results = [evaluate_check(context, check) for check in checks]
    failures = [item for item in results if not item["passed"]]
    return {
        "status": "pass" if not failures else "fail",
        "results": results,
        "failures": failures,
    }
