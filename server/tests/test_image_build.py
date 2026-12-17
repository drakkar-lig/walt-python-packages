"""Unit tests of the image build sessions and of the related mounts."""
import signal
import subprocess

import numpy as np

from walt.server.mount import tools
from walt.server.processes.main.images.build import ImageBuildSession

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


def make_session(pid_file):
    session = ImageBuildSession.__new__(ImageBuildSession)
    session._pid_file = pid_file
    session._ibron_task = None
    session._ibron_wf = None
    session._ibron_detaching = False
    return session


def test_cleanup_stops_running_command(tmp_path):
    # the client was killed while a RUN command was running
    proc = subprocess.Popen(["sleep", "60"])
    pid_file = tmp_path / "pid"
    pid_file.write_text(f"{proc.pid}\n")
    try:
        make_session(str(pid_file)).cleanup()
        assert proc.wait(timeout=5) == -signal.SIGKILL
    finally:
        proc.kill()


def test_cleanup_no_running_command(tmp_path):
    # podman removed the pid file at the end of the RUN command
    make_session(str(tmp_path / "pid")).cleanup()
    make_session(None).cleanup()
