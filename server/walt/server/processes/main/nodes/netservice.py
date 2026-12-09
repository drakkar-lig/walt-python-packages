#!/usr/bin/env python
import operator
import itertools
import numpy as np
from collections import defaultdict
from time import time

from walt.common.tcp import Requests

# Coding rule: avoid python loops over nodes in this module, delegate this
# work to numpy (masks, np.isin(), np_lookup()...) or to C builtins (e.g.,
# map() with dict.pop or operator.attrgetter).
# The code must scale to many nodes, and the server may be traced with
# trackexec (even in production, cf. "walt help show trackexec"): it
# records each python instruction, so a loop over nodes induces a
# significant amount of logging and logging time.

# On bootup, WalT nodes open a tcp connection to the server.
# It allows two things:
# 1- It allows the server to know the node is booted, and
#    to detect the node is down when the connection is lost.
# 2- It allows the server to send BLINK and REBOOT requests.

# Older WalT versions handled these 2 features separately,
# nodes were opening a TCP server based on "busybox nc -l" for
# point 2. And this TCP server also allowed debugging facilities
# such as opening a basic shell. However, it was hard to
# secure this TCP server properly, especially regarding VPN nodes
# and the fact an attacker could use the physical network
# interface to access this service. (option "-s" to bind to
# a specific interface is not often compiled in busybox)

NODE_DEFAULT_BOOT_RETRIES = 9
NODE_DEFAULT_BOOT_TIMEOUT = 180
NODE_MIN_BOOT_TIMEOUT = 60
MSG_NOT_BOOTED_YET = "Node is not booted yet"

np_extract_cause = np.vectorize(operator.methodcaller("get", "cause", None), otypes="O")
get_ip = operator.attrgetter("ip")

# pending deferred reboots, see defer_reboot()
DEFERRED_REBOOTS_DT = np.dtype([("mac", object), ("ip", object),
                                ("name", object), ("deadline", float),
                                ("cause", object)])


def np_lookup(column, mapping, default=None):
    """vectorized dict lookup with a default value for missing keys"""
    # mapping.get is a C builtin (no python frame to trace), and the scalar
    # 'default' is broadcast as its second argument.
    return np.vectorize(mapping.get, otypes="O")(column, default)


