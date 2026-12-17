"""Import a Supervisor-managed 0.1/0.2 network into the pinned web-embed schema."""
from datetime import datetime, timezone
import json
import sqlite3
import uuid

from .run import legacy_settings


def legacy_toml(opts):
    env = legacy_settings(opts)
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    lines = [
        f'instance_id = "{uuid.uuid4()}"',
        f'hostname = {quote(opts["hostname"])}',
        'listeners = ' + quote(env["ET_LISTENERS"].split(",")),
        'dhcp = ' + ('false' if "ET_IPV4" in env else 'true'),
    ]
    if "ET_IPV4" in env:
        lines.append('ipv4 = ' + quote(env["ET_IPV4"]))
    lines += ['[network_identity]', 'network_name = ' + quote(opts["network_name"]),
              'network_secret = ' + quote(opts["network_secret"])]
    for peer in opts.get("peers") or []:
        lines.extend(['[[peer]]', 'uri = ' + quote(peer)])
    for cidr in opts.get("proxy_networks") or []:
        lines.extend(['[[proxy_network]]', 'cidr = ' + quote(cidr)])
    return '\n'.join(lines + ['[flags]', 'disable_upnp = true'])


async def migrate(session, url, db, device, opts):
    # Commit the marker and network together. A user may later delete or rename
    # the network in the dashboard without the old options recreating it.
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS ha_import (device TEXT PRIMARY KEY)")
        if conn.execute("SELECT 1 FROM ha_import WHERE device=?", (device,)).fetchone():
            return
        if opts.get("network_name") and opts.get("network_secret"):
            async with session.post(url + "/api/v1/parse-config", timeout=10,
                                    json={"toml_config": legacy_toml(opts)}) as res:
                res.raise_for_status()
                config = (await res.json())["config"]
            if not config or config.get("network_name") != opts["network_name"] or (
                    config.get("network_secret") != opts["network_secret"]):
                raise RuntimeError("Legacy network conversion failed")
            config["advanced_settings"] = True
            # The native TOML parser abbreviates host routes. Keep explicit
            # prefixes for the dashboard editor, including individual /32s.
            config["proxy_cidrs"] = opts.get("proxy_networks") or []
            rows = conn.execute("SELECT network_config FROM user_running_network_configs "
                                "WHERE user_id=1 AND device_id=?", (device,))
            if any(json.loads(row[0]).get("network_name") == opts["network_name"] for row in rows):
                print("已有同名 Web 网络，保留其配置，不重复导入")
            else:
                now = datetime.now(timezone.utc).isoformat()
                conn.execute("""INSERT INTO user_running_network_configs
                    (user_id, device_id, network_instance_id, network_config,
                     source, disabled, create_time, update_time)
                    VALUES (1, ?, ?, ?, 'user', 0, ?, ?)""",
                    (device, config["instance_id"], json.dumps(config), now, now))
                print("已导入旧网络，后续请在 Web UI 中编辑")
        conn.execute("INSERT INTO ha_import VALUES (?)", (device,))
