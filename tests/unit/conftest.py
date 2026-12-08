import pytest

from salfeld_mcp.config import load_settings

BASE_URL = "https://portal.test/api/"
EMAIL = "parent@example.com"
PASSWORD = "s3cret-pass"
SESSION = "sess-abc-123456"


@pytest.fixture
def settings(tmp_path):
    return load_settings(
        {
            "SALFELD_EMAIL": EMAIL,
            "SALFELD_PASSWORD": PASSWORD,
            "SALFELD_BASE_URL": BASE_URL,
            "SALFELD_TIMEZONE": "Europe/Paris",
            "SALFELD_AUDIT_LOG": str(tmp_path / "audit.jsonl"),
            "SALFELD_MIN_REQUEST_INTERVAL_MS": "0",
            "SALFELD_DEVICE_CACHE_SECONDS": "0",
        },
        env_file=tmp_path / "none.env",
    )
