"""Translate Supervisor options into EasyTier v2.6.4 environment variables."""
import asyncio
import ipaddress
import json
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit


class OptionError(ValueError):
    pass


def endpoint(value):
    try:
        url = urlsplit(value)
        if (url.scheme in {"tcp", "udp", "ws", "wss", "quic"}
                and url.hostname and url.port and not url.username
                and not re.search(r"[,\s\x00]", value)):
            return value
    except ValueError:
        pass
    raise OptionError("节点地址格式错误，请填写协议、主机和端口")


def settings(opts):
    host = opts["hostname"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", host):
        raise OptionError("请检查节点名称")
    env = {"ET_HOSTNAME": host, "ET_CONSOLE_LOG_LEVEL": "warn",
           "ET_RPC_PORTAL": "127.0.0.1:15888"}
    if opts["mode"] == "web":
        env["ET_CONFIG_SERVER"] = endpoint(opts.get("config_server", ""))
        return env
    if opts["mode"] != "manual":
        raise OptionError("未知配置模式")
    for key in ("network_name", "network_secret"):
        value = opts.get(key, "")
        if not value.strip() or "\0" in value:
            raise OptionError("请填写网络名称和组网密钥")
        env["ET_" + key.upper()] = value
    port = opts["listen_port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise OptionError("监听端口无效")
    env["ET_LISTENERS"] = f"tcp://0.0.0.0:{port},udp://0.0.0.0:{port}"
    env["ET_DISABLE_UPNP"] = "true"
    address = (opts.get("ipv4") or "").strip()
    if address:
        ipaddress.IPv4Interface(address)
        env["ET_IPV4"] = address
    else:
        env["ET_DHCP"] = "true"
    if opts.get("peers"):
        env["ET_PEERS"] = ",".join(endpoint(p) for p in opts["peers"])
    if opts.get("proxy_networks"):
        nets = [ipaddress.IPv4Network(s) for s in opts["proxy_networks"]]
        if any(n.prefixlen == 0 for n in nets):
            raise OptionError("不支持代理默认路由")
        env["ET_PROXY_NETWORKS"] = ",".join(map(str, nets))
    return env


def main():
    try:
        os.umask(0o077)
        opts = json.loads(Path("/data/options.json").read_text())
        env = settings(opts)
        if not Path("/dev/net/tun").is_char_device():
            sys.exit("未找到 /dev/net/tun，请检查设备映射")
        identity = Path("/data/machine-id")
        if not identity.exists():
            identity.write_text(str(uuid.uuid4()))
        env["ET_MACHINE_ID"] = identity.read_text().strip()
    except OptionError as error:
        sys.exit(str(error))
    except (KeyError, TypeError, AttributeError, ValueError, OSError):
        sys.exit("配置读取失败，请检查 IPv4、代理网段及 /data 文件")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("ET_")}
    print("正在启动 EasyTier，配置模式为", "Web" if "ET_CONFIG_SERVER" in env else "手动")
    from console import supervise
    password = opts.get("console_password") or ""
    if len(password) < 12:
        if password:
            print("控制台密码不足 12 位，暂不启动控制台")
        password = ""
    sys.exit(asyncio.run(supervise(clean | env, password)))


if __name__ == "__main__":
    main()
