import pytest

from salfeld_mcp.config import load_settings
from salfeld_mcp.errors import ConfigError

BASE = {"SALFELD_EMAIL": "parent@example.com", "SALFELD_PASSWORD": "s3cret-pass"}


def test_reads_from_environ(tmp_path):
    s = load_settings(BASE, env_file=tmp_path / "missing.env")
    assert s.email == "parent@example.com"
    assert s.read_only is False
    assert s.base_url.endswith("/api/")


def test_falls_back_to_env_file(tmp_path):
    f = tmp_path / ".env"
    f.write_text("SALFELD_EMAIL=a@b.c\nSALFELD_PASSWORD=pw123456\n")
    s = load_settings({}, env_file=f)
    assert s.email == "a@b.c"
    assert s.password == "pw123456"


def test_environ_wins_over_file(tmp_path):
    f = tmp_path / ".env"
    f.write_text("SALFELD_EMAIL=file@b.c\nSALFELD_PASSWORD=filepw12\n")
    s = load_settings(BASE, env_file=f)
    assert s.email == "parent@example.com"


@pytest.mark.parametrize("missing", ["SALFELD_EMAIL", "SALFELD_PASSWORD"])
def test_missing_variable_is_named_without_values(missing, tmp_path):
    env = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ConfigError) as exc:
        load_settings(env, env_file=tmp_path / "none.env")
    msg = str(exc.value)
    assert missing in msg
    assert "s3cret-pass" not in msg and "parent@example.com" not in msg


def test_repr_hides_secrets(tmp_path):
    s = load_settings(BASE, env_file=tmp_path / "none.env")
    text = repr(s)
    assert "s3cret-pass" not in text
    assert "parent@example.com" not in text


@pytest.mark.parametrize(
    "raw,expected", [("true", True), ("1", True), ("false", False), ("", False)]
)
def test_read_only_parsing(raw, expected, tmp_path):
    s = load_settings({**BASE, "SALFELD_READ_ONLY": raw}, env_file=tmp_path / "n.env")
    assert s.read_only is expected


def test_invalid_values_raise(tmp_path):
    nf = tmp_path / "n.env"
    with pytest.raises(ConfigError, match="SALFELD_READ_ONLY"):
        load_settings({**BASE, "SALFELD_READ_ONLY": "maybe"}, env_file=nf)
    with pytest.raises(ConfigError, match="SALFELD_TIMEZONE"):
        load_settings({**BASE, "SALFELD_TIMEZONE": "Mars/Base"}, env_file=nf)
    with pytest.raises(ConfigError, match="SALFELD_LOG_LEVEL"):
        load_settings({**BASE, "SALFELD_LOG_LEVEL": "LOUD"}, env_file=nf)


def test_timezone_and_base_url_normalised(tmp_path):
    s = load_settings(
        {**BASE, "SALFELD_TIMEZONE": "Europe/Paris", "SALFELD_BASE_URL": "http://x.test/api"},
        env_file=tmp_path / "n.env",
    )
    assert str(s.timezone) == "Europe/Paris"
    assert s.base_url == "http://x.test/api/"
