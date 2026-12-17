"""Local EasyTier web-embed process and Supervisor Ingress adapter."""
import asyncio
import hashlib
import json
from pathlib import Path
import secrets
import signal
import socket
import sqlite3

from aiohttp import ClientSession, ClientError, DummyCookieJar, web
from argon2 import PasswordHasher

LOOPBACK = "127.0.0.1"
SUPERVISOR = "172.30.32.2"
INGRESS_PORT = 18189
DB = Path("/data/easytier-web.db")

# Use the current Ingress path, even if the previous session URL was cached.
META = """
const base = location.origin + location.pathname.replace(/\\/+$/, '');
window.apiMeta = {api_host: base};
localStorage.setItem('apiHosts', JSON.stringify([{value:base,usedAt:Date.now()}]));
if (localStorage.getItem('apiHost')) localStorage.setItem('apiHost', btoa(base));
if (location.hash.startsWith('#/h/') && !location.hash.startsWith('#/h/'+btoa(base)))
  history.replaceState(null, '', location.pathname);
"""


def available_port(host):
    with socket.socket() as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def configure_account(db, password):
    # v2.6.4 uses the database username as agent token. Keep this random,
    # separate from the public login alias, and rotate it on each start.
    token = secrets.token_hex(24)
    # Official dashboard sends an MD5 digest to the Argon2 verifier.
    digest = hashlib.md5(password.encode(), usedforsecurity=False).hexdigest()
    hashed = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1).hash(digest)
    with sqlite3.connect(db) as conn:
        if conn.execute("SELECT id FROM users ORDER BY id").fetchall() != [(1,), (2,)]:
            raise RuntimeError("Unexpected EasyTier user schema")
        conn.execute("UPDATE users SET username=?, password=? WHERE id=1", (token, hashed))
        conn.execute("UPDATE users SET username=?, password=? WHERE id=2",
                     (secrets.token_hex(24), "!"))
        conn.execute("DELETE FROM tower_sessions")
    return token


async def backend(session, password, children, db=DB):
    api = available_port(LOOPBACK)
    agent = available_port("0.0.0.0")
    while agent == api:
        agent = available_port("0.0.0.0")
    url = f"http://{LOOPBACK}:{api}"
    proc = await asyncio.create_subprocess_exec(
        "easytier-web-embed", "--db", str(db), "--disable-registration",
        "--api-server-addr", LOOPBACK, "--web-server-addr", LOOPBACK,
        "--api-server-port", str(api), "--config-server-protocol", "tcp",
        "--config-server-port", str(agent), "--console-log-level", "error",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    children.append(proc)
    for _ in range(100):
        if proc.returncode is not None:
            raise RuntimeError("easytier-web-embed exited")
        try:
            async with session.get(url + "/", timeout=2) as response:
                if response.status == 200 and "EasyTier Dashboard" in await response.text():
                    token = await asyncio.to_thread(configure_account, db, password)
                    return url, token, f"tcp://{LOOPBACK}:{agent}/{token}"
        except (ClientError, TimeoutError):
            pass
        await asyncio.sleep(.1)
    raise RuntimeError("Dashboard startup timeout")


def application(session, url=None, token=None, notice=None):
    async def proxy(req):
        if req.remote != SUPERVISOR:
            raise web.HTTPForbidden()
        if notice:
            return web.Response(text=notice, content_type="text/plain", charset="utf-8")
        if req.path == "/api_meta.js":
            return web.Response(text=META, content_type="application/javascript",
                                headers={"Cache-Control": "no-store"})
        if req.path == "/api/v1/auth/password":
            raise web.HTTPForbidden(text="Change console_password in Home Assistant.")
        headers = {}
        if req.content_type:
            headers["Content-Type"] = req.headers.get("Content-Type", "application/octet-stream")
        if "et_console" in req.cookies:
            headers["Cookie"] = "id=" + req.cookies["et_console"]
        body = await req.read()
        if req.path == "/api/v1/auth/login" and req.method == "POST":
            try:
                creds = await req.json()
                if not isinstance(creds, dict) or creds.get("username") != "haos":
                    raise web.HTTPUnauthorized()
                creds["username"] = token
            except ValueError:
                raise web.HTTPBadRequest()
            body = json.dumps(creds).encode()
            headers["Content-Type"] = "application/json"
        try:
            async with session.request(req.method, url + req.raw_path, data=body,
                                       headers=headers, allow_redirects=False) as res:
                result = web.Response(status=res.status, body=await res.read(), headers={
                    "Content-Type": res.headers.get("Content-Type", "application/octet-stream"),
                    "Cache-Control": "no-store",
                    "Referrer-Policy": "no-referrer",
                    "Content-Security-Policy": "connect-src 'self'; frame-ancestors 'self'",
                })
                if "id" in res.cookies:
                    cookie = res.cookies["id"]
                    result.set_cookie("et_console", cookie.value, httponly=True, samesite="Lax",
                                      path=req.headers.get("X-Ingress-Path", "/") or "/",
                                      max_age=None if cookie.value else 0)
                return result
        except (ClientError, TimeoutError):
            raise web.HTTPBadGateway()

    app = web.Application(client_max_size=4 * 1024 * 1024)
    app.router.add_route("*", "/{path:.*}", proxy)
    return app


async def supervise(env, password):
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    children = []
    runner = None
    async with ClientSession(cookie_jar=DummyCookieJar(), trust_env=False) as session:
        try:
            notice = None
            url = token = None
            if "ET_CONFIG_SERVER" in env:
                notice = "正在使用外部 Web 托管。请登录已配置的外部控制台。"
            elif not password:
                notice = "在 EasyTier 配置中设置控制台密码（至少 12 位）并重启。登录用户名为 haos。"
            else:
                try:
                    url, token, server = await backend(session, password, children)
                    env["ET_CONFIG_SERVER"] = server
                    print("官方 Web 控制台已启动，登录用户名为 haos")
                except Exception as exc:
                    print("控制台启动失败，继续手动组网", str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
                    notice = "控制台启动失败，请查看加载项日志。"
                    await terminate(children)
                    children.clear()
            runner = web.AppRunner(application(session, url, token, notice), access_log=None)
            await runner.setup()
            try:
                await web.TCPSite(runner, "0.0.0.0", INGRESS_PORT).start()
            except OSError:
                print("Ingress 端口 18189 不可用，继续运行组网服务")
            core = await asyncio.create_subprocess_exec("easytier-core", env=env)
            children.append(core)
            waits = [asyncio.create_task(p.wait()) for p in children]
            waits.append(asyncio.create_task(stop.wait()))
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            if not stop.is_set() and core.returncode is None:
                print("控制台意外退出，保留现有网络。重启加载项可恢复控制台。")
                await asyncio.wait(waits[-2:], return_when=asyncio.FIRST_COMPLETED)
            return core.returncode or 0
        finally:
            if runner:
                await runner.cleanup()
            await terminate(children)


async def terminate(children):
    for proc in reversed(children):
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 4)
            except TimeoutError:
                proc.kill()
                await proc.wait()
