"""Shared HTTP & sandbox helper for ATS provider connectors."""

from __future__ import annotations

import base64
import json
import logging
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


def try_live_json_request(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    basic_user: str | None = None,
) -> Any | None:
    """Attempt a live ATS API call with short timeout; returns None on error so sandbox fallback runs safely."""
    req_headers = {"Accept": "application/json", **(headers or {})}
    if basic_user is not None:
        token = base64.b64encode(f"{basic_user}:".encode("utf-8")).decode("ascii")
        req_headers["Authorization"] = f"Basic {token}"

    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except Exception as exc:
        logger.info("ATS live API fallback to sandbox (%s %s): %s", method, url, exc)
        return None
