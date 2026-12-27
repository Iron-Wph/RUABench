"""Probe remote policy inference servers over HTTP or WebSocket."""

from __future__ import annotations

import json
import struct
import urllib.request
from typing import Any

from ruabench.core.policy_endpoint import PolicyEndpoint
from ruabench.core.ws_client import (
    WS_OP_BINARY,
    WS_OP_TEXT,
    ws_connect,
    ws_recv_message,
    ws_send_frame,
)
from ruabench.runner.evaluation.policy_spec import PolicySpec

__all__ = ["probe_endpoint"]

_WS_PROBE_MAX_BYTES = 16 * 1024 * 1024


def _probe_ws_metadata(parsed: PolicyEndpoint, timeout_s: float) -> Any:
    """Probe metadata over RFC 6455 WebSocket using stdlib only (no policy package imports)."""
    req_json = b'{"op":"metadata"}'
    payload = struct.pack(">I", len(req_json)) + req_json
    with ws_connect(parsed, timeout_s=timeout_s) as bsock:
        ws_send_frame(bsock.sock, WS_OP_BINARY, (payload,), len(payload), mask=True)
        reply = ws_recv_message(
            bsock,
            _WS_PROBE_MAX_BYTES,
            expect_masked=False,
            reply_mask=True,
        )
    if reply is None:
        raise EOFError("policy WebSocket closed before replying")
    opcode, body = reply
    if opcode not in (WS_OP_BINARY, WS_OP_TEXT):
        raise ValueError(f"unexpected WebSocket opcode: {opcode}")
    envelope = json.loads(body.decode("utf-8"))
    if not isinstance(envelope, dict):
        raise ValueError("expected JSON object envelope")
    status = envelope.get("status")
    if not isinstance(status, int) or isinstance(status, bool):
        raise ValueError("missing status in WebSocket probe response")
    if status != 200:
        raise RuntimeError(f"WS {status}: {envelope.get('error', 'probe failed')}")
    return envelope.get("body")


def probe_endpoint(
    spec: PolicySpec,
    endpoint: str,
    *,
    timeout_s: float = 10.0,
    expected_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify the remote VLA inference server is reachable and matches the policy protocol."""
    parsed = PolicyEndpoint.parse(endpoint)
    if parsed.scheme in {"ws", "wss"}:
        url = endpoint.rstrip("/")
        try:
            payload = _probe_ws_metadata(parsed, timeout_s=timeout_s)
        except Exception as exc:
            raise RuntimeError(
                f"{spec.name} server probe failed at {url}; start the server or check --endpoint: {exc}"
            ) from exc
    else:
        url = endpoint.rstrip("/") + spec.probe_path
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(url, timeout=timeout_s) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"{spec.name} server probe failed at {url}; start the server or check --endpoint: {exc}"
            ) from exc
    if not isinstance(payload, dict):
        raise ValueError(f"unexpected {spec.name} probe payload from {url}")
    expected_protocol = (expected_metadata or {}).get("protocol", spec.protocol)
    if expected_protocol is not None and payload.get("protocol") != expected_protocol:
        raise ValueError(
            f"{spec.name} server at {url} reported protocol {payload.get('protocol')!r}, "
            f"expected {expected_protocol!r}"
        )
    if expected_metadata and any(payload.get(k) != v for k, v in expected_metadata.items()):
        raise ValueError(f"{spec.name} server at {url} does not match the policy contract")
    return payload
