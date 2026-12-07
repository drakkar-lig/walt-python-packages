"""SSH keys of the server (to connect to nodes) and host keys of the nodes.

They are stored in KEYS_DIR (/var/lib/walt/keys), generated the first
time the server starts (see prepare_ssh_keys()).

For each purpose we use one RSA key and one elliptic-curve key: these
algorithms rely on different mathematical problems (factoring and
discrete logarithm on elliptic curves), so if the OpenSSH software of
future OS images refuses one of them (e.g., after an attack), the server
can still connect to nodes using the other one.

The host keys of the nodes are the same on all nodes: when mounting an
image, the server overwrites its host keys with these ones (see
walt.server.mount.setup), so that the server always knows the host keys
of the nodes. Although they are stored in a different format, dropbear
and sshd host keys must be the same, because a node may be booted first
with an OS image equipped with openssh (e.g., a debian image) and later
be rebooted with an OS image equipped with dropbear (e.g. openwrt).
So we generate the openssh key with ssh-keygen and then convert it with
dropbearconvert.
"""
import shlex
import subprocess
from pathlib import Path

from walt.server.const import (
    KEYS_DIR,
    NODE_SSH_HOST_KEY_TYPES,
    SERVER_SSH_KEY_TYPES,
)

KEY_BITS = {"rsa": 4096, "ecdsa": 256}
NODES_HOST_KEY_ALIAS = "walt.node"  # see SSH_NODE_COMMAND


def server_ssh_key_path(key_type, keys_dir=KEYS_DIR):
    return Path(keys_dir) / f"id_{key_type}"


def node_ssh_host_key_path(key_type, keys_dir=KEYS_DIR):
    return Path(keys_dir) / f"ssh_host_{key_type}_key"


def node_dropbear_host_key_path(key_type, keys_dir=KEYS_DIR):
    return Path(keys_dir) / f"dropbear_{key_type}_host_key"


def pub_path(key_path):
    return key_path.parent / (key_path.name + ".pub")


def _run(cmd):
    subprocess.run(shlex.split(cmd), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _ensure_ssh_key(key_path, key_type):
    """Generate an openssh key pair at <key_path> if missing.
    Return True if it was generated."""
    if key_path.exists() and pub_path(key_path).exists():
        return False
    key_path.parent.mkdir(parents=True, exist_ok=True)
    # generate with a temporary name, then rename: an interrupted
    # generation does not leave an incomplete key pair
    tmp_path = key_path.parent / (key_path.name + ".tmp")
    for path in (tmp_path, pub_path(tmp_path)):
        path.unlink(missing_ok=True)
    bits = KEY_BITS.get(key_type)
    bits_opt = "" if bits is None else f"-b {bits}"
    _run(f"ssh-keygen -q -N '' -C walt-server -t {key_type} {bits_opt} "
         f"-f {tmp_path}")
    pub_path(tmp_path).rename(pub_path(key_path))
    tmp_path.rename(key_path)
    return True


def _ensure_dropbear_key(ssh_key_path, dropbear_key_path, force):
    if dropbear_key_path.exists() and not force:
        return
    tmp_path = dropbear_key_path.parent / (dropbear_key_path.name + ".tmp")
    tmp_path.unlink(missing_ok=True)
    _run(f"dropbearconvert openssh dropbear {ssh_key_path} {tmp_path}")
    tmp_path.rename(dropbear_key_path)


def prepare_ssh_keys(keys_dir=KEYS_DIR):
    for key_type in SERVER_SSH_KEY_TYPES:
        _ensure_ssh_key(server_ssh_key_path(key_type, keys_dir), key_type)
    for key_type in NODE_SSH_HOST_KEY_TYPES:
        ssh_key_path = node_ssh_host_key_path(key_type, keys_dir)
        generated = _ensure_ssh_key(ssh_key_path, key_type)
        _ensure_dropbear_key(ssh_key_path,
                             node_dropbear_host_key_path(key_type, keys_dir),
                             force=generated)


def get_node_authorized_keys(keys_dir=KEYS_DIR):
    """Return the lines to add to /root/.ssh/authorized_keys of nodes."""
    return b"".join(
        pub_path(server_ssh_key_path(key_type, keys_dir)).read_bytes()
        for key_type in SERVER_SSH_KEY_TYPES
    )


def get_node_known_hosts(keys_dir=KEYS_DIR):
    """Return the content of the known_hosts file the server uses when
    connecting to nodes."""
    lines = []
    for key_type in NODE_SSH_HOST_KEY_TYPES:
        key_pub_path = pub_path(node_ssh_host_key_path(key_type, keys_dir))
        alg, key = key_pub_path.read_text().split()[:2]
        lines.append(f"{NODES_HOST_KEY_ALIAS} {alg} {key}\n")
    return "".join(lines)


def get_node_host_key_files(keys_dir=KEYS_DIR):
    """Return {<path in a node OS>: <path on server>} for the host keys
    the server writes in the OS images."""
    files = {}
    for key_type in NODE_SSH_HOST_KEY_TYPES:
        ssh_key_path = node_ssh_host_key_path(key_type, keys_dir)
        files[f"/etc/ssh/{ssh_key_path.name}"] = ssh_key_path
        files[f"/etc/ssh/{ssh_key_path.name}.pub"] = pub_path(ssh_key_path)
        dropbear_key_path = node_dropbear_host_key_path(key_type, keys_dir)
        files[f"/etc/dropbear/{dropbear_key_path.name}"] = dropbear_key_path
    return files
