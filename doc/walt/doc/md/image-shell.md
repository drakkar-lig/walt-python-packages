
# Editing a WalT image with a shell

In order to automate a given test or experiment, you must modify the OS
images the nodes will boot. `walt image shell` is one easy way
to do this. It provides a shell running in a virtual environment (a "Linux
container") where you can make the changes, for example install packages and
automate the startup of your experiment script at bootup (using `cron`, or
a `systemd` unit, etc.).

When you exit the shell, WalT lets you save the changes, either to the
same image or to a new one.


## The virtual environment provided by `walt image shell`

Some of the images allow starting the OS init in the virtual environment,
making the shell session resemble the experience of `walt node shell`.
For instance, we see here that various OS services were automatically
started in the background:
```console
$ walt image shell pc-x86-64-default
Note: the OS was started in a virtual environment.
Run 'walt help show image-shell' for more info.

root@image-shell:~# ps -ef
UID      PID PPID  C STIME TTY       TIME CMD
root       1    0  1 12:05 ?     00:00:00 /sbin/init
root       7    0  0 12:05 pts/0 00:00:00 /bin/bash
root      22    1  0 12:05 ?     00:00:00 /lib/systemd/systemd-journald
_rpc      48    1  0 12:05 ?     00:00:00 /sbin/rpcbind -f -w
avahi     52    1  0 12:05 ?     00:00:00 avahi-daemon: running [image-shell.local]
root      53    1  0 12:05 ?     00:00:00 /usr/sbin/cron -f
message+  54    1  0 12:05 ?     00:00:00 /usr/bin/dbus-daemon --system [...]
root      56    1  0 12:05 ?     00:00:00 lldpd: monitor.
root      60    1  0 12:05 ?     00:00:00 /lib/systemd/systemd-logind
_lldpd    64   56  0 12:05 ?     00:00:00 lldpd: no neighbor.
avahi     65   52  0 12:05 ?     00:00:00 avahi-daemon: chroot helper
root      70    1  0 12:05 ?     00:00:00 sshd: /usr/sbin/sshd -D [...]
root      91    7  0 12:05 pts/0 00:00:00 ps -ef
root@image-shell:~#
```

Other more minimalist images may not provide such feature, so the virtual
environment is started with just the shell process itself:
```console
$ walt image shell pc-x86-64-openwrt
Note: this is a limited virtual environment (with just the shell process).
Run 'walt help show image-shell' for more info.

BusyBox v1.33.2 (2022-04-16 12:59:34 UTC) built-in shell (ash)

~ # ps -ef
  PID USER       VSZ STAT COMMAND
    1 root      1108 S    /bin/sh
    7 root      1104 R    ps -ef
~ #
```

In the first case, the user can easily install and configure complex tooling,
for instance install the `postgresql-server` package, then connect to the
new postgresql service, start a `psql` command, and initialize a database
relevant for the experiment.

In the second case, doing the same is hard because there is no OS tooling
ready to start and manage the postgresql service once it is installed.

The default images of WalT (for Raspberry Pi boards, PC nodes and virtual
nodes) support the first case. To get their latest version, see
[`walt help show default-images`](default-images.md). If ever you need it,
you can learn how to add this support to an image lacking it by typing
[`walt help show image-from-scratch`](image-from-scratch.md).


## Overcoming the limits of the virtual environment

Even if the image supports starting the OS, `walt image shell` still runs
in a container, not on a real node. Some operations may fail there:
* commands which require special privileges not allowed in a container
  (e.g., modifying the OS firewall rules);
* commands specifically designed to work on a real machine (e.g., a script
  probing a peripheral device supposedly connected to the machine);
* commands which need the OS services to be running, in the case of a
  limited virtual environment (see above).

This may happen for instance with a complex installation procedure you did
not write yourself. In these cases, you may:
* Write the installation procedure in a Dockerfile, and divert the failing
  `RUN` commands to a real node: `walt image build` then runs these steps
  on the node, and saves the resulting changes in the new image.
  See section "Diverting Dockerfile RUN commands to a real node" in
  [`walt help show image-build`](image-build.md).
* Do the changes directly on the node and then save the modified OS using
  `walt node save`; see [`walt help show node-save`](node-save.md).
* Automate a part of this setup procedure at node bootup.
* Use one of the `persistent` boot modes
  (cf. [`walt help show boot-modes`](boot-modes.md)).


## Notes on CPU emulation

Since the image is expected to be booted by a node, and the CPU architecture
of the node may be different from the one of the server (e.g. ARM-based
raspberry pi versus amd64-based server), the binaries found inside an image
may not be compatible with the server CPU. In this case, any binary you run
in this shell will involve **CPU emulation**, leading to a slower behavior.


## Alternate commands to modify a WalT image

The other options to modify an OS image are:
* `walt image cp`: add a file or directory to a given image. See [`walt help show image-cp`](image-cp.md).
* `walt image build`: build an image by using a Dockerfile, possibly diverting
  some of its `RUN` commands to a real node. See [`walt help show image-build`](image-build.md).
* `walt node save`: save OS modifications you have done directly on a node
  to a new WalT image. See [`walt help show node-save`](node-save.md).