class NodeNetServiceListener:
    REQ_ID = Requests.REQ_NODE_NET_SERVICE

    def __init__(self, manager, sock_file,
                 sock_files_per_ip, listeners_per_ip, **kwargs):
        self.manager = manager
        self.sock_file = sock_file
        self.sock_files_per_ip = sock_files_per_ip
        self.listeners_per_ip = listeners_per_ip
        self.node_ip, _ = self.sock_file.getpeername()
        self.sock_files_per_ip[self.node_ip] = self.sock_file
        self.sock_file.write(b'OK\n')
        listeners_per_ip[self.node_ip] = self
        self.set_keepalive()
        self._status = "IDLE"
        # global-monotonic connection serial number, used by the batch
        # processor to reason about which connection superseded which
        # (and thus which connections are obsolete at any point in time).
        self.conn_serial = next(self.manager._conn_serial_seq)
        # note: the connection is registered synchronously when it is
        # accepted, so the event timestamp is just time() here.
        # If the node should reboot right away (deferred reboot), it is
        # not considered booted.
        if not self.manager.apply_deferred_reboot(self):
            self._add_booted_evt(True)

    def set_keepalive(self):
        self.sock_file.set_keepalive()

    def is_connected(self):
        return self._status != "BROKEN"

    def _add_booted_evt(self, booted, event_ts=None, **details):
        # 'event_ts' must be the event-loop detection time when available
        # (i.e. the 'ts' parameter of handle_event()): it is not subject to
        # reentrancy issues (calling time() here could reorder events).  When
        # not provided (i.e., a new connection), fall back to now.
        if event_ts is None:
            event_ts = time()
        self.manager.add_booted_event(
                self.node_ip, event_ts, self.conn_serial, booted, details)

    def _return_node_response(self, response):
        req, cb, env = self._request_info
        node = env["nodes_per_ip"][self.node_ip]
        cb(env, node, response)

    # handle_event() will be called when the event loop detects
    # something for us
    def handle_event(self, ts):
        try:
            if self._status in ("IDLE", "REQUESTING"):
                msg = self.sock_file.readline().decode()
                if len(msg) == 0:
                    err = "empty read"
                elif msg.strip() == "":
                    # we get periodical "\n" messages to maintain
                    # the connection alive
                    return True  # continue
                elif self._status == "REQUESTING":
                    self._return_node_response(msg.strip())
                    self._status = "IDLE"
                    return True  # continue
                else:
                    err = "garbage traffic from node"
            else:
                assert (self._status == "BROKEN")
                err = "lost connection"
        except Exception as e:
            # e.g. "Connection timed out", not "[Errno 110] Connection ..."
            err = getattr(e, "strerror", None) or str(e)
        # If we are here, there was an Exception or an empty read, which means
        # the connection was lost.
        was_requesting = (self._status == "REQUESTING")
        self._status = "BROKEN"    # before the callback, see is_connected()
        if was_requesting:
            self._return_node_response(f"KO {err}")
        # A lost connection is always recorded here.  Whether this event is
        # significant or merely the (expected) consequence of a previous
        # explicit down (e.g. reboot / powersave) or of a reconnection is
        # decided later, in the (single-threaded, event_ts-ordered) batch
        # processor: a redundant disconnection -- node already down, or an
        # obsolete connection -- is ignored there.  Doing the decision here
        # would be subject to event-loop reentrancy issues, so we simply queue
        # the raw event with its detection timestamp and let the batch
        # processor be the single source of truth.
        self._add_booted_evt(False, event_ts=ts,
                             cause=f"unknown ({err})",
                             note="server-detected disconnection")
        return False  # we should be removed from the event loop

    def close(self):
        # forget this listener, unless the node reconnected meanwhile
        # (otherwise requests to the node would be sent to this closed
        # connection instead of being answered "Node is not booted yet")
        if self.listeners_per_ip.get(self.node_ip) is self:
            del self.listeners_per_ip[self.node_ip]
        if self.sock_file:
            if self.sock_files_per_ip.get(self.node_ip) is self.sock_file:
                del self.sock_files_per_ip[self.node_ip]
            self.sock_file.close()
            self.sock_file = None

    def request_to_node(self, req, cb, env):
        node = env["nodes_per_ip"][self.node_ip]
        if self._status == "REQUESTING":
            cb(env, node, "node is busy")
            return
        elif self._status == "IDLE":
            try:
                self.sock_file.write(f"{req}\n".encode())
                self._status = "REQUESTING"
                self._request_info = (req, cb, env)
                return
            except:
                pass
        # if we're here something wrong happened
        self._status = "BROKEN"
        cb(env, node, "communication issue")


