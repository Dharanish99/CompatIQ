"""Deterministic remediation grouping for compliance findings."""
from __future__ import annotations

from collections import defaultdict

from app.db.models import ComplianceFinding, RemediationAction


def build_remediation_actions(scan_id: str, findings: list[ComplianceFinding]) -> list[RemediationAction]:
    actionable = [f for f in findings if f.status in {"BLOCKED", "WARNING", "UNKNOWN", "NEEDS_REVIEW"}]
    groups: dict[tuple, list[ComplianceFinding]] = defaultdict(list)
    for finding in actionable:
        groups[(
            finding.rule_id or "manual-review",
            finding.component_type or "unknown_component",
            finding.required_version_raw or finding.expected_value or "",
            finding.status,
        )].append(finding)

    actions: list[RemediationAction] = []
    for idx, ((rule_id, component_type, target, status), rows) in enumerate(groups.items(), start=1):
        devices = sorted({row.device_id for row in rows})
        priority = _priority(status, rows)
        title = _title(status, component_type, target)
        actions.append(RemediationAction(
            remediation_id=f"REM-{scan_id}-{idx:03d}",
            scan_id=scan_id,
            rule_id=None if rule_id == "manual-review" else rule_id,
            finding_ids_json=[row.finding_id for row in rows],
            title=title,
            description=_description(status, component_type, target, len(devices)),
            priority=priority,
            affected_devices_count=len(devices),
            affected_device_ids_json=devices,
            component_type=component_type,
            target_version=target or None,
            action_type=_action_type(status, component_type),
            evidence_excerpt=rows[0].evidence_excerpt,
            source_page=rows[0].source_page,
            metadata_json={"advisory": True, "mock_inventory": True},
        ))
    return actions


def _priority(status: str, rows: list[ComplianceFinding]) -> str:
    if status == "BLOCKED" or any((row.severity or "").lower() in {"critical", "high"} for row in rows):
        return "P0_BLOCKER"
    if status == "WARNING":
        return "P1_HIGH"
    if status == "UNKNOWN":
        return "P2_MEDIUM"
    return "P3_LOW"


def _title(status: str, component_type: str, target: str) -> str:
    label = component_type.replace("_", " ").title()
    if status == "BLOCKED":
        return f"Resolve blocker for {label}" + (f" {target}" if target else "")
    if status == "WARNING":
        return f"Review warning for {label}" + (f" {target}" if target else "")
    if status == "UNKNOWN":
        return f"Collect missing inventory for {label}"
    return f"Manually review {label}"


def _description(status: str, component_type: str, target: str, count: int) -> str:
    label = component_type.replace("_", " ")
    if status == "UNKNOWN":
        return f"{count} device(s) need inventory data for {label} before a reliable advisory result can be produced."
    if target:
        return f"{count} device(s) require {label} remediation toward {target} before rollout."
    return f"{count} device(s) require {label} remediation or manual review before rollout."


def _action_type(status: str, component_type: str) -> str:
    if status in {"UNKNOWN", "NEEDS_REVIEW"}:
        return "manual_review"
    if "os" in component_type:
        return "upgrade_os"
    if "bios" in component_type:
        return "upgrade_bios"
    if "firmware" in component_type or "nic" in component_type:
        return "upgrade_firmware"
    if "agent" in component_type:
        return "upgrade_agent"
    return "upgrade_component"
