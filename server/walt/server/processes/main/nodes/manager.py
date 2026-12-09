import base64

from pathlib import Path

from walt.common.constants import (
        WALT_SERVER_DAEMON_PORT,
        WALT_SERVER_TCP_PORT
)
from walt.common.tools import get_mac_address
from walt.common.tools import get_persistent_random_mac
from walt.common.tcp import Requests
from walt.server.const import (
        SSH_NODE_COMMAND,
        WALT_INTF,
)
from walt.server.popen import BetterPopen
from walt.server.processes.main.filesystem import FilesystemsCache
from walt.server.sshkeys import get_node_known_hosts
from walt.server.processes.main.nodes.expose import ExposeManager
from walt.server.processes.main.nodes.powersave import PowersaveManager
from walt.server.processes.main.nodes.reboot import reboot_nodes
from walt.server.processes.main.nodes.register import (
        wf_handle_registration_request
)
from walt.server.processes.main.nodes.show import show
from walt.server.processes.main.nodes.use import ContinuousUseSession
from walt.server.processes.main.nodes.webapi import web_api_list_nodes
from walt.server.processes.main.nodes.netservice import (
        NodeNetServiceManager,
        NODE_DEFAULT_BOOT_RETRIES,
        NODE_DEFAULT_BOOT_TIMEOUT,
        NODE_MIN_BOOT_TIMEOUT
)
from walt.server.processes.main.nodes.wait import WaitInfo
from walt.server.vpn.features import VPN_LINK_DEFAULT
from walt.server.workflow import Workflow
from walt.server.tools import get_server_ip, get_walt_subnet, ip

VNODE_DEFAULT_RAM = "512M"
VNODE_DEFAULT_CPU_CORES = 4
VNODE_DEFAULT_DISKS = "16G[template=swap]"
VNODE_DEFAULT_NETWORKS = "walt-net"
VNODE_DEFAULT_BOOT_DELAY = "random"

MSG_NOT_VIRTUAL = "WARNING: %s is not a virtual node. IGNORED.\n"

FS_CMD_PATTERN = SSH_NODE_COMMAND + ' root@%(fs_id)s "sh"'  # use node_ip as our fs ID

CMD_START_VNODE = (
    "walt-virtual-node --hostname %(name)s --mac %(mac)s --ip %(ip)s"
    "                  --server-ip %(server_ip)s --cpu-cores %(cpu_cores)d"
    "                  --ram %(ram)s --disks %(disks)s --networks %(networks)s"
  """                  --netmask %(netmask)s --gateway "%(gateway)s" """
    "                  --boot-delay %(boot_delay)s"
)

FETCH_NODE_CONFIG_PATTERN = f"""\
export walt_boot_mode=%(boot_mode)s
export walt_persist_path=%(persist_path)s
export walt_vnode_mode=%(is_vnode)d
export walt_vpn_node=%(is_vpn_node)d
export walt_node_model=%(node_model)s
export walt_network_names='%(network_names)s'
"""

MSG_NODE_CMD_PERSISTENT = """\
Mode: {boot_mode} -- The OS diverges from original image.
Run 'walt help show boot-modes' & 'walt help show shells' for more info.
"""

MSG_NODE_CMD_VOLATILE = """\
Mode: {boot_mode} -- Node reboots discard changes outside /persist.
Run 'walt help show boot-modes' & 'walt help show shells' for more info.
"""

class FetchNodeConfigHandler:
    def __init__(self, manager, sock_file, **kwargs):
        self._sock_file = sock_file
        node_ip, _ = sock_file.getpeername()
        env = manager.get_node_config_vars(node_ip)
        if env is not None:
            content = FETCH_NODE_CONFIG_PATTERN % env
            sock_file.write(content.encode())
    # We responded immediately in __init__(), so after that
    # let's get removed from the event loop.
    def handle_event(self, ts):
        return False
    def close(self):
        self._sock_file.close()


