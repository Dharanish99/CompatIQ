"""
CompatIQ Inventory Repository
CRUD operations for inventory_snapshots, inventory_devices, inventory_components.
All upserts are idempotent.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import InventoryComponent, InventoryDevice, InventorySnapshot

logger = logging.getLogger(__name__)


class InventoryRepository:

    def __init__(self, db: Session) -> None:
        self._db = db

    # ── Snapshots ─────────────────────────────────────────────────────────────

    def get_snapshot(self, snapshot_id: str) -> InventorySnapshot | None:
        return self._db.query(InventorySnapshot).filter(
            InventorySnapshot.snapshot_id == snapshot_id
        ).first()

    def get_active_snapshot(self) -> InventorySnapshot | None:
        return self._db.query(InventorySnapshot).filter(
            InventorySnapshot.is_active == True  # noqa: E712
        ).order_by(InventorySnapshot.updated_at.desc()).first()

    def list_snapshots(self) -> list[InventorySnapshot]:
        return self._db.query(InventorySnapshot).order_by(InventorySnapshot.created_at.desc()).all()

    def upsert_snapshot(self, snapshot_id: str, data: dict) -> InventorySnapshot:
        snapshot = self.get_snapshot(snapshot_id)
        if snapshot is None:
            snapshot = InventorySnapshot(snapshot_id=snapshot_id, **data)
            self._db.add(snapshot)
        else:
            for key, value in data.items():
                if hasattr(snapshot, key):
                    setattr(snapshot, key, value)
            snapshot.updated_at = datetime.now(UTC)
        self._db.flush()
        return snapshot

    # ── Devices ───────────────────────────────────────────────────────────────

    def get_device(self, device_id: str) -> InventoryDevice | None:
        return self._db.query(InventoryDevice).filter(
            InventoryDevice.device_id == device_id
        ).first()

    def list_devices(
        self,
        snapshot_id: str | None = None,
        device_type: str | None = None,
        vendor: str | None = None,
        environment: str | None = None,
        limit: int = 500,
    ) -> list[InventoryDevice]:
        q = self._db.query(InventoryDevice)
        if snapshot_id:
            q = q.filter(InventoryDevice.snapshot_id == snapshot_id)
        if device_type:
            q = q.filter(func.lower(InventoryDevice.device_type) == device_type.lower())
        if vendor:
            q = q.filter(func.lower(InventoryDevice.vendor) == vendor.lower())
        if environment:
            q = q.filter(func.lower(InventoryDevice.environment) == environment.lower())
        return q.order_by(InventoryDevice.hostname).limit(limit).all()

    def upsert_device(self, device_id: str, snapshot_id: str, data: dict) -> InventoryDevice:
        device = self.get_device(device_id)
        if device is None:
            device = InventoryDevice(device_id=device_id, snapshot_id=snapshot_id, **data)
            self._db.add(device)
        else:
            for key, value in data.items():
                if hasattr(device, key) and key not in {"device_id", "snapshot_id"}:
                    setattr(device, key, value)
            device.updated_at = datetime.now(UTC)
        self._db.flush()
        return device

    def count_devices(self, snapshot_id: str | None = None) -> int:
        q = self._db.query(func.count(InventoryDevice.id))
        if snapshot_id:
            q = q.filter(InventoryDevice.snapshot_id == snapshot_id)
        return q.scalar() or 0

    # ── Components ────────────────────────────────────────────────────────────

    def list_components_for_device(self, device_id: str) -> list[InventoryComponent]:
        return self._db.query(InventoryComponent).filter(
            InventoryComponent.device_id == device_id
        ).order_by(InventoryComponent.component_type).all()

    def upsert_component(self, component_instance_id: str, device_id: str, data: dict) -> InventoryComponent:
        comp = self._db.query(InventoryComponent).filter(
            InventoryComponent.component_instance_id == component_instance_id
        ).first()
        if comp is None:
            comp = InventoryComponent(
                component_instance_id=component_instance_id,
                device_id=device_id,
                **data,
            )
            self._db.add(comp)
        else:
            for key, value in data.items():
                if hasattr(comp, key) and key not in {"component_instance_id", "device_id"}:
                    setattr(comp, key, value)
            comp.updated_at = datetime.now(UTC)
        self._db.flush()
        return comp

    def count_components(self, snapshot_id: str | None = None) -> int:
        q = self._db.query(func.count(InventoryComponent.id))
        if snapshot_id:
            q = q.join(InventoryDevice, InventoryComponent.device_id == InventoryDevice.device_id)
            q = q.filter(InventoryDevice.snapshot_id == snapshot_id)
        return q.scalar() or 0

    def search_components(self, query: str, limit: int = 50) -> list[InventoryComponent]:
        """Keyword search across component_type, component_name, vendor, version_raw."""
        q_lower = f"%{query.lower()}%"
        return self._db.query(InventoryComponent).filter(
            InventoryComponent.component_name.ilike(q_lower)
            | InventoryComponent.component_type.ilike(q_lower)
            | InventoryComponent.vendor.ilike(q_lower)
            | InventoryComponent.version_raw.ilike(q_lower)
            | InventoryComponent.value_raw.ilike(q_lower)
        ).limit(limit).all()
