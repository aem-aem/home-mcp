"""Lenient response models. Unknown fields are kept; only the fields we use are required."""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError

from ..errors import UnexpectedResponseError

# Device families, as used by the portal client: < 10 is Windows ("CC"), >= 10 Android ("CB").
ANDROID_MIN_TYPE = 10


class _Model(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class DeviceInfo(_Model):
    device_id: str = Field(alias="deviceId")
    device_type: int = Field(alias="deviceType")
    device_name: str = Field(default="", alias="deviceName")
    version_info: str = Field(default="", alias="versionInfo")
    manufacturer: str = ""
    last_history: str | None = Field(default=None, alias="lastHistory")

    @property
    def is_android(self) -> bool:
        return self.device_type >= ANDROID_MIN_TYPE


class StatusInfo(_Model):
    total_seconds_today: int = Field(alias="totalSecondsToday")
    total_day_remaining: int = Field(alias="totalDayRemaining")
    ext_time: int = Field(alias="extTime")
    until_action: int = Field(alias="untilAction")
    until_date_time: str = Field(alias="untilDateTime")
    last_app_name: str | None = Field(default=None, alias="lastAppName")
    last_pkg_name: str | None = Field(default=None, alias="lastPkgName")
    is_in_use: bool = Field(default=False, alias="isInUse")
    battery: int | None = None
    lic_days: int | None = Field(default=None, alias="licDays")
    lic_trial: bool = Field(default=False, alias="licTrial")
    licence_issue: bool = Field(default=False, alias="licenceIssue")
    last_sync: str | None = Field(default=None, alias="lastAzDateTime")
    has_roaming: bool = Field(default=False, alias="hasRoaming")


class PeriodTotals(_Model):
    total_device: int = Field(alias="totalDevice")
    total_allowed_plus: int = Field(default=0, alias="totalAllowedPlus")
    total_roaming: int = Field(default=0, alias="totalRoaming")
    has_roaming: bool = Field(default=False, alias="hasRoaming")


class UsageLogEntry(_Model):
    entry: str = Field(alias="Entry")
    kind: int | None = Field(default=None, alias="Kind")
    pkg_name: str = Field(default="", alias="pkgName")
    period: str = Field(default="", alias="Period")
    percent: float = 0
    list_kind: int | None = Field(default=None, alias="listKind")
    opt_bonus_type: int = Field(default=0, alias="optBonusType")


class UsageReport(_Model):
    logs: list[UsageLogEntry]
    history: list[dict[str, Any]] = Field(default_factory=list)
    no_data: bool = Field(default=False, alias="noData")
    has_program_history: bool = Field(default=False, alias="hasProgramHistory")
    has_web_history: bool = Field(default=False, alias="hasWebHistory")
    has_blocked_history: bool = Field(default=False, alias="hasBlockedHistory")
    has_portal_history: bool = Field(default=False, alias="hasPortalHistory")


class AppEntry(_Model):
    entry: str
    details: str = ""
    install_date: str | None = Field(default=None, alias="installDate")
    kind: int
    opt_type: int = Field(default=0, alias="optType")


class AllowedPlusEntry(_Model):
    entry: str
    details: str = ""
    opt_type: int = Field(default=0, alias="optType")
    is_web: bool = Field(default=False, alias="isWeb")


class ExtensionInfo(_Model):
    ext_time: int = Field(alias="extTime")


M = TypeVar("M", bound=_Model)


def _first_field(exc: PydanticValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "?"
    loc = errors[0].get("loc", ())
    return ".".join(str(part) for part in loc) or "?"


def parse_model(model: type[M], data: Any, endpoint: str) -> M:
    """Validate one object. Raises UnexpectedResponseError naming endpoint and field."""
    if not isinstance(data, dict):
        raise UnexpectedResponseError(endpoint, "objet JSON")
    try:
        return model.model_validate(data)
    except PydanticValidationError as exc:
        raise UnexpectedResponseError(endpoint, _first_field(exc)) from exc


def parse_list(model: type[M], data: Any, endpoint: str) -> list[M]:
    """Validate a JSON array. `null` is treated as an empty list, like the web client does."""
    if data is None:
        return []
    if not isinstance(data, list):
        raise UnexpectedResponseError(endpoint, "tableau JSON")
    out: list[M] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise UnexpectedResponseError(endpoint, f"[{index}]")
        try:
            out.append(model.model_validate(item))
        except PydanticValidationError as exc:
            raise UnexpectedResponseError(endpoint, f"[{index}].{_first_field(exc)}") from exc
    return out
