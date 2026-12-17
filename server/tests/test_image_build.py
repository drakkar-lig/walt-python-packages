"""Unit tests of the mounts related to image builds."""
import numpy as np

from walt.server.mount import tools

IMAGE_ID = "a" * 64
BUILD_ID = "b" * 64
MAC = "52:54:00:01:02:03"


def test_image_build_paths():
    rootfs = f"/var/lib/containers/storage/overlay/{BUILD_ID}/merged"
    assert tools.get_image_build_id(rootfs) == BUILD_ID
    paths = tools.get_image_build_mount_path(
        np.array([BUILD_ID], dtype=object))
    assert list(paths) == [f"/var/lib/walt/image-builds/{BUILD_ID}/fs"]


def test_detect_mounts(monkeypatch):
    mountpoints = [
        f"/var/lib/containers/storage/overlay/{BUILD_ID}/merged",
        tools.get_image_mount_path(IMAGE_ID),
        tools.get_image_build_mount_path(BUILD_ID),
        tools.get_node_rw_mount_path(MAC, IMAGE_ID, "user/image:latest"),
    ]
    monkeypatch.setattr(tools, "findmnt",
                        lambda *args: "\n".join(mountpoints))
    image_mounts, node_rw_mounts, build_mounts = tools.detect_mounts()
    assert list(image_mounts.image_id) == [IMAGE_ID]
    assert list(build_mounts.build_id) == [BUILD_ID]
    assert node_rw_mounts.tolist() == [(MAC, IMAGE_ID, "user/image:latest")]
