import ast
import importlib
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import mcp_chat
from mcp_chat.prompt import PromptError, default_prompt_text, read_prompt, render_prompt

PACKAGE = Path(mcp_chat.__file__).parent
NOW = datetime(2026, 11, 29, 8, 5, tzinfo=ZoneInfo("Europe/Paris"))  # a Sunday


# --- prompts --------------------------------------------------------------------------------------


def test_placeholders_are_filled_in():
    out = render_prompt("{{weekday}} {{date}} {{time}} {{timezone}} {{unknown}}", NOW)
    assert out == "dimanche 29/11/2026 08:05 Europe/Paris {{unknown}}"


def test_every_weekday_is_named_in_french():
    names = [
        render_prompt("{{weekday}}", datetime(2026, 11, 23 + i, tzinfo=ZoneInfo("UTC")))
        for i in range(7)
    ]
    assert names == ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def test_the_default_prompt_is_generic_and_complete():
    text = default_prompt_text()
    assert all(p in text for p in ("{{date}}", "{{time}}", "{{weekday}}", "{{timezone}}"))
    assert "salfeld" not in text.lower() and "téléphone" not in text.lower()
    assert "{{" not in render_prompt(text, NOW)  # nothing left unfilled


def test_a_prompt_file_replaces_the_default(tmp_path):
    f = tmp_path / "p.md"
    f.write_text("  Mon rôle.  \n")
    assert read_prompt(f) == "  Mon rôle.  \n"
    assert render_prompt(read_prompt(f), NOW) == "Mon rôle."
    assert read_prompt(None) == default_prompt_text()


def test_missing_or_empty_prompt_files_are_reported(tmp_path):
    with pytest.raises(PromptError, match="Impossible de lire"):
        read_prompt(tmp_path / "absent.md")
    empty = tmp_path / "empty.md"
    empty.write_text("  \n")
    with pytest.raises(PromptError, match="vide"):
        read_prompt(empty)


# --- independence from the Salfeld server ---------------------------------------------------------


def python_files():
    return sorted(PACKAGE.rglob("*.py"))


def test_the_package_imports_nothing_from_the_salfeld_server():
    for path in python_files():
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            assert not any(n.split(".")[0] == "salfeld_mcp" for n in names), path


def test_the_package_never_mentions_salfeld():
    for path in [*python_files(), *PACKAGE.rglob("*.md")]:
        assert not re.search(r"salfeld", path.read_text(), re.IGNORECASE), path


def test_the_package_can_be_imported_without_the_salfeld_server_installed(monkeypatch):
    import sys

    blocked = {k: sys.modules.pop(k) for k in list(sys.modules) if k.split(".")[0] == "salfeld_mcp"}
    monkeypatch.setitem(sys.modules, "salfeld_mcp", None)  # any import of it now raises
    try:
        for name in ("config", "prompt", "answers", "errors", "policy", "approval", "core", "cli"):
            importlib.reload(importlib.import_module(f"mcp_chat.{name}"))
    finally:
        sys.modules.update(blocked)


# --- telemetry ------------------------------------------------------------------------------------


def test_telemetry_is_switched_off_at_import():
    for name, value in (
        ("OTEL_SDK_DISABLED", "true"),
        ("OTEL_TRACES_EXPORTER", "none"),
        ("OTEL_METRICS_EXPORTER", "none"),
        ("OTEL_LOGS_EXPORTER", "none"),
    ):
        assert os.environ[name] == value


def test_telemetry_is_forced_off_even_if_the_environment_asks_otherwise(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "otlp")
    importlib.reload(mcp_chat)
    assert os.environ["OTEL_SDK_DISABLED"] == "true"
    assert os.environ["OTEL_TRACES_EXPORTER"] == "none"


def test_no_tracer_provider_with_an_exporter_exists():
    from opentelemetry import trace

    provider = trace.get_tracer_provider()
    processors = getattr(getattr(provider, "_active_span_processor", None), "_span_processors", ())
    assert len(processors) == 0, "a span processor/exporter is registered"


def test_the_package_never_configures_strands_telemetry():
    for path in python_files():
        text = path.read_text()
        assert "StrandsTelemetry" not in text and "setup_otlp_exporter" not in text, path
