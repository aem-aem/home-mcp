"""Every address, constant and body sent to the TP-Link cloud lives here (see api-notes.md).

The application identity below is the one of the Tapo Android app: the cloud signs and routes
requests by application. These values are public constants of that app (they identify the app, not
the user); using them is an accepted choice of the user (spec, point 3).
"""

from __future__ import annotations

import json
from typing import Any

# --- application identity -------------------------------------------------------------------
ENTRY_URL = "https://n-wap.i.tplinkcloud.com"
APP_TYPE = "TP-Link_Tapo_Android"
APP_VERSION = "3.4.451"
ACCESS_KEY = "4d11b6b9d5ea4d19a829adbb9714b057"
SECRET_KEY = "6ed7d97f3e73467f8a5bab90b577ba4c"
SIGNING_TIMESTAMP = "9999999999"  # the app signs with this fixed value
# Credentials may only be sent to these domains (and only over https).
TRUSTED_DOMAIN = "tplinkcloud.com"

# --- paths ----------------------------------------------------------------------------------
ACCOUNT_STATUS = "/api/v2/account/getAccountStatusAndUrl"
LOGIN = "/api/v2/account/login"
REFRESH = "/api/v2/account/refreshToken"
PASSTHROUGH = "/api/v2/common/passthrough"
ROOT = "/"  # `{"method": "getDeviceList"}` is posted to the root of the regional server

# Paths whose bodies hold credentials: never traced.
SECRET_PATHS = ("api/v2/account/",)

# --- error codes ----------------------------------------------------------------------------
OK = 0
WRONG_CREDENTIALS = -20601
ACCOUNT_LOCKED = -20675
MFA_REQUIRED = -20677
TOKEN_EXPIRED = -20651
REFRESH_EXPIRED = -20655
DEVICE_OFFLINE = -20571

# --- plugs ----------------------------------------------------------------------------------
PLUG_TYPE = "SMART.TAPOPLUG"


def query_params(term_id: str, token: str | None = None) -> dict[str, str]:
    params = {
        "appName": APP_TYPE,
        "appVer": APP_VERSION,
        "netType": "wifi",
        "termID": term_id,
        "ospf": "Android 14",
        "brand": "TPLINK",
        "locale": "en_US",
        "model": "Pixel",
        "termName": "Pixel",
        "termMeta": "Pixel",
    }
    if token:
        params["token"] = token
    return params


def account_status_body(user: str) -> dict[str, Any]:
    return {"appType": APP_TYPE, "cloudUserName": user}


def login_body(user: str, password: str, term_id: str) -> dict[str, Any]:
    return {
        "appType": APP_TYPE,
        "appVersion": APP_VERSION,
        "cloudPassword": password,
        "cloudUserName": user,
        "platform": "Android",
        "refreshTokenNeeded": True,
        "supportBindAccount": False,
        "terminalUUID": term_id,
        "terminalName": "Pixel",
        "terminalMeta": "Pixel",
    }


def refresh_body(refresh_token: str, term_id: str) -> dict[str, Any]:
    return {"appType": APP_TYPE, "refreshToken": refresh_token, "terminalUUID": term_id}


def device_list_body() -> dict[str, Any]:
    return {"method": "getDeviceList"}


def passthrough_body(device_id: str, method: str, params: dict[str, Any] | None) -> dict[str, Any]:
    request: dict[str, Any] = {"method": method}
    if params is not None:
        request["params"] = params
    # The device's own request travels as a JSON string inside the JSON body.
    return {"deviceId": device_id, "requestData": json.dumps(request)}


# --- the plug's own methods (Tapo "SMART" protocol) -----------------------------------------
GET_DEVICE_INFO = "get_device_info"
SET_DEVICE_INFO = "set_device_info"
GET_COUNTDOWN = "get_countdown_rules"
ADD_COUNTDOWN = "add_countdown_rule"
EDIT_COUNTDOWN = "edit_countdown_rule"
REMOVE_COUNTDOWN = "remove_countdown_rules"


def power_params(on: bool) -> dict[str, Any]:
    return {"device_on": on}


def countdown_params(minutes: int, on: bool) -> dict[str, Any]:
    seconds = minutes * 60
    return {"delay": seconds, "desired_states": {"on": on}, "enable": True, "remain": seconds}


def countdown_edit_params(rule_id: str, minutes: int, on: bool) -> dict[str, Any]:
    return {"id": rule_id, **countdown_params(minutes, on)}


def countdown_remove_params(rule_ids: list[str]) -> dict[str, Any]:
    return {"id_list": rule_ids}
