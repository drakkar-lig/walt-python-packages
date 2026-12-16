
# Shell usage notes

## Introduction

WalT users can use the following kinds of shell sessions:
* `walt node shell`
* `walt image shell`


Their purpose is very different.


## `walt node shell`: access to the real node

`walt node shell` just wraps a ssh session to the node.

Warning: in the default boot mode, `network-volatile`, a WalT node
is a very **volatile** environment. Each time the node reboots, it loses
all modifications made on files (created, suppressed, modified), and
restarts from the original files of the OS image it boots.
This ensures that a node booting a given image will always act the same.

However, for convenience, a directory `/persist` is available on each node.
Data stored there do remain available accross reboots. You can use it to
store large experiment results files for instance.
See [`walt help show slash-persist`](slash-persist.md) for more info.

For more specific needs, you may also consider alternate boot modes
(see [`walt help show boot-modes`](boot-modes.md)), and make the whole OS
persistent.


## `walt image shell`: modification of operating system

`walt image shell` provides a shell running in a virtual environment (a
"Linux container") on the server, where you can modify an OS image, for
example install packages. When you exit the shell, the changes can be saved
to the image or to a new one.
See [`walt help show image-shell`](image-shell.md) for more info.


## Summary table

The following table summarizes usage of these 2 commands and their limits.

|                 | walt node shell            | walt image shell                            |
|-----------------|----------------------------|---------------------------------------------|
| persistence     | until the node reboots (1) | yes                                         |
| backend         | the real node              | virtual environment, possible CPU emulation |
| target workflow | testing/debugging          | apply changes                               |

(1): unless the boot-mode was modified (cf. [`walt help show boot-modes`](boot-modes.md)).
