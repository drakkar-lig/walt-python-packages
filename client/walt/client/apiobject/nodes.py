from collections import defaultdict

from walt.client.apiobject.base import (
    APICommentedString,
    APIItemClassFactory,
    APIItemInfoCache,
    APIObjectBase,
    APIObjectRegistry,
    APISetOfItemsClassFactory,
)
from walt.client.apiobject.config import APINodeConfig
from walt.client.apiobject.images import (
    APIImageBase,
    get_image_from_name,
    get_image_object_from_fullname,
    update_image_cache,
)
from walt.client.apitools import get_devices_names, silent_server_link
from walt.client.config import conf
from walt.client.exceptions import (
    NodeAlreadyOwnedException,
    NodeHasLogsException,
    NodeNotOwnedException,
    OpAppliesNodeOwnedException,
    NodeCmdFailedException,
    OperationFailedException,
    ParameterNotAnImageException,
)
from walt.client.timeout import timeout_context


class APINodeInfoCache(APIItemInfoCache):
    def __init__(self):
        super().__init__(show_aliases=False)

    def do_refresh(self, server):
        nodes_info = server.get_nodes_info("all-nodes")
        # populate attributes
        self.info_per_id = {}
        self.id_per_name = {}
        self.names_per_id = defaultdict(set)
        for info in nodes_info:
            name = info.pop("name")
            node_id = info["mac"]
            self.id_per_name[name] = node_id
            self.info_per_id[node_id] = info
            self.names_per_id[node_id].add(name)

    def do_remove_item(self, server, item_name):
        node_id = self.id_per_name[item_name]
        node_info = self.info_per_id[node_id]
        is_virtual = node_info["virtual"]
        if is_virtual:
            return server.remove_vnode(item_name)
        else:
            return server.forget(item_name)

    def do_rename_item(self, server, item_name, new_item_name):
        return server.rename(item_name, new_item_name)


__info_cache__ = APINodeInfoCache()


class APINodeCmdResult(APIObjectBase):
    """Result of a command run on a node (see <node>.run())"""

    def __init__(self, node, cmd, exit_status, output):
        super().__init__()
        self._info = dict(
            event="end-of-run",
            node=node,
            cmd=cmd,
            exit_status=exit_status,
            output=output,
        )

    def __get_remote_info__(self):
        return self._info

    @property
    def __dynamic_doc__(self):
        return f"result of command on {self._info['node'].name}"

    def __repr__(self, level=0):
        if level == 1:
            return f"<exit status {self._info['exit_status']}>"
        return super().__repr__(level)


class APINodeCmdOutputFragment(APIObjectBase):
    """Output line of a command run on a node (see <node>.run(stream=True))"""

    def __init__(self, node, fragment):
        super().__init__()
        self._info = dict(event="output-fragment", node=node, fragment=fragment)

    def __get_remote_info__(self):
        return self._info

    @property
    def __dynamic_doc__(self):
        return f"output of command on {self._info['node'].name}"

    def __repr__(self, level=0):
        if level == 1:
            return f"<output {self._info['fragment']!r}>"
        return super().__repr__(level)


class APINodeCmdResults(dict):
    """Results of a command run on a set of nodes, indexed by node name"""

    def names(self):
        return self.keys()


class APINodeBase:
    """Base class of all APINode classes, for use in isinstance()"""

    pass


class APISetOfNodesBase:
    """Base class of all APISetOfNodes classes, for use in isinstance()"""

    pass


