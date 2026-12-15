"""Unit tests of the preparation of overlay mounts exported over NFS."""
import os
import subprocess

import pytest
from walt.server.mount.fhandles import encode_dir_handle, prepare_nfs_export


def upper_state(upper):
    """Directories of the upper layer, with their ctime."""
    return {
        dir_path: os.stat(dir_path).st_ctime_ns
        for dir_path, _, _ in os.walk(upper)
    }


@pytest.fixture
def overlay(tmp_path):
    """An overlay mount with two lower layers, like a WalT image mount."""
    if os.geteuid() != 0:
        pytest.skip("mounting an overlay requires root")
    l1, l2, upper, work, mnt = (
        tmp_path / name for name in ("l1", "l2", "upper", "work", "mnt"))
    for path in (l1 / "usr/lib/systemd/system/multi-user.target.wants",
                 l1 / "etc/systemd",
                 l2 / "usr/lib/systemd/system/sysinit.target.wants",
                 l2 / "usr/bin", upper, work, mnt):
        path.mkdir(parents=True)
    (l2 / "usr/lib/systemd/system/ssh.service").touch()
    opts = (f"lowerdir={l2}:{l1},upperdir={upper},workdir={work},"
            "index=on,nfs_export=on")
    res = subprocess.run(["mount", "-t", "overlay", "overlay", "-o", opts,
                          str(mnt)], capture_output=True, text=True)
    if res.returncode != 0:
        pytest.skip(f"cannot mount an overlay with nfs_export=on: "
                    f"{res.stderr.strip()}")
    yield mnt, upper
    subprocess.run(["umount", str(mnt)], check=True)


def test_encoding_copies_up_directories(overlay):
    # the kernel behavior prepare_nfs_export() is about: encoding the
    # handle of a directory of the lowest layer, below a directory
    # merged from both layers, copies up its ancestors
    mnt, upper = overlay
    assert len(upper_state(upper)) == 1
    encode_dir_handle(mnt / "usr/lib/systemd/system/multi-user.target.wants")
    assert str(upper / "usr/lib/systemd/system") in upper_state(upper)


def test_prepare_does_all_copy_ups(overlay):
    mnt, upper = overlay
    prepare_nfs_export(mnt)
    state = upper_state(upper)
    assert str(upper / "usr/lib/systemd/system") in state
    # the NFS server encoding the handles now changes no directory
    for dir_path, _, _ in os.walk(mnt):
        encode_dir_handle(dir_path)
    assert upper_state(upper) == state


def test_encode_error(tmp_path):
    with pytest.raises(OSError):
        encode_dir_handle(tmp_path / "missing")
    prepare_nfs_export(tmp_path / "missing")  # no error
