"""
CompatIQ Inventory API
PostgreSQL-backed device inventory endpoints.

Endpoints:
    POST /api/inventory/seed-mock          — seed mock inventory from JSON file
    GET  /api/inventory/snapshots          — list inventory snapshots
    GET  /api/inventory/active-summary     — summary of active snapshot
    GET  /api/inventory/devices            — list devices (filterable)
    GET  /api/inventory/devices/{id}       — single device with components
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.repositories.inventory_repository import InventoryRepository
from app.services.inventory_seed_service import seed_mock_inventory

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/inventory", tags=["Inventory"])


# ── Helpers ────────────────────────────────────────────────────────────────────

def _device_payload(device, include_components: bool = False) -> dict:
    data = {
        "device_id": device.device_id,
        "snapshot_id": device.snapshot_id,
        "hostname": device.hostname,
        "product_line": device.product_line,
        "device_type": device.device_type,
        "vendor": device.vendor,
        "model": device.model,
        "serial_number": device.serial_number,
        "os_name": device.os_name,
        "os_version": device.os_version,
        "location": device.location,
        "owner_department": device.owner_department,
        "environment": device.environment,
        "criticality": device.criticality,
        "metadata": device.metadata_json or {},
    }
    if include_components:
        data["components"] = [_component_payload(c) for c in device.components]
    return data


def _component_payload(comp) -> dict:
    return {
        "component_instance_id": comp.component_instance_id,
        "component_type": comp.component_type,
        "component_name": comp.component_name,
        "component_family": comp.component_family,
        "vendor": comp.vendor,
        "version_raw": comp.version_raw,
        "version_normalized": comp.version_normalized,
        "version_scheme": comp.version_scheme,
        "value_raw": comp.value_raw,
        "value_normalized": comp.value_normalized,
        "install_state": comp.install_state,
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/seed-mock")
def seed_mock(db: Session = Depends(get_db)) -> dict:
    """
    Seed mock inventory from data/device_inventory/compactiq_5_inventory_mockdata.json.
    Idempotent — safe to call multiple times. Returns counts of upserted records.
    """
    result = seed_mock_inventory(db)
    return {
        "status": result.status,
        "snapshot_id": result.snapshot_id,
        "devices_upserted": result.devices_upserted,
        "components_upserted": result.components_upserted,
        "warnings": result.warnings,
        "message": result.message,
        "is_mock": True,
    }


@router.get("/snapshots")
def list_snapshots(db: Session = Depends(get_db)) -> list[dict]:
    """List all inventory snapshots."""
    repo = InventoryRepository(db)
    snapshots = repo.list_snapshots()
    return [
        {
            "snapshot_id": s.snapshot_id,
            "name": s.name,
            "description": s.description,
            "source_type": s.source_type,
            "source_filename": s.source_filename,
            "is_active": s.is_active,
            "device_count": repo.count_devices(s.snapshot_id),
            "component_count": repo.count_components(s.snapshot_id),
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }
        for s in snapshots
    ]


@router.get("/active-summary")
def active_summary(db: Session = Depends(get_db)) -> dict:
    """
    Return a summary of the currently active inventory snapshot.
    If no snapshot is loaded, returns status='no_inventory'.
    """
    repo = InventoryRepository(db)
    snapshot = repo.get_active_snapshot()
    if snapshot is None:
        return {
            "status": "no_inventory",
            "message": "No inventory loaded. Call POST /api/inventory/seed-mock to load mock inventory.",
            "snapshot": None,
        }
    return {
        "status": "loaded",
        "snapshot": {
            "snapshot_id": snapshot.snapshot_id,
            "name": snapshot.name,
            "source_type": snapshot.source_type,
            "is_active": snapshot.is_active,
        },
        "device_count": repo.count_devices(snapshot.snapshot_id),
        "component_count": repo.count_components(snapshot.snapshot_id),
        "is_mock": snapshot.source_type == "mock",
        "mock_badge": "Mock Data" if snapshot.source_type == "mock" else None,
    }


@router.get("/devices")
def list_devices(
    snapshot_id: str | None = Query(None),
    device_type: str | None = Query(None),
    vendor: str | None = Query(None),
    environment: str | None = Query(None),
    limit: int = Query(200, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """
    List inventory devices with optional filters.
    If no snapshot_id provided, uses the active snapshot.
    """
    repo = InventoryRepository(db)

    # Resolve active snapshot if not specified
    if not snapshot_id:
        snapshot = repo.get_active_snapshot()
        if snapshot:
            snapshot_id = snapshot.snapshot_id

    devices = repo.list_devices(
        snapshot_id=snapshot_id,
        device_type=device_type,
        vendor=vendor,
        environment=environment,
        limit=limit,
    )
    return [_device_payload(d, include_components=False) for d in devices]


@router.get("/devices/{device_id}")
def get_device(device_id: str, db: Session = Depends(get_db)) -> dict:
    """Get a single device with its full component list."""
    repo = InventoryRepository(db)
    device = repo.get_device(device_id)
    if device is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found.")
    return _device_payload(device, include_components=True)
