"""Unit tests of the VPN configuration (single VPN boot mode)."""
from walt.server.config import sanitize_conf
from walt.server.mount.setup import NODE_SCRIPTS


def test_old_vpn_conf_with_boot_mode():
    # before WalT v11, there was a VPN boot mode: the configurations of
    # these versions are still valid, without this attribute
    for boot_mode in ("enforced", "permissive"):
        conf = {"vpn": {"enabled": True,
                        "ssh-entrypoint": "ep.example.org",
                        "http-entrypoint": "ep.example.org",
                        "boot-mode": boot_mode}}
        sanitize_conf(conf)
        assert conf["vpn"] == {"enabled": True,
                               "ssh-entrypoint": "ep.example.org",
                               "http-entrypoint": "ep.example.org"}
    # early deployments, without the "enabled" attribute
    conf = {"vpn": {"ssh-entrypoint": "ep.example.org",
                    "http-entrypoint": "ep.example.org",
                    "boot-mode": "permissive"}}
    sanitize_conf(conf)
    assert conf["vpn"] == {"enabled": True,
                           "ssh-entrypoint": "ep.example.org",
                           "http-entrypoint": "ep.example.org"}


def test_vpn_conf():
    conf = {"vpn": {"enabled": True,
                    "ssh-entrypoint": "ep.example.org",
                    "http-entrypoint": "ep.example.org"}}
    sanitize_conf(conf)
    assert conf["vpn"]["enabled"]
    conf = {"vpn": {"enabled": True, "ssh-entrypoint": "ep.example.org"}}
    sanitize_conf(conf)
    assert conf["vpn"] == {"enabled": False}


def test_vpn_auto_enroll_installed_in_bin():
    # [image-root]:/bin/walt-vpn-auto-enroll (on debian, /bin is /usr/bin:
    # it replaces the script of rpi64-debian images built before WalT v11,
    # whose service runs "walt-vpn-auto-enroll" found in the PATH)
    template, internal = NODE_SCRIPTS["walt-vpn-auto-enroll"]
    assert not template and not internal