class NodeNetServiceManager(object):
    def __init__(self, tcp_server, nodes_manager):
        self._sock_files_per_ip = {}
        self._listeners_per_ip = {}
        self._booted_events = []
        self._nodes = nodes_manager
        self._ev_loop = nodes_manager.ev_loop
        self._db = nodes_manager.db
        self._logs = nodes_manager.logs
        self._devices = nodes_manager.devices
        self._booted_macs = set()
        # monotonic sequence used to number net-service (TCP) connections.
        # It lets the batch processor order connections and tell which
        # connection superseded which.
        self._conn_serial_seq = itertools.count(1)
        # per-mac maximum 'conn_serial' seen among 'booted' events (i.e. the
        # most recent connection registered for that node).  Used to discard
        # disconnections detected on connections that have been superseded.
        self._booted_conn_serial = {}
        self._boot_info = {}
        self._boot_info_table = None
        self._deferred_reboots = np.recarray(0, dtype=DEFERRED_REBOOTS_DT)
        self._next_bg_process = None
        self._bg_processing = False
        self._cleaning_up = False
        for cls in [NodeNetServiceListener]:
            tcp_server.register_listener_class(
                manager=self,
                req_id=cls.REQ_ID,
                cls=cls,
                sock_files_per_ip=self._sock_files_per_ip,
                listeners_per_ip=self._listeners_per_ip,
            )

    def cleanup(self):
        self._cleaning_up = True

    def get_booted_macs(self):
        return self._booted_macs.copy()

    def forget_device(self, mac):
        self._deferred_reboots = self._deferred_reboots[
                self._deferred_reboots.mac != mac]
        self._booted_macs.discard(mac)  # if ever it was inside
        self._booted_conn_serial.pop(mac, None)
        if mac in self._boot_info:
            del self._boot_info[mac]
        mask = (self._boot_info_table.mac != mac)
        self._boot_info_table = self._boot_info_table[mask]
        # verify we just have a view of the original array
        assert self._boot_info_table.base is not None

    def _record_boot_info(self, boot_info):
        dt_names = list(boot_info.dtype.names[1:])  # 'mac' excluded
        self._boot_info_table = boot_info
        self._boot_info = dict(zip(boot_info["mac"], boot_info[dt_names]))
        self._plan_bg_process()

    def prepare(self):
        # initialize _boot_info
        # note: 3 cases must be considered for conf->'boot.timeout':
        # * it may be an integer
        # * it may be missing, in which case a default value NODE_DEFAULT_BOOT_TIMEOUT
        #   is returned
        # * it may be disabled, in which case the value stored is 'null'::jsonb and
        #   the value to return is None.
        now = time()
        boot_info = self._db.execute(f"""
            SELECT
                mac,
                NULLIF(COALESCE(conf->'boot.timeout',
                                '{NODE_DEFAULT_BOOT_TIMEOUT}'::jsonb),
                       'null'::jsonb)::int
                    AS timeout,
                COALESCE((conf->'boot.retries')::int, {NODE_DEFAULT_BOOT_RETRIES})
                    AS retries,
                COALESCE((conf->'boot.retries')::int, {NODE_DEFAULT_BOOT_RETRIES})
                    AS remaining_retries,
                'startup' AS cause,
                EXTRACT(EPOCH FROM current_timestamp)::float8 AS boot_start_time,
                NULL as netservice
            FROM devices
            WHERE type = 'node';
        """)
        self._record_boot_info(boot_info)

    def add_booted_event(self, *evt):
        # each event is (ip, event_ts, conn_serial, booted, details)
        self._booted_events.append(evt)
        self._plan_bg_process()

    def update_node_boot_retries(self, node_mac, retries):
        old_retries = self._boot_info[node_mac]["retries"]
        old_remaining_retries = self._boot_info[node_mac]["remaining_retries"]
        remaining_retries = old_remaining_retries + retries - old_retries
        if remaining_retries < 0:
            remaining_retries = 0
        self._boot_info[node_mac].retries = retries
        self._boot_info[node_mac].remaining_retries = remaining_retries
        self._plan_bg_process()

    def update_node_boot_timeout(self, node_mac, timeout):
        self._boot_info[node_mac].timeout = timeout
        self._plan_bg_process()

    def record_nodes_boot_start(self, nodes):
        now = time()
        update_macs = set(node.mac for node in nodes) - self._booted_macs
        update_mask = np.isin(self._boot_info_table.mac, list(update_macs))
        self._boot_info_table.boot_start_time[update_mask] = now
        self._plan_bg_process()

    def register_node(self, mac):
        dt = self._boot_info_table.dtype
        values = (mac, NODE_DEFAULT_BOOT_TIMEOUT, NODE_DEFAULT_BOOT_RETRIES,
                  NODE_DEFAULT_BOOT_RETRIES, "startup", time(), None)
        self._record_boot_info(np.append(
                self._boot_info_table,
                np.array([values], dtype=dt)).view(np.recarray))

    def reset_boot_retries(self, nodes):
        update_macs = set(node.mac for node in nodes)
        update_mask = np.isin(self._boot_info_table.mac, list(update_macs))
        retries = self._boot_info_table.retries[update_mask]
        self._boot_info_table.remaining_retries[update_mask] = retries

    def change_nodes_bootup_status(self, nodes, booted=True, **details):
        now = time()
        # explicit up/down requests (reboot / powersave ...) are not tied to a
        # specific net-service connection, so conn_serial is 0 (it is only
        # meaningful for the connection-related events; these explicit events
        # are never discarded by the batch processor anyway).
        self._booted_events += [(node.ip, now, 0, booted, details)
                                for node in nodes]
        if not booted and self._deferred_reboots.size > 0:
            # the node is going down (reboot, powersave...): a deferred
            # reboot is no longer needed
            ips = list(map(get_ip, nodes))
            self._deferred_reboots = self._deferred_reboots[
                    ~np.isin(self._deferred_reboots.ip, ips)]
        self._plan_bg_process()

    def defer_reboot(self, nodes, cause):
        # These nodes (a recarray) should be rebooted, but they are still
        # booting (MSG_NOT_BOOTED_YET), and they could not be hard-rebooted
        # (e.g., VPN nodes, or nodes without PoE). Since they may be
        # booting an outdated configuration (e.g., the previous image, in
        # the case of "walt node boot"), we send them a REBOOT request
        # when their bootup completes, i.e., when they connect.
        # This request expires with the boot timeout of the node.
        timeout_per_mac = dict(self._boot_info_table[["mac", "timeout"]])
        timeouts = np_lookup(nodes.mac, timeout_per_mac)
        timeouts[timeouts == None] = NODE_DEFAULT_BOOT_TIMEOUT
        deferred = np.recarray(nodes.size, dtype=DEFERRED_REBOOTS_DT)
        deferred.mac, deferred.ip, deferred.name = nodes.mac, nodes.ip, nodes.name
        deferred.deadline = time() + timeouts.astype(float)
        deferred.cause = cause
        # a new request replaces the previous one, if any
        kept = self._deferred_reboots[
                ~np.isin(self._deferred_reboots.mac, deferred.mac)]
        self._deferred_reboots = np.concatenate((kept, deferred)).view(
                np.recarray)

    def apply_deferred_reboot(self, listener):
        """Called when a node connects (i.e., its bootup completes).
           If a reboot of this node was deferred (see defer_reboot()),
           send the REBOOT request and return True. In this case, the node
           is not considered booted: no "booted" event is recorded, and
           related code (e.g., "walt node wait") is not triggered."""
        if self._deferred_reboots.size == 0:
            return False  # fast path
        mask = (self._deferred_reboots.ip == listener.node_ip)
        if not mask.any():
            return False  # no deferred reboot for this node
        node = self._deferred_reboots[mask][0]
        self._deferred_reboots = self._deferred_reboots[~mask]
        if time() > node.deadline:
            return False  # expired
        cause = node.cause

        def cb(env, node, result_msg):
            if result_msg == "OK":
                # the node is booting again
                mask = (self._boot_info_table.mac == node.mac)
                self._boot_info_table.boot_start_time[mask] = time()
                self._boot_info_table.cause[mask] = cause
                self._plan_bg_process()
                self._logs.platform_log(
                    "nodes", line=f"{node.name}: deferred reboot OK.")
                return
            self._logs.platform_log(
                "nodes", error=True,
                line=f"{node.name}: deferred reboot failed "
                     f"({result_msg.lower()}).")
            if listener.is_connected():
                # the node runs (but could not reboot): it is booted
                listener._add_booted_evt(True)

        listener.request_to_node("REBOOT", cb,
                                 dict(nodes_per_ip={node.ip: node}))
        return True

    def _mask_valid_boot_timeout(self):
        # the node should not be booted yet
        mask = ~np.isin(self._boot_info_table.mac, list(self._booted_macs))
        # node's timeout should not have been set to none in config
        mask &= (self._boot_info_table.timeout != None)
        # node's remaining_retries should not be 0
        mask &= (self._boot_info_table.remaining_retries != 0)
        # node should not be in powersave mode
        mask &= (self._boot_info_table.cause != "powersave")
        return mask

    def _plan_bg_process(self):
        # if bg process is already running, just let it recall
        # _plan_bg_process() when it is done
        if self._bg_processing:
            return
        # otherwise, if some events are pending, call bg process immediately
        if len(self._booted_events) > 0:
            self._bg_process()
            return
        # otherwise, use the event loop to start bg process when the
        # next node should be booted
        next_boot_check = self._next_bg_process
        mask = self._mask_valid_boot_timeout()
        if mask.any():
            boot_info = self._boot_info_table[mask]
            min_boot_check = np.min(boot_info.boot_start_time + boot_info.timeout)
            if next_boot_check is None:
                next_boot_check = min_boot_check
            else:
                next_boot_check = min(min_boot_check, next_boot_check)
        if next_boot_check is None:
            return  # nothing to monitor
        if self._next_bg_process is None or self._next_bg_process > next_boot_check:
            self._next_bg_process = next_boot_check
            self._ev_loop.plan_event(ts=next_boot_check, callback=self._bg_process)

    def _bg_process(self):
        if self._cleaning_up:
            return
        if self._bg_processing:
            return
        self._bg_processing = True
        self._next_bg_process = None
        # process events
        self._bg_process_booted_events()
        # check boot timeouts
        failing_nodes = self._bg_boot_check()
        # reboot nodes if needed and then plan next bg process
        if len(failing_nodes) > 0:
            def cb(status):
                self._bg_processing = False
                self._plan_bg_process()
            self._nodes.reboot_nodes(None, cb, failing_nodes, True, "bootup timeout",
                              reset_boot_retries=False)
        else:
            self._bg_processing = False
            self._plan_bg_process()

    def _bg_process_booted_events(self):
        if len(self._booted_events) > 0:
            evts = self._fetch_booted_events()
            self._apply_booted_events(evts)
        self._plan_bg_process()

    def _fetch_booted_events(self):
        """Consume self._booted_events and return them as a recarray
           with node names and macs (as returned by the database)."""
        dt = [("ip", "O"), ("event_ts", "f8"), ("conn_serial", "i8"),
              ("booted", "?"), ("details", "O")]
        booted_evts = np.array(self._booted_events, dtype=dt)
        self._booted_events = []    # reset
        # analyse content of details
        dt = [("ip", "O"), ("event_ts", "f8"), ("conn_serial", "i8"),
              ("booted", "?"), ("cause", "O"), ("ll_details", "O")]
        processed_evts = np.empty(booted_evts.size, dtype=dt)
        processed_evts[["ip", "event_ts", "conn_serial", "booted"]] = \
                booted_evts[["ip", "event_ts", "conn_serial", "booted"]]
        # extract cause
        processed_evts["cause"] = np_extract_cause(booted_evts["details"])
        # compute logline details
        logline_details = np.vectorize(repr)(booted_evts["details"])
        logline_details = np.char.replace(logline_details, "'", '')
        processed_evts["ll_details"] = np.char.strip(logline_details, "{}")
        # note: if a virtual node was just removed or a node was forgotten,
        # ip is missing from db, and the event is just ignored.
        values_holder = ("%s," * processed_evts.size)[:-1]
        sql = f"""WITH events(ip, event_ts, conn_serial, booted, cause, ll_details) AS (
                    VALUES {values_holder}
                )
                SELECT d.name, d.mac, e.ip, e.event_ts, e.conn_serial, e.booted,
                       e.cause, e.ll_details,
                       NULL as logline, 0 as priority
                FROM events e
                LEFT JOIN devices d ON e.ip = d.ip
                WHERE d.ip IS NOT NULL"""
        return self._db.execute(sql, processed_evts.tolist())

    def _apply_booted_events(self, next_evts):
        """Process a batch of events, as returned by
           _fetch_booted_events(), and update the bootup status of nodes."""
        # Events may be queued out of order (event loop reentrancy), so
        # sort them by timestamp.
        next_evts = next_evts[
                np.argsort(next_evts.event_ts.astype(float), kind="stable")]
        while next_evts.size > 0:
            # In some rare cases we may have a batch of two events or
            # more from the same node.
            # Let's compute the first event of each distinct mac address,
            # and the remaining events will be processed at next
            # loop step.
            # The state (self._booted_macs, self._booted_conn_serial) always
            # reflects the node's timeline at the point of the event being
            # processed.
            _, uniq_idx = np.unique(next_evts["mac"], return_index=True)
            if uniq_idx.size < next_evts.size:  # unlikely
                # slow path
                evts = next_evts[uniq_idx]
                # Note: 'uniq_idx' is an array of indices, we have
                # to compute the corresponding negative mask.
                mask_next_step = np.ones(next_evts.size, dtype=bool)
                mask_next_step[uniq_idx] = False
                next_evts = next_evts[mask_next_step]
            else:
                # fast path
                evts = next_evts
                next_evts = next_evts[:0]  # empty
            # Ignore "server-detected disconnection" down events that are
            # redundant at this point of the node's timeline:
            #  A. the node is already down (e.g. an explicit reboot or
            #     powersave down was just processed, and the resulting
            #     loss of the TCP connection is detected afterwards),
            #  B. a newer connection of the node has already been
            #     registered (the node reconnected before the death of the
            #     old connection was detected): the connection is obsolete.
            # Other events (ups, explicit downs such as powersave) are
            # always fully processed.
            mask_evt_up = evts.booted.astype(bool)
            mask_evt_down = ~mask_evt_up
            mask_already_up = np.isin(evts.mac, list(self._booted_macs))
            mask_disconn = mask_evt_down & (np.char.find(
                    evts.ll_details.astype(str),
                    "server-detected disconnection") >= 0)
            if mask_disconn.any():
                known_conn_serial = np_lookup(
                        evts.mac, self._booted_conn_serial, -1).astype(int)
                mask_obsolete = (
                        known_conn_serial > evts.conn_serial.astype(int))
                mask_ignore = mask_disconn & (
                        ~mask_already_up | mask_obsolete)
                if mask_ignore.any():
                    if mask_ignore.all():
                        continue
                    mask_keep = ~mask_ignore
                    evts = evts[mask_keep]
                    mask_evt_up = mask_evt_up[mask_keep]
                    mask_evt_down = ~mask_evt_up
                    mask_already_up = mask_already_up[mask_keep]
            # remember the latest connection of nodes that are booting
            if mask_evt_up.any():
                up_macs = evts.mac[mask_evt_up]
                up_conn_serial = evts.conn_serial[mask_evt_up].astype(int)
                old = np_lookup(up_macs, self._booted_conn_serial, -1)
                self._booted_conn_serial.update(zip(
                        up_macs,
                        np.maximum(old.astype(int), up_conn_serial)))
            # compute and emit a logline for each event
            evts.logline = "node " + evts.name
            evts.logline[mask_evt_up] += " is booted"
            evts_down = evts[mask_evt_down]
            if evts_down.size > 0:
                evts.logline[mask_evt_down] += " is down"
                mask_details = mask_evt_down & (evts.ll_details != "")
                ll_details = " (" + evts.ll_details[mask_details] + ")"
                evts.logline[mask_details] += ll_details
            self._logs.platform_log("nodes", lines=evts.logline)
            # Update self._boot_info_table timestamp and cause.
            # If a node went down unexpectedly, we have no idea
            # when it started to reboot, so set boot_start_time to now
            # (i.e., the time when we detect it is down).
            # If it was expected, then boot_start_time will be updated
            # again shortly (e.g., in the case of a hard-reboot, when PoE
            # is re-enabled).
            # Boot retries are reset only when a booted node goes down:
            # a down event about a node which was not booted (e.g., the
            # hard-reboot triggered by a boot timeout) must not reset
            # them, otherwise the number of retries would never decrease.
            # (Explicit reboot requests reset them in reboot.py.)
            if evts_down.size > 0:
                now = time()
                mask = np.isin(self._boot_info_table.mac, evts_down.mac)
                self._boot_info_table.boot_start_time[mask] = now
                was_up_macs = evts.mac[mask_evt_down & mask_already_up]
                if was_up_macs.size > 0:
                    mask_reset = np.isin(
                            self._boot_info_table.mac, was_up_macs)
                    retries = self._boot_info_table.retries[mask_reset]
                    self._boot_info_table.remaining_retries[mask_reset] = \
                            retries
                if np.unique(evts_down.cause).size == 1:
                    # same cause for all events (likely), fast path
                    self._boot_info_table.cause[mask] = evts_down.cause[0]
                else:
                    # generic case
                    cause_per_mac = dict(evts_down[["mac", "cause"]])
                    macs = self._boot_info_table.mac[mask]
                    causes = np_lookup(macs, cause_per_mac)
                    self._boot_info_table.cause[mask] = causes
            # For next updates, ignore events not changing current status
            mask_changed = np.bitwise_xor(mask_evt_up, mask_already_up)
            mask_changed = mask_changed.astype(bool)
            if mask_changed.any():
                evts = evts[mask_changed]
                mask_evt_up = mask_evt_up[mask_changed]
                mask_evt_down = ~mask_evt_up
                evts_up = evts[mask_evt_up]
                evts_down = evts[mask_evt_down]
                # update self._booted_macs
                self._booted_macs |= set(evts_up.mac)
                self._booted_macs -= set(evts_down.mac)
                # unblock any related "walt node wait" command,
                # notify the powersave module
                for node_info in evts_up:
                    self._nodes.wait_info.node_bootup_event(node_info)
                    self._nodes.powersave.node_bootup_event(node_info)
        # forget connection serials of nodes that are down
        stale = set(self._booted_conn_serial) - self._booted_macs
        list(map(self._booted_conn_serial.pop, stale))

    def _bg_boot_check(self):
        mask = self._mask_valid_boot_timeout()
        if mask.any():
            now = time()
            boot_info = self._boot_info_table[mask]
            submask = (now >= boot_info.boot_start_time + boot_info.timeout)
            if submask.any():
                indices = np.flatnonzero(mask)[submask]
                self._boot_info_table.remaining_retries[indices] -= 1
                # We will hard reboot this node below, but if hard-reboot fails,
                # boot start time will not be updated. So we artificially set it
                # now to force a delay of NODE_DEFAULT_BOOT_TIMEOUT before the next
                # hard-reboot try, in this failure case.
                self._boot_info_table.boot_start_time[indices] = now
                boot_info = self._boot_info_table[indices]
                where_sql = "d.mac = ANY(%s)"
                failing_nodes = self._devices.get_multiple_device_info(
                                    where_sql, (list(boot_info.mac),))
                name_per_mac = dict(failing_nodes[["mac", "name"]])
                names = np_lookup(boot_info.mac, name_per_mac)
                loglines = names + ": boot timeout reached, trying hard-reboot "
                mask_more_tries = (boot_info.remaining_retries > 0)
                num_retries = boot_info.remaining_retries[mask_more_tries]
                num_retries = num_retries.astype(str).astype("O")
                loglines[mask_more_tries] += "(" + num_retries + " retries left)."
                loglines[~mask_more_tries] += "(last try)."
                self._logs.platform_log("nodes", lines=loglines)
                return failing_nodes
        return []   # no failing nodes

    def node_request(self, nodes, req, cb, cb_kwargs):
        num_nodes = len(nodes)
        results = defaultdict(list)
        if num_nodes == 0:
            cb(results, **cb_kwargs)
            return
        nodes_per_ip = {node.ip: node for node in nodes}
        env = dict(num_nodes=num_nodes, results=results,
                   nodes_per_ip=nodes_per_ip,
                   cb=cb, cb_kwargs=cb_kwargs)
        for node in nodes:
            listener = self._listeners_per_ip.get(node.ip)
            if listener is None:
                self._node_request_cb(env, node, MSG_NOT_BOOTED_YET)
            else:
                listener.request_to_node(req, self._node_request_cb, env)

    def _node_request_cb(self, env, node, result_msg):
        env["results"][result_msg].append(node)
        env["num_nodes"] -= 1
        if env["num_nodes"] == 0:  # done
            cb, cb_kwargs, results = (
                    env["cb"], env["cb_kwargs"], env["results"]
            )
            cb(results, **cb_kwargs)
