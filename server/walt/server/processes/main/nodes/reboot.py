import numpy as np

from time import time

from walt.common.formatting import format_sentence_about_nodes
from walt.server.processes.main.nodes.netservice import MSG_NOT_BOOTED_YET
from walt.server.tools import np_lookup
from walt.server.workflow import Workflow

POE_REBOOT_DELAY = 2  # seconds

# The reboot workflow tries several reboot methods, one step after the other.
# The env variable "remaining_nodes" (a recarray) holds the nodes which are not
# handled yet: it initially contains all nodes, and each step removes the ones
# it could handle. The nodes a step could not handle remain there for the next
# steps, and the reason is recorded by node name in "softreboot_errors" or
# "hardreboot_errors". These errors are only for reporting: the nodes still in
# "remaining_nodes" at the end are the ones which could not be rebooted.


def exclude_nodes(nodes, excluded_macs):
    return nodes[~np.isin(nodes.mac, list(excluded_macs))]


def reboot_nodes(task_callback, **env):
    wf = Workflow([wf_reboot_nodes,
                   wf_return_task_result],
                  task_callback=task_callback,
                  **env)
    wf.run()


def wf_reboot_nodes(wf, requester, server, nodes, hard_only,
                        reboot_cause, reset_boot_retries=True,
                        **env):
    # init remaining_nodes and provide shortcuts to server objects
    wf.update_env(
        remaining_nodes=nodes,
        nodes_manager=server.nodes,
        blocking=server.blocking,
        ev_loop=server.ev_loop,
        db=server.db,
    )
    # reset boot retries if requested or not specified
    if reset_boot_retries:
        server.nodes.status_manager.reset_boot_retries(nodes)
    # notify the powersave module we are working on these nodes
    server.nodes.powersave.handle_event("reboot", nodes)
    # prepare work
    wf.insert_steps([
            wf_soft_reboot_nodes,
            wf_hard_reboot_virtual_nodes,
            wf_hard_reboot_nodes,
            wf_defer_reboots,
            wf_reply_requester,
    ])
    # start process
    wf.next()


def wf_return_task_result(wf, task_callback, reboot_result, **env):
    task_callback(reboot_result)
    wf.next()


def wf_hard_reboot_virtual_nodes(wf, nodes_manager, remaining_nodes, reboot_cause,
                                 **env):
    # check for virtual vs physical nodes
    # and hard reboot vnodes by killing their VM
    mask_virtual = remaining_nodes.virtual.astype(bool)
    vnodes = remaining_nodes[mask_virtual]
    for node in vnodes:
        # restart VM
        nodes_manager.vnode_hard_reboot(node.mac)
        nodes_manager.change_nodes_bootup_status(
                nodes=[node], booted=False,
                cause=reboot_cause, method="vnode hard-reboot")
    wf.update_env(remaining_nodes=remaining_nodes[~mask_virtual],
                  vmrebooted=tuple(vnodes.name))
    wf.next()


def wf_soft_reboot_nodes(wf, db, nodes_manager, hard_only, remaining_nodes,
                         reboot_cause, **env):
    if hard_only or len(remaining_nodes) == 0:
        wf.update_env(softrebooted=[], softreboot_errors={})
        wf.next()
    else:
        # do not try a softreboot for nodes with PoE off
        off_macs = db.get_poe_off_macs()
        nodes_manager.netservices.node_request(
            exclude_nodes(remaining_nodes, off_macs),
            "REBOOT",
            wf_softreboot_callback,
            dict(remaining_nodes=remaining_nodes, wf=wf,
                 nodes_manager=nodes_manager, reboot_cause=reboot_cause),
        )


def wf_softreboot_callback(results, wf, remaining_nodes, nodes_manager, reboot_cause):
    softrebooted = []
    softreboot_errors = {}
    for result_msg, nodes in results.items():
        if result_msg == "OK":
            softrebooted = [node.name for node in nodes]
            remaining_nodes = exclude_nodes(
                    remaining_nodes, (node.mac for node in nodes))
            nodes_manager.change_nodes_bootup_status(
                nodes=nodes, booted=False, cause=reboot_cause, method="soft-reboot")
            nodes_manager.record_nodes_boot_start(nodes)
        else:
            for node in nodes:
                softreboot_errors[node.name] = result_msg.lower()
    wf.update_env(remaining_nodes=remaining_nodes,
                  softrebooted=softrebooted, softreboot_errors=softreboot_errors)
    wf.next()