class Tools:
    @staticmethod
    def get_comma_nodeset(nodes):
        node_names = set(n.name for n in nodes)
        return ",".join(node_names)

    @staticmethod
    def get_image_name_or_keyword(image):
        if isinstance(image, str):
            if image in ("default", "free"):
                image_name_or_keyword = image
            else:
                image = get_image_from_name(image)
                image_name_or_keyword = image.name
        else:
            if isinstance(image, APIImageBase):
                image_name_or_keyword = image.name
            else:
                raise ParameterNotAnImageException()
        return image_name_or_keyword

    @staticmethod
    def boot_image(nodes, image, cause, force=False, ownership_mode="owned-or-free"):
        image_name_or_keyword = Tools.get_image_name_or_keyword(image)
        for n in nodes:
            n._check_owned_or_force(force, ownership_mode)
        nodeset = Tools.get_comma_nodeset(nodes)
        with silent_server_link() as server:
            if not server.set_image(nodeset, image_name_or_keyword):
                raise OperationFailedException("Changing the image of the nodes failed")
            reboot_status = server.reboot_nodes(nodeset, cause=cause)
        # update node info cache to print the correct image name
        # on this node
        __info_cache__.refresh()
        # update image info cache (the <image>.in_use flag may have changed)
        update_image_cache()
        if reboot_status != "OK":
            raise OperationFailedException(
                "The image of the nodes was changed, but rebooting them failed")

    @staticmethod
    def reboot(nodes, force, hard_only):
        for n in nodes:
            n._check_owned_or_force(force)
        with silent_server_link() as server:
            status = server.reboot_nodes(Tools.get_comma_nodeset(nodes),
                                         hard_only=hard_only)
        if status != "OK":
            raise OperationFailedException("Rebooting the nodes failed")

    @staticmethod
    def run(nodes, cmd, force, stream):
        """Run cmd on the nodes in parallel. If stream is False, return the
           set of results indexed by node name, otherwise a generator of
           events (output fragments of all nodes, and the result of each node
           when its command ends)."""
        import shlex

        if not isinstance(cmd, str):
            cmd = shlex.join(cmd)
        nodes = sorted(nodes, key=lambda n: n.name)
        if len(nodes) > 0:
            for n in nodes:
                n._check_owned_or_force(force)
            Tools.wait(nodes, -1)
            # nodes are booted now, ensure we have up-to-date IPs
            __info_cache__.refresh()
        events = Tools.iter_run_events(nodes, cmd, keep_output=not stream)
        if stream:
            return events
        results = APINodeCmdResults((n.name, None) for n in nodes)  # sorted
        for evt in events:
            if evt.event == "end-of-run":
                results[evt.node.name] = evt
        return APIObjectRegistry(results, "Results of command on nodes")

    @staticmethod
    def iter_run_events(nodes, cmd, keep_output):
        import codecs

        from walt.client.interactive import iter_node_cmd_outputs

        # note: unlike "walt node run", we never use a tty and we do
        # not forward stdin (the command gets an empty input).
        cmds = {n.name: (n.ip, cmd) for n in nodes}
        nodes = {n.name: n for n in nodes}
        decoders = defaultdict(
            lambda: codecs.getincrementaldecoder("utf-8")(errors="replace")
        )
        pending = defaultdict(str)  # last line of output, not complete yet
        outputs = defaultdict(list)
        for evt_type, name, value in iter_node_cmd_outputs(cmds):
            node = nodes[name]
            if evt_type == "output":
                lines = (pending[name] + decoders[name].decode(value)).split("\n")
                pending[name] = lines[-1]
                fragments = [line + "\n" for line in lines[:-1]]
            else:  # "end"
                last = pending.pop(name, "") + decoders[name].decode(b"", final=True)
                fragments = [last] if len(last) > 0 else []
            for fragment in fragments:
                if keep_output:
                    outputs[name].append(fragment)
                yield APINodeCmdOutputFragment(node, fragment)
            if evt_type == "end":
                output = "".join(outputs.pop(name, ())) if keep_output else None
                yield APINodeCmdResult(node, cmd, value, output)

    @staticmethod
    def check_run_results(results, single_node):
        failed = sorted(name for name, res in results.items() if res.exit_status != 0)
        if len(failed) == 0:
            return
        if single_node:
            result = results[failed[0]]
            raise NodeCmdFailedException(
                f"Command failed on node {failed[0]}"
                f" (exit status {result.exit_status})",
                result=result,
            )
        raise NodeCmdFailedException(
            "Command failed on node(s) " + ", ".join(failed), results=results
        )

    @staticmethod
    def iter_and_check_run_events(events, single_node):
        results = {}
        for evt in events:
            yield evt
            if evt.event == "end-of-run":
                results[evt.node.name] = evt
        results = APINodeCmdResults(sorted(results.items()))
        results = APIObjectRegistry(results, "Results of command on nodes")
        Tools.check_run_results(results, single_node)

    @staticmethod
    def run_and_check(nodes, cmd, check, force, stream, single_node):
        res = Tools.run(nodes, cmd, force, stream)
        if not check:
            return res
        if stream:
            return Tools.iter_and_check_run_events(res, single_node)
        Tools.check_run_results(res, single_node)
        return res

    @staticmethod
    def wait(nodes, timeout):
        with silent_server_link() as server:
            with timeout_context(timeout):
                ok = server.wait_for_nodes(Tools.get_comma_nodeset(nodes))
        if not ok:
            raise OperationFailedException("Waiting for the nodes failed")


