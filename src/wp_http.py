"""HTTP client for WordPress REST API (openssl on some hosts breaks TLS with requests)."""

from __future__ import annotations

from curl_cffi import requests as curl_requests

SESSION = curl_requests.Session(impersonate="chrome")