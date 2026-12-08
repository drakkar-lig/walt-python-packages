# WalT VPN Security notes


## HTTP protocol usage

The early bootup steps of a WalT VPN node rely on the
Raspberry Pi 5 HTTP boot feature.

In this boot mode, the board downloads a FAT image containing
boot files such as a Linux kernel and an init ramdisk (initramfs).
The HTTP request targets the VPN HTTP entrypoint, which redirects
to the WalT server.
This FAT image is signed by the WalT server and the board verifies
this signature thanks to the server public key stored in its EEPROM.

The FAT image does not contain any secrets, so the fact HTTP is
a clear-text protocol is not a problem.

See [`walt help show vpn-boot`](vpn-boot.md) for more
technical details.


## SSH protocol usage

In the initramfs bootup phase, an SSH connection is made to the
WalT server (possibly passing through the SSH entrypoint acting
as a proxy).
Authentication of the node is based on an SSH certificate
established when the node first registered, and stored in its
EEPROM.
Authentication of the server is based on SSH entrypoint host keys,
also retrieved when the node first registered, and stored in its
EEPROM.

This SSH connection then serves as a tunnel, with one virtual
network interface at each end, and the node continues with the
usual WalT network boot procedure through this tunnel.

See [`walt help show vpn-boot`](vpn-boot.md) for more
technical details.


## Signed boot

The Raspberry Pi boards do not include a secure element, so
the VPN secrets are left readable in their EEPROM. To prevent
unauthorized people to read those secrets and use them to
breach the WalT VPN, WalT OS images of VPN nodes are designed
to only allow a remote login from the WalT server. So the secrets
are only readable by WalT users.

However, if unauthorized people can access a board physically,
they could try to make it boot another OS, and bypass this
security measure. This is why the EEPROM of VPN nodes enables
signed boot, and stores the public key of the WalT server: nodes
only boot files signed by the server, whether they come from the
HTTP entrypoint or from their copy on the SD card (see
[`walt help show vpn`](vpn.md)). A board cannot boot over TFTP, or
boot another OS from a SD card.

It is still possible to reinitialize the EEPROM of a board, by
using an SD card and the archive called `rpi-5-sd-recovery.tar.gz`
(e.g., when moving a board to another WalT platform).
See [`walt help show node-install`](node-install.md).
After such a reinitialization, the EEPROM is obviously free of any
VPN secrets, and the board is ready to register again as a WalT VPN
node.

See [`walt help show vpn-boot`](vpn-boot.md) for more
technical details.


## Revoking an SSH certificate

As explained in the previous section, stealing a node deployed in a
public place and booting it elsewhere should not be enough to read
the VPN secrets.

However, as an additional security measure, we propose to revoke the
SSH certificate of the node in this case.

For this purpose, run `walt-vpn-admin` as user `root` on the
WalT server and select the appropriate menu entry.
