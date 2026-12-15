"""Preparation of overlay mounts exported over NFS."""
import ctypes
import os

AT_FDCWD = -100
MAX_HANDLE_SZ = 128

_libc = ctypes.CDLL(None, use_errno=True)


class FileHandle(ctypes.Structure):
    _fields_ = [
        ("handle_bytes", ctypes.c_uint),
        ("handle_type", ctypes.c_int),
        ("f_handle", ctypes.c_ubyte * MAX_HANDLE_SZ),
    ]


def encode_dir_handle(path):
    """Encode the file handle of a directory, like the NFS server does."""
    fh = FileHandle(handle_bytes=MAX_HANDLE_SZ)
    mount_id = ctypes.c_int()
    if _libc.name_to_handle_at(AT_FDCWD, os.fsencode(path),
                               ctypes.byref(fh), ctypes.byref(mount_id),
                               0) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno), path)


def prepare_nfs_export(mount_path):
    """Encode the file handles of all directories of an overlay mount.

    With option nfs_export=on, overlayfs copies up some directories
    when their file handle is encoded for the first time. When this
    happens while a node lists such a directory over NFS, the directory
    changes during the listing and the NFS client of the node may get a
    truncated listing (e.g. systemd missing most of its unit files at
    boot). Encoding all handles right after the mount avoids this: it
    performs these copy-ups before any node uses the mount.
    """
    for dir_path, _, _ in os.walk(mount_path):
        try:
            encode_dir_handle(dir_path)
        except OSError:
            pass  # the NFS server will report the error if it gets it
