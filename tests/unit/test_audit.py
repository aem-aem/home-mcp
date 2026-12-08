import json
import os
import stat

from salfeld_mcp.logging_setup import register_secrets
from salfeld_mcp.safety.audit import AuditLog


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_appends_one_json_line_per_record(tmp_path):
    log = AuditLog(tmp_path / "state" / "audit.jsonl")
    await log.append({"ts": "t1", "tool": "set_extension", "result": "ok", "args": {"minutes": 5}})
    await log.append({"ts": "t2", "tool": "cancel_block", "result": "ok"})
    rows = lines(tmp_path / "state" / "audit.jsonl")
    assert [r["tool"] for r in rows] == ["set_extension", "cancel_block"]
    assert rows[0]["args"] == {"minutes": 5}


async def test_file_and_folder_are_private(tmp_path):
    path = tmp_path / "state" / "audit.jsonl"
    await AuditLog(path).append({"tool": "x"})
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


async def test_unknown_fields_are_dropped(tmp_path):
    path = tmp_path / "audit.jsonl"
    await AuditLog(path).append(
        {"tool": "x", "headers": {"X-sessionId": "leak"}, "password": "leak", "result": "ok"}
    )
    text = path.read_text()
    assert "leak" not in text and "headers" not in text and "password" not in text


async def test_registered_secrets_are_masked_in_values(tmp_path):
    register_secrets("super-secret-value")
    path = tmp_path / "audit.jsonl"
    await AuditLog(path).append(
        {
            "tool": "x",
            "error": "failed with super-secret-value",
            "args": {"a": "super-secret-value"},
        }
    )
    assert "super-secret-value" not in path.read_text()


async def test_append_only_across_instances(tmp_path):
    path = tmp_path / "audit.jsonl"
    await AuditLog(path).append({"tool": "a"})
    await AuditLog(path).append({"tool": "b"})
    assert [r["tool"] for r in lines(path)] == ["a", "b"]


async def test_unwritable_location_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    await AuditLog(blocker / "sub" / "audit.jsonl").append({"tool": "x"})  # parent is a file
