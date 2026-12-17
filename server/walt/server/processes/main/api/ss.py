from walt.common.api import api, api_expose_method
from walt.server.processes.main.apisession import APISession

# Server -> Server API (thus the name SSAPI)
# Provides remote calls performed from one server executable
# to another one.
# For instance walt-dhcp-event sends requests to walt-server-daemon
# when a new DHCP address is assigned.
# Note that since both executables belong to the server code,
# API versioning is not relevant here. But for clarity we use
# the same decorators as for the other APIs.


@api
class SSAPI(APISession):
    @api_expose_method
    def register_device(self, context, *args, **kwargs):
        return context.server.add_or_update_device(context.task, *args, **kwargs)

    @api_expose_method
    def register_fake_device(self, context, *args, **kwargs):
        return context.server.register_fake_device(
                context.requester, *args, **kwargs)

    @api_expose_method
    def web_api_v1_nodes(self, context, *args):
        return context.nodes.web_api_list_nodes("v1", *args)

    @api_expose_method
    def web_api_v1_images(self, context, *args):
        return context.images.web_api_list_images("v1", *args)

    @api_expose_method
    def get_web_links_info(self, context):
        return context.server.expose.get_web_links_info()

    @api_expose_method
    def get_vpn_auth_keys(self, context):
        return context.server.db.get_vpn_auth_keys()

    @api_expose_method
    def revoke_vpn_auth_key(self, context, cert_id):
        return context.server.vpn.revoke_vpn_auth_key(cert_id)

    @api_expose_method
    def get_exports_info(self, context):
        return context.server.exports.get_exports_info()

    @api_expose_method
    def plan_update_exports(self, context, next_time):
        return context.server.exports.plan_update(next_time)

    @api_expose_method
    def image_build_run_on_node_prepare(self, context, session_id, rootfs):
        session = self.get_session_object(session_id)
        session.image_build_run_on_node_start_workflow(
                context.requester, context.task, rootfs)

    @api_expose_method
    def image_build_run_on_node_run_cmd(self, context, session_id):
        session = self.get_session_object(session_id)
        session.image_build_run_on_node_resume_workflow(
                context.requester, context.task)

    @api_expose_method
    def image_build_run_on_node_cleanup(self, context, session_id):
        session = self.get_session_object(session_id)
        # The caller must wait for the end of this procedure: podman will
        # continue the build (and umount this container) when it returns,
        # so our own mount of the container must be removed before.
        session.image_build_run_on_node_resume_workflow(
                None, context.task)

    @api_expose_method
    def image_build_save_pid_file(self, context, session_id, pid_file):
        session = self.get_session_object(session_id)
        session.save_pid_file(pid_file)
