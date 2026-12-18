"""Unit tests of the mounts exported to nodes."""
import contextlib

import pytest
from walt.server.mount import mount as mount_mod
from walt.server.mount.setup import fix_boot_firmware_mount

IMAGE_ID = "a" * 64
BUILD_ID = "b" * 64
MAC = "52:54:00:01:02:03"
FULLNAME = "user/image:latest"
OVERLAY = "/overlay/merged"


class FakeBuildah:
    def __call__(self, *args, **kwargs):
        pass

    def mount(self, *args):
        return OVERLAY

    def containers(self, *args):
        return ""

    def tag(self, *args):
        pass


@pytest.mark.parametrize("function, args", [
    (mount_mod.image_mount, (IMAGE_ID,)),
    (mount_mod.node_rw_mount, (MAC, IMAGE_ID, FULLNAME)),
    (mount_mod.image_build_mount, (BUILD_ID, OVERLAY)),
])
def test_mounts_prepared_for_nfs(monkeypatch, function, args):
    # whatever the kind of mount, the overlay must be prepared for NFS
    # before it is made available to nodes
    calls = []
    for name, fake in dict(
            buildah=FakeBuildah(),
            serialized_mounts=contextlib.nullcontext,
            mount_exists=lambda path: False,
            image_exists=lambda name: True,
            failsafe_makedirs=lambda path: None,
            prepare_nfs_export=lambda path: calls.append(("prepare", path)),
            mount=lambda *args: calls.append(("mount",) + args[:2]),
            ).items():
        monkeypatch.setattr(mount_mod, name, fake)
    function(print, *args)
    assert calls == [("prepare", OVERLAY), ("mount", "--bind", OVERLAY)]


def test_fix_boot_firmware_mount(tmp_path):
    units = tmp_path / "etc/systemd/system"
    units.mkdir(parents=True)
    # image without this unit: nothing to do
    fix_boot_firmware_mount(str(tmp_path))
    assert list(units.iterdir()) == []
    # image with this unit
    (units / "boot-firmware.mount").touch()
    fix_boot_firmware_mount(str(tmp_path))
    conf_path = units / "boot-firmware.mount.d/walt.conf"
    assert "\nDefaultDependencies=no\n" in conf_path.read_text()
    # setup() may be called again on the same filesystem
    mtime = conf_path.stat().st_mtime_ns
    fix_boot_firmware_mount(str(tmp_path))
    assert conf_path.stat().st_mtime_ns == mtime


def test_fix_boot_firmware_mount_already_fixed(tmp_path):
    # recent images include the fix in the unit itself
    units = tmp_path / "etc/systemd/system"
    units.mkdir(parents=True)
    (units / "boot-firmware.mount").write_text(
        "[Unit]\nConditionVirtualization=!container\n"
        "DefaultDependencies=no\n\n[Mount]\nWhat=/boot/firmware\n")
    fix_boot_firmware_mount(str(tmp_path))
    assert not (units / "boot-firmware.mount.d").exists()
