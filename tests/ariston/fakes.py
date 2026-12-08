"""A stateful fake Ariston portal, served through an httpx MockTransport."""

from __future__ import annotations

import json

import httpx

USER = "heater-user@example.com"
PASSWORD = "heater-s3cret"
GATEWAY = "AABBCCDDEEFF"
TOKEN = "tok-ariston-0123456789"
BASE_URL = "https://ariston.test/api/v2/"


class FakePortal:
    """Keeps the heater state; every request is recorded in `calls` as (method, path, body)."""

    def __init__(self) -> None:
        self.mode = 5
        self.heating = False
        self.available = 1
        self.requested = 1
        self.maximum = 4
        self.plants: list[dict] = [{"gw": GATEWAY, "name": "Salle de bain"}]
        self.calls: list[tuple[str, str, dict | None]] = []
        self.headers: list[httpx.Headers] = []
        self.logins = 0
        self.bad_token_status = 405  # what the real portal answers to a GET with a bad token
        self.reject_tokens: set[str] = set()  # tokens the portal currently refuses
        self.fail: dict[str, list[int]] = {}  # path suffix -> statuses to answer, in order
        self.apply_effect = True  # False: the portal accepts writes but never shows them
        self.apply_after_reads = 0  # the portal shows the new values only after N plantData reads
        self._pending: list[tuple[str, int]] = []
        self._reads_left = 0
        self.main_override: dict | None = None
        self.transport_errors: dict[str, int] = {}

    # --- handler ---------------------------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v2/")
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, path, body))
        self.headers.append(request.headers)

        for suffix, count in list(self.transport_errors.items()):
            if path.endswith(suffix) and count > 0:
                self.transport_errors[suffix] -= 1
                raise httpx.ConnectError("boom", request=request)
        for suffix, statuses in self.fail.items():
            if path.endswith(suffix) and statuses:
                return httpx.Response(statuses.pop(0), json={"error": "x"})

        if path == "accounts/login":
            if body != {"usr": USER, "pwd": PASSWORD}:
                return httpx.Response(401, json={"error": "bad credentials"})
            self.logins += 1
            return httpx.Response(200, json={"token": TOKEN, "act": False})

        token = request.headers.get("ar.authToken")
        if token != TOKEN or token in self.reject_tokens:
            return httpx.Response(self.bad_token_status if request.method == "GET" else 401)

        if request.method == "GET":
            return self._get(path)
        return self._post(path, body)

    def _get(self, path: str) -> httpx.Response:
        if path == "velis/plants":
            return httpx.Response(200, json=self.plants)
        if path == f"velis/medPlantData/{GATEWAY}":
            self._tick()  # each read-back round starts with this read
            if self.main_override is not None:
                return httpx.Response(200, json=self.main_override)
            return httpx.Response(
                200,
                json={
                    "mode": self.mode,
                    "heatReq": self.heating,
                    "avShw": self.available,
                    "on": True,
                },
            )
        if path == f"velis/plantData/{GATEWAY}":
            return httpx.Response(
                200,
                json={"reqShw": self.requested, "maxReqShw": self.maximum, "mode": self.mode},
            )
        return httpx.Response(404)

    def _tick(self) -> None:
        """Show the pending writes once `apply_after_reads` main reads have gone by."""
        if not self._pending:
            return
        if self._reads_left > 0:
            self._reads_left -= 1
            return
        for kind, value in self._pending:
            if kind == "mode":
                self.mode = value
            else:
                self.requested = value
        self._pending = []

    def _post(self, path: str, body: dict | None) -> httpx.Response:
        assert body is not None
        if path == f"velis/medPlantData/{GATEWAY}/mode":
            kind = "mode"
        elif path == f"velis/plantData/{GATEWAY}/showers":
            kind = "showers"
        else:
            return httpx.Response(404)
        if not self.apply_effect:
            return httpx.Response(200, json={})
        if self.apply_after_reads:
            self._pending.append((kind, body["new"]))
            self._reads_left = self.apply_after_reads
        elif kind == "mode":
            self.mode = body["new"]
        else:
            self.requested = body["new"]
        return httpx.Response(200, json={})

    # --- helpers ---------------------------------------------------------------------------

    def writes(self) -> list[tuple[str, str, dict | None]]:
        return [c for c in self.calls if c[0] == "POST" and c[1] != "accounts/login"]

    def reads(self) -> list[str]:
        return [c[1] for c in self.calls if c[0] == "GET"]