class NodesManager(object):
    def __init__(self, server):
        self.server = server
        self.db = server.db
        self.devices = server.devices
        self.logs = server.logs
        self.blocking = server.blocking
        self.settings = server.settings
        self.wait_info = WaitInfo()
        self.ev_loop = server.ev_loop
        self.exports = server.exports
        self.expose_manager = ExposeManager(server.tcp_server, server.ev_loop)
        self.netservices = NodeNetServiceManager(server.tcp_server, self)
        self.status_manager = self.netservices  # it is the same object
        self.filesystems = FilesystemsCache(server.ev_loop, FS_CMD_PATTERN)
        self.vnodes = {}
        self.powersave = PowersaveManager(server)
        server.tcp_server.register_listener_class(
            manager=self,
            req_id=Requests.REQ_FETCH_NODE_CONFIG,
            cls=FetchNodeConfigHandler,
        )
        self.node_register_kwargs = dict(
            blocking=server.blocking,
            db=server.db,
            devices=server.devices,
            dhcpd=server.dhcpd,
            exports=server.exports,
            images=server.images.store,
            logs=server.logs,
            named=server.named,
            registry=server.registry,
            status_manager=self.status_manager,
        )
        self._cleaning_up = False

    def forget_device(self, mac):
        self.status_manager.forget_device(mac)

    def prepare(self):
        known_hosts_nodes = Path("/var/lib/walt/ssh/known_hosts.nodes")
        known_hosts_nodes.parent.mkdir(parents=True, exist_ok=True)
        known_hosts_nodes.write_text(get_node_known_hosts())
        self.status_manager.prepare()

    def restore(self):
        # restore powersave status
        self.powersave.restore()
        # start virtual nodes
        where_sql, where_values = "d.type = 'node' and d.virtual", ()
        for vnode in self.devices.get_multiple_device_info(where_sql, where_values):
            self.start_vnode(vnode)

    def update_node_boot_retries(self, node_mac, retries):
        self.status_manager.update_node_boot_retries(node_mac, retries)

    def update_node_boot_timeout(self, node_mac, timeout):
        self.status_manager.update_node_boot_timeout(node_mac, timeout)

    def record_nodes_boot_start(self, nodes):
        self.status_manager.record_nodes_boot_start(nodes)

    def get_booted_macs(self):
        return self.status_manager.get_booted_macs()

    def terminate_vnode_process(self, node_mac):
        if node_mac in self.vnodes:
            popen, listener = self.vnodes[node_mac]
            popen.close()
            listener.close()
            del self.vnodes[node_mac]

    def cleanup(self):
        self._cleaning_up = True
        # stop nodes bootup monitoring
        self.status_manager.cleanup()
        # stop virtual nodes
        for vnode in self.db.select("devices", type="node", virtual=True):
            print(f"stop vnode {vnode.name}")
            self.terminate_vnode_process(vnode.mac)
        # cleanup filesystem interpreters
        self.filesystems.cleanup()

    def forget_vnode(self, node_mac):
        self.terminate_vnode_process(node_mac)
        # note: the calling code takes care of discarding db data
        # about this vnode (see server.py)

    def wf_register_node(self, wf, **env):
        if self._cleaning_up:
            wf.interrupt()
            return
        wf.update_env(
            **self.node_register_kwargs,
        )
        wf.insert_steps([wf_handle_registration_request])
        wf.next()

    def blink_callback(self, results, requester, task):
        # we have just one node, so one entry in results
        result_msg = tuple(results.keys())[0]
        node = results[result_msg][0]
        if result_msg == "OK":
            task.return_result(True)
        else:
            requester.stderr.write(
                "Blink request to %s failed: %s\n" % (node.name, result_msg)
            )
            task.return_result(False)

    def blink(self, requester, task, node_name, blink_status):
        if self._cleaning_up:
            task.return_result(False)
            return
        req = "BLINK %d" % int(blink_status)
        node = self.get_node_info(requester, node_name)
        if node is None:
            return False  # error already reported
        task.set_async()
        cb_kwargs = dict(requester=requester, task=task)
        self.netservices.node_request(
                (node,), req, self.blink_callback, cb_kwargs)

    def show(self, username, show_all, names_only):
        return show(self, username, show_all, names_only)

    def web_api_list_nodes(self, *args):
        return web_api_list_nodes(self.devices, self.settings, *args)

    def start_vnode(self, node):
        # start vnode
        cmd = CMD_START_VNODE % dict(
            mac=node.mac,
            ip=node.ip,
            name=node.name,
            server_ip=get_server_ip(),
            cpu_cores=node.conf.get("cpu.cores", VNODE_DEFAULT_CPU_CORES),
            ram=node.conf.get("ram", VNODE_DEFAULT_RAM),
            disks=node.conf.get("disks", VNODE_DEFAULT_DISKS),
            networks=node.conf.get("networks", VNODE_DEFAULT_NETWORKS),
            boot_delay=node.conf.get("boot.delay", VNODE_DEFAULT_BOOT_DELAY),
            netmask=node.netmask,
            gateway=node.gateway,
        )
        print(cmd)
        popen = BetterPopen(
            self.ev_loop,
            cmd,
            lambda popen: popen.stdin.write(b'EXIT\n'),
            shell=False,
        )
        listener = self.logs.monitor_file(popen.stdout, node.ip, "virtualconsole")
        self.vnodes[node.mac] = popen, listener

    def _vnode_write(self, node_mac, line):
        """Send a line to the walt-virtual-node process of a vnode.

        Return False if this process has ended (e.g., it failed to create
        the disks of the VM) or the vnode was just removed.
        """
        if node_mac not in self.vnodes:
            return False
        popen = self.vnodes[node_mac][0]
        if popen.stdin is None:
            return False  # ended, and BetterPopen already closed stdin
        try:
            popen.stdin.write(line)
        except OSError:
            return False  # ended, but the event loop did not notice yet
        return True

    def vnode_hard_reboot(self, node_mac):
        if self._cleaning_up:
            return
        if not self._vnode_write(node_mac, b'KILL_VM\n'):
            # the vnode process has ended: start a new one
            self.terminate_vnode_process(node_mac)
            node = self.devices.get_device_info(mac=node_mac)
            if node is not None:
                self.start_vnode(node)

    def vnode_console_input(self, node_mac, buf):
        if self._cleaning_up:
            return
        # qemu has escape sequences starting with <ctrl-a>. we do not want
        # to let them accessible to the user.
        # to send a <ctrl-a> to the guest, we send <ctrl-a><ctrl-a> to qemu.
        if buf == b"\x01":
            buf = b"\x01\x01"
        self._vnode_write(node_mac, b'INPUT ' + base64.b64encode(buf) + b'\n')

    def vnode_update_vm_setting(self, node_mac, setting_name, setting_value):
        if self._cleaning_up:
            return
        # if the vnode process has ended, the new setting will apply when
        # vnode_hard_reboot() starts a new one.
        self._vnode_write(
            node_mac, f"CONF {setting_name} {setting_value}\n".encode("ascii"))

    def vnode_rename(self, node_mac, new_name):
        self.vnode_update_vm_setting(node_mac, "hostname", new_name)

    def get_node_info(self, requester, node_name):
        device_info = self.devices.get_device_info(requester, node_name)
        if device_info is None:
            return None  # error already reported
        device_type = device_info.type
        if device_type != "node":
            # if the user uses "walt device forget" but the node is still
            # there, it may be detected by the DHCP server and temporarily
            # recorded again as an unknown device. When the previous bootup
            # monitoring connection ends at this time, this function gets
            # called with requester set to None and we get here.
            if requester is not None:
                requester.stderr.write(
                    "%s is not a node, it is a %s.\n" % (node_name, device_type)
                )
            return None
        return device_info

    def get_virtual_node_info(self, requester, node_name):
        node = self.get_node_info(requester, node_name)
        if node is None:
            return None  # error already reported
        if not node.virtual:
            requester.stderr.write(
                "FAILED: %s is a real node (not virtual).\n" % node_name
            )
            return None
        return node

    def get_node_ip(self, requester, node_name):
        node_info = self.get_node_info(requester, node_name)
        if node_info is None:
            return None  # error already reported
        if node_info.ip is None:
            self.notify_unknown_ip(requester, node_name)
        return node_info.ip

    def get_nodes_ip(self, requester, node_set):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return ()  # error already reported
        return tuple(node.ip for node in nodes)

    def get_nodes_info(self, requester, node_set):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return ()  # error already reported
        return nodes

    def get_node_models_using_image(self, image_fullname):
        return set(node.model for node in self.db.select("nodes", image=image_fullname))

    def get_vpn_links_using_image(self, image_fullname):
        db_result = self.db.execute("""
            SELECT DISTINCT COALESCE(d.conf->>'vpn.link', %s) as vpn_link
            FROM devices d, nodes n
            WHERE d.mac = n.mac AND n.image = %s;""",
            (VPN_LINK_DEFAULT, image_fullname))
        return set(db_result.vpn_link)

    def reboot_node_set(self, requester, task, node_set, hard_only, reboot_cause):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return None  # error already reported
        task.set_async()
        self.reboot_nodes(requester, task.return_result, nodes, hard_only, reboot_cause)

    def reboot_nodes(self, requester, task_callback, nodes, hard_only, reboot_cause,
                     reset_boot_retries=True):
        reboot_nodes(
            server=self.server,
            requester=requester,
            task_callback=task_callback,
            nodes=nodes,
            hard_only=hard_only,
            reboot_cause=reboot_cause,
            reset_boot_retries=reset_boot_retries,
        )

    def parse_node_set(self, requester, node_set, **kwargs):
        device_set = self.devices.parse_device_set(requester, node_set, **kwargs)
        if device_set is None:
            return None
        for device_info in device_set:
            if device_info.type != "node":
                requester.stderr.write(
                    "%s is not a node, it is a %s.\n"
                    % (device_info.name, device_info.type)
                )
                return None
        return device_set

    def change_nodes_bootup_status(self, *args, **kwargs):
        return self.status_manager.change_nodes_bootup_status(*args, **kwargs)

    def develop_node_set(self, requester, node_set):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return None
        return self.devices.as_device_set(n.name for n in nodes)

    def validate_cp_entity(self, requester, node_name, index, **info):
        if self.get_node_info(requester, node_name) is None:
            return "FAILED"
        else:
            return "OK"

    def get_node_filesystem(self, requester, node_name):
        node_ip = self.get_node_ip(requester, node_name)
        if node_ip is None:
            return None
        return self.filesystems[node_ip]

    def get_cp_entity_filesystem(self, requester, node_name, **info):
        return self.get_node_filesystem(requester, node_name)

    def get_cp_entity_attrs(self, requester, node_name, **info):
        owned, free, not_owned, _ = self.filter_ownership(requester, node_name)
        ownership = "error"
        if len(owned) == 1:
            ownership = "owned"
        elif len(free) == 1:
            ownership = "free"
        elif len(not_owned) == 1:
            ownership = "not_owned"
        node_info = self.get_node_info(requester, node_name)
        return dict(
            node_name=node_info.name,
            node_ip=node_info.ip,
            node_image=node_info.image,
            node_ownership=ownership,
        )

    def filter_ownership(self, requester, node_set):
        username = requester.get_username()
        if not username:
            return (), (), (), ()  # client already disconnected, give up
        devices = self.devices.parse_device_set(requester, node_set)
        if devices is None:
            return (), (), (), ()
        owned, free, not_owned, not_nodes = (), (), (), ()
        for n in devices:
            if n.type != "node":
                not_nodes += (n.name,)
            elif n.image.startswith(username + "/"):
                owned += (n.name,)
            elif n.image.startswith("waltplatform/"):
                free += (n.name,)
            else:
                not_owned += (n.name,)
        return owned, free, not_owned, not_nodes

    def wait(self, requester, task, nodes):
        task.set_async()
        wf = Workflow(
            [self.wf_wait,
             self._wf_unblock_wait_task,
            ],
            requester=requester,
            task=task,
            nodes=nodes,
        )
        wf.run()

    def wf_wait(self, wf, requester, nodes, **env):
        # the "booted" attribute of given node objects is
        # possibly outdated, update it.
        booted_macs = self.get_booted_macs()
        for node in nodes:
            node.booted = (node.mac in booted_macs)
        wf.insert_steps([
            self.powersave.wf_wakeup_nodes,
            self.wait_info.wf_wait,
        ])
        wf.next()

    def _wf_unblock_wait_task(self, wf, task, **env):
        task.return_result(True)
        wf.next()

    def get_node_config_vars(self, node_ip):
        db_result = self.db.execute(f"""
            SELECT
                COALESCE(d.conf->>'boot.mode', 'network-volatile')
                    as boot_mode,
                COALESCE((d.conf->'mount.persist')::boolean::int, 1)
                    as mount_persist,
                COALESCE(d.conf->>'networks', 'walt-net')
                    as networks,
                d.virtual::int
                    as is_vnode,
                d.name, d.mac, vn.vpnmac, n.model
            FROM devices d
            LEFT JOIN nodes n ON d.mac = n.mac
            LEFT JOIN vpnnodes vn ON d.mac = vn.mac
            WHERE d.ip = '{node_ip}'
              AND d.type = 'node';
        """)
        if len(db_result) != 1:
            return None
        node_info = db_result[0]
        if node_info.mount_persist:
            server_ip = get_server_ip()
            name = node_info.name
            persist_path = f"{server_ip}:/var/lib/walt/nodes/{name}/persist"
        else:
            persist_path = ""
        if self.exports.mac_used_for_image_build_export(node_info.mac):
            boot_mode = "image-build-run-on-node"
        else:
            boot_mode = node_info.boot_mode
        network_names = {}
        network_names[node_info.mac] = "walt-net"
        if node_info.vpnmac:
            # VPN nodes may reach the walt network with or without the VPN
            network_names[node_info.vpnmac] = "walt-net"
            is_vpn_node = True
        else:
            is_vpn_node = False
        for net_info in node_info.networks.split(','):
            net_name = net_info.split('[')[0]
            if net_name == 'walt-net':
                continue  # already processed above
            mac_file = (
                    Path("/var/lib/walt/nodes/") /
                    node_info.name /
                    "networks" /
                    f"{net_name}.mac")
            mac = get_persistent_random_mac(mac_file)
            network_names[mac] = net_name
        network_names = " ".join(
                f"{name}@{mac}" for mac, name in network_names.items())
        return dict(
            boot_mode = boot_mode,
            is_vnode = node_info.is_vnode,
            is_vpn_node = is_vpn_node,
            node_model = node_info.model,
            persist_path = persist_path,
            network_names = network_names,
        )

    def get_node_cmd_startup_msg(self, node_name):
        node_info = self.db.execute(f"""
            SELECT
                COALESCE(conf->>'boot.mode', 'network-volatile')
                    as boot_mode
            FROM devices
            WHERE name = '{node_name}'
              AND type = 'node';
        """)
        if len(node_info) != 1:
            return None
        boot_mode = node_info[0].boot_mode
        if boot_mode.endswith("-volatile"):
            msg = MSG_NODE_CMD_VOLATILE
        else:
            msg = MSG_NODE_CMD_PERSISTENT
        return msg.replace("{boot_mode}", boot_mode)

    def wait_for_node_set(self, api, requester, task, node_set):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return False  # issue already reported
        session = ContinuousUseSession(self.powersave, nodes)
        api.register_session_object(session)
        return self.wait(requester, task, nodes)

    def record_continuous_use_of_node_set(self, api, requester, node_set):
        nodes = self.parse_node_set(requester, node_set)
        if nodes is None:
            return False  # issue already reported
        session = ContinuousUseSession(self.powersave, nodes)
        api.register_session_object(session)
        return True
