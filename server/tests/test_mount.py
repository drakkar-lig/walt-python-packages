"""Unit tests of the mounts exported to nodes."""
import contextlib

import pytest
from walt.server.mount import mount as mount_mod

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

