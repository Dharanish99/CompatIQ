"""Deterministic advisory compliance scan engine.

The engine compares reviewed/staged rule candidates with PostgreSQL inventory.
It never uses an LLM to decide PASS/WARNING/BLOCKED/UNKNOWN.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.db.models import (
    ComplianceDeviceResult,
    ComplianceFinding,
    ComplianceRuleEvaluation,
    ComplianceScanRun,
    Document,
    InventoryComponent,
    InventoryDevice,
    InventorySnapshot,
    RuleCandidate,
)
from app.services.compliance_applicability import (
    DeviceRuleEvaluation,
    RequirementCheck,
    aggregate_status,
    candidate_is_usable,
    canonical_component_type,
    evaluate_candidate_for_device,
)
from app.services.compliance_remediation import build_remediation_actions


class ComplianceScanError(ValueError):
    pass


def run_compliance_scan(
    document_id: str,
    inventory_snapshot_id: str | None,
    db: Session,
    options: dict | None = None,
) -> ComplianceScanRun:
    options = options or {}
    include_pending = bool(options.get("include_pending"))

    document = db.query(Document).filter(Document.document_id == document_id).first()
    if document is None:
        raise ComplianceScanError(f"Document '{document_id}' was not found.")

    snapshot = _snapshot(db, inventory_snapshot_id)
    if snapshot is None:
        raise ComplianceScanError("No active inventory snapshot is loaded. Seed or select an inventory snapshot first.")

    candidates = [
        candidate for candidate in db.query(RuleCandidate).filter(RuleCandidate.document_id == document_id).all()
        if candidate_is_usable(candidate, include_pending=include_pending)
    ]
    devices = db.query(InventoryDevice).filter(InventoryDevice.snapshot_id == snapshot.snapshot_id).all()
    components_by_device = {
        device.device_id: db.query(InventoryComponent).filter(InventoryComponent.device_id == device.device_id).all()
        for device in devices
    }

    scan_id = f"SCAN-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6].upper()}"
    scan = ComplianceScanRun(
        scan_id=scan_id,
        document_id=document_id,
        inventory_snapshot_id=snapshot.snapshot_id,
        status="running",
        metadata_json={
            "document_name": document.original_filename or document.filename,
            "rules_considered": len(candidates),
            "include_pending": include_pending,
            "advisory": True,
            "inventory_source_type": snapshot.source_type,
        },
        limitations_json=_limitations(snapshot, candidates, devices),
    )
    db.add(scan)
    db.flush()

    findings: list[ComplianceFinding] = []
    rule_statuses: dict[int, Counter] = defaultdict(Counter)
    device_statuses: dict[str, Counter] = defaultdict(Counter)

    for candidate in candidates:
        for device in devices:
            evaluation = evaluate_candidate_for_device(candidate, device, components_by_device.get(device.device_id, []), include_pending=include_pending)
            rule_statuses[candidate.candidate_id][evaluation.status] += 1
            device_statuses[device.device_id][evaluation.status] += 1
            if evaluation.checks:
                for check in evaluation.checks:
                    findings.append(_finding(scan_id, candidate, device, evaluation, check, len(findings) + 1))
            else:
                # Keep a traceable row for not-applicable rule/device combinations.
                findings.append(_not_applicable_finding(scan_id, candidate, device, evaluation, len(findings) + 1))

    device_rows = [_device_result(scan_id, device, device_statuses.get(device.device_id, Counter())) for device in devices]
    rule_rows = [_rule_result(scan_id, candidate, rule_statuses.get(candidate.candidate_id, Counter())) for candidate in candidates]

    db.add_all(device_rows)
    db.add_all(rule_rows)
    db.add_all(findings)
    db.flush()
    remediations = build_remediation_actions(scan_id, findings)
    db.add_all(remediations)

    status_counts = Counter(row.status for row in device_rows)
    finding_counts = Counter(row.status for row in findings)
    decision_status, decision_summary = _decision(status_counts, finding_counts, len(devices), len(candidates))
    scan.status = "completed_with_warnings" if scan.limitations_json else "completed"
    scan.decision_status = decision_status
    scan.decision_summary = decision_summary
    scan.total_devices = len(devices)
    scan.pass_devices = status_counts["PASS"]
    scan.warning_devices = status_counts["WARNING"]
    scan.blocked_devices = status_counts["BLOCKED"]
    scan.unknown_devices = status_counts["UNKNOWN"]
    scan.not_applicable_devices = status_counts["NOT_APPLICABLE"]
    scan.needs_review_devices = status_counts["NEEDS_REVIEW"]
    scan.total_findings = len(findings)
    scan.blocking_findings = finding_counts["BLOCKED"]
    scan.warning_findings = finding_counts["WARNING"]
    scan.unknown_findings = finding_counts["UNKNOWN"]
    scan.completed_at = datetime.now(UTC)
    scan.metadata_json = {**(scan.metadata_json or {}), "remediation_actions": len(remediations)}
    db.commit()
    db.refresh(scan)
    return scan


def readiness_summary(scan: ComplianceScanRun, devices: list[ComplianceDeviceResult], findings: list[ComplianceFinding], remediations: list) -> dict:
    blocked_scope = sorted({d.product_line or d.device_type or d.device_id for d in devices if d.status == "BLOCKED"})
    conditional_scope = sorted({d.product_line or d.device_type or d.device_id for d in devices if d.status in {"WARNING", "UNKNOWN", "NEEDS_REVIEW"}})
    allowed_scope = sorted({d.product_line or d.device_type or d.device_id for d in devices if d.status == "PASS"})
    top_blockers = [f for f in findings if f.status == "BLOCKED"][:5]
    return {
        "scan_id": scan.scan_id,
        "decision_status": scan.decision_status,
        "decision_summary": scan.decision_summary,
        "allowed_scope": allowed_scope,
        "blocked_scope": blocked_scope,
        "conditional_scope": conditional_scope,
        "top_blockers": [
            {"device_id": f.device_id, "rule_id": f.rule_id, "reason": f.reason, "remediation": f.remediation}
            for f in top_blockers
        ],
        "top_remediations": [
            {"title": r.title, "priority": r.priority, "affected_devices_count": r.affected_devices_count}
            for r in remediations[:5]
        ],
        "limitations": scan.limitations_json or [],
    }


def _snapshot(db: Session, snapshot_id: str | None) -> InventorySnapshot | None:
    query = db.query(InventorySnapshot)
    if snapshot_id:
        return query.filter(InventorySnapshot.snapshot_id == snapshot_id).first()
    return query.filter(InventorySnapshot.is_active == True).first()  # noqa: E712


def _limitations(snapshot: InventorySnapshot, candidates: list[RuleCandidate], devices: list[InventoryDevice]) -> list[str]:
    out = ["Results are advisory and based on the currently loaded inventory snapshot."]
    if snapshot.source_type == "mock":
        out.append("Inventory source is mock data; do not treat this as enterprise production certification.")
    if not candidates:
        out.append("No reviewed/staged rule candidates were available; scan cannot produce meaningful device verdicts.")
    if not devices:
        out.append("No devices were available in the selected inventory snapshot.")
    return out


def _finding(
    scan_id: str,
    candidate: RuleCandidate,
    device: InventoryDevice,
    evaluation: DeviceRuleEvaluation,
    check: RequirementCheck,
    ordinal: int,
) -> ComplianceFinding:
    comp = check.component
    req = check.requirement or {}
    component_type = canonical_component_type(_first(req, "component_type", "component_family", "component_name") or (comp.component_type if comp else None))
    required = _first(req, "version_raw", "version_normalized", "required_version", "min_version")
    expected = _first(req, "value_raw", "value_normalized", "expected_value", "component_name")
    return ComplianceFinding(
        finding_id=f"FIND-{scan_id}-{ordinal:05d}",
        scan_id=scan_id,
        device_id=device.device_id,
        inventory_device_id=device.id,
        rule_candidate_id=candidate.candidate_id,
        rule_id=candidate.rule_id,
        status=check.status,
        severity=check.severity,
        finding_type=check.finding_type,
        component_type=component_type,
        component_name=(comp.component_name if comp else None) or str(_first(req, "component_name", "component_type") or ""),
        component_family=comp.component_family if comp else _first(req, "component_family"),
        installed_version_raw=comp.version_raw if comp else None,
        installed_version_normalized=comp.version_normalized if comp else None,
        required_version_raw=str(required) if required not in (None, "") else None,
        required_version_normalized=check.comparison.required_normalized if check.comparison else None,
        operator=str(_first(req, "operator", "requirement_kind", "predicate") or "installed"),
        expected_value=str(expected) if expected not in (None, "") else None,
        actual_value=(comp.value_raw or comp.value_normalized if comp else None),
        reason=check.reason,
        evidence_excerpt=candidate.source_excerpt,
        source_document_id=candidate.document_id,
        source_chunk_id=candidate.source_chunk_id,
        kg_path_text=_kg_path_text(candidate, component_type),
        remediation=check.remediation,
        confidence_score=check.confidence_score,
        metadata_json={
            "applicable": evaluation.applicable,
            "applicability_trace": evaluation.applicability_trace,
            "review_status": candidate.review_status,
            "rule_type": candidate.rule_type,
            "advisory": True,
        },
    )


def _not_applicable_finding(scan_id: str, candidate: RuleCandidate, device: InventoryDevice, evaluation: DeviceRuleEvaluation, ordinal: int) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id=f"FIND-{scan_id}-{ordinal:05d}",
        scan_id=scan_id,
        device_id=device.device_id,
        inventory_device_id=device.id,
        rule_candidate_id=candidate.candidate_id,
        rule_id=candidate.rule_id,
        status="NOT_APPLICABLE",
        severity=candidate.severity or "info",
        finding_type="applicability",
        reason=evaluation.reason,
        evidence_excerpt=candidate.source_excerpt,
        source_document_id=candidate.document_id,
        source_chunk_id=candidate.source_chunk_id,
        metadata_json={"applicability_trace": evaluation.applicability_trace, "advisory": True},
    )


def _device_result(scan_id: str, device: InventoryDevice, counts: Counter) -> ComplianceDeviceResult:
    statuses = []
    statuses.extend(["BLOCKED"] * counts["BLOCKED"])
    statuses.extend(["WARNING"] * counts["WARNING"])
    statuses.extend(["UNKNOWN"] * counts["UNKNOWN"])
    statuses.extend(["NEEDS_REVIEW"] * counts["NEEDS_REVIEW"])
    statuses.extend(["PASS"] * counts["PASS"])
    statuses.extend(["NOT_APPLICABLE"] * counts["NOT_APPLICABLE"])
    status = aggregate_status(statuses) if statuses else "NEEDS_REVIEW"
    return ComplianceDeviceResult(
        scan_id=scan_id,
        device_id=device.device_id,
        inventory_device_id=device.id,
        hostname=device.hostname,
        product_line=device.product_line,
        device_type=device.device_type,
        model=device.model,
        environment=device.environment,
        criticality=device.criticality,
        status=status,
        summary=_device_summary(device, status, counts),
        blocking_count=counts["BLOCKED"],
        warning_count=counts["WARNING"],
        unknown_count=counts["UNKNOWN"],
        passed_count=counts["PASS"],
        not_applicable_count=counts["NOT_APPLICABLE"],
        needs_review_count=counts["NEEDS_REVIEW"],
        recommended_action=_recommended_action(status),
        metadata_json={"advisory": True},
    )


def _rule_result(scan_id: str, candidate: RuleCandidate, counts: Counter) -> ComplianceRuleEvaluation:
    status = aggregate_status(list(counts.elements())) if counts else "NEEDS_REVIEW"
    return ComplianceRuleEvaluation(
        scan_id=scan_id,
        rule_candidate_id=candidate.candidate_id,
        rule_id=candidate.rule_id,
        rule_type=candidate.rule_type,
        rule_summary=(candidate.explanation or candidate.source_excerpt or "")[:500],
        review_status=candidate.review_status,
        severity=candidate.severity,
        status=status,
        applicable_devices=counts["PASS"] + counts["WARNING"] + counts["BLOCKED"] + counts["UNKNOWN"] + counts["NEEDS_REVIEW"],
        pass_devices=counts["PASS"],
        warning_devices=counts["WARNING"],
        blocked_devices=counts["BLOCKED"],
        unknown_devices=counts["UNKNOWN"],
        not_applicable_devices=counts["NOT_APPLICABLE"],
        needs_review_devices=counts["NEEDS_REVIEW"],
        source_document_id=candidate.document_id,
        source_excerpt=candidate.source_excerpt,
        metadata_json={"normalization_status": candidate.normalization_status, "advisory": True},
    )


def _decision(device_counts: Counter, finding_counts: Counter, total_devices: int, total_rules: int) -> tuple[str, str]:
    if not total_devices or not total_rules:
        return "INSUFFICIENT_EVIDENCE", "A scan ran, but there were not enough devices or reviewed/staged rules to produce rollout readiness."
    if finding_counts["BLOCKED"]:
        if device_counts["BLOCKED"] < total_devices:
            return "PARTIAL_ROLLOUT", f"{device_counts['BLOCKED']} device(s) are blocked; other devices may be candidates for staged rollout after review."
        return "BLOCKED", "All evaluated devices have at least one blocking advisory finding."
    if finding_counts["UNKNOWN"] + finding_counts["NEEDS_REVIEW"] > finding_counts["PASS"]:
        return "INSUFFICIENT_EVIDENCE", "Too many findings require missing inventory data or manual review."
    if finding_counts["WARNING"]:
        return "READY_WITH_WARNINGS", "No blocking findings were found, but warnings should be reviewed before rollout."
    return "READY", "All applicable mandatory checks passed for the selected advisory inventory snapshot."


def _device_summary(device: InventoryDevice, status: str, counts: Counter) -> str:
    return f"{device.hostname or device.device_id} evaluated as {status}: {counts['BLOCKED']} blockers, {counts['WARNING']} warnings, {counts['UNKNOWN']} unknowns."


def _recommended_action(status: str) -> str:
    if status == "BLOCKED":
        return "Resolve blocking remediation actions before rollout."
    if status == "WARNING":
        return "Review warnings and decide whether to proceed with conditions."
    if status in {"UNKNOWN", "NEEDS_REVIEW"}:
        return "Collect missing inventory facts or manually review ambiguous rules."
    return "No immediate action required for this advisory scan."


def _kg_path_text(candidate: RuleCandidate, component_type: str) -> str:
    return f"{candidate.rule_id or 'Rule candidate'} -> requires/evaluates {component_type}" if component_type else None


def _first(item: dict, *keys: str) -> Any:
    for key in keys:
        if isinstance(item, dict) and item.get(key) not in (None, "", []):
            return item.get(key)
    return None