def wf_hard_reboot_nodes(wf, requester, remaining_nodes, **env):
    if len(remaining_nodes) > 0:
        if requester is not None and requester.has_hook("client_hard_reboot"):
            hard_reboot_method_name = requester.get_hard_reboot_method_name()
            hard_reboot_steps = [wf_client_hard_reboot]
        else:
            hard_reboot_method_name = "PoE-reboot"
            hard_reboot_steps = [wf_filter_poe_rebootable, wf_poe_reboot]
        wf.insert_steps(hard_reboot_steps)
        wf.update_env(hard_reboot_method_name=hard_reboot_method_name)
    else:
        wf.update_env(
            hardrebooted=[], hardreboot_errors={}, hard_reboot_method_name="none"
        )
    wf.next()


def wf_client_hard_reboot(wf, requester, remaining_nodes, nodes_manager, reboot_cause,
                          hard_reboot_method_name, **env):
    mac_to_name = dict(zip(remaining_nodes.mac, remaining_nodes.name))
    mac_hardrebooted, mac_hardreboot_errors = requester.hard_reboot_nodes(
            tuple(remaining_nodes.mac))
    mask_rebooted = np.isin(remaining_nodes.mac, list(mac_hardrebooted))
    hardrebooted = remaining_nodes[mask_rebooted]
    if len(hardrebooted) > 0:
        nodes_manager.change_nodes_bootup_status(
            nodes=hardrebooted, booted=False,
            cause=reboot_cause, method=hard_reboot_method_name)
        nodes_manager.record_nodes_boot_start(hardrebooted)
    wf.update_env(
        remaining_nodes=remaining_nodes[~mask_rebooted],
        hardrebooted=tuple(hardrebooted.name),
        hardreboot_errors={
            mac_to_name[mac]: error for mac, error in mac_hardreboot_errors.items()
        },
    )
    wf.next()


def wf_filter_poe_rebootable(wf, server, remaining_nodes, **env):
    poe_nodes, _, errors = server.poe.filter_poe_rebootable(remaining_nodes)
    wf.update_env(poe_nodes=poe_nodes,
                  hardreboot_errors=errors)
    wf.next()


def wf_poe_reboot(wf, db, poe_nodes, **env):
    if len(poe_nodes) == 0:
        # nothing to do here
        wf.update_env(hardrebooted=[])
        wf.next()
        return
    off_macs = db.get_poe_off_macs()
    already_off_mask = np.isin(poe_nodes.mac, list(off_macs))
    already_off = poe_nodes[already_off_mask]
    not_already_off = poe_nodes[~already_off_mask]
    powered_off = poe_nodes[:0]  # empty set for now
    wf.update_env(
        not_already_off=not_already_off,
        already_off=already_off,
        powered_off=powered_off
    )
    if len(not_already_off) > 0:
        wf.insert_steps(
            [
                wf_poe_poweroff,
                wf_poe_after_poweroff,
                wf_poe_poweron,
                wf_poe_after_poweron,
            ]
        )
    else:
        wf.insert_steps([wf_poe_poweron, wf_poe_after_poweron])
    wf.next()


def wf_poe_poweroff(wf, not_already_off, server, **env):
    wf.insert_steps([server.poe.wf_nodes_set_poe])
    wf.update_env(nodes=not_already_off,
                  poe_status=False,  # off
                  reason="hard-reboot")
    wf.next()


def wf_poe_after_poweroff(wf, ev_loop, nodes_manager, hardreboot_errors,
                          nodes_ok, poe_errors, reboot_cause, **env):
    hardreboot_errors.update(**poe_errors)
    wf.update_env(powered_off=nodes_ok)
    if len(nodes_ok) > 0:
        nodes_manager.change_nodes_bootup_status(
            nodes=nodes_ok, booted=False,
            cause=reboot_cause, method="PoE hard-reboot")
        timeout_at = time() + POE_REBOOT_DELAY
        ev_loop.plan_event(ts=timeout_at, callback=wf.next)
    else:
        wf.next()


