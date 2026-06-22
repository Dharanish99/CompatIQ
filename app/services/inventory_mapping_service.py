"""
Map approved document rules against the active PostgreSQL inventory snapshot.

This service intentionally reads inventory from Postgres only. It does not load
the legacy local JSON inventory file; that file is only used by the seed API to
populate inventory tables.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import InventoryComponent, InventoryDevice, InventorySnapshot, RuleCandidate
from app.repositories.inventory_repository import InventoryRepository


ACTIVE_RULE_STATUSES = {"approved", "staged", "edited"}


@dataclass
class InventoryRuleMapping:
    snapshot_id: str
    candidate_id: int
    document_id: str
    device_id: str
    hostname: str | None
    rule_id: str | None
    status: str
    condition_matched: bool
    matched_component_ids: list[str] = field(default_factory=list)
    missing_requirements: list[dict] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    is_mock: bool = False


@dataclass
class InventoryMappingResult:
    snapshot: InventorySnapshot | None
    devices: list[InventoryDevice] = field(default_factory=list)
    components_by_device: dict[str, list[InventoryComponent]] = field(default_factory=dict)
    mappings: list[InventoryRuleMapping] = field(default_factory=list)
    candidates_evaluated: int = 0
    candidates_skipped: int = 0
    warnings: list[str] = field(default_factory=list)


def build_inventory_rule_mappings(candidates: list[RuleCandidate], db: Session) -> InventoryMappingResult:
    repo = InventoryRepository(db)
    snapshot = repo.get_active_snapshot()
    if snapshot is None:
        return InventoryMappingResult(
            snapshot=None,
            warnings=["No active PostgreSQL inventory snapshot is loaded; inventory KB/KG mapping skipped."],
        )

    devices = repo.list_devices(snapshot_id=snapshot.snapshot_id, limit=1000)
    components_by_device = {
        device.device_id: repo.list_components_for_device(device.device_id)
        for device in devices
    }
    result = InventoryMappingResult(
        snapshot=snapshot,
        devices=devices,
        components_by_device=components_by_device,
    )

    for candidate in candidates:
        if candidate.review_status not in ACTIVE_RULE_STATUSES:
            result.candidates_skipped += 1
            continue

        conditions = _candidate_items(candidate, "conditions")
        requirements = _candidate_items(candidate, "requirements")
        if not requirements:
            result.candidates_skipped += 1
            continue

        result.candidates_evaluated += 1
        condition_logic = (candidate.condition_logic or _normalized_payload(candidate).get("condition_logic") or "AND").upper()

        for device in devices:
            comps = components_by_device.get(device.device_id, [])
            condition_matched, condition_matches = _conditions_match(conditions, condition_logic, device, comps)
            if not condition_matched:
                continue

            status, matched_ids, missing, details = _evaluate_requirements(requirements, device, comps)
            result.mappings.append(InventoryRuleMapping(
                snapshot_id=snapshot.snapshot_id,
                candidate_id=candidate.candidate_id,
                document_id=candidate.document_id,
                device_id=device.device_id,
                hostname=device.hostname,
                rule_id=candidate.rule_id,
                status=status,
                condition_matched=True,
                matched_component_ids=matched_ids,
                missing_requirements=missing,
                details={
                    **details,
                    "condition_logic": condition_logic,
                    "condition_matches": condition_matches,
                    "rule_type": candidate.rule_type,
                    "severity": candidate.severity,
                    "review_status": candidate.review_status,
                },
                is_mock=snapshot.source_type == "mock",
            ))

    return result


def _normalized_payload(candidate: RuleCandidate) -> dict:
    if isinstance(candidate.normalized_rule_json, dict):
        return candidate.normalized_rule_json
    return {}


def _candidate_items(candidate: RuleCandidate, key: str) -> list[dict]:
    payload = _normalized_payload(candidate)
    raw = payload.get(key)
    if raw is None:
        raw = candidate.conditions_json if key == "conditions" else candidate.requirement_json
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _conditions_match(
    conditions: list[dict],
    logic: str,
    device: InventoryDevice,
    components: list[InventoryComponent],
) -> tuple[bool, list[dict]]:
    real_conditions = [
        item for item in conditions
        if not (
            _norm(item.get("component_type")) == "unknown"
            and _norm(item.get("operator")) in {"installed", "exists", ""}
            and not item.get("value_raw")
            and not item.get("version_raw")
        )
    ]
    if not real_conditions:
        return True, []

    matches: list[dict] = []
    bools: list[bool] = []
    for item in real_conditions:
        ok, matched = _item_matches_inventory(item, device, components)
        bools.append(ok)
        if ok:
            matches.append({
                "condition_id": item.get("condition_id"),
                "component_type": item.get("component_type"),
                "matched": matched,
            })

    return (any(bools) if logic == "OR" else all(bools)), matches


def _evaluate_requirements(
    requirements: list[dict],
    device: InventoryDevice,
    components: list[InventoryComponent],
) -> tuple[str, list[str], list[dict], dict]:
    matched_ids: list[str] = []
    missing: list[dict] = []
    evaluations: list[dict] = []
    has_violation = False
    has_unknown = False

    for req in requirements:
        ok, matched = _item_matches_inventory(req, device, components)
        operator = _norm(req.get("operator") or req.get("requirement_kind"))
        negative = operator in {"!=", "not_in", "not_supported", "must_not", "not_allowed"}

        if negative:
            satisfied = not ok
            if ok:
                has_violation = True
                missing.append({"requirement": req, "reason": "not_allowed_present", "matched": matched})
        else:
            satisfied = ok
            if not ok:
                has_violation = True
                missing.append({"requirement": req, "reason": "requirement_not_met"})

        if ok and isinstance(matched, dict) and matched.get("component_instance_id"):
            matched_ids.append(str(matched["component_instance_id"]))
        if not ok and _requires_observed_value(req):
            has_unknown = True

        evaluations.append({
            "requirement_id": req.get("requirement_id"),
            "component_type": req.get("component_type"),
            "operator": req.get("operator"),
            "version_raw": req.get("version_raw"),
            "value_raw": req.get("value_raw"),
            "satisfied": satisfied,
            "matched": matched,
        })

    if has_violation and has_unknown:
        status = "unknown"
    elif has_violation:
        status = "violates"
    else:
        status = "compliant"

    return status, sorted(set(matched_ids)), missing, {"evaluations": evaluations}


def _item_matches_inventory(
    item: dict,
    device: InventoryDevice,
    components: list[InventoryComponent],
) -> tuple[bool, dict | None]:
    component_type = _norm(item.get("component_type"))
    if component_type in {"device_model", "model", "device", "device_type", "device_family"}:
        return _device_matches(item, device)

    candidates = [comp for comp in components if _component_identity_matches(item, comp)]
    if not candidates and component_type == "os":
        return _device_os_matches(item, device)

    for comp in candidates:
        if _operator_matches(item, comp):
            return True, _component_payload(comp)
    return False, _component_payload(candidates[0]) if candidates else None


def _component_identity_matches(item: dict, comp: InventoryComponent) -> bool:
    wanted_type = _norm(item.get("component_type"))
    if wanted_type and wanted_type != "unknown" and wanted_type not in {
        _norm(comp.component_type),
        _norm(comp.component_family),
    }:
        if wanted_type == "network_adapter" and _norm(comp.component_type) in {"nic", "adapter"}:
            pass
        else:
            return False

    needles = [
        item.get("component_name"),
        item.get("component_family"),
        item.get("value_raw"),
        item.get("value_normalized"),
        item.get("vendor"),
    ]
    needles = [str(v) for v in needles if v not in (None, "", "os", "network_os")]
    if not needles:
        return True

    haystack = _inventory_text(comp)
    return any(_loose_contains(haystack, needle) for needle in needles)


def _operator_matches(item: dict, comp: InventoryComponent) -> bool:
    operator = _norm(item.get("operator") or item.get("requirement_kind") or "installed")
    required_version = item.get("version_normalized") or item.get("version_raw")
    required_value = item.get("value_normalized") if item.get("value_normalized") is not None else item.get("value_raw")

    if operator in {"installed", "exists", "required_present", ""}:
        return True

    observed_version = comp.version_normalized or comp.version_raw
    if required_version and observed_version:
        cmp_value = _compare_versions(str(observed_version), str(required_version))
        if cmp_value is not None:
            return _compare_by_operator(cmp_value, operator)

    observed_value = comp.value_normalized if comp.value_normalized is not None else comp.value_raw
    if required_value is not None and observed_value is not None:
        same = _norm(required_value) == _norm(observed_value) or _loose_contains(str(observed_value), str(required_value))
        if operator in {"==", "matches", "in", "exact_version"}:
            return same
        if operator in {"!=", "not_in", "not_allowed", "must_not"}:
            return not same

    if required_version and not observed_version:
        return False
    return True


def _device_matches(item: dict, device: InventoryDevice) -> tuple[bool, dict | None]:
    value = item.get("value_normalized") or item.get("value_raw") or item.get("component_name")
    haystack = " ".join(str(v) for v in [
        device.device_type,
        device.product_line,
        device.vendor,
        device.model,
        device.hostname,
        device.os_name,
        device.os_version,
        " ".join(device.tags_json or []),
    ] if v)
    ok = _loose_contains(haystack, str(value)) if value else True
    return ok, _device_payload(device) if ok else None


def _device_os_matches(item: dict, device: InventoryDevice) -> tuple[bool, dict | None]:
    value = item.get("value_raw") or item.get("component_name")
    version = item.get("version_normalized") or item.get("version_raw")
    haystack = f"{device.os_name or ''} {device.os_version or ''}"
    name_ok = _loose_contains(haystack, str(value)) if value else True
    if not name_ok:
        return False, None
    if version and device.os_version:
        cmp_value = _compare_versions(device.os_version, str(version))
        if cmp_value is not None and not _compare_by_operator(cmp_value, _norm(item.get("operator") or "==")):
            return False, _device_payload(device)
    return True, _device_payload(device)


def _requires_observed_value(item: dict) -> bool:
    return bool(item.get("version_raw") or item.get("version_normalized") or item.get("value_raw") or item.get("value_normalized"))


def _component_payload(comp: InventoryComponent | None) -> dict | None:
    if comp is None:
        return None
    return {
        "component_instance_id": comp.component_instance_id,
        "device_id": comp.device_id,
        "component_type": comp.component_type,
        "component_name": comp.component_name,
        "component_family": comp.component_family,
        "vendor": comp.vendor,
        "version_raw": comp.version_raw,
        "version_normalized": comp.version_normalized,
        "value_raw": comp.value_raw,
        "value_normalized": comp.value_normalized,
        "install_state": comp.install_state,
    }


def _device_payload(device: InventoryDevice) -> dict:
    return {
        "device_id": device.device_id,
        "hostname": device.hostname,
        "vendor": device.vendor,
        "model": device.model,
        "device_type": device.device_type,
        "os_name": device.os_name,
        "os_version": device.os_version,
    }


def _inventory_text(comp: InventoryComponent) -> str:
    return " ".join(str(v) for v in [
        comp.component_type,
        comp.component_name,
        comp.component_family,
        comp.vendor,
        comp.version_raw,
        comp.version_normalized,
        comp.value_raw,
        comp.value_normalized,
    ] if v).lower()


def _loose_contains(haystack: str, needle: str) -> bool:
    h = _norm_text(haystack)
    n = _norm_text(needle)
    if not n:
        return True
    if n in h:
        return True
    tokens = [tok for tok in n.split() if len(tok) > 1]
    return bool(tokens) and all(tok in h for tok in tokens)


def _norm(value: Any) -> str:
    return _norm_text(str(value or ""))


def _norm_text(value: str) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", value.lower()).strip()


def _compare_versions(observed: str, required: str) -> int | None:
    left = _version_parts(observed)
    right = _version_parts(required)
    if not left or not right:
        return None
    width = max(len(left), len(right))
    left += [0] * (width - len(left))
    right += [0] * (width - len(right))
    if left == right:
        return 0
    return 1 if left > right else -1


def _version_parts(value: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", value)]


def _compare_by_operator(cmp_value: int, operator: str) -> bool:
    if operator in {">=", "min_version"}:
        return cmp_value >= 0
    if operator in {">"}:
        return cmp_value > 0
    if operator in {"<=", "max_version"}:
        return cmp_value <= 0
    if operator in {"<"}:
        return cmp_value < 0
    if operator in {"!=", "not_in", "not_allowed", "must_not"}:
        return cmp_value != 0
    return cmp_value == 0
