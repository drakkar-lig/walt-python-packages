# scripting API: node management

Scripting features for node management are available at `walt.client.api.nodes`:

```
(.venv) ~/experiment$ python3
>>> from walt.client import api
>>> api.nodes
< -- API submodule for WALT nodes --

  methods:
  - self.create_vnode(node_name): Create a virtual node
  - self.get_nodes(node_set='all-nodes'): Return nodes of the platform
>
>>>
```

## Creating a virtual node

```
>>> from walt.client import api
>>> vn23 = api.nodes.create_vnode('vn23')
Node vn23 is now booting your image "pc-image:latest".
Use `walt node boot vn23 <other-image>` if needed.
>>> vn23
< -- virtual node vn23 --

  read-only attributes:
  - self.booted: False
  - self.config: <node configuration>
  - self.device_type: 'node'
  - self.gateway: ''
  - self.image: <image pc-image>
  - self.ip: '192.168.152.6'
  - self.mac: '52:54:00:2b:d4:76'
  - self.model: 'pc-x86-64'
  - self.name: 'vn23'
  - self.netmask: '255.255.255.0'
  - self.owner: 'eduble'  # yourself
  - self.type: 'node'
  - self.virtual: True

  methods:
  - self.acquire(force=False): Get ownership of this node
  - self.boot(image, force=False): Boot the specified WalT image
  - self.get_logs(realtime=False, history=None, timeout=-1):
      Iterate over historical or realtime logs
  - self.reboot(force=False, hard_only=False): Reboot this node
  - self.release(): Release ownership of this node
  - self.remove(force=False): Remove this virtual node
  - self.rename(new_name, force=False): Rename this virtual node
  - self.run(cmd, check=True, force=False, stream=False):
      Run a command on this node
  - self.wait(timeout=-1): Wait until node is booted
>
>>>
```

## Getting access to plaform nodes

Use api method `api.nodes.get_nodes()`:
```
>>> nodes = api.nodes.get_nodes()   # default is to get all nodes
>>> len(nodes)
9
>>> nodes = api.nodes.get_nodes('my-nodes')
>>> len(nodes)
6
>>> nodes = api.nodes.get_nodes('rpibp,vn23')
>>> len(nodes)
2
>>> nodes = api.nodes.get_nodes(['rpibp', 'vn23'])
>>> len(nodes)
2
>>> nodes
< -- Set of WalT nodes (2 items) --

  methods:
  - self.acquire(force=False): Get ownership of all nodes in this set
  - self.boot(image, force=False):
      Boot the specified image on all nodes of this set
  - self.filter(**kwargs):
      Return the subset of nodes matching the given attributes
  - self.get(k, default=None): Return item specified or default value if missing
  - self.get_logs(realtime=False, history=None, timeout=-1):
      Iterate over historical or realtime logs
  - self.items(): Iterate over key & value pairs this set contains
  - self.keys(): Iterate over keys this set contains
  - self.reboot(force=False, hard_only=False): Reboot all nodes of this set
  - self.release(): Release ownership of all nodes in this set
  - self.run(cmd, check=True, force=False, stream=False):
      Run a command on all nodes of this set
  - self.values(): Iterate over values this set contains
  - self.wait(timeout=-1): Wait until all nodes of this set are booted

  sub-items:
  - self['rpibp']: <node rpibp>
  - self['vn23']: <virtual node vn23>

  note: these sub-items are also accessible using self.<shortcut>,
        for handy completion (use <obj>.<tab><tab> to list them).
>
>>>
```

## Working with node sets

Some API functions such as `api.nodes.get_nodes()` return a set of nodes.
Sets of nodes provide the following features:
* nodes in the set can be accessed by using their name (e.g. `nodes['rpibp']`);
* they provide group operations for all nodes of the set, such as `reboot()`, `wait()`, `get_logs()`, `run()` functions;
* they provide a `filter()` method allowing to select nodes having given attribute values (e.g. `nodes.filter(virtual=True, booted=True)`), and returning a new set of nodes;
* they provide the self-description features of API objects.

Here is a sample code which reboots all virtual nodes:
```
from walt.client import api
nodes = api.nodes.get_nodes()
nodes = nodes.filter(booted = True, virtual = True)
nodes.reboot()
```

Indeed the user is free to use regular python sets instead, such as in this example:
```
from walt.client import api
nodes = api.nodes.get_nodes()
nodes = set(n for n in nodes if n.booted and n.virtual)
for node in nodes:
    node.reboot()
```

