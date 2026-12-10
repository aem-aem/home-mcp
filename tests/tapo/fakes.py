"""A stateful fake TP-Link cloud with one plug behind it, served through an httpx MockTransport."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import httpx

from tapo_mcp import endpoints

USER = "parent@example.com"
PASSWORD = "tapo-s3cret-pass"
TOKEN = "tok-tapo-0123456789abcdef"
REFRESH = "ref-tapo-0123456789abcdef"
NEW_TOKEN = "tok-tapo-renewed-0123456789"
DEVICE_ID = "80221AABBCCDDEEFF00112233445566778899"
MAC = "AA-BB-CC-DD-EE-FF"
ENTRY = "https://n-wap.i.tplinkcloud.com"
REGIONAL = "https://eu-wap.tplinkcloud.com"
NAME = "Prise salon"


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


class FakeCloud:
    """Keeps the plug's state. Every request is recorded in `calls` as (host, path, body)."""

    def __init__(self) -> None:
        self.on = False
        self.online = True
        self.rules: list[dict] = []  # countdown rules, as the plug stores them
        self.max_rules = 1
        self.calls: list[tuple[str, str, dict]] = []
        self.logins = 0
        self.refreshes = 0
        self.headers: list[httpx.Headers] = []
        self.params: list[dict] = []
        self.regional = REGIONAL
        self.token = TOKEN
        self.login_error: int | str | None = None  # outer error code of the login answer
        self.login_inner_error: int | str | None = None  # error inside result, outer code 0
        self.expire_token_once = False
        self.refresh_fails = False
        self.device_error: dict[str, int] = {}  # plug method -> error_code answered by the plug
        self.cloud_error: dict[str, int] = {}  # plug method -> error_code answered by the cloud
        self.fail_http: dict[str, list[int]] = {}  # path or plug method -> HTTP statuses
        self.net_errors: dict[str, int] = {}
        self.devices: list[dict] | None = None
        self.apply_effect = True  # False: the plug accepts writes but never shows them
        self.plug_methods: list[str] = []
        self.signature_checks: list[bool] = []

    # --- helpers ---------------------------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def plug_entry(self) -> dict:
        return {
            "deviceId": DEVICE_ID,
            "alias": b64(NAME),
            "deviceModel": "P100",
            "deviceType": endpoints.PLUG_TYPE,
            "status": 1 if self.online else 0,
            "deviceMac": MAC.replace("-", ""),
            "appServerUrl": self.regional,
        }

    def writes(self) -> list[str]:
        return [
            m
            for m in self.plug_methods
            if m
            in (
                endpoints.SET_DEVICE_INFO,
                endpoints.ADD_COUNTDOWN,
                endpoints.EDIT_COUNTDOWN,
                endpoints.REMOVE_COUNTDOWN,
            )
        ]

    def _signed_ok(self, request: httpx.Request, path: str) -> bool:
        """Recompute the signature the way the cloud would."""
        body = request.content
        auth = dict(p.strip().split("=", 1) for p in request.headers["X-Authorization"].split(","))
        md5 = base64.b64encode(hashlib.md5(body).digest()).decode()
        to_sign = f"{md5}\n{auth['Timestamp']}\n{auth['Nonce']}\n{path}"
        expected = hmac.new(endpoints.SECRET_KEY.encode(), to_sign.encode(), hashlib.sha1)
        return (
            request.headers["Content-MD5"] == md5
            and auth["AccessKey"] == endpoints.ACCESS_KEY
            and auth["Signature"] == expected.hexdigest()
        )

    # --- handler ---------------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path or "/"
        body = json.loads(request.content) if request.content else {}
        host = f"{request.url.scheme}://{request.url.host}"
        self.calls.append((host, path, body))
        self.headers.append(request.headers)
        self.params.append(dict(request.url.params))
        self.signature_checks.append(self._signed_ok(request, path))

        key = body.get("method") if path == "/" else path
        if path == endpoints.PASSTHROUGH:
            key = json.loads(body["requestData"])["method"]
        for name, count in list(self.net_errors.items()):
            if key == name and count > 0:
                self.net_errors[name] -= 1
                raise httpx.ConnectError("boom", request=request)
        for name, statuses in self.fail_http.items():
            if key == name and statuses:
                return httpx.Response(statuses.pop(0), text="oops")

        if path == endpoints.ACCOUNT_STATUS:
            return self._ok({"appServerUrl": self.regional})
        if path == endpoints.LOGIN:
            return self._login(body)
        if path == endpoints.REFRESH:
            return self._refresh(body)

        token = request.url.params.get("token")
        if token != self.token:
            return self._answer(endpoints.TOKEN_EXPIRED)
        if self.expire_token_once:
            self.expire_token_once = False
            self.token = "something-else"
            return self._answer(endpoints.TOKEN_EXPIRED)

        if path == "/" and body.get("method") == "getDeviceList":
            devices = self.devices if self.devices is not None else [self.plug_entry()]
            return self._ok({"deviceList": devices})
        if path == endpoints.PASSTHROUGH:
            return self._passthrough(body)
        return httpx.Response(404)

    @staticmethod
    def _answer(code: int, result: dict | None = None, msg: str | None = None) -> httpx.Response:
        payload: dict = {"error_code": code}
        if result is not None:
            payload["result"] = result
        if msg:
            payload["msg"] = msg
        return httpx.Response(200, json=payload)

    def _ok(self, result: dict) -> httpx.Response:
        return self._answer(0, result)

    def _login(self, body: dict) -> httpx.Response:
        if self.login_error is not None:
            return self._answer(int(self.login_error), msg="login refused")
        if body.get("cloudUserName") != USER or body.get("cloudPassword") != PASSWORD:
            return self._answer(endpoints.WRONG_CREDENTIALS, msg="bad credentials")
        self.logins += 1
        self.token = TOKEN
        if self.login_inner_error is not None:
            return self._ok({"errorCode": self.login_inner_error, "errorMsg": "inner"})
        return self._ok(
            {"token": TOKEN, "refreshToken": REFRESH, "errorCode": "0", "nickname": "x"}
        )

    def _refresh(self, body: dict) -> httpx.Response:
        self.refreshes += 1
        if self.refresh_fails or body.get("refreshToken") != REFRESH:
            return self._answer(endpoints.REFRESH_EXPIRED)
        self.token = NEW_TOKEN
        return self._ok({"token": NEW_TOKEN, "refreshToken": REFRESH})

    # --- the plug --------------------------------------------------------------------------

    def _passthrough(self, body: dict) -> httpx.Response:
        request = json.loads(body["requestData"])
        method, params = request["method"], request.get("params")
        self.plug_methods.append(method)
        if body["deviceId"] != DEVICE_ID:
            return self._answer(-20600, msg="unknown device")
        if method in self.cloud_error:
            return self._answer(self.cloud_error[method], msg="cloud says no")
        if not self.online:
            return self._answer(endpoints.DEVICE_OFFLINE, msg="Device is offline")
        if method in self.device_error:
            return self._reply({"error_code": self.device_error[method]})
        return self._reply(self._run(method, params))

    def _reply(self, data: dict) -> httpx.Response:
        return self._ok({"responseData": json.dumps(data)})

    def _run(self, method: str, params: dict | None) -> dict:
        if method == endpoints.GET_DEVICE_INFO:
            return {
                "error_code": 0,
                "result": {
                    "device_on": self.on,
                    "nickname": b64(NAME),
                    "mac": MAC,
                    "ip": "192.168.1.50",
                    "ssid": b64("MyWifi"),
                    "latitude": 4800,
                    "longitude": 200,
                    "overheated": False,
                },
            }
        if method == endpoints.GET_COUNTDOWN:
            return {
                "error_code": 0,
                "result": {"enable": True, "rule_list": self.rules, "sum": len(self.rules)},
            }
        if method == endpoints.SET_DEVICE_INFO:
            assert params is not None
            if self.apply_effect:
                self.on = params["device_on"]
            return {"error_code": 0}
        if method == endpoints.ADD_COUNTDOWN:
            assert params is not None
            if len(self.rules) >= self.max_rules:
                return {"error_code": -1001}
            if self.apply_effect:
                self.rules.append(
                    {
                        "id": f"rule{len(self.rules) + 1}",
                        "enable": params["enable"],
                        "delay": params["delay"],
                        "desired_states": params["desired_states"],
                        "remain": params["remain"],
                    }
                )
            return {"error_code": 0, "result": {"id": "rule1"}}
        if method == endpoints.EDIT_COUNTDOWN:
            assert params is not None
            rule = next((r for r in self.rules if r["id"] == params["id"]), None)
            if rule is None:
                return {"error_code": -1002}
            if self.apply_effect:
                rule.update({k: v for k, v in params.items() if k != "id"})
            return {"error_code": 0}
        if method == endpoints.REMOVE_COUNTDOWN:
            assert params is not None
            if self.apply_effect:
                self.rules = [r for r in self.rules if r["id"] not in params["id_list"]]
            return {"error_code": 0}
        return {"error_code": -1003}
