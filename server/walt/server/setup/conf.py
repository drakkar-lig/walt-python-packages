import copy
import json
import os
import re
import sys
import textwrap
from pathlib import Path

import yaml
from walt.server.config import cleanup_defaults
from walt.server.setup.netconf import (
    edit_netconf_interactive,
    get_default_netconf,
    get_netconf_entry_comments,
    sanitize_netconf,
)
from walt.server.setup.regconf import edit_regconf_interactive, get_default_regconf
from walt.server.setup.vpn import edit_vpnconf_interactive, get_default_vpnconf
from walt.server.tools import ensure_text_file_content

YAML_INDENT = 4


def category_comment(s):
    return "\n" + s + "\n" + (len(s) * "-")


WALT_SERVER_CONF = {
    "PATH": Path("/etc/walt/server.conf"),
    "HEADER_COMMENT": """
# WalT server configuration file.
# Run 'walt-server-setup --edit-conf' to update.
""",
    "COMMENT_INFO": {
        (0, "network:"): category_comment("network configuration"),
        (0, "registries:"): category_comment("image registries"),
        (0, "services:"): category_comment("service files"),
        (0, "vpn:"): category_comment("VPN configuration"),
    },
}

CONTAINERS_REGISTRIES_CONF = {
    "PATH": Path("/etc/containers/registries.conf.d/walt.conf"),
    "HEADER_COMMENT": """
# Image registries configuration for this WALT server.
# Run 'walt-server-setup --edit-conf' to update.""",
}

WALT_SERVER_SPEC_PATH = Path("/etc/walt/server.spec")
WALT_SERVER_SPEC_CONTENT = """\
{
    # optional features implemented
    # -----------------------------
    "features": [ "ptp", "nbfs-281026", "nbfs-251126" ]
}
"""

ROOT_LEGACY_WALTRC_PATH = Path("/root/.waltrc")
ROOT_WALT_CONFIG_PATH = Path("/root/.walt/config")
SKEL_WALT_CONFIG_PATH = Path("/etc/skel/.walt/config")
LOCAL_WALT_CONFIG_CONTENT = """\
# WalT configuration file
# ***********************

# WalT platform
# -------------
walt:
    # IP or hostname of WalT server
    server: localhost
"""


def get_current_conf():
    try:
        from walt.server import conf

        return copy.deepcopy(conf)
    except Exception:
        return None


def edit_conf_tty_error(reason):
    print(f"Sorry, {reason}, but STDOUT is not a terminal.")
    print(
        "Please run walt-server-setup again in a terminal, without redirecting"
        " its output."
    )
    print("Exiting.")
    sys.exit(1)


def edit_conf_keep():
    return get_current_conf()


def edit_conf_set_default():
    # verify we will not overwrite an existing conf
    conf = get_current_conf()
    if conf is not None:
        print("Note: found valid yaml file at /etc/walt/server.conf, keeping it.")
    conf = edit_conf_add_defaults(conf)
    return conf


def edit_conf_add_defaults(conf, network=True):
    if conf is None:
        conf = {}
    if network and "network" not in conf:
        conf["network"] = get_default_netconf()
    if "registries" not in conf:
        conf["registries"] = get_default_regconf()
    if "vpn" not in conf or len(conf["vpn"]) == 0:
        conf["vpn"] = get_default_vpnconf()
    return conf


def is_complete_conf(conf):
    return (
        conf is not None
        and "network" in conf
        and "registries" in conf
        and len(conf.get("vpn", {})) > 0
    )


def edit_conf_interactive():
    conf = get_current_conf()
    # if the network was not configured yet, the network editor proposes
    # a configuration depending on the wired interfaces it detects;
    # otherwise, it proposes the current one
    conf = edit_conf_add_defaults(conf, network=False)
    conf["network"] = edit_netconf_interactive(conf.get("network"))
    conf["registries"] = edit_regconf_interactive(conf["registries"])
    conf["vpn"] = edit_vpnconf_interactive(conf["vpn"])
    return conf


def define_server_conf(mode, opt_edit_conf):
    if mode == "image-install":
        # the conf of a server image is defined when the image is deployed,
        # unless --edit-conf is given
        if not opt_edit_conf:
            return edit_conf_set_default()
        reason = "option --edit-conf requires the configuration editor"
    elif mode == "install":
        # a first install needs the user to validate the configuration
        reason = "a first install requires the configuration editor"
    elif opt_edit_conf:
        reason = "option --edit-conf requires the configuration editor"
    elif not is_complete_conf(get_current_conf()):
        # e.g., the new version has one more item to configure
        reason = "the server configuration is incomplete"
    else:
        # upgrade, with a complete configuration
        return edit_conf_keep()
    if not os.isatty(1):
        edit_conf_tty_error(reason)
    return edit_conf_interactive()


