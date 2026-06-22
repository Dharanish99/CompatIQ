"""Safe, deterministic version normalization/comparison for advisory scans."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class VersionCompareResult:
    status: str
    reason: str
    installed_normalized: str | None = None
    required_normalized: str | None = None
    comparison: int | None = None


def normalize_version(value: str | None) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    lowered = raw.lower().replace("build", " build ")
    build = re.search(r"\bbuild\s*(\d+(?:\.\d+)*)", lowered)
    h_release = re.search(r"\b(\d{2})h([12])\b", lowered)
    branch = re.search(r"\b(\d+)\.x\b", lowered)
    numbers = re.findall(r"\d+(?:\.\d+)*", lowered)
    if build:
        return f"build:{build.group(1)}"
    if h_release:
        return f"windows:{h_release.group(1)}.{h_release.group(2)}"
    if branch:
        return f"branch:{branch.group(1)}"
    if numbers:
        return numbers[0]
    return re.sub(r"\s+", " ", lowered)


def compare_versions(installed: str | None, required: str | None, operator: str | None = ">=") -> VersionCompareResult:
    if installed in (None, ""):
        return VersionCompareResult("unknown", "Installed version is missing.")
    if required in (None, "") and (operator or "").lower() not in {"installed", "exists", "not_supported"}:
        return VersionCompareResult("needs_review", "Required version/value is missing.", normalize_version(str(installed)), None)

    op = (operator or ">=").strip().lower()
    left = normalize_version(str(installed))
    right = normalize_version(str(required)) if required not in (None, "") else None
    if op in {"installed", "exists", "supports"}:
        return VersionCompareResult("pass", "Required component is installed.", left, right, 0)
    if op in {"not_supported", "not_in", "must_not", "not_allowed"}:
        return VersionCompareResult("blocked", "Unsupported component/configuration is present.", left, right, 0)
    if left is None or right is None:
        return VersionCompareResult("needs_review", "Version comparison is ambiguous.", left, right)

    cmp_value = _cmp(left, right)
    if cmp_value is None:
        same = left == right or left in right or right in left
        if op in {"==", "=", "exact_version", "in"}:
            return VersionCompareResult("pass" if same else "blocked", _reason(same, installed, required, op), left, right, 0 if same else None)
        if op in {"!=", "not_equals"}:
            return VersionCompareResult("blocked" if same else "pass", _reason(not same, installed, required, op), left, right, 0 if same else None)
        return VersionCompareResult("needs_review", f"Cannot reliably compare '{installed}' with '{required}'.", left, right)

    ok = _operator_ok(cmp_value, op)
    return VersionCompareResult("pass" if ok else "blocked", _reason(ok, installed, required, op), left, right, cmp_value)


def _cmp(left: str, right: str) -> int | None:
    if left.startswith("branch:") or right.startswith("branch:"):
        left_nums = [int(x) for x in re.findall(r"\d+", left)]
        right_nums = [int(x) for x in re.findall(r"\d+", right)]
        if left_nums and right_nums:
            return (left_nums[0] > right_nums[0]) - (left_nums[0] < right_nums[0])
        return None
    if left.startswith("windows:") or right.startswith("windows:") or left.startswith("build:") or right.startswith("build:"):
        return _numeric_cmp(left, right)
    if re.fullmatch(r"\d+(?:\.\d+)*", left) and re.fullmatch(r"\d+(?:\.\d+)*", right):
        return _numeric_cmp(left, right)
    return None


def _numeric_cmp(left: str, right: str) -> int | None:
    l_nums = [int(x) for x in re.findall(r"\d+", left)]
    r_nums = [int(x) for x in re.findall(r"\d+", right)]
    if not l_nums or not r_nums:
        return None
    width = max(len(l_nums), len(r_nums))
    l_nums += [0] * (width - len(l_nums))
    r_nums += [0] * (width - len(r_nums))
    return (l_nums > r_nums) - (l_nums < r_nums)


def _operator_ok(cmp_value: int, operator: str) -> bool:
    if operator in {">=", "min_version", "requires", "supports"}:
        return cmp_value >= 0
    if operator == ">":
        return cmp_value > 0
    if operator in {"<=", "max_version"}:
        return cmp_value <= 0
    if operator == "<":
        return cmp_value < 0
    if operator in {"!=", "not_equals"}:
        return cmp_value != 0
    return cmp_value == 0


def _reason(ok: bool, installed: str | None, required: str | None, operator: str) -> str:
    return f"Installed version {installed} {'satisfies' if ok else 'does not satisfy'} requirement {operator} {required}."