One can also group individual nodes into a set by using binary-or operators:
```
>>> from walt.client import api
>>> nodes = api.nodes.get_nodes()
>>> nodes = nodes['rpi2b'] | nodes['rpi3b-test'] | nodes['rpibp']
>>> nodes
< -- Set of WalT nodes (3 items) --

  methods:
  - self.acquire(force=False): Get ownership of all nodes in this set
  - self.boot(image, force=False):
      Boot the specified image on all nodes of this set
  - self.filter(**kwargs):
      Return the subset of nodes matching the given attributes
  - self.get(k, default=None): Return item specified or default value if missing
  - self.get_logs(realtime=False, history=None, timeout=-1):
      Iterate over historical or realtime logs
  - self.items(): Iterate over key & value pairs this set contains
  - self.keys(): Iterate over keys this set contains
  - self.reboot(force=False, hard_only=False): Reboot all nodes of this set
  - self.release(): Release ownership of all nodes in this set
  - self.run(cmd, check=True, force=False, stream=False):
      Run a command on all nodes of this set
  - self.values(): Iterate over values this set contains
  - self.wait(timeout=-1): Wait until all nodes of this set are booted

  sub-items:
  - self['rpi2b']: <node rpi2b>
  - self['rpi3b-test']: <node rpi3b-test>
  - self['rpibp']: <node rpibp>

  note: these sub-items are also accessible using self.<shortcut>,
        for handy completion (use <obj>.<tab><tab> to list them).
>
>>>
```

## Interacting with a given node

Interacting with a given node is pretty obvious, as shown in this interactive session:

```
>>> rpibp = nodes['rpibp']
>>> rpibp
< -- node rpibp --

  read-only attributes:
  - self.booted: True
  - self.config: <node configuration>
  - self.device_type: 'node'
  - self.gateway: ''
  - self.image: <default for rpi-b-plus nodes>
  - self.ip: '192.168.152.3'
  - self.mac: 'b8:27:eb:68:a2:df'
  - self.model: 'rpi-b-plus'
  - self.name: 'rpibp'
  - self.netmask: '255.255.255.0'
  - self.owner: 'waltplatform'  # node is free
  - self.type: 'node'
  - self.virtual: False

  methods:
  - self.acquire(force=False): Get ownership of this node
  - self.boot(image, force=False): Boot the specified WalT image
  - self.forget(force=False): Forget this node
  - self.get_logs(realtime=False, history=None, timeout=-1):
      Iterate over historical or realtime logs
  - self.reboot(force=False, hard_only=False): Reboot this node
  - self.release(): Release ownership of this node
  - self.rename(new_name, force=False): Rename this node
  - self.run(cmd, check=True, force=False, stream=False):
      Run a command on this node
  - self.wait(timeout=-1): Wait until node is booted
>
>>> rpibp.reboot()
Node rpibp: rebooted ok.
>>> 
```

These operations can be automated in a script, for instance to emulate `walt node reboot <node-name>`:

```
import sys
from walt.client import api

if len(sys.argv) < 2:
    sys.exit('Node name is missing.')
nodes = api.nodes.get_nodes()
node_name = sys.argv[1]
if node_name not in nodes:
    sys.exit(f'Could not find node {node_name} on the platform!')
node = nodes[node_name]
node.reboot()
```


## Booting a WalT image

Method `<node>.boot()` allows to boot a WalT image on a single node:

```
>>> vn23.boot('pc-x86-64-test-suite')
Node vn23 will now boot pc-x86-64-test-suite.
Node vn23: rebooted ok.
>>>
```

Instead of specifying the image by its name, one can also specify an image object:

```
>>> images = api.images.get_images()
>>> test_suite_image = images['pc-x86-64-test-suite']
>>> vn23.boot(test_suite_image)
Node vn23 will now boot pc-x86-64-test-suite.
Node vn23: rebooted ok.
>>>
```

See [`walt help show scripting-images`](scripting-images.md) for more info about image objects.

Alternatively, method `<set-of-nodes>.boot()` can also be used to boot an image on several nodes at once.


## Running commands on nodes

Method `<node>.run(cmd)` runs a command on a node, similarly to `walt node run`.
`cmd` may be a string (interpreted by the shell of the node) or a list of arguments.
The method waits for the node to be booted, runs the command, and returns a result object
with attributes `exit_status` and `output` (standard output and standard error of the command
are merged).

