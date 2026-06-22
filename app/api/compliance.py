"""Compliance scan API backed by deterministic PostgreSQL scan results."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.compliance_engine import ComplianceScanError, readiness_summary, run_compliance_scan
from app.services.compliance_repository import (
    ComplianceRepository,
    device_payload,
    finding_payload,
    remediation_payload,
    rule_payload,
    scan_payload,
)

router = APIRouter(prefix="/compliance", tags=["Compliance"])


class RunScanRequest(BaseModel):
    document_id: str
    inventory_snapshot_id: str | None = None
    include_pending: bool = False
    options: dict = Field(default_factory=dict)


@router.post("/scans")
def run_scan(payload: RunScanRequest, db: Session = Depends(get_db)) -> dict:
    try:
        scan = run_compliance_scan(
            document_id=payload.document_id,
            inventory_snapshot_id=payload.inventory_snapshot_id,
            db=db,
            options={**payload.options, "include_pending": payload.include_pending},
        )
    except ComplianceScanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return scan_payload(scan)


@router.post("/scan")
def run_scan_legacy(payload: RunScanRequest, db: Session = Depends(get_db)) -> dict:
    return run_scan(payload, db)


@router.get("/scans/latest")
def latest_scan(document_id: str | None = Query(None), db: Session = Depends(get_db)) -> dict:
    scan = ComplianceRepository(db).latest_scan(document_id=document_id)
    if scan is None:
        return {
            "status": "no_completed_scan",
            "message": "Compliance engine is available, but no completed advisory scan exists yet.",
            "compliance_engine_available": True,
            "latest_scan_available": False,
            "limitations": ["Run POST /api/compliance/scans before asking for device compliance verdicts."],
        }
    return {**scan_payload(scan), "compliance_engine_available": True, "latest_scan_available": True}


@router.get("/summary")
def compliance_summary(document_id: str | None = Query(None), db: Session = Depends(get_db)) -> dict:
    latest = latest_scan(document_id=document_id, db=db)
    if latest.get("status") == "no_completed_scan":
        return {**latest, "violations": 0, "compliant": 0}
    summary = latest.get("summary", {})
    return {
        **latest,
        "violations": summary.get("blocking_findings", 0),
        "compliant": summary.get("pass_devices", 0),
    }


@router.get("/scans/{scan_id}")
def scan_detail(scan_id: str, db: Session = Depends(get_db)) -> dict:
    repo = ComplianceRepository(db)
    scan = repo.get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' was not found.")
    return {
        **scan_payload(scan),
        "devices": [device_payload(row) for row in repo.list_devices(scan_id)],
        "findings": [finding_payload(row) for row in repo.list_findings(scan_id)[:200]],
        "rules": [rule_payload(row) for row in repo.list_rules(scan_id)],
        "remediation": [remediation_payload(row) for row in repo.list_remediation(scan_id)],
    }


@router.get("/scans/{scan_id}/devices")
def scan_devices(
    scan_id: str,
    status: str | None = Query(None),
    product_line: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[dict]:
    _require_scan(scan_id, db)
    return [device_payload(row) for row in ComplianceRepository(db).list_devices(scan_id, status=status, product_line=product_line)]


@router.get("/scans/{scan_id}/devices/{device_id}")
def scan_device(scan_id: str, device_id: str, db: Session = Depends(get_db)) -> dict:
    repo = ComplianceRepository(db)
    _require_scan(scan_id, db)
    device = repo.get_device(scan_id, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' was not found in scan '{scan_id}'.")
    return {
        **device_payload(device),
        "findings": [finding_payload(row) for row in repo.list_findings(scan_id, device_id=device_id)],
    }


@router.get("/scans/{scan_id}/findings")
@router.get("/scans/{scan_id}/violations")
def scan_findings(
    scan_id: str,
    status: str | None = Query(None),
    severity: str | None = Query(None),
    rule_id: str | None = Query(None),
    device_id: str | None = Query(None),
    component_type: str | None = Query(None),
    db: Session = Depends(get_db),
) -> list[dict]:
    _require_scan(scan_id, db)
    return [
        finding_payload(row)
        for row in ComplianceRepository(db).list_findings(
            scan_id,
            status=status,
            severity=severity,
            rule_id=rule_id,
            device_id=device_id,
            component_type=component_type,
        )
    ]


@router.get("/violations")
def latest_violations(document_id: str | None = Query(None), db: Session = Depends(get_db)) -> list[dict]:
    repo = ComplianceRepository(db)
    scan = repo.latest_scan(document_id=document_id)
    if scan is None:
        return []
    return [finding_payload(row) for row in repo.list_findings(scan.scan_id, status="BLOCKED")]


@router.get("/scans/{scan_id}/rules")
def scan_rules(scan_id: str, db: Session = Depends(get_db)) -> list[dict]:
    _require_scan(scan_id, db)
    return [rule_payload(row) for row in ComplianceRepository(db).list_rules(scan_id)]


@router.get("/scans/{scan_id}/rules/{rule_id}")
def scan_rule(scan_id: str, rule_id: str, db: Session = Depends(get_db)) -> dict:
    repo = ComplianceRepository(db)
    _require_scan(scan_id, db)
    row = repo.get_rule(scan_id, rule_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' was not found in scan '{scan_id}'.")
    return {
        **rule_payload(row),
        "findings": [finding_payload(item) for item in repo.list_findings(scan_id, rule_id=rule_id)],
    }


@router.get("/scans/{scan_id}/remediation")
def scan_remediation(scan_id: str, db: Session = Depends(get_db)) -> list[dict]:
    _require_scan(scan_id, db)
    return [remediation_payload(row) for row in ComplianceRepository(db).list_remediation(scan_id)]


@router.get("/scans/{scan_id}/readiness")
def scan_readiness(scan_id: str, db: Session = Depends(get_db)) -> dict:
    repo = ComplianceRepository(db)
    scan = _require_scan(scan_id, db)
    return readiness_summary(
        scan,
        repo.list_devices(scan_id),
        repo.list_findings(scan_id),
        repo.list_remediation(scan_id),
    )


def _require_scan(scan_id: str, db: Session):
    scan = ComplianceRepository(db).get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' was not found.")
    return scan
