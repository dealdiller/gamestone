import logging

import requests

logger = logging.getLogger(__name__)

TIMEOUT = 30
RETRIES = 3


class LiveProviderError(Exception):
    """Stable codes only. Response bodies may contain secrets."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


class LiveSession:
    """One HTTPS client per provider. Credentials stay on the worker side."""

    def __init__(self, base_url: str, *, headers: dict[str, str] | None = None):
        if not base_url.startswith("https://"):
            raise LiveProviderError("invalid_configuration")
        self._base = base_url.rstrip("/")
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json", **(headers or {})})

    def request(
        self, method: str, path: str, *,
        params: dict | None = None, data: dict | None = None, json_body: dict | None = None,
    ) -> dict:
        url = self._base + path
        if not url.startswith("https://"):
            raise LiveProviderError("invalid_configuration")
        last_code = "transport_error"
        for attempt in range(1, RETRIES + 1):
            try:
                response = self._session.request(
                    method, url, params=params, data=data, json=json_body, timeout=TIMEOUT,
                )
            except requests.exceptions.Timeout:
                last_code = "timeout"
            except requests.exceptions.RequestException:
                last_code = "transport_error"
            else:
                if response.status_code in (408, 429, 500, 502, 503, 504) and attempt < RETRIES:
                    continue
                if not 200 <= response.status_code < 300:
                    raise LiveProviderError(f"http_{response.status_code}", status=response.status_code)
                try:
                    payload = response.json()
                except ValueError:
                    raise LiveProviderError("invalid_response") from None
                if not isinstance(payload, dict):
                    raise LiveProviderError("invalid_response")
                return payload
        raise LiveProviderError(last_code)