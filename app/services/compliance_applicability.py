"""Rule applicability and component matching for deterministic compliance scans."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.db.models import InventoryComponent, InventoryDevice, RuleCandidate
from app.services.compliance_versioning import VersionCompareResult, compare_versions


COMPONENT_ALIASES: dict[str, set[str]] = {
    "tpm_firmware": {"tpm", "tpm firmware", "tpm fw", "trusted platform module"},
    "system_bios": {"bios", "system bios"},
    "platform_driver_pack": {"driver pack", "platform driver pack", "dell command update", "dcu"},
    "security_agent": {"security agent", "crowdstrike", "falcon", "falcon sensor"},
    "endpoint_management_agent": {"endpoint management agent", "intune", "ime", "management extension"},
    "enterprise_os": {"enterprise os", "windows", "windows 11", "windows server", "os"},
    "nic_firmware": {"nic", "nic firmware", "network adapter", "ethernet", "x710", "nvm"},
    "gpu_management_module": {"gpu", "nvidia", "vgpu", "nvidia vgpu"},
    "system_firmware": {"idrac", "idrac9", "system firmware", "firmware"},
}


@dataclass
class RequirementCheck:
    status: str
    severity: str
    finding_type: str
    reason: str
    requirement: dict
    component: InventoryComponent | None = None
    comparison: VersionCompareResult | None = None
    remediation: str | None = None
    confidence_score: float | None = None


@dataclass
class DeviceRuleEvaluation:
    status: str
    applicable: bool
    reason: str
    checks: list[RequirementCheck] = field(default_factory=list)
    applicability_trace: list[str] = field(default_factory=list)


ACTIVE_REVIEW_STATUSES = {"staged", "approved", "approved_for_next_stage", "reviewed", "edited"}


def candidate_is_usable(candidate: RuleCandidate, include_pending: bool = False) -> bool:
    status = (candidate.review_status or "").lower()
    if status in {"rejected", "discarded"}:
        return False
    return status in ACTIVE_REVIEW_STATUSES or (include_pending and status.startswith("pending"))


def evaluate_candidate_for_device(
    candidate: RuleCandidate,
    device: InventoryDevice,
    components: list[InventoryComponent],
    include_pending: bool = False,
) -> DeviceRuleEvaluation:
    if not candidate_is_usable(candidate, include_pending=include_pending):
        return DeviceRuleEvaluation("NOT_APPLICABLE", False, "Rule candidate is not usable for scans.")

    conditions = _items(_payload(candidate).get("conditions")) or _items(candidate.conditions_json)
    requirements = _items(_payload(candidate).get("requirements")) or _items(candidate.requirement_json)
    applies, trace = _conditions_apply(conditions, candidate.condition_logic, device, components)
    if not applies:
        return DeviceRuleEvaluation("NOT_APPLICABLE", False, "Rule conditions do not match this device.", [], trace)
    if not requirements:
        check = RequirementCheck(
            status="NEEDS_REVIEW",
            severity=_severity(candidate),
            finding_type="ambiguous_rule",
            reason="No machine-readable requirement was found for this reviewed/staged rule candidate.",
            requirement={},
            confidence_score=candidate.confidence_score,
        )
        return DeviceRuleEvaluation("NEEDS_REVIEW", True, check.reason, [check], trace)

    checks = [_evaluate_requirement(candidate, req, device, components) for req in requirements]
    status = aggregate_status([check.status for check in checks])
    return DeviceRuleEvaluation(status, True, _summary_reason(status, checks), checks, trace)


def aggregate_status(statuses: list[str]) -> str:
    priority = ["BLOCKED", "WARNING", "UNKNOWN", "NEEDS_REVIEW", "PASS", "NOT_APPLICABLE"]
    if not statuses:
        return "NEEDS_REVIEW"
    for item in priority:
        if item in statuses:
            return item
    return "NEEDS_REVIEW"


def canonical_component_type(value: Any) -> str:
    text = _norm(value)
    if not text:
        return "unknown"
    for canonical, aliases in COMPONENT_ALIASES.items():
        if text == canonical or text in {_norm(a) for a in aliases}:
            return canonical
        if any(alias and alias in text for alias in {_norm(a) for a in aliases}):
            return canonical
    return text.replace(" ", "_")


def _evaluate_requirement(
    candidate: RuleCandidate,
    req: dict,
    device: InventoryDevice,
    components: list[InventoryComponent],
) -> RequirementCheck:
    severity = _severity(candidate, req)
    operator = str(_first(req, "operator", "requirement_kind", "predicate") or "installed").lower()
    negative = operator in {"not_supported", "not_in", "must_not", "not_allowed", "!="} or "unsupported" in (
        (candidate.rule_type or "") + " " + (candidate.source_excerpt or "")
    ).lower()
    comp = _find_component(req, device, components)

    required_version = _first(req, "version_normalized", "version_raw", "required_version", "min_version")
    expected_value = _first(req, "value_normalized", "value_raw", "expected_value", "component_name")
    finding_type = "unsupported_configuration" if negative else "minimum_version_requirement" if required_version else "required_dependency"

    if comp is None:
        if negative:
            return RequirementCheck("PASS", severity, finding_type, "Unsupported configuration was not observed on this device.", req)
        return RequirementCheck("UNKNOWN", severity, finding_type, "Required inventory component is missing or not mapped.", req)

    observed = comp.version_normalized or comp.version_raw or comp.value_normalized or comp.value_raw
    if negative:
        cmp_result = compare_versions(observed, required_version or expected_value, "not_supported")
        return RequirementCheck(
            "BLOCKED",
            severity,
            finding_type,
            f"Unsupported configuration is present: {comp.component_name} {observed or ''}.".strip(),
            req,
            comp,
            cmp_result,
            _remediation_for(req, comp, candidate),
            candidate.confidence_score,
        )

    if required_version:
        cmp_result = compare_versions(comp.version_normalized or comp.version_raw, str(required_version), operator)
        status = {"pass": "PASS", "blocked": _blocked_or_warning(severity), "unknown": "UNKNOWN", "needs_review": "NEEDS_REVIEW"}[cmp_result.status]
        return RequirementCheck(status, severity, finding_type, cmp_result.reason, req, comp, cmp_result, _remediation_for(req, comp, candidate), candidate.confidence_score)

    if expected_value:
        same = _loose_contains(_component_text(comp), str(expected_value))
        return RequirementCheck("PASS" if same else _blocked_or_warning(severity), severity, finding_type, f"Inventory value {'matches' if same else 'does not match'} expected value {expected_value}.", req, comp, None, _remediation_for(req, comp, candidate), candidate.confidence_score)

    return RequirementCheck("PASS", severity, "component_present", f"Required component is present: {comp.component_name}.", req, comp, None, None, candidate.confidence_score)


def _conditions_apply(
    conditions: list[dict],
    logic: str | None,
    device: InventoryDevice,
    components: list[InventoryComponent],
) -> tuple[bool, list[str]]:
    real = [c for c in conditions if c]
    if not real:
        return True, ["No explicit conditions; rule treated as broadly applicable."]
    bools: list[bool] = []
    trace: list[str] = []
    for condition in real:
        key = _norm(_first(condition, "field", "component_type", "entity_type", "condition_type"))
        value = _first(condition, "value_normalized", "value_raw", "product_line", "system", "system_name", "device_family", "model", "component_name")
        haystack = " ".join(str(v) for v in [
            device.product_line, device.device_type, device.vendor, device.model, device.hostname,
            device.os_name, device.os_version, " ".join(device.tags_json or []), *[_component_text(c) for c in components],
        ] if v)
        if not value or key in {"unknown", ""}:
            ok = True
        elif "all" in _norm(value) and "product" in _norm(value):
            ok = True
        else:
            ok = _loose_contains(haystack, str(value))
        bools.append(ok)
        trace.append(f"{key or 'condition'} {value or ''}: {'matched' if ok else 'not matched'}".strip())
    return (any(bools) if (logic or "AND").upper() == "OR" else all(bools)), trace


def _find_component(req: dict, device: InventoryDevice, components: list[InventoryComponent]) -> InventoryComponent | None:
    wanted = canonical_component_type(_first(req, "component_type", "component_family", "component_name", "field"))
    if wanted in {"enterprise_os", "os"}:
        return _synthetic_os_component(req, device)
    needles = [_first(req, "component_name", "component_family", "value_raw", "value_normalized")]
    ranked: list[InventoryComponent] = []
    for comp in components:
        comp_type = canonical_component_type(comp.component_type or comp.component_family or comp.component_name)
        type_ok = wanted in {"unknown", ""} or wanted == comp_type or wanted in canonical_component_type(comp.component_name)
        text = _component_text(comp)
        name_ok = not needles[0] or _loose_contains(text, str(needles[0]))
        if type_ok and name_ok:
            ranked.append(comp)
    if not ranked and needles[0]:
        ranked = [comp for comp in components if _loose_contains(_component_text(comp), str(needles[0]))]
    return ranked[0] if ranked else None


def _synthetic_os_component(req: dict, device: InventoryDevice) -> InventoryComponent | None:
    if not device.os_name and not device.os_version:
        return None
    return InventoryComponent(
        device_id=device.device_id,
        component_type="enterprise_os",
        component_name=device.os_name or "Operating System",
        version_raw=device.os_version,
        version_normalized=device.os_version,
        install_state="installed",
    )


def _payload(candidate: RuleCandidate) -> dict:
    return candidate.normalized_rule_json if isinstance(candidate.normalized_rule_json, dict) else {}


def _items(value: Any) -> list[dict]:
    if isinstance(value, dict):
        return [value]
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _first(item: dict, *keys: str) -> Any:
    for key in keys:
        if item.get(key) not in (None, "", []):
            return item.get(key)
    return None


def _severity(candidate: RuleCandidate, req: dict | None = None) -> str:
    raw = (req or {}).get("severity") or candidate.severity or ""
    text = _norm(raw)
    if text in {"critical", "high", "blocker"}:
        return "high"
    if text in {"low", "info", "informational"}:
        return "low"
    return "medium"


def _blocked_or_warning(severity: str) -> str:
    return "BLOCKED" if severity in {"critical", "high"} else "WARNING"


def _summary_reason(status: str, checks: list[RequirementCheck]) -> str:
    first = next((c for c in checks if c.status == status), checks[0] if checks else None)
    if first:
        return first.reason
    return f"Rule evaluated as {status}."


def _remediation_for(req: dict, comp: InventoryComponent | None, candidate: RuleCandidate) -> str:
    target = _first(req, "version_raw", "version_normalized", "required_version", "min_version", "value_raw")
    component = (comp.component_name if comp else None) or _first(req, "component_name", "component_type") or "the required component"
    if "unsupported" in ((candidate.rule_type or "") + " " + (candidate.source_excerpt or "")).lower():
        return f"Remove or upgrade unsupported {component} before rollout."
    if target:
        return f"Upgrade {component} to {target} or later before rollout."
    return f"Review and remediate {component} according to the source rule evidence."


def _component_text(comp: InventoryComponent) -> str:
    return " ".join(str(v) for v in [
        comp.component_type, comp.component_name, comp.component_family, comp.vendor,
        comp.version_raw, comp.version_normalized, comp.value_raw, comp.value_normalized,
    ] if v)


def _loose_contains(haystack: str, needle: str) -> bool:
    h = _norm(haystack)
    n = _norm(needle)
    if not n:
        return True
    if n in h:
        return True
    tokens = [tok for tok in n.split() if len(tok) > 1]
    return bool(tokens) and all(tok in h for tok in tokens)


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", str(value or "").lower()).strip()
