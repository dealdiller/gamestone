import json
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from typing import Literal

MAX_RESPONSE_BYTES = 64 * 1024


def _connect(host: str, *, timeout: int):
    """Seam for loopback tests. Production keeps the real HTTPS transport."""
    return HTTPSConnection(host, timeout=timeout)


class ProviderError(Exception):
    """Only expose stable codes. URLs, headers and responses may contain secrets."""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ProviderError("invalid_response")
    return result


def request_json(
    method: Literal["GET", "POST"], host: str, path: str, *,
    payload: dict | None = None, headers: dict[str, str] | None = None,
) -> dict:
    request_headers = {"Accept": "application/json", **(headers or {})}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    try:
        # Never forward credentials across a redirect. A timed-out POST may
        # already have succeeded, so the transport must not replay requests.
        with closing(_connect(host, timeout=20)) as connection:
            connection.request(method, path, body, request_headers)
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise ProviderError(f"http_{response.status}")
                if response.headers.get_content_type() != "application/json":
                    raise ProviderError("invalid_response")
                size = response.length
                if size is not None and size > MAX_RESPONSE_BYTES:
                    raise ProviderError("response_too_large")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ProviderError("response_too_large")
                if size is not None and len(raw) != size:
                    raise ProviderError("invalid_response")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(data, dict):
            raise ProviderError("invalid_response")
        return data
    except TimeoutError:
        raise ProviderError("timeout") from None
    except (OSError, HTTPException):
        raise ProviderError("transport_error") from None
    except (ValueError, RecursionError):
        raise ProviderError("invalid_response") from None