def same_confs(c1, c2):
    if c1 is None or c2 is None or "network" not in c1 or "network" not in c2:
        return False
    sanitize_netconf(c1["network"])
    sanitize_netconf(c2["network"])
    return c1 == c2


def dump_commented_conf(conf, comment_info):
    reordered_conf = {}
    for k in ["network", "registries", "services", "vpn"]:
        if k in conf:
            section_conf = conf[k]
            if len(section_conf) > 0:
                reordered_conf[k] = section_conf
    conf_dump = yaml.dump(reordered_conf,
                          indent=YAML_INDENT,
                          sort_keys=False)
    # add comments
    def add_desc_comment(match):
        indent, pattern = match.groups()
        depth = len(indent) / YAML_INDENT
        comment = comment_info.get((depth, pattern), None)
        if comment is None:
            lines = []
        else:
            lines = [
                (f"# {line}" if len(line) > 0 else line)
                for line in comment.splitlines()
            ]
        lines += [pattern]
        return "\n".join(f"{indent}{line}" for line in lines)

    conf_dump = re.sub(
        r"^([ \t]*)([^\n]*)", add_desc_comment, conf_dump, flags=re.MULTILINE
    )
    return WALT_SERVER_CONF["HEADER_COMMENT"] + conf_dump + "\n"


def dump_containers_registries_conf(regconf):
    containers_registries = []
    for reg in regconf:
        if reg["api"] == "docker-hub":
            containers_registries.append(
                dict(
                    prefix="docker.io", location="registry-1.docker.io", insecure=False
                )
            )
        else:
            location = f'{reg["host"]}:{reg["port"]}'
            insecure = reg["protocol"] != "https"  # 'http' or 'https-no-verify'
            containers_registries.append(
                dict(prefix=location, location=location, insecure=insecure)
            )
    header = CONTAINERS_REGISTRIES_CONF["HEADER_COMMENT"]
    seach_list_text = "unqualified-search-registries = " + json.dumps(
        list(reg["prefix"] for reg in containers_registries)
    )
    reg_sections_text = textwrap.dedent(
        "\n\n".join(
            f"""\
            [[registry]]
            prefix = "{reg['prefix']}"
            location = "{reg['location']}"
            insecure = {json.dumps(reg['insecure'])}""" for reg in containers_registries
        )
    )
    return "\n\n".join((header, seach_list_text, reg_sections_text)) + "\n"


def update_server_conf(conf):
    conf = cleanup_defaults(conf)
    comment_info = dict(WALT_SERVER_CONF["COMMENT_INFO"])
    netconf = conf["network"]
    netconf_entry_comments = get_netconf_entry_comments(netconf)
    comment_info.update({(1, k): v for (k, v) in netconf_entry_comments.items()})
    conf_text = dump_commented_conf(conf, comment_info)
    curr_conf_text = None
    if WALT_SERVER_CONF["PATH"].exists():
        curr_conf_text = WALT_SERVER_CONF["PATH"].read_text()
    same_conf = (conf_text == curr_conf_text)
    if not same_conf:
        print(f'Saving configuration at {WALT_SERVER_CONF["PATH"]}... ', end="")
        WALT_SERVER_CONF["PATH"].parent.mkdir(parents=True, exist_ok=True)
        WALT_SERVER_CONF["PATH"].write_text(conf_text)
        print("done")
    if not same_conf or not CONTAINERS_REGISTRIES_CONF["PATH"].exists():
        print(
            (
                "Saving registries configuration at"
                f" {CONTAINERS_REGISTRIES_CONF['PATH']}... "
            ),
            end="",
        )
        registries_text = dump_containers_registries_conf(conf["registries"])
        CONTAINERS_REGISTRIES_CONF["PATH"].parent.mkdir(parents=True, exist_ok=True)
        CONTAINERS_REGISTRIES_CONF["PATH"].write_text(registries_text)
        print("done")


def fix_other_conf_files():
    if not ROOT_WALT_CONFIG_PATH.exists() and ROOT_LEGACY_WALTRC_PATH.exists():
        print(
            f"Moving legacy {ROOT_LEGACY_WALTRC_PATH} -> {ROOT_WALT_CONFIG_PATH}... ",
            end="",
        )
        sys.stdout.flush()
        ROOT_WALT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        ROOT_LEGACY_WALTRC_PATH.rename(str(ROOT_WALT_CONFIG_PATH))
        print("done")
    for path, content in (
        (ROOT_WALT_CONFIG_PATH, LOCAL_WALT_CONFIG_CONTENT),
        (SKEL_WALT_CONFIG_PATH, LOCAL_WALT_CONFIG_CONTENT),
    ):
        if not path.exists():
            print(f"Writing {path}... ", end="")
            sys.stdout.flush()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            print("done")
    ensure_text_file_content(WALT_SERVER_SPEC_PATH,
                             WALT_SERVER_SPEC_CONTENT)
