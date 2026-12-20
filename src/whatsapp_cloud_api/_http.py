"""Thin HTTP layer over the Graph API: one session, auth, timeouts, error mapping."""
from typing import Any, Optional

import requests

from .exceptions import WhatsAppAPIError

GRAPH_BASE_URL = "https://graph.facebook.com"


def api_error_from_response(response: requests.Response) -> WhatsAppAPIError:
    """Build a WhatsAppAPIError from a Graph API error response."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    err = body.get("error", {}) if isinstance(body, dict) else {}
    message = err.get("message") or f"HTTP {response.status_code}: {response.text[:200]}"
    details = None
    if isinstance(err.get("error_data"), dict):
        details = err["error_data"].get("details")
    return WhatsAppAPIError(
        message,
        code=err.get("code"),
        subcode=err.get("error_subcode"),
        error_type=err.get("type"),
        fbtrace_id=err.get("fbtrace_id"),
        details=details,
        status_code=response.status_code,
        response=response,
    )


class HttpClient:
    def __init__(
        self,
        bearer_token: str,
        version: str,
        *,
        timeout: float = 30,
        session: Optional[requests.Session] = None,
        base_url: str = GRAPH_BASE_URL,
    ) -> None:
        self.bearer_token = bearer_token
        self.version = version
        self.timeout = timeout
        self.session = session or requests.Session()
        self.base_url = base_url.rstrip("/")

    def url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        return f"{self.base_url}/{self.version}/{path.lstrip('/')}"

    def request(
        self,
        method: str,
        path: str,
        *,
        raise_on_error: bool = False,
        auth_scheme: str = "Bearer",
        headers: Optional[dict] = None,
        **kwargs: Any,
    ) -> requests.Response:
        all_headers = {"Authorization": f"{auth_scheme} {self.bearer_token}"}
        if headers:
            all_headers.update(headers)
        kwargs.setdefault("timeout", self.timeout)
        response = self.session.request(method, self.url(path), headers=all_headers, **kwargs)
        if raise_on_error and not response.ok:
            raise api_error_from_response(response)
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> Any:
        """Request and return parsed JSON, always raising on errors."""
        response = self.request(method, path, raise_on_error=True, **kwargs)
        return response.json()
