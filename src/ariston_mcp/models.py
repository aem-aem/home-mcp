"""Tolerant parsing of the portal answers: unknown fields are ignored, missing ones are named."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import endpoints
from .errors import UnexpectedResponseError

MANUAL = 1
PROGRAM = 5
MODE_NAMES = {MANUAL: "MANUAL", PROGRAM: "PROGRAM", 8: "NIGHT"}
UNKNOWN_MODE = "unknown"


def mode_name(code: int) -> str:
    return MODE_NAMES.get(code, UNKNOWN_MODE)


def _field(data: Any, endpoint: str, name: str, kind: type) -> Any:
    if not isinstance(data, dict):
        raise UnexpectedResponseError(endpoint, name)
    value = data.get(name)
    if kind is int and isinstance(value, float) and value.is_integer():
        value = int(value)
    # bool is a subclass of int: a boolean is never a valid count or mode code.
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise UnexpectedResponseError(endpoint, name)
    return value


@dataclass(frozen=True)
class MainData:
    """`GET velis/medPlantData/{gw}`: what get_status reports."""

    mode: int
    heating: bool
    showers_ready: int

    @classmethod
    def parse(cls, data: Any) -> MainData:
        ep = endpoints.MAIN_DATA_NAME
        return cls(
            mode=_field(data, ep, "mode", int),
            heating=_field(data, ep, "heatReq", bool),
            showers_ready=_field(data, ep, "avShw", int),
        )


@dataclass(frozen=True)
class ShowersData:
    """`GET velis/plantData/{gw}`: the requested number of showers and its maximum."""

    requested: int
    maximum: int

    @classmethod
    def parse(cls, data: Any) -> ShowersData:
        ep = endpoints.PLANT_DATA_NAME
        return cls(
            requested=_field(data, ep, "reqShw", int),
            maximum=_field(data, ep, "maxReqShw", int),
        )


@dataclass(frozen=True)
class Plant:
    """One installation of the account (`GET velis/plants`)."""

    gateway: str
    name: str

    @classmethod
    def parse_list(cls, data: Any) -> list[Plant]:
        if not isinstance(data, list):
            raise UnexpectedResponseError(endpoints.PLANTS, "liste")
        plants = []
        for item in data:
            gw = item.get("gw") if isinstance(item, dict) else None
            if not isinstance(gw, str) or not gw:
                raise UnexpectedResponseError(endpoints.PLANTS, "gw")
            name = item.get("name")
            plants.append(cls(gateway=gw, name=name if isinstance(name, str) else ""))
        return plants
