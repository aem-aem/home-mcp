"""Tolerant parsing of the cloud's answers: unknown fields are ignored, missing ones are named."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any

from . import endpoints
from .errors import UnexpectedResponseError


def decode_name(raw: str) -> str:
    """Tapo names come base64-encoded from the cloud. Decode once, where they enter the program."""
    try:
        decoded = base64.b64decode(raw, validate=True).decode("utf-8")
    except binascii.Error, ValueError:
        return raw
    # A plain word that happens to be valid base64 would decode to garbage: keep it as it is.
    return decoded if decoded.isprintable() and decoded else raw


def _require(data: Any, method: str, name: str, kind: type) -> Any:
    if not isinstance(data, dict):
        raise UnexpectedResponseError(method, name)
    value = data.get(name)
    if kind is int and isinstance(value, float) and value.is_integer():
        value = int(value)
    # bool is a subclass of int: a boolean is never a valid count.
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise UnexpectedResponseError(method, name)
    return value


@dataclass(frozen=True)
class DeviceEntry:
    """One device of the account (`getDeviceList`)."""

    device_id: str
    name: str
    model: str
    device_type: str
    online: bool
    base_url: str

    @property
    def is_plug(self) -> bool:
        return self.device_type == endpoints.PLUG_TYPE

    @classmethod
    def parse_list(cls, result: Any) -> list[DeviceEntry]:
        method = "getDeviceList"
        raw = result.get("deviceList") if isinstance(result, dict) else None
        if not isinstance(raw, list):
            raise UnexpectedResponseError(method, "deviceList")
        entries = []
        for item in raw:
            device_id = _require(item, method, "deviceId", str)
            alias = item.get("alias") if isinstance(item.get("alias"), str) else ""
            entries.append(
                cls(
                    device_id=device_id,
                    name=decode_name(alias) if alias else "",
                    model=str(item.get("deviceModel") or ""),
                    device_type=str(item.get("deviceType") or ""),
                    online=item.get("status") == 1,
                    base_url=str(item.get("appServerUrl") or ""),
                )
            )
        return entries


@dataclass(frozen=True)
class DeviceInfo:
    """`get_device_info`: only what the tools report."""

    on: bool

    @classmethod
    def parse(cls, result: Any) -> DeviceInfo:
        return cls(on=_require(result, endpoints.GET_DEVICE_INFO, "device_on", bool))


@dataclass(frozen=True)
class CountdownRule:
    """One countdown rule: in `remaining` seconds the plug goes to `on`."""

    rule_id: str
    enabled: bool
    on: bool
    remaining: int

    @property
    def active(self) -> bool:
        return self.enabled and self.remaining > 0

    @classmethod
    def parse_list(cls, result: Any) -> list[CountdownRule]:
        method = endpoints.GET_COUNTDOWN
        if not isinstance(result, dict):
            raise UnexpectedResponseError(method, "result")
        raw = result.get("rule_list", result.get("rules"))
        if raw is None:
            if result.get("sum", 0) in (0, None):
                return []  # no rule: some firmwares leave the list out
            raise UnexpectedResponseError(method, "rule_list")
        if not isinstance(raw, list):
            raise UnexpectedResponseError(method, "rule_list")
        rules = []
        for item in raw:
            states = item.get("desired_states") if isinstance(item, dict) else None
            on = states.get("on") if isinstance(states, dict) else None
            if not isinstance(on, bool):
                raise UnexpectedResponseError(method, "desired_states.on")
            rules.append(
                cls(
                    rule_id=str(_require(item, method, "id", str)),
                    enabled=_require(item, method, "enable", bool),
                    on=on,
                    remaining=_require(item, method, "remain", int),
                )
            )
        return rules
