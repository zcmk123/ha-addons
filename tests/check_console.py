"""Run from the simulated Supervisor container, never from a live HA instance."""
import hashlib
import http.cookiejar
import ipaddress
import json
import sys
import uuid
import time
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request

base = 'http://172.30.32.3:18189'
client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
stage = sys.argv[1]


def request(path, data=None, method=None, identity=True):
    headers = {"X-Ingress-Path": "/", "Content-Type": "application/json"}
    if identity:
        headers["X-Remote-User-Id"] = "admin-test"
    req = Request(base + path, json.dumps(data).encode() if data else None,
                  headers=headers, method=method)
    with client.open(req, timeout=10) as response:
        return response.read()


try:
    request("/", identity=False)
except HTTPError as exc:
    assert exc.code == 403
else:
    raise AssertionError("Missing Supervisor identity accepted")

assert b"EasyTier Dashboard" in request("/")
if stage == "password":
    request("/api/v1/auth/login", {"username": "haos",
            "password": hashlib.md5(b"ci-console-test").hexdigest()})
else:
    assert b"#/h/" in request("/api_meta.js")

for attempt in range(35):
    machines = json.loads(request("/api/v1/machines"))["machines"]
    if machines:
        info = machines[0].get("info") or {}
        ids = info.get("running_network_instances") or []
        if info and (ids or stage == "fresh"):
            break
    time.sleep(1)
else:
    raise RuntimeError("Node or network missing")
assert info["hostname"] == "haos"
if stage == "fresh":
    assert not ids
    print("Fresh install accepts empty options")
    sys.exit()
assert len(ids) == 1


def as_uuid(parts):
    return uuid.UUID(hex="".join(f"{parts['part'+str(i)]:08x}" for i in range(1,5)))


path = f'/api/v1/machines/{as_uuid(info["machine_id"])}/networks/config/{as_uuid(ids[0])}'
cfg = json.loads(request(path))
assert cfg["network_name"] == "isolated"
assert cfg["network_secret"] == "dummy-ci-only"
assert [str(ipaddress.ip_network(c)) for c in cfg["proxy_cidrs"]] == ["192.0.2.5/32"]
if stage == "import":
    assert cfg["virtual_ipv4"] == "10.144.144.2"
    cfg["virtual_ipv4"] = "10.144.144.9"
    # The official editor stops the active network before editing it.
    # Save alone creates a disabled entry. Save and start re-enables it.
    state_path = path.replace("/config/", "/")
    request(state_path, {"disabled": True}, "PUT")
    request(path, {"config": cfg}, "PUT")
    request(state_path, {"disabled": False}, "PUT")
else:
    assert cfg["virtual_ipv4"] == "10.144.144.9"
print("Web network verified", stage)
