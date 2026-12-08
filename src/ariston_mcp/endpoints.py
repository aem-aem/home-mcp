"""Every path and body sent to the Ariston NET portal lives here (see api-notes.md)."""

from __future__ import annotations

from typing import Any

LOGIN = "accounts/login"
PLANTS = "velis/plants"

# Names used in error messages: the gateway id is never part of them.
MAIN_DATA_NAME = "velis/medPlantData"
PLANT_DATA_NAME = "velis/plantData"


def main_data(gateway: str) -> str:
    return f"velis/medPlantData/{gateway}"


def plant_data(gateway: str) -> str:
    return f"velis/plantData/{gateway}"


def mode_path(gateway: str) -> str:
    return f"velis/medPlantData/{gateway}/mode"


def showers_path(gateway: str) -> str:
    return f"velis/plantData/{gateway}/showers"


def login_body(user: str, password: str) -> dict[str, str]:
    return {"usr": user, "pwd": password}


def change_body(old: int, new: int) -> dict[str, Any]:
    return {"old": old, "new": new}
