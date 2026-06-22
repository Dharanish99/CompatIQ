"""Repository helpers for compliance scan persistence and API serialization."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import (
    ComplianceDeviceResult,
    ComplianceFinding,
    ComplianceRuleEvaluation,
    ComplianceScanRun,
    RemediationAction,
)


class ComplianceRepository:
    def __init__(self, db: Session):
        self.db = db

    def latest_scan(self, document_id: str | None = None) -> ComplianceScanRun | None:
        query = self.db.query(ComplianceScanRun).filter(ComplianceScanRun.status.in_(["completed", "completed_with_warnings"]))
        if document_id:
            query = query.filter(ComplianceScanRun.document_id == document_id)
        return query.order_by(ComplianceScanRun.completed_at.desc(), ComplianceScanRun.created_at.desc()).first()

    def get_scan(self, scan_id: str) -> ComplianceScanRun | None:
        return self.db.query(ComplianceScanRun).filter(ComplianceScanRun.scan_id == scan_id).first()

    def list_devices(self, scan_id: str, status: str | None = None, product_line: str | None = None) -> list[ComplianceDeviceResult]:
        query = self.db.query(ComplianceDeviceResult).filter(ComplianceDeviceResult.scan_id == scan_id)
        if status:
            query = query.filter(ComplianceDeviceResult.status == status)
        if product_line:
            query = query.filter(ComplianceDeviceResult.product_line == product_line)
        return query.order_by(ComplianceDeviceResult.status, ComplianceDeviceResult.hostname).all()

    def get_device(self, scan_id: str, device_id: str) -> ComplianceDeviceResult | None:
        return self.db.query(ComplianceDeviceResult).filter(
            ComplianceDeviceResult.scan_id == scan_id,
            ComplianceDeviceResult.device_id == device_id,
        ).first()

    def list_findings(
        self,
        scan_id: str,
        status: str | None = None,
        severity: str | None = None,
        rule_id: str | None = None,
        device_id: str | None = None,
        component_type: str | None = None,
    ) -> list[ComplianceFinding]:
        query = self.db.query(ComplianceFinding).filter(ComplianceFinding.scan_id == scan_id)
        if status:
            query = query.filter(ComplianceFinding.status == status)
        if severity:
            query = query.filter(ComplianceFinding.severity == severity)
        if rule_id:
            query = query.filter(ComplianceFinding.rule_id == rule_id)
        if device_id:
            query = query.filter(ComplianceFinding.device_id == device_id)
        if component_type:
            query = query.filter(ComplianceFinding.component_type == component_type)
        return query.order_by(ComplianceFinding.status, ComplianceFinding.rule_id, ComplianceFinding.device_id).all()

    def list_rules(self, scan_id: str) -> list[ComplianceRuleEvaluation]:
        return self.db.query(ComplianceRuleEvaluation).filter(
            ComplianceRuleEvaluation.scan_id == scan_id
        ).order_by(ComplianceRuleEvaluation.status, ComplianceRuleEvaluation.rule_id).all()

    def get_rule(self, scan_id: str, rule_id: str) -> ComplianceRuleEvaluation | None:
        return self.db.query(ComplianceRuleEvaluation).filter(
            ComplianceRuleEvaluation.scan_id == scan_id,
            ComplianceRuleEvaluation.rule_id == rule_id,
        ).first()

    def list_remediation(self, scan_id: str) -> list[RemediationAction]:
        return self.db.query(RemediationAction).filter(
            RemediationAction.scan_id == scan_id
        ).order_by(RemediationAction.priority, RemediationAction.title).all()


def scan_payload(scan: ComplianceScanRun) -> dict:
    return {
        "scan_id": scan.scan_id,
        "document_id": scan.document_id,
        "inventory_snapshot_id": scan.inventory_snapshot_id,
        "status": scan.status,
        "decision_status": scan.decision_status,
        "decision_summary": scan.decision_summary,
        "summary": {
            "total_devices": scan.total_devices,
            "pass_devices": scan.pass_devices,
            "warning_devices": scan.warning_devices,
            "blocked_devices": scan.blocked_devices,
            "unknown_devices": scan.unknown_devices,
            "not_applicable_devices": scan.not_applicable_devices,
            "needs_review_devices": scan.needs_review_devices,
            "total_findings": scan.total_findings,
            "blocking_findings": scan.blocking_findings,
            "warning_findings": scan.warning_findings,
            "unknown_findings": scan.unknown_findings,
        },
        "limitations": scan.limitations_json or [],
        "metadata": scan.metadata_json or {},
        "started_at": scan.started_at.isoformat() if scan.started_at else None,
        "completed_at": scan.completed_at.isoformat() if scan.completed_at else None,
    }


def device_payload(row: ComplianceDeviceResult) -> dict:
    return {
        "device_id": row.device_id,
        "inventory_device_id": row.inventory_device_id,
        "hostname": row.hostname,
        "product_line": row.product_line,
        "device_type": row.device_type,
        "model": row.model,
        "environment": row.environment,
        "criticality": row.criticality,
        "status": row.status,
        "summary": row.summary,
        "blocking_count": row.blocking_count,
        "warning_count": row.warning_count,
        "unknown_count": row.unknown_count,
        "passed_count": row.passed_count,
        "not_applicable_count": row.not_applicable_count,
        "needs_review_count": row.needs_review_count,
        "recommended_action": row.recommended_action,
        "metadata": row.metadata_json or {},
    }


def finding_payload(row: ComplianceFinding) -> dict:
    return {
        "finding_id": row.finding_id,
        "scan_id": row.scan_id,
        "device_id": row.device_id,
        "rule_candidate_id": row.rule_candidate_id,
        "rule_id": row.rule_id,
        "status": row.status,
        "severity": row.severity,
        "finding_type": row.finding_type,
        "component_type": row.component_type,
        "component_name": row.component_name,
        "component_family": row.component_family,
        "installed_version_raw": row.installed_version_raw,
        "installed_version_normalized": row.installed_version_normalized,
        "required_version_raw": row.required_version_raw,
        "required_version_normalized": row.required_version_normalized,
        "operator": row.operator,
        "expected_value": row.expected_value,
        "actual_value": row.actual_value,
        "reason": row.reason,
        "evidence_excerpt": row.evidence_excerpt,
        "source_document_id": row.source_document_id,
        "source_page": row.source_page,
        "source_chunk_id": row.source_chunk_id,
        "kg_path_text": row.kg_path_text,
        "kb_record_id": row.kb_record_id,
        "remediation": row.remediation,
        "confidence_score": row.confidence_score,
        "metadata": row.metadata_json or {},
    }


def rule_payload(row: ComplianceRuleEvaluation) -> dict:
    return {
        "rule_candidate_id": row.rule_candidate_id,
        "rule_id": row.rule_id,
        "rule_type": row.rule_type,
        "rule_summary": row.rule_summary,
        "review_status": row.review_status,
        "severity": row.severity,
        "status": row.status,
        "applicable_devices": row.applicable_devices,
        "pass_devices": row.pass_devices,
        "warning_devices": row.warning_devices,
        "blocked_devices": row.blocked_devices,
        "unknown_devices": row.unknown_devices,
        "not_applicable_devices": row.not_applicable_devices,
        "needs_review_devices": row.needs_review_devices,
        "source_document_id": row.source_document_id,
        "source_page": row.source_page,
        "source_excerpt": row.source_excerpt,
        "metadata": row.metadata_json or {},
    }


def remediation_payload(row: RemediationAction) -> dict:
    return {
        "remediation_id": row.remediation_id,
        "scan_id": row.scan_id,
        "rule_id": row.rule_id,
        "finding_ids": row.finding_ids_json or [],
        "title": row.title,
        "description": row.description,
        "priority": row.priority,
        "affected_devices_count": row.affected_devices_count,
        "affected_device_ids": row.affected_device_ids_json or [],
        "component_type": row.component_type,
        "target_version": row.target_version,
        "action_type": row.action_type,
        "source": row.source,
        "evidence_excerpt": row.evidence_excerpt,
        "source_page": row.source_page,
        "status": row.status,
        "metadata": row.metadata_json or {},
    }
