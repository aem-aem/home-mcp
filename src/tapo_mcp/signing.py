"""Request signing for the TP-Link cloud (HMAC-SHA1), as the Tapo app does it.

Every request carries two headers computed over the exact bytes of the JSON body:

    Content-MD5:     base64(md5(body))
    X-Authorization: Timestamp=<ts>, Nonce=<uuid4>, AccessKey=<key>, Signature=<hex hmac-sha1>

where the HMAC is keyed with the application's secret key and covers
"<content_md5>\\n<timestamp>\\n<nonce>\\n<url path without query>". The key pair identifies the
application, not the user. Pure functions: no network.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid


def content_md5(body: bytes) -> str:
    return base64.b64encode(hashlib.md5(body).digest()).decode()  # noqa: S324 - part of the protocol


def signing_headers(
    body: bytes,
    path: str,
    *,
    access_key: str,
    secret_key: str,
    timestamp: str,
    nonce: str | None = None,
) -> dict[str, str]:
    md5 = content_md5(body)
    nonce = nonce or str(uuid.uuid4())
    to_sign = f"{md5}\n{timestamp}\n{nonce}\n{path}"
    signature = hmac.new(secret_key.encode(), to_sign.encode(), hashlib.sha1).hexdigest()
    return {
        "Content-MD5": md5,
        "X-Authorization": (
            f"Timestamp={timestamp}, Nonce={nonce}, AccessKey={access_key}, Signature={signature}"
        ),
    }