class APINodeFactory:
    __nodes_per_mac__ = {}

    @staticmethod
    def create(in_node_name):
        node_mac = __info_cache__[in_node_name]["mac"]
        api_node = APINodeFactory.__nodes_per_mac__.get(node_mac)
        if api_node is not None:
            return api_node
        is_virtual = __info_cache__[in_node_name]["virtual"]
        if is_virtual:
            item_label = "virtual node"
        else:
            item_label = "node"
        item_cls = APIItemClassFactory.create(
            __info_cache__, in_node_name, item_label, APINodeBase, APISetOfNodesFactory
        )

        class APINode(item_cls, APINodeBase):
            def __get_remote_info__(self):
                info = super().__get_remote_info__()
                owner = info["image"].split("/")[0]
                if owner == conf.walt.username:
                    owner = APICommentedString(owner, "yourself")
                elif owner == "waltplatform":
                    owner = APICommentedString(owner, "node is free")
                info.update(owner=owner, device_type="node")
                del info["conf"]
                info["image"] = get_image_object_from_fullname(info["image"])
                return info

            def __volatile_attrs__(self):
                return ("booted",)

            def __force_refresh__(self):
                __info_cache__.refresh()

            @property
            def config(self):
                return APINodeConfig(self._get_config, self._set_config)

            def _get_config(self):
                with silent_server_link() as server:
                    dev_configs = server.get_device_config_data(self.name)
                    if dev_configs is None:
                        raise OperationFailedException(
                            "Reading the node configuration failed")
                    settings = dev_configs[0]["settings"]
                    return {k.replace(".", "_"): v for k, v in settings.items()}

            def _set_config(self, setting_name, setting_value):
                setting_name = setting_name.replace("_", ".")
                with silent_server_link() as server:
                    ok = server.set_device_config(
                        self.name, (f"{setting_name}={setting_value}",)
                    )
                if not ok:
                    raise OperationFailedException(
                        "Changing the node configuration failed")

            def _check_owned_or_force(self, force=False, mode="owned-or-free"):
                if mode == "free-or-not-owned" and self.owner == conf.walt.username:
                    raise NodeAlreadyOwnedException()
                if mode == "owned" and self.owner != conf.walt.username:
                    raise OpAppliesNodeOwnedException()
                if (
                    mode in ("owned-or-free", "free-or-not-owned")
                    and not force
                    and self.owner not in (conf.walt.username, "waltplatform")
                ):
                    raise NodeNotOwnedException()

            def reboot(self, force=False, hard_only=False):
                """Reboot this node"""
                Tools.reboot((self,), force, hard_only)

            def wait(self, timeout=-1):
                """Wait until node is booted"""
                Tools.wait((self,), timeout)

            def run(self, cmd, check=True, force=False, stream=False):
                """Run a command on this node

                cmd: the command line (str), or a list of command arguments.
                check: if True, raise NodeCmdFailedException if the exit status is not 0
                  (the result is then available as attribute 'result' of the exception).
                force: allow running the command on a node owned by someone else.
                stream: if True, return a generator of events (see below).

                Like "walt node run", this method waits for the node to be booted.
                Unlike "walt node run", the command never runs in a pseudo-terminal,
                and gets an empty standard input.

                Return a result object with attributes exit_status and output
                (output of the command, with stdout and stderr merged).

                With stream=True, the generator yields an event object for each
                line of output (event='output-fragment', attribute fragment), and
                at the end the result object (event='end-of-run', output=None).
                If check is True, the exception is raised after this last event.
                """
                res = Tools.run_and_check((self,), cmd, check, force, stream, True)
                if stream:
                    return res
                return res[self.name]

            def get_logs(self, realtime=False, history=None, timeout=-1):
                """Iterate over historical or realtime logs"""
                from walt.client.apiobject.logs import get_api_logs_submodule

                api_logs = get_api_logs_submodule()
                return api_logs.get_logs(
                    realtime=realtime, history=history, issuers=self, timeout=timeout
                )

            def _remove_or_forget(self, force=False):
                self._check_owned_or_force(force)
                with silent_server_link() as server:
                    if not force:
                        # note: do not count logs of "*console" streams
                        logs_cnt = server.count_logs(
                            history=(None, None),
                            issuers=set([self.name]),
                            exclude_consoles=True
                        )
                        if logs_cnt > 0:
                            raise NodeHasLogsException()
                # ok, do it
                self.__remove_from_cache__()
                # forget in factory
                del APINodeFactory.__nodes_per_mac__[node_mac]

            if is_virtual:

                def remove(self, force=False):
                    return self._remove_or_forget(force)

            else:

                def forget(self, force=False):
                    return self._remove_or_forget(force)

            def rename(self, new_name, force=False):
                self._check_owned_or_force(force)
                return self.__rename_in_cache__(new_name)

            def boot(self, image, force=False):
                """Boot the specified WalT image"""
                Tools.boot_image((self,), image, "image change", force=force)

            def release(self):
                """Release ownership of this node"""
                Tools.boot_image((self,), "free", "release",
                                 ownership_mode="owned")

            def acquire(self, force=False):
                """Get ownership of this node"""
                Tools.boot_image((self,), "default", "acquire",
                                 ownership_mode="free-or-not-owned",
                                 force=force)

        api_node = APINode()
        APINodeFactory.__nodes_per_mac__[node_mac] = api_node
        __info_cache__.register_obj(api_node)
        return api_node


