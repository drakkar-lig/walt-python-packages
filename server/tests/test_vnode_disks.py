"""Unit tests of the disk templates of virtual nodes (walt-virtual-node)."""
import pytest

from walt.virtual.node import node


@pytest.mark.parametrize("template", ["ext4", "hybrid-boot-v", "hybrid-boot-p"])
def test_obsolete_hybrid_templates_give_ext4_disks(monkeypatch, template):
    # WalT 11.0 still accepts the hybrid-boot-v/p templates of WalT 10.0
    # (with a warning); walt-virtual-node used to crash when formatting
    # such a disk (part_type undefined), and the server then crashed when
    # trying to hard-reboot this vnode.
    commands = []
    monkeypatch.setattr(node, "do", lambda cmd, **kwargs: commands.append(
            (cmd, kwargs.get("input"))))
    monkeypatch.setattr(node.subprocess, "run",
            lambda *args, **kwargs: type("Res", (), {"stdout": "/dev/loop7"}))
    node.apply_disk_template("/tmp/disk.dd", template)
    assert commands[0][1] == " 1 : start=2048 type=83"
    assert commands[2][0] == "mkfs.ext4 /dev/loop7"
