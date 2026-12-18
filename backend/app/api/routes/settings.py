"""Application settings endpoints (never exposing secrets)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.api import SettingsOut, SettingsUpdateRequest
from app.services.event_service import record_audit
from app.services.settings_service import build_settings_out, update_runtime_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def get_application_settings(db: Session = Depends(get_db)) -> SettingsOut:
    """Return effective non-secret runtime settings and secret presence flags."""
    return build_settings_out(db)


@router.patch("", response_model=SettingsOut)
def patch_application_settings(
    payload: SettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> SettingsOut:
    """Validate and persist updated non-secret runtime settings."""
    updated, changed_keys = update_runtime_settings(db, payload)
    record_audit(
        action="settings.update",
        resource_type="application_settings",
        details={"changed_keys": changed_keys},
    )
    return updated
