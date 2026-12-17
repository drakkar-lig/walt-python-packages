import functools
import random
import sys

from pathlib import Path
from subprocess import CalledProcessError

from walt.common.tools import failsafe_makedirs
from walt.server.exttools import mount, buildah
from walt.server.mount.fhandles import prepare_nfs_export
from walt.server.mount.tools import (
        get_image_build_mount_path,
        get_image_mount_container_name,
        get_image_mount_image_name,
        get_image_mount_path,
        get_node_rw_mount_container_name,
        get_node_rw_mount_image_name,
        get_node_rw_mount_path,
        image_build_print,
        image_exists,
        img_print,
        mount_exists,
        node_rw_print,
        long_image_id,
        serialized_mounts,
)
from walt.server.mount.setup import setup

USAGE = f"""\
USAGE:
{sys.argv[0]} --image <img-id>
or
{sys.argv[0]} --node-rw <node-mac> <img-id> <img-fullname>
or
{sys.argv[0]} --image-build <build-id> <rootfs>
"""


def list_buildah_containers():
    with serialized_mounts():
        return buildah.containers(
                "--format", "{{.ContainerName}}").splitlines()


def failsafe_buildah_from(log_print, image, cont_name):
    if cont_name in list_buildah_containers():
        log_print(
            "Note: walt server was probably not stopped properly "
            "and container still exists. Going on."
        )
    else:
        with serialized_mounts():
            buildah("from", "--pull-never", "--name", cont_name, image)


def mount_container_for_nfs(cont_name):
    """Mount a buildah container with the options needed for NFS exports."""
    with serialized_mounts():
        return buildah.mount(
            "--storage-opt", "mountopt=nfs_export=on", cont_name)


def publish_mount(overlay_path, mount_path):
    """Make an overlay mount available to nodes, at mount_path.

    All mounts exported to nodes (images, node-rw, image builds) must go
    through this function: it performs the preparation they all need.
    The caller should do its own changes in the overlay before this.
    """
    prepare_nfs_export(overlay_path)
    failsafe_makedirs(mount_path)
    with serialized_mounts():
        mount("--bind", overlay_path, mount_path)


def image_mount(log_print, image_id):
    mount_path = get_image_mount_path(image_id)
    # if server daemon was killed and restarted, the mount may
    # still be there
    if mount_exists(mount_path):
        return False  # nothing to do
    cont_name = get_image_mount_container_name(image_id)
    image_name = get_image_mount_image_name(image_id)
    if not image_exists(image_name):
        # create a buildah container
        failsafe_buildah_from(log_print, image_id, cont_name)
        # mount the container content in a directory
        with serialized_mounts():
            buildah_mount_path = buildah.mount(cont_name)
        # call setup code
        setup(image_id, buildah_mount_path, log_print)
        # commit the setup changes
        with serialized_mounts():
            buildah.commit("--format", "docker", cont_name, image_name,
                       hide_stderr=True)
            buildah.umount(cont_name)
            buildah.rm(cont_name)
    # re-start the buildah container from this image with setup changes
    failsafe_buildah_from(log_print, image_name, cont_name)
    publish_mount(mount_container_for_nfs(cont_name), mount_path)


def node_rw_mount(log_print, node_mac, image_id, image_fullname):
    mount_path = get_node_rw_mount_path(
            node_mac, image_id, image_fullname)
    # if server daemon was killed and restarted, the mount may
    # still be there
    if mount_exists(mount_path):
        return False  # nothing to do
    cont_name = get_node_rw_mount_container_name(
            node_mac, image_id, image_fullname)
    image_name = get_node_rw_mount_image_name(
            node_mac, image_id, image_fullname)
    # Containers of node-rw mounts (aka nodes with
    # boot-mode=network-persistent) are not removed when the server
    # restarts, because we don't want to lose the data they hold,
    # so let's check if this container already exists or if it's new.
    new_container = False
    if not cont_name in list_buildah_containers():
        # Save the image linked to the image mount as a new name
        # specific to this node-rw mount, and we'll start the container
        # from it. This allows to eventually umount the source image
        # without having to remove this container.
        src_image_name = get_image_mount_image_name(image_id)
        with serialized_mounts():
            buildah.tag(src_image_name, image_name)
            buildah("from", "--pull-never", "--name", cont_name, image_name)
        # we've just created the container
        new_container = True
    # mount the container content in a directory
    buildah_mount_path = mount_container_for_nfs(cont_name)
    # if the container is old, restart the setup() procedure
    # to ensure any change in server code having occurred since this
    # existing container was created is taken into account.
    if not new_container:
        setup(image_id, buildah_mount_path, log_print,
              process_image_spec=False)
    publish_mount(buildah_mount_path, mount_path)


# When a Dockerfile includes "RUN --on-node <cmd>", the node boots the
# container of the image build, which podman already mounted at <rootfs>,
# in /var/lib/containers. We bind-mount it in /var/lib/walt because the
# TFTP server cannot access files out of this directory.
def image_build_mount(log_print, build_id, rootfs):
    mount_path = get_image_build_mount_path(build_id)
    if mount_exists(mount_path):
        return  # nothing to do
    publish_mount(rootfs, mount_path)


def run():
    if len(sys.argv) == 3 and sys.argv[1] == "--image":
        image_id = long_image_id(sys.argv[2])
        log_print = functools.partial(img_print, image_id)
        log_print("mounting...")
        image_mount(log_print, image_id)
        log_print("mounting done")
    elif len(sys.argv) == 5 and sys.argv[1] == "--node-rw":
        node_mac = sys.argv[2]
        image_id = long_image_id(sys.argv[3])
        image_fullname = sys.argv[4]
        log_print = functools.partial(node_rw_print, node_mac)
        log_print("mounting...")
        node_rw_mount(log_print, node_mac, image_id, image_fullname)
        log_print("mounting done")
    elif len(sys.argv) == 4 and sys.argv[1] == "--image-build":
        build_id, rootfs = sys.argv[2:]
        log_print = functools.partial(image_build_print, build_id)
        log_print("mounting...")
        image_build_mount(log_print, build_id, rootfs)
        log_print("mounting done")
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    run()
