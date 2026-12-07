"""Unit tests of the ssh keys of the server and host keys of the nodes."""
import shutil
import subprocess

import pytest

from walt.server import sshkeys
from walt.server.const import SSH_NODE_COMMAND

pytestmark = pytest.mark.skipif(
    shutil.which("ssh-keygen") is None or
    shutil.which("dropbearconvert") is None,
    reason="ssh-keygen and dropbearconvert are needed")


def key_info(pub_path):
    # "<bits> <fingerprint> <comment> (<TYPE>)"
    out = subprocess.run(["ssh-keygen", "-l", "-f", str(pub_path)],
                         check=True, capture_output=True, text=True).stdout
    bits, _, _, key_type = out.split()
    return int(bits), key_type


def test_prepare_ssh_keys(tmp_path):
    sshkeys.prepare_ssh_keys(tmp_path)
    # server keys: one elliptic-curve key, one long RSA key
    assert key_info(tmp_path / "id_ed25519.pub")[1] == "(ED25519)"
    assert key_info(tmp_path / "id_rsa.pub") == (4096, "(RSA)")
    # node host keys, for openssh and dropbear
    assert key_info(tmp_path / "ssh_host_ecdsa_key.pub") == (256, "(ECDSA)")
    assert key_info(tmp_path / "ssh_host_rsa_key.pub") == (4096, "(RSA)")
    for key_type in ("ecdsa", "rsa"):
        assert (tmp_path / f"dropbear_{key_type}_host_key").exists()
    assert not list(tmp_path.glob("*.tmp*"))
    # existing keys are kept
    mtimes = {p: p.stat().st_mtime_ns for p in tmp_path.iterdir()}
    sshkeys.prepare_ssh_keys(tmp_path)
    assert mtimes == {p: p.stat().st_mtime_ns for p in tmp_path.iterdir()}


def test_dropbear_key_follows_regenerated_ssh_key(tmp_path):
    sshkeys.prepare_ssh_keys(tmp_path)
    dropbear_key = tmp_path / "dropbear_rsa_host_key"
    old_dropbear = dropbear_key.read_bytes()
    # an incomplete openssh key pair is regenerated, and the dropbear
    # key must then be converted again
    (tmp_path / "ssh_host_rsa_key.pub").unlink()
    sshkeys.prepare_ssh_keys(tmp_path)
    assert dropbear_key.read_bytes() != old_dropbear


def test_node_files(tmp_path):
    sshkeys.prepare_ssh_keys(tmp_path)
    authorized_keys = sshkeys.get_node_authorized_keys(tmp_path).decode()
    assert [line.split()[0] for line in authorized_keys.splitlines()] == \
        ["ssh-ed25519", "ssh-rsa"]
    known_hosts = sshkeys.get_node_known_hosts(tmp_path)
    assert [line.split()[:2] for line in known_hosts.splitlines()] == \
        [["walt.node", "ecdsa-sha2-nistp256"], ["walt.node", "ssh-rsa"]]
    files = sshkeys.get_node_host_key_files(tmp_path)
    assert files["/etc/ssh/ssh_host_rsa_key"] == tmp_path / "ssh_host_rsa_key"
    assert files["/etc/dropbear/dropbear_ecdsa_host_key"] == \
        tmp_path / "dropbear_ecdsa_host_key"
    assert len(files) == 6


def test_ssh_node_command_uses_walt_keys_only():
    args = SSH_NODE_COMMAND.split()
    assert "IdentitiesOnly=yes" in args
    identities = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
    assert identities == ["/var/lib/walt/keys/id_ed25519",
                          "/var/lib/walt/keys/id_rsa"]
