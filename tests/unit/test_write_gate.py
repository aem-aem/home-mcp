import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.portal.models import DeviceInfo
from salfeld_mcp.safety.audit import AuditLog
from salfeld_mcp.safety.write_gate import PENDING_MESSAGE, Plan, WriteGate

from .fakes import device

DEV = DeviceInfo.model_validate(device())
NOW = datetime(2026, 11, 28, 18, 0, tzinfo=ZoneInfo("Europe/Paris"))


class Recorder:
    """Stands in for the portal: a single integer value that `apply` writes."""

    def __init__(self, value=0, takes_effect=True, apply_error=None, read_error=None):
        self.value = value
        self.takes_effect = takes_effect
        self.apply_error = apply_error
        self.read_error = read_error
        self.applied = 0
        self.reads = 0

    def plan(self, target):
        async def apply():
            self.applied += 1
            if self.apply_error:
                raise self.apply_error
            if self.takes_effect:
                self.value = target

        async def read():
            self.reads += 1
            if self.read_error:
                raise self.read_error
            return self.value

        return Plan(
            summary=f"Mettre la valeur à {target}",
            before=self.value,
            after=target,
            apply=apply,
            read_state=read,
            details={"resolved": "2026-11-28T20:00:00+01:00"},
        )


@pytest.fixture
def gate(tmp_path):
    return WriteGate(AuditLog(tmp_path / "audit.jsonl"), lambda: NOW), tmp_path / "audit.jsonl"


def audit_rows(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


@pytest.mark.parametrize("confirm", [False, None, "true", 1, "yes"])
async def test_without_real_confirmation_nothing_is_written(gate, confirm):
    g, path = gate
    rec = Recorder(value=0)
    out = await g.run(
        tool="set_extension", device=DEV, args={"minutes": 5}, confirm=confirm, plan=rec.plan(5)
    )
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == 0 and out["after"] == 5
    assert out["details"]["resolved"] == "2026-11-28T20:00:00+01:00"
    assert "confirm=true" in out["how_to_confirm"]
    assert rec.applied == 0 and rec.reads == 0 and rec.value == 0
    assert audit_rows(path) == []  # a preview is not a write


async def test_confirmed_write_applies_rereads_and_audits(gate):
    g, path = gate
    rec = Recorder(value=0)
    out = await g.run(
        tool="set_extension", device=DEV, args={"minutes": 5}, confirm=True, plan=rec.plan(5)
    )
    assert out["status"] == "applied"
    assert out["before"] == 0 and out["after"] == 5 and out["expected"] == 5
    assert out["pending_sync"] is False
    assert rec.applied == 1 and rec.reads == 1
    [row] = audit_rows(path)
    assert row["tool"] == "set_extension" and row["result"] == "ok"
    assert row["device_id"] == "dev-1" and row["args"] == {"minutes": 5}
    assert row["before"] == 0 and row["after"] == 5 and row["pending_sync"] is False
    assert row["ts"] == NOW.isoformat()


async def test_write_not_yet_visible_is_reported_as_pending_sync(gate):
    g, path = gate
    rec = Recorder(value=0, takes_effect=False)
    out = await g.run(tool="set_extension", device=DEV, args={}, confirm=True, plan=rec.plan(5))
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert out["after"] == 0 and out["expected"] == 5
    assert out["message"] == PENDING_MESSAGE
    assert audit_rows(path)[0]["pending_sync"] is True


async def test_failed_read_back_does_not_turn_a_write_into_a_failure(gate):
    g, path = gate
    rec = Recorder(read_error=RuntimeError("boom"))
    out = await g.run(tool="set_extension", device=DEV, args={}, confirm=True, plan=rec.plan(5))
    assert out["status"] == "applied" and out["pending_sync"] is True and out["after"] is None
    assert rec.applied == 1
    assert audit_rows(path)[0]["result"] == "ok"


async def test_failed_write_is_audited_and_raised(gate):
    g, path = gate
    rec = Recorder(apply_error=ValueError("portal said no"))
    with pytest.raises(ValueError, match="portal said no"):
        await g.run(
            tool="set_extension", device=DEV, args={"minutes": 5}, confirm=True, plan=rec.plan(5)
        )
    assert rec.applied == 1 and rec.reads == 0
    [row] = audit_rows(path)
    assert row["result"] == "error" and "portal said no" in row["error"]


async def test_each_confirmed_call_is_applied_once(gate):
    g, path = gate
    rec = Recorder()
    await g.run(tool="t", device=DEV, args={}, confirm=True, plan=rec.plan(1))
    await g.run(tool="t", device=DEV, args={}, confirm=True, plan=rec.plan(2))
    assert rec.applied == 2 and len(audit_rows(path)) == 2


async def test_custom_matcher_is_used(gate):
    g, _ = gate
    rec = Recorder(value=0)
    plan = rec.plan(5)
    plan.matches = lambda actual, expected: abs(actual - expected) <= 5
    rec.takes_effect = False
    out = await g.run(tool="t", device=DEV, args={}, confirm=True, plan=plan)
    assert out["pending_sync"] is False
