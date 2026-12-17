"""Run from the simulated Supervisor container, never from a live HA instance."""
import hashlib
import http.cookiejar
import json
import time
from urllib.request import build_opener, HTTPCookieProcessor, Request

base = 'http://172.30.32.3:18189'
client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(path, data=None):
    request = Request(base + path, data, headers={
        "X-Ingress-Path": "/", "Content-Type": "application/json"})
    with client.open(request, timeout=5) as response:
        return response.read()


assert b"EasyTier Dashboard" in get("/")
assert b"location.pathname" in get("/api_meta.js")
get("/api/v1/auth/login", json.dumps({
    "username": "haos",
    "password": hashlib.md5(b"ci-console-test").hexdigest()
}).encode())
for attempt in range(25):
    summary = json.loads(get("/api/v1/summary"))
    if summary.get("device_count") == 1:
        print("Official dashboard login and device check passed")
        break
    time.sleep(1)
else:
    raise RuntimeError(f"Local node missing: {summary}")