def wf_poe_poweron(wf, ev_loop, server, already_off, powered_off,
                   hardreboot_errors, **env):
    all_off = np.concatenate((already_off, powered_off)).view(np.recarray)
    if len(all_off) > 0:
        wf.insert_steps([server.poe.wf_nodes_set_poe])
        wf.update_env(nodes=all_off,
                      poe_status=True,  # on
                      reason=None)
        wf.next()
    else:
        wf.update_env(nodes_ok=all_off, poe_errors={})
        wf.next()


def wf_poe_after_poweron(wf, nodes_manager, remaining_nodes,
                         hardreboot_errors, nodes_ok, poe_errors, **env):
    if len(nodes_ok) > 0:
        nodes_manager.record_nodes_boot_start(nodes_ok)
    hardreboot_errors.update(**poe_errors)
    wf.update_env(remaining_nodes=exclude_nodes(remaining_nodes, nodes_ok.mac),
                  hardrebooted=tuple(nodes_ok.name))
    wf.next()


def wf_defer_reboots(wf, nodes_manager, remaining_nodes, softreboot_errors,
                     reboot_cause, **env):
    # the remaining nodes could not be rebooted: if some of them are still
    # booting, reboot them when their bootup completes
    soft_errors = np_lookup(remaining_nodes.name, softreboot_errors)
    mask_booting = (soft_errors == MSG_NOT_BOOTED_YET.lower())
    deferred = remaining_nodes[mask_booting]
    if len(deferred) > 0:
        nodes_manager.netservices.defer_reboot(deferred, reboot_cause)
    wf.update_env(remaining_nodes=remaining_nodes[~mask_booting],
                  deferred=tuple(deferred.name))
    wf.next()


def wf_reply_requester(
    wf,
    requester,
    nodes_manager,
    remaining_nodes,
    deferred,
    vmrebooted,
    softrebooted,
    hardrebooted,
    softreboot_errors,
    hardreboot_errors,
    hard_reboot_method_name,
    **env
):
    rebooted = tuple(vmrebooted) + tuple(softrebooted) + tuple(hardrebooted)
    if len(rebooted) > 0:
        logline = format_sentence_about_nodes("%s: rebooted OK.", rebooted)
        if requester is None:
            nodes_manager.logs.platform_log("nodes", line=logline)
        else:
            requester.stdout.write(f"{logline}\n")
    if len(deferred) > 0:
        logline = format_sentence_about_nodes(
            "%s: still booting, will reboot when bootup completes.", deferred)
        if requester is None:
            nodes_manager.logs.platform_log("nodes", line=logline)
        else:
            requester.stdout.write(f"{logline}\n")
    if len(remaining_nodes) == 0:
        # all requested nodes were handled.
        # in this case we can be brief and not detail how each node was rebooted.
        wf.update_env(reboot_result="OK")
    else:
        # not all went well: explain the errors, grouping the nodes
        # having the same errors in a single sentence
        names = remaining_nodes.name
        hard_errors = np_lookup(names, hardreboot_errors)
        hard_explain = f"{hard_reboot_method_name} (" + hard_errors + ")"
        explain = "failed " + hard_explain
        # nodes for which soft reboot was tried too
        soft_errors = np_lookup(names, softreboot_errors)
        mask_soft = (soft_errors != None)
        explain[mask_soft] = ("failed soft-reboot (" + soft_errors[mask_soft]
                              + ") and " + hard_explain[mask_soft])
        # group the nodes (keeping their order in each group)
        uniq_explain, group_idx = np.unique(explain, return_inverse=True)
        order = np.argsort(group_idx, kind="stable")
        group_sizes = np.bincount(group_idx)
        groups = np.split(names[order], np.cumsum(group_sizes)[:-1])
        # (platform_log() expects a numpy array of lines)
        loglines = np.array(list(map(format_sentence_about_nodes,
                                     "%s: " + uniq_explain, groups)),
                            dtype=object)
        if requester is None:
            nodes_manager.logs.platform_log("nodes", lines=loglines,
                                            error=True)
        else:
            requester.stderr.write("\n".join(loglines) + "\n")
        # unblock client
        wf.update_env(reboot_result="FAILED")
    wf.next()
