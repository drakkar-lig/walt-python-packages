import sys

from walt.server.workflow import Workflow

currently_registering_macs = set()


def decapitalize(msg):
    return msg[0].lower() + msg[1:]


def is_currently_registering_mac(mac):
    return mac in currently_registering_macs


def wf_handle_registration_request(wf,
    db, logs, exports, mac, images, model, dhcpd, named,
    image_fullname=None, **env
):
    if mac in currently_registering_macs:
        # we already started a registration procedure for this mac,
        # ignore this one
        wf.interrupt()
        return
    currently_registering_macs.add(mac)
    if image_fullname is None:
        image_fullname = images.get_free_image_fullname(model)
        default_image_fullname = images.get_default_image_fullname(model)
        wf.update_env(image_fullname = image_fullname,
                      default_image_fullname = default_image_fullname)
    wf_steps = []
    # if image is not available locally yet
    if image_fullname not in images:
        if default_image_fullname not in images:
            # we have to pull an image, that will be long,
            # let's inform the user (by logs)
            db_info = db.select_unique("devices", mac=mac)
            logs.platform_log("devices",
                line=f"Device {db_info.name} is a walt node of type '{model}'.")
            logs.platform_log("devices",
                line=(
                    f"Trying to download a default image for '{model}' nodes:"
                    f" {default_image_fullname}..."
                ))
            wf_steps += [wf_pull_image, wf_after_pull_image]
        wf_steps += [wf_retag_default_image]
    wf_steps += [wf_update_device_in_db, wf_update_status_manager,
                 exports.wf_update, dhcpd.wf_update, named.wf_update,
                 wf_done_registering_mac]
    wf.insert_steps(wf_steps)
    wf.next()


def wf_pull_image(wf, blocking, default_image_fullname, **env):
    blocking.pull_image(None, default_image_fullname, wf.next)


def wf_after_pull_image(wf, pull_result, default_image_fullname,
                        mac, model, logs, **env):
    if pull_result[0]:
        # ok
        logs.platform_log("devices",
            line=(f"Image {default_image_fullname} "
                  "was downloaded successfully."))
        wf.next()
    else:
        failure = pull_result[1]
        # not being able to download default images for nodes
        # is a rather important issue
        logs.platform_log("devices", line=decapitalize(failure), error=True)
        logs.platform_log("devices",
            line=(
                f"New {model} nodes will be seen as devices of type 'unknown' until"
                " this is solved."
            ), error=True)
        currently_registering_macs.discard(mac)
        wf.interrupt()


def wf_retag_default_image(wf, images, registry,
                           default_image_fullname, image_fullname, **env):
    registry.tag(default_image_fullname, image_fullname)
    images.register_image(image_fullname)
    wf.next()


def wf_update_device_in_db(wf, db, devices, logs, mac, model,
                           image_fullname, **env):
    # the device may have been forgotten in the meantime (e.g., while
    # its default image was downloaded): do not turn it into a node again,
    # skip the registration steps (but not the next steps of a parent
    # workflow, if any)
    if db.select_unique("devices", mac=mac) is None:
        logs.platform_log("devices",
            line=f"Registration of {mac} cancelled: device was forgotten.")
        wf.skip_to(wf_done_registering_mac)
        wf.next()
        return
    # turn the device into a node
    devices.add_or_update(mac=mac, type="node",
                          model=model, image=image_fullname)
    wf.next()

def wf_update_status_manager(wf, status_manager, mac, **env):
    status_manager.register_node(mac)
    wf.next()

def wf_done_registering_mac(wf, mac, **env):
    currently_registering_macs.discard(mac)
    wf.next()
