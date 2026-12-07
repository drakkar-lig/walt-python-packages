
# Node-side boot scripts: walt-init

When nodes boot, the kernel does not start the init system of the OS image directly.
Instead, the kernel parameter `init=/bin/walt-init` makes it start `walt-init`, a set of
shell scripts provided by the server, which implements the features common to all
walt nodes (boot modes, `/persist`, swap, clock synchronization, reboot requests, etc.)
and then calls `exec /sbin/init`. For an overview of the whole boot procedure, see
[`walt help show node-bootup`](node-bootup.md).


## Where is the code?

These scripts are stored in directory `server/walt/server/mount/`, and listed in
variable `NODE_SCRIPTS` of `server/walt/server/mount/setup.py`. For each script, this
variable indicates whether it is a template (the server then fills in parameters such
as its IP address), and whether it should be installed in `/bin/` or
`/bin/_walt_internal_/` on the image.

The function `setup()` of this file copies them to the image when the server mounts
it. These changes are applied to a derived image (`localhost/walt/mount:image-<id>`),
not to the image of the user. The server discards these derived images when it stops,
so they are re-created with the current version of the scripts when it starts again.

Thus, for testing a modification of these scripts:
1. Update the venv with your modifications: run `make quick-venv-update`
2. Restart the server: run `systemctl restart walt-server`
3. Reboot a node: run `walt node reboot <node>`

The main steps are implemented by these scripts (others are helpers):

| Script               | Purpose                                                       |
|----------------------|---------------------------------------------------------------|
| walt-init            | Runs on the OS image: fetches node config, mounts `/persist`, prepares a small filesystem in RAM ("memfs") and switches to it |
| walt-init-memfs-main | Runs in the memfs: swap, boot mode verification, mounts the final root filesystem according to the boot mode |
| walt-init-finalfs    | Runs in the final root filesystem: starts background processes and calls `exec /sbin/init` |
| walt-net-service     | Background process: notifies the server when the node is booted, handles reboot and blink requests |
| walt-clock-sync      | Background process: clock synchronization with the server     |

Background processes run in the memfs (using `chroot`), so that they keep running
even if the network filesystem of the node becomes unreachable.


## Coding rules

These scripts must run on any walt image, so they can only rely on `/bin/busybox`
(interpreted by `busybox sh`) and on the few commands listed in
[`walt help show image-from-scratch`](image-from-scratch.md). Use the helpers of
`walt-script-base` when relevant (e.g., `busybox_has_applet`, `run_busybox_or_not`).

Scripts sourcing `walt-init-common` run with `set -e` and an `EXIT` trap:
* during the boot procedure, any error leads to a reboot, or to an emergency shell if
  `<ENTER>` is pressed on the console within 5 seconds (except on VPN nodes);
* after the OS init was started, an unexpected exit of a background process forces
  a reboot.

An image may redefine some functions of `walt-init-common` (`walt_mount`,
`walt_umount`, `walt_switch_root_fs`, `walt_load_kernel_modules`, `walt_preinit`,
`walt_mount_union`, etc.) in a file `/bin/walt-init-overrides`. For instance, the
FreeBSD image of repository `walt-images` uses this to replace Linux-specific
operations.

Since published images may rely on these functions, changing them is discouraged.
If you have to, the changes must remain backward-compatible with their current
behavior, so that images already published continue to work.

An image which defines such an override file must declare the following in its
`Dockerfile`, because older servers ignore this file:
```
LABEL walt.server.minversion="11"
```

It is also possible to add new overridable functions in `walt-init-common`. In this
case, images which override them must declare `LABEL walt.server.minversion="<N>"`,
where `<N>` is the WALT version which introduced them.
See [`walt help show image-from-scratch`](image-from-scratch.md) for more info
about this label.


## Debugging

Each step prints a line such as `*** Mounting /persist... ***` on the console of the
node. With a virtual node, you can view it using
[`walt node console`](node-console.md).

The scripts also emit log lines with stream name `walt-init`, for instance when the
boot mode falls back to `network-volatile`:
```
$ walt log show --history -1h: --streams walt-init
```

For a detailed trace, create directory `/persist/logs/walt-init` on the node, and
reboot it:
```
$ walt node shell <node>
[...]
root@<node>:~# mkdir -p /persist/logs/walt-init
root@<node>:~# exit
$ walt node reboot <node>
```
On each subsequent boot, `walt-init` mounts `/persist` with the `sync` option (to
avoid losing data in buffers if the node reboots abruptly), and runs
`walt-init-memfs-main`, `walt-net-service` and `walt-clock-sync` with `sh -x`. The
traces are appended to `<script-name>.log` files in this directory, after a header
line indicating the date. Remove the directory to disable these traces.
