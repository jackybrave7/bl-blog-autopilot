"""HTTPS client for WordPress (OpenSSL in some environments fails TLS; curl_cffi works)."""

from __future__ import annotations

from curl_cffi import requests as curl_requests

WP_IMPERSONATE = "chrome"

SESSION = curl_requests.Session(impersonate=WP_IMPERSONATE)