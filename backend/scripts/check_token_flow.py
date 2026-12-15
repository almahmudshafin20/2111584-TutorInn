"""Check the TutorInn sign-in, refresh, reuse and logout flow against a running server.

Uses only the Python standard library, so it runs without installing anything:

    python scripts/check_token_flow.py --base-url https://your-app.vercel.app --email student@example.com

The password is prompted (or read from the TUTORINN_PASSWORD environment variable); it is
never accepted as an argument and never printed. Use an ordinary Student or Tutor account.
The script signs the account out at the end.

Steps and expected results:
  1. POST /api/auth/login                         -> 200, refresh + CSRF cookies set
  2. GET  /api/auth/me with the access token      -> 200
  3. POST /api/auth/refresh with X-CSRF-Token     -> 200, new refresh cookie, new access token
  4. POST /api/auth/refresh without X-CSRF-Token  -> 403 (CSRF protection)
  5. GET  /api/auth/me with the old access token  -> 401 (rotation retired it)
  6. Re-send the old refresh cookie               -> 401 (reuse rejected; session family revoked)
  7. Sign in again, then POST /api/auth/logout    -> 200
  8. GET  /api/auth/me with that access token     -> 401 (revoked by logout)
  9. POST /api/auth/refresh with that old cookie  -> 401
Exit code 0 means every step matched.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from getpass import getpass
from http.cookies import SimpleCookie

REFRESH_COOKIE = "tutorinn_refresh"
CSRF_COOKIE = "tutorinn_csrf"


class Client:
    """Tiny HTTP client that keeps the two auth cookies itself, so they can be replayed on purpose."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.cookies: dict[str, str] = {}

    def call(self, method: str, path: str, *, body: dict | None = None, headers: dict | None = None,
             cookies: dict[str, str] | None = None) -> tuple[int, dict]:
        jar = self.cookies if cookies is None else cookies
        request_headers = {"Accept": "application/json", "User-Agent": "tutorinn-token-flow-check"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if jar:
            request_headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in jar.items())
        request_headers.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=request_headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw, set_cookies = response.status, response.read(), response.headers.get_all("Set-Cookie") or []
        except urllib.error.HTTPError as error:
            status, raw, set_cookies = error.code, error.read(), error.headers.get_all("Set-Cookie") or []
        if cookies is None:
            for header in set_cookies:
                parsed = SimpleCookie()
                parsed.load(header)
                for name, morsel in parsed.items():
                    if name in (REFRESH_COOKIE, CSRF_COOKIE):
                        if morsel.value and morsel["max-age"] != "0":
                            self.cookies[name] = morsel.value
                        else:
                            self.cookies.pop(name, None)
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            payload = {"raw": raw[:200].decode(errors="replace")}
        return status, payload if isinstance(payload, dict) else {"data": payload}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default=os.getenv("TUTORINN_BASE_URL", "http://localhost:8000"))
    parser.add_argument("--email", default=os.getenv("TUTORINN_EMAIL"), required=os.getenv("TUTORINN_EMAIL") is None)
    args = parser.parse_args()
    password = os.getenv("TUTORINN_PASSWORD") or getpass("Password (not shown): ")

    client = Client(args.base_url)
    failures = 0

    def check(step: str, status: int, expected: int, detail: str = "") -> None:
        nonlocal failures
        ok = status == expected
        failures += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {step}: HTTP {status} (expected {expected}){' - ' + detail if detail and not ok else ''}")

    def bearer(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    status, body = client.call("POST", "/api/auth/login", body={"email": args.email, "password": password})
    check("1. login", status, 200, str(body.get("detail", "")))
    if status != 200:
        return 1
    first_access = body["access_token"]
    first_cookies = dict(client.cookies)
    if REFRESH_COOKIE not in first_cookies or CSRF_COOKIE not in first_cookies:
        print("[FAIL] login did not set both auth cookies")
        return 1

    status, _ = client.call("GET", "/api/auth/me", headers=bearer(first_access))
    check("2. /me with access token", status, 200)

    status, body = client.call("POST", "/api/auth/refresh", headers={"X-CSRF-Token": client.cookies[CSRF_COOKIE]})
    check("3. refresh with X-CSRF-Token", status, 200, str(body.get("detail", "")))
    second_access = body.get("access_token", "")
    rotated = client.cookies.get(REFRESH_COOKIE) not in (None, first_cookies[REFRESH_COOKIE])
    check("3b. refresh cookie rotated", 200 if rotated else 0, 200)

    status, _ = client.call("POST", "/api/auth/refresh", cookies=dict(client.cookies))
    check("4. refresh without X-CSRF-Token", status, 403)

    status, _ = client.call("GET", "/api/auth/me", headers=bearer(first_access))
    check("5. old access token after rotation", status, 401)

    status, _ = client.call("POST", "/api/auth/refresh", cookies=first_cookies,
                            headers={"X-CSRF-Token": first_cookies[CSRF_COOKIE]})
    check("6. reuse of the old refresh token", status, 401)
    if second_access:
        status, _ = client.call("GET", "/api/auth/me", headers=bearer(second_access))
        check("6b. reuse revoked the whole session family", status, 401)

    client.cookies.clear()
    status, body = client.call("POST", "/api/auth/login", body={"email": args.email, "password": password})
    check("7a. sign in again", status, 200, str(body.get("detail", "")))
    if status != 200:
        return 1
    access = body["access_token"]
    cookies_before_logout = dict(client.cookies)
    status, _ = client.call("POST", "/api/auth/logout",
                            headers={"X-CSRF-Token": client.cookies[CSRF_COOKIE], **bearer(access)})
    check("7b. logout", status, 200)

    status, _ = client.call("GET", "/api/auth/me", headers=bearer(access))
    check("8. access token after logout", status, 401)

    status, _ = client.call("POST", "/api/auth/refresh", cookies=cookies_before_logout,
                            headers={"X-CSRF-Token": cookies_before_logout[CSRF_COOKIE]})
    check("9. refresh token after logout", status, 401)

    print("All checks passed." if failures == 0 else f"{failures} check(s) failed.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