Unlike `walt node run`, the command never runs in a pseudo-terminal.

```
>>> res = rpibp.run("uname -m")
>>> res
< -- result of command on rpibp --

  read-only attributes:
  - self.cmd: 'uname -m'
  - self.event: 'end-of-run'
  - self.exit_status: 0
  - self.node: <node rpibp>
  - self.output: 'armv6l\n'
>
>>> res = rpibp.run(["cat", "/etc/hostname"])
>>> res.output
'rpibp\n'
>>>
```

With `check=True` (the default value), or if the `check` parameter is not specified,
a command that returns a non-zero exit code will raise a `NodeCmdFailedException`
exception.
The command result is then available as attribute `result` of the exception.
Use `check=False` to prevent this.

```
>>> from walt.client.exceptions import NodeCmdFailedException
>>> try:
...     rpibp.run("ls /missing")
... except NodeCmdFailedException as e:
...     print(e)
...     print(e.result.output)
...
Command failed on node rpibp (exit status 2)
ls: cannot access '/missing': No such file or directory

>>> rpibp.run("ls /missing", check=False).exit_status
2
>>>
```

Method `<set-of-nodes>.run(cmd)` runs the command on all nodes of the set in parallel,
and returns the set of results, indexed by node name:

```
>>> results = nodes.run("hostname")
>>> results
< -- Results of command on nodes (2 items) --

  methods:
  - self.get(k, default=None): Return item specified or default value if missing
  - self.items(): Iterate over key & value pairs this set contains
  - self.keys(): Iterate over keys this set contains
  - self.values(): Iterate over values this set contains

  sub-items:
  - self['rpi2b']: <exit status 0>
  - self['rpibp']: <exit status 0>

  note: these sub-items are also accessible using self.<shortcut>,
        for handy completion (use <obj>.<tab><tab> to list them).
>
>>> results.rpibp.output
'rpibp\n'
>>>
```

With `check=True` (the default), if the command fails on one or more nodes,
exception `NodeCmdFailedException` is raised after the command has run on all nodes,
and the set of results is available as attribute `results` of the exception.

For commands running longer or printing much data, one may use `stream=True`.
The method then returns a sequence of events:
* One `output-fragment` event for each line of output
* The result object as one final `end-of-run` event

```
>>> for evt in rpibp.run('dmesg', stream=True):
...     print(evt)
...
< -- output of command on rpibp --

  read-only attributes:
  - self.event: 'output-fragment'
  - self.fragment: '[    0.000000] Booting Linux on physical CPU 0x0\n'
  - self.node: <node rpibp>
>
< -- output of command on rpibp --

  read-only attributes:
  - self.event: 'output-fragment'
  - self.fragment: '[    0.000000] Linux version 6.12.47+rpt-rpi-v6 (builder@raspberry...
  - self.node: <node rpibp>
>

[...]

< -- result of command on rpibp --

  read-only attributes:
  - self.cmd: 'dmesg'
  - self.event: 'end-of-run'
  - self.exit_status: 0
  - self.node: <node rpibp>
  - self.output: None
>
```

The result object (the `end-of-run` event) has its attribute `output` set to `None` in this case.

With a set of nodes, the events of all nodes are mixed: use attribute `node` of
each event to know where it comes from.

```
>>> for evt in nodes.run("for i in 1 2; do echo $i; sleep 1; done", stream=True):
...     if evt.event == "output-fragment":
...         print(f"{evt.node.name}: {evt.fragment}", end="")
...     else:
...         print(f"{evt.node.name}: exit status {evt.exit_status}")
...
rpi2b: 1
rpibp: 1
rpi2b: 2
rpibp: 2
rpibp: exit status 0
rpi2b: exit status 0
>>>
```

With `check=True`, the exception is raised after the last event.
If the script stops reading the events before the end, the command is interrupted
the next time it writes output (a command which writes nothing continues running
on the node until it ends).

As an alternative to using `run()` methods with `stream=True`, one may consider
editing the OS image and automating the startup of a background process
(e.g., make it an OS service).
If this process emits WalT log lines, they can be easily retrieved from a python
script (see below), either in realtime or later.


## Working with logs

Method `<node>.get_logs()` is the same as `api.logs.get_logs()` with the
parameter `issuers` set to `<node>`. See [`walt help show scripting-logs`](scripting-logs.md) for more info.