class APISetOfNodesFactory:
    @classmethod
    def create(item_set_factory, in_names):
        item_set_cls = APISetOfItemsClassFactory.create(
            __info_cache__,
            in_names,
            "node",
            APINodeBase,
            APINodeFactory,
            APISetOfNodesBase,
            item_set_factory,
        )

        class APISetOfNodes(item_set_cls, APISetOfNodesBase):
            """Set of WalT nodes"""

            def _get_walt_nodeset(self):
                node_names = set(n.name for n in self)
                return ",".join(node_names)

            def reboot(self, force=False, hard_only=False):
                """Reboot all nodes of this set"""
                Tools.reboot(self, force, hard_only)

            def wait(self, timeout=-1):
                """Wait until all nodes of this set are booted"""
                Tools.wait(self, timeout)

            def run(self, cmd, check=True, force=False, stream=False):
                """Run a command on all nodes of this set

                cmd: the command line (str), or a list of command arguments.
                check: if True, raise NodeCmdFailedException if the exit status is not 0
                  on one or more nodes (the set of results is then available as
                  attribute 'results' of the exception).
                force: allow running the command on a node owned by someone else.
                stream: if True, return a generator of events (see <node>.run()).

                Like "walt node run", this method waits for the nodes to be booted.
                Unlike "walt node run", the command never runs in a pseudo-terminal,
                and gets an empty standard input.

                The command runs on all nodes in parallel. Return the set of
                results, indexed by node name (see <node>.run()).

                With stream=True, the events of all nodes are mixed (each event
                has a 'node' attribute), and the result object of a node is yielded
                when its command ends. If check is True, the exception is raised
                after the last of these result objects.
                """
                return Tools.run_and_check(self, cmd, check, force, stream, False)

            def get_logs(self, realtime=False, history=None, timeout=-1):
                """Iterate over historical or realtime logs"""
                from walt.client.apiobject.logs import get_api_logs_submodule

                api_logs = get_api_logs_submodule()
                return api_logs.get_logs(
                    realtime=realtime, history=history, issuers=self, timeout=timeout
                )

            def boot(self, image, force=False):
                """Boot the specified image on all nodes of this set"""
                Tools.boot_image(self, image, "image change", force=force)

            def release(self):
                """Release ownership of all nodes in this set"""
                Tools.boot_image(self, "free", "release", ownership_mode="owned")

            def acquire(self, force=False):
                """Get ownership of all nodes in this set"""
                Tools.boot_image(self, "default", "acquire",
                                 ownership_mode="free-or-not-owned",
                                 force=force)

        return APISetOfNodes()


class APINodesSubModule(APIObjectBase):
    """API submodule for WALT nodes"""

    def get_nodes(self, node_set="all-nodes"):
        """Return nodes of the platform"""
        with silent_server_link() as server:
            names = get_devices_names(server, node_set, allowed_device_set="all-nodes")
            if names is None:
                raise OperationFailedException("Invalid set of nodes specified")
        return APISetOfNodesFactory.create(names)

    def create_vnode(self, node_name):
        """Create a virtual node"""
        with silent_server_link() as server:
            if not server.create_vnode(node_name):
                raise OperationFailedException("Creating the virtual node failed")
        __info_cache__.refresh()  # detect the new node
        return APINodeFactory.create(node_name)


def get_api_nodes_submodule():
    return APINodesSubModule()
