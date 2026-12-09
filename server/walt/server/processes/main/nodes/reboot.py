import numpy as np

from time import time

from walt.common.formatting import format_sentence_about_nodes
from walt.server.processes.main.nodes.netservice import MSG_NOT_BOOTED_YET
from walt.server.workflow import Workflow

POE_REBOOT_DELAY = 2  # seconds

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
        remaining_nodes=list(nodes),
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
    vmrebooted = []
    for node in remaining_nodes.copy():
        if node.virtual:
            # restart VM
            nodes_manager.vnode_hard_reboot(node.mac)
            nodes_manager.change_nodes_bootup_status(
                    nodes=[node], booted=False,
                    cause=reboot_cause, method="vnode hard-reboot")
            # move node to 'vmrebooted' category
            remaining_nodes.remove(node)
            vmrebooted.append(node.name)
    wf.update_env(vmrebooted=vmrebooted)
    wf.next()


def wf_soft_reboot_nodes(wf, db, nodes_manager, hard_only, remaining_nodes,
                         reboot_cause, **env):
    if hard_only or len(remaining_nodes) == 0:
        wf.update_env(softrebooted=[], softreboot_errors={})
        wf.next()
    else:
        # do not try a softreboot for nodes with PoE off
        off_macs = db.get_poe_off_macs()
        softrebootable_nodes = list(n for n in remaining_nodes if n.mac not in off_macs)
        nodes_manager.netservices.node_request(
            softrebootable_nodes,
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
            for node in nodes:
                remaining_nodes.remove(node)
                softrebooted.append(node.name)
            nodes_manager.change_nodes_bootup_status(
                nodes=nodes, booted=False, cause=reboot_cause, method="soft-reboot")
            nodes_manager.record_nodes_boot_start(nodes)
        else:
            for node in nodes:
                softreboot_errors[node.name] = result_msg.lower()
    wf.update_env(softrebooted=softrebooted, softreboot_errors=softreboot_errors)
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
    mac_to_name = {node.mac: node.name for node in remaining_nodes}
    mac_to_node = {node.mac: node for node in remaining_nodes}
    node_macs = tuple(mac_to_name.keys())
    mac_hardrebooted, mac_hardreboot_errors = requester.hard_reboot_nodes(node_macs)
    hardrebooted = [mac_to_node[mac] for mac in mac_hardrebooted]
    if len(hardrebooted) > 0:
        nodes_manager.change_nodes_bootup_status(
            nodes=hardrebooted, booted=False,
            cause=reboot_cause, method=hard_reboot_method_name)
        nodes_manager.record_nodes_boot_start(hardrebooted)
    wf.update_env(
        hardrebooted=[mac_to_name[mac] for mac in mac_hardrebooted],
        hardreboot_errors={
            mac_to_name[mac]: error for mac, error in mac_hardreboot_errors.items()
        },
    )
    wf.next()


def wf_filter_poe_rebootable(wf, server, remaining_nodes, **env):
    nodes_ok, _, errors = server.poe.filter_poe_rebootable(remaining_nodes)
    wf.update_env(remaining_nodes=nodes_ok,
                  hardreboot_errors=errors)
    wf.next()


def wf_poe_reboot(
    wf, db, blocking, remaining_nodes, hardreboot_errors, **env
):
    if len(remaining_nodes) == 0:
        # nothing to do here
        wf.update_env(hardrebooted=[])
        wf.next()
        return
    off_macs = db.get_poe_off_macs()
    already_off_mask = np.isin(remaining_nodes.mac, list(off_macs))
    already_off = remaining_nodes[already_off_mask]
    not_already_off = remaining_nodes[~already_off_mask]
    powered_off = remaining_nodes[:0]  # empty set for now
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
        wf.update_env(nodes_ok=[], poe_errors={})
        wf.next()


def wf_poe_after_poweron(wf, nodes_manager,
                         hardreboot_errors, nodes_ok, poe_errors, **env):
    if len(nodes_ok) > 0:
        nodes_manager.record_nodes_boot_start(nodes_ok)
    hardreboot_errors.update(**poe_errors)
    wf.update_env(hardrebooted=[n.name for n in nodes_ok])
    wf.next()


def wf_defer_reboots(wf, nodes, nodes_manager, softreboot_errors,
                     hardreboot_errors, reboot_cause, **env):
    # nodes which are still booting, and could not be hard-rebooted:
    # reboot them when their bootup completes
    deferred = nodes[:0]  # empty for now
    if len(hardreboot_errors) > 0:
        soft_errors = np.vectorize(softreboot_errors.get, otypes="O")(
                nodes.name, None)
        mask = (soft_errors == MSG_NOT_BOOTED_YET.lower())
        mask &= np.isin(nodes.name, list(hardreboot_errors))
        if mask.any():
            deferred = nodes[mask]
            nodes_manager.netservices.defer_reboot(deferred, reboot_cause)
            list(map(hardreboot_errors.pop, deferred.name))
    wf.update_env(deferred=tuple(deferred.name))
    wf.next()


def wf_reply_requester(
    wf,
    requester,
    nodes_manager,
    hard_only,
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
    if len(hardreboot_errors) == 0:
        # hard reboot is the last step, and it was applied to all nodes still not
        # rebooted at this time => having no hard reboot error means we could
        # eventually reboot all requested nodes.
        # in this case we can be brief and not detail how each node was rebooted.
        wf.update_env(reboot_result="OK")
    else:
        # not all went well: explain the errors, grouping the nodes
        # having the same errors in a single sentence
        names = np.array(list(hardreboot_errors), dtype=object)
        hard_errors = np.array(list(hardreboot_errors.values()), dtype=object)
        hard_explain = f"{hard_reboot_method_name} (" + hard_errors + ")"
        explain = "failed " + hard_explain
        # nodes for which soft reboot was tried too
        soft_errors = np.vectorize(softreboot_errors.get, otypes="O")(
                names, None)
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
