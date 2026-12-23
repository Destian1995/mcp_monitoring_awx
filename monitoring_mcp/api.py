"""HTTP access to the configured internal infrastructure APIs."""

import os
import ssl
from urllib.parse import urlsplit

import httpx


def request_json(
    service: str, path: str, *, method: str = "GET", params=None, payload=None, base_url: str | None = None,
):
    url_setting = f"{service}_URL" if base_url is None else f"{service}_URLS"
    base_url = (os.environ.get(url_setting, "") if base_url is None else base_url).strip().rstrip("/")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"Set {url_setting} to a valid internal server URL")
    if parsed.query or parsed.fragment:
        raise ValueError(f"{url_setting} must not contain a query or fragment")

    token = os.environ.get(f"{service}_TOKEN", "").strip()
    if service == "AWX" and not token:
        raise ValueError("Set AWX_TOKEN to an AWX OAuth2 token")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    ca_file = os.environ.get("TLS_CA_FILE", "").strip()
    tls = ssl.create_default_context()
    if ca_file:
        tls.load_verify_locations(cafile=ca_file)

    try:
        with httpx.Client(
            headers=headers,
            verify=tls,
            timeout=float(os.environ.get("HTTP_TIMEOUT_SECONDS", "30")),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            response = client.request(
                method, f"{base_url}/{path.lstrip('/')}", params=params, json=payload
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"{service} returned HTTP {exc.response.status_code} for {path}") from None
    except httpx.RequestError as exc:
        if method == "POST":
            raise RuntimeError(f"{service} launch outcome is unknown: {type(exc).__name__}. Check existing jobs before retrying.") from None
        raise RuntimeError(f"{service} request failed: {type(exc).__name__}") from None


def awx_page(path: str, fields: tuple[str, ...], page: int = 1, **filters) -> dict:
    if page < 1:
        raise ValueError("page must be positive")
    result = request_json("AWX", path, params={"page": page, "page_size": 20, **filters})
    return {
        "count": result.get("count"),
        "page": page,
        "has_more": bool(result.get("next")),
        "results": [{key: item.get(key) for key in fields} for item in result.get("results", [])],
    }


def positive_id(value: int) -> int:
    if value < 1:
        raise ValueError("ID must be positive")
    return value
