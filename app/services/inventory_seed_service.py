"""
CompatIQ Inventory Seed Service
Seeds PostgreSQL inventory tables from the mock JSON data file.
Running twice is safe — all operations are idempotent upserts.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.repositories.inventory_repository import InventoryRepository

logger = logging.getLogger(__name__)

MOCK_INVENTORY_FILE = Path(__file__).parent.parent.parent / "data" / "device_inventory" / "compactiq_5_inventory_mockdata.json"
MOCK_SNAPSHOT_ID = "MOCK-INVENTORY-001"


@dataclass
class InventorySeedResult:
    status: str  # success | error
    snapshot_id: str = MOCK_SNAPSHOT_ID
    devices_upserted: int = 0
    components_upserted: int = 0
    warnings: list[str] = field(default_factory=list)
    message: str = ""


def seed_mock_inventory(db: Session) -> InventorySeedResult:
    """
    Load mock inventory from JSON file into PostgreSQL.
    Idempotent: running twice updates existing records, does not duplicate.
    """
    if not MOCK_INVENTORY_FILE.exists():
        return InventorySeedResult(
            status="error",
            message=f"Mock inventory file not found: {MOCK_INVENTORY_FILE}",
        )

    try:
        with MOCK_INVENTORY_FILE.open(encoding="utf-8") as f:
            raw_devices: list[dict] = json.load(f)
    except Exception as exc:
        return InventorySeedResult(status="error", message=f"Failed to read mock inventory file: {exc}")

    repo = InventoryRepository(db)
    warnings: list[str] = []
    devices_upserted = 0
    components_upserted = 0

    try:
        # 1. Upsert the snapshot record
        repo.upsert_snapshot(
            snapshot_id=MOCK_SNAPSHOT_ID,
            data={
                "name": "CompatIQ Mock Inventory v5",
                "description": (
                    "Representative mock inventory with Dell/NVIDIA/VMware/Cisco devices. "
                    "Includes BIOS, TPM, driver, OS, NIC, GPU, and security agent components."
                ),
                "source_type": "mock",
                "source_filename": MOCK_INVENTORY_FILE.name,
                "is_active": True,
                "metadata_json": {"record_count": len(raw_devices)},
            },
        )

        # Deactivate any other snapshots so this one is the active one
        from app.db.models import InventorySnapshot
        db.query(InventorySnapshot).filter(
            InventorySnapshot.snapshot_id != MOCK_SNAPSHOT_ID
        ).update({"is_active": False})

        # 2. Upsert each device
        for raw in raw_devices:
            device_id = raw.get("device_id")
            if not device_id:
                warnings.append(f"Skipping device with missing device_id: {raw.get('hostname', 'unknown')}")
                continue

            # Derive os_name/os_version from components if not at top level
            os_name, os_version = _extract_os(raw)

            try:
                repo.upsert_device(
                    device_id=device_id,
                    snapshot_id=MOCK_SNAPSHOT_ID,
                    data={
                        "hostname": raw.get("hostname"),
                        "product_line": raw.get("product_line") or raw.get("model_normalized"),
                        "device_type": raw.get("device_type"),
                        "vendor": raw.get("manufacturer"),
                        "model": raw.get("model"),
                        "serial_number": raw.get("serial_number"),
                        "os_name": os_name,
                        "os_version": os_version,
                        "location": raw.get("location"),
                        "owner_department": raw.get("department") or raw.get("owner_team"),
                        "environment": raw.get("environment"),
                        "criticality": raw.get("lifecycle_status"),
                        "tags_json": [],
                        "metadata_json": {
                            "asset_tag": raw.get("asset_tag"),
                            "last_seen_at": raw.get("last_seen_at"),
                            "manufacturer": raw.get("manufacturer"),
                            "model_normalized": raw.get("model_normalized"),
                        },
                    },
                )
                devices_upserted += 1
            except Exception as exc:
                warnings.append(f"Device {device_id} upsert failed: {exc}")
                continue

            # 3. Upsert each component
            for comp in raw.get("components", []):
                comp_instance_id = comp.get("component_instance_id")
                if not comp_instance_id:
                    # Generate deterministic id from device+type+name
                    comp_instance_id = f"{device_id}:{comp.get('component_type','x')}:{comp.get('component_name','x')}"

                try:
                    repo.upsert_component(
                        component_instance_id=comp_instance_id,
                        device_id=device_id,
                        data={
                            "component_type": comp.get("component_type", "unknown"),
                            "component_name": comp.get("component_name", ""),
                            "component_family": comp.get("component_family"),
                            "vendor": comp.get("vendor"),
                            "version_raw": comp.get("version_raw"),
                            "version_normalized": comp.get("version_normalized"),
                            "version_scheme": comp.get("version_scheme"),
                            "value_raw": comp.get("value_raw"),
                            "value_normalized": comp.get("value_normalized"),
                            "install_state": comp.get("status", "installed"),
                            "metadata_json": comp.get("metadata", {}),
                        },
                    )
                    components_upserted += 1
                except Exception as exc:
                    warnings.append(f"Component {comp_instance_id} upsert failed: {exc}")

        db.commit()
        logger.info(
            "Mock inventory seeded: %d devices, %d components",
            devices_upserted, components_upserted,
        )
        return InventorySeedResult(
            status="success",
            snapshot_id=MOCK_SNAPSHOT_ID,
            devices_upserted=devices_upserted,
            components_upserted=components_upserted,
            warnings=warnings,
            message=f"Seeded {devices_upserted} devices and {components_upserted} components from mock inventory.",
        )

    except Exception as exc:
        db.rollback()
        logger.error("Mock inventory seed failed: %s", exc)
        return InventorySeedResult(status="error", message=str(exc), warnings=warnings)


def _extract_os(raw: dict) -> tuple[str | None, str | None]:
    """Extract OS name/version from components list if not top-level."""
    for comp in raw.get("components", []):
        if comp.get("component_type") in {"os", "enterprise_os"}:
            return comp.get("component_name"), comp.get("version_raw")
    return None, None
