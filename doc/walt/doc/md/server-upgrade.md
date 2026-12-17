
# WalT server upgrade

This section explains how to upgrade a WalT server.
When a new version of WalT is available, you can follow these steps to update it.


## Preliminary check

This procedure works for upgrading your debian-based WALT server installation,
considering your OS is Debian Bookworm (Debian 12), or Debian Trixie (Debian 13).
You can verify it using:
```
$ grep VERSION /etc/os-release
```

For upgrading an older installation, contact us at `walt-contact at univ-grenoble-alpes.fr`.


## Upgrade procedure

Important note: if the server OS is Debian Bookworm (Debian 12),
these upgrade steps will automatically update it to Debian Trixie (Debian 13),
and you will have to reboot the machine once `walt-server-setup` is done
(it ends with the message "You must now reboot the machine").
If the server OS is already Debian Trixie, no reboot is needed.

Run this as `root` user:

```text
~# apt update; apt install -y python3-venv debian-archive-keyring
~# python3 -m venv /opt/walt-11.1
~# /opt/walt-11.1/bin/pip install --upgrade pip
~# /opt/walt-11.1/bin/pip install walt-server walt-client
~# /opt/walt-11.1/bin/walt-server-setup
```

Your server is now running the newest WALT software!


## Migration notes

### From 10.0 to 11.x

The hybrid boot modes are now selected by the `boot.mode` setting of the
node (see [`walt help show boot-modes`](boot-modes.md)).
The content of the local disk no longer triggers them, as it did with WalT v10.
In order to let nodes continue booting with boot mode `hybrid-volatile` or
`hybrid-persistent`, set their boot mode explicitly:
```
$ walt node config <node-name> boot.mode=<boot-mode>
```
