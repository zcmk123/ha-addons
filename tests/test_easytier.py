import os
from pathlib import Path
import subprocess
import unittest

import yaml

from easytier.fetch import extract
from easytier.run import settings, legacy_settings

ROOT = Path(__file__).resolve().parents[1] / "easytier"
CONFIG = yaml.safe_load((ROOT / "config.yaml").read_text())
DEFAULTS = CONFIG["options"]
MANUAL = dict(DEFAULTS, network_name="test", network_secret="dummy $' ; 中文",
              peers=["tcp://example.org:11010", "udp://[::1]:11010"])
WEB = dict(DEFAULTS, mode="web", config_server="udp://example.org:22020/test")


class AddonTests(unittest.TestCase):
    def test_schema(self):
        self.assertEqual(set(DEFAULTS), {"hostname", "mode", "config_server", "console_password"})
        for path in (ROOT / "translations").glob("*.yaml"):
            self.assertEqual(CONFIG["schema"].keys(), yaml.safe_load(path.read_text())["configuration"].keys())

    def test_empty_credentials(self):
        self.assertEqual(settings(DEFAULTS), settings(MANUAL))
        self.assertNotIn("ET_NETWORK_NAME", settings(DEFAULTS))
        for o in [dict(DEFAULTS, mode="web")]:
            with self.assertRaises(ValueError):
                settings(o)

    def test_manual(self):
        env = legacy_settings(MANUAL)
        self.assertEqual(env["ET_DHCP"], "true")
        self.assertEqual(env["ET_NETWORK_SECRET"], MANUAL["network_secret"])
        self.assertEqual(env["ET_PEERS"], ",".join(MANUAL["peers"]))
        self.assertNotIn("ET_PROXY_NETWORKS", env)
        self.assertNotIn("ET_CONFIG_SERVER", env)

    def test_fixed_ip(self):
        env = legacy_settings(dict(MANUAL, ipv4="10.0.0.2", proxy_networks=["192.168.1.1/32"]))
        self.assertNotIn("ET_DHCP", env)
        self.assertEqual(env["ET_IPV4"], "10.0.0.2")
        self.assertEqual(env["ET_PROXY_NETWORKS"], "192.168.1.1/32")

    def test_invalid_options(self):
        for patch in [dict(ipv4="999.0.0.1"), dict(listen_port=65536),
                      dict(peers=["tcp://bad:12,udp://other:123"]),
                      dict(proxy_networks=["0.0.0.0/0"]), dict(proxy_networks=["10.0.0.2/24"]),
                      dict(mode="other"), dict(hostname="a b")]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                legacy_settings(MANUAL | patch)

    def test_web_ignores_manual_settings(self):
        env = settings(MANUAL | WEB | {"network_name": "ignored"})
        self.assertEqual(env["ET_CONFIG_SERVER"], WEB["config_server"])
        self.assertNotIn("ET_NETWORK_NAME", env)
        self.assertNotIn("ET_NETWORK_SECRET", env)

    def test_corrupt_archive(self):
        with self.assertRaises(ValueError):
            extract(b"bad", "aarch64", None)

    @unittest.skipUnless(os.getenv("ET_BINARY"), "optional native CLI parser check")
    def test_cli_parser(self):
        for opts in [MANUAL, WEB, dict(MANUAL, ipv4="10.0.0.1")]:
            subprocess.run([os.environ["ET_BINARY"], "--check-config", "--config-file", "-"],
                           input=b"", env=os.environ | settings(opts), check=True)
