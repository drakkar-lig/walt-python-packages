import time

from includes.common import (
    TEST_IMAGE_URL,
    define_test,
    expect_exception,
    get_first_items,
    skip_test,
    test_create_vnode,
    test_suite_image,
    test_suite_node,
)
from walt.client import api
from walt.client.exceptions import NodeCmdFailedException, OperationFailedException


def get_existing_vnode():
    nodes = api.nodes.get_nodes()
    node_name = test_suite_node()
    if node_name not in nodes:
        skip_test("requires a vnode but create_vnode test did not create it")
    return nodes[node_name]


@define_test("api.nodes.create_vnode()")
def test_api_nodes_create_vnode():
    test_create_vnode()


@define_test("api.nodes.create_vnode() failure")
def test_api_nodes_create_vnode_failure():
    with expect_exception(OperationFailedException):
        api.nodes.create_vnode("invalid name")
    assert "invalid name" not in api.nodes.get_nodes()


@define_test("api.nodes.get_nodes() failure")
def test_api_nodes_get_nodes_failure():
    with expect_exception(OperationFailedException):
        api.nodes.get_nodes("__missing__node")


@define_test("repr(api.nodes.get_nodes())")
def test_repr_get_nodes():
    # this obviously varies depending on existing nodes,
    # this test just verifies it runs without error
    print(repr(api.nodes.get_nodes()))


@define_test("api node_set.filter()")
def test_api_node_set_filter():
    nodes = api.nodes.get_nodes()
    first_node = get_first_items(nodes, 1, "walt node")
    set_of_1_node = nodes.filter(name=first_node.name, model=first_node.model)
    if len(set_of_1_node) != 1:
        raise Exception("Unexpected size for resulting node set (should be 1)")


@define_test("api node_set.get()")
def test_api_node_set_get():
    nodes = api.nodes.get_nodes()
    first_node, second_node = get_first_items(nodes, 2, "walt node")
    if nodes.get(first_node.name) != first_node:
        raise Exception("node_set.get() does not return the expected node")
    if nodes.get(first_node.name, second_node) != first_node:
        raise Exception("node_set.get() does not return the expected node")
    if nodes.get("__missing__node", second_node) != second_node:
        raise Exception("node_set.get() does not return the default value")
    if nodes.get("__missing__node") is not None:
        raise Exception("node_set.get() does not return expected None value")


@define_test("api node_set.items()")
def test_api_node_set_items():
    nodes = api.nodes.get_nodes()
    assert all(item_name == item.name for item_name, item in nodes.items())


@define_test("api node_set.keys()")
def test_api_node_set_keys():
    nodes = api.nodes.get_nodes()
    assert set(nodes.keys()) == set(k for k, v in nodes.items())


@define_test("api node_set.values()")
def test_api_node_set_values():
    nodes = api.nodes.get_nodes()
    assert set(v.name for v in nodes.values()) == set(nodes.keys())


@define_test("api node[.name] in node_set")
def test_api_node_in_node_set():
    nodes = api.nodes.get_nodes()
    first_node = get_first_items(nodes, 1, "walt node")
    assert first_node in nodes
    assert first_node.name in nodes
    assert "__missing__node" not in nodes


@define_test("api node | node -> node_set")
def test_api_node_binary_or():
    nodes = api.nodes.get_nodes()
    first_node, second_node, third_node = get_first_items(nodes, 3, "walt node")
    assert first_node in (first_node | second_node | third_node)
    assert first_node not in (second_node | third_node)


@define_test("api node_set[name]")
def test_api_node_set_brackets():
    nodes = api.nodes.get_nodes()
    first_node = get_first_items(nodes, 1, "walt node")
    assert first_node == nodes[first_node.name]


@define_test("api node_set.<shortcut>")
def test_api_node_set_shortcut():
    nodes = api.nodes.get_nodes()
    shortcut_names = tuple(nodes.__shortcut_names__())
    assert len(shortcut_names) == len(nodes)
    assert all(nodes[k] == getattr(nodes, shortcut) for k, shortcut in shortcut_names)


@define_test("api repr(node)")
def test_api_repr_node():
    nodes = api.nodes.get_nodes()
    first_node = get_first_items(nodes, 1, "walt node")
    assert first_node.mac in repr(first_node)


@define_test("api node.boot(<image>)")
def test_api_node_boot():
    node = get_existing_vnode()
    image_name = f"{test_suite_image()}-node-boot"
    image = api.images.clone(TEST_IMAGE_URL, force=True, image_name=image_name)
    if image is None or image.name != image_name:
        skip_test("requires an image but cloning fails")
    from walt.client.config import conf

    node.boot("default")  # check boot('default')
    assert node.owner == conf.walt.username
    node.boot(image.name)  # check boot(<image-name>)
    assert node.owner == conf.walt.username


@define_test("api node.get_logs()")
def test_api_node_get_logs():
    node = get_existing_vnode()
    # more testing will be done in api-logs.py
    for logline in node.get_logs(history="full"):
        break


@define_test("api node.reboot()")
def test_api_node_reboot():
    node = get_existing_vnode()
    node.reboot(force=True)
    node.reboot(force=True, hard_only=True)


@define_test("api node.wait()")
def test_api_node_wait():
    node = get_existing_vnode()
    node.wait(timeout=90)


@define_test("api node.release()")
def test_api_node_release():
    node = get_existing_vnode()
    node.release()
    assert node.owner == "waltplatform"


@define_test("api node.acquire()")
def test_api_node_acquire():
    node = get_existing_vnode()
    node.acquire()
    from walt.client.config import conf

    assert node.owner == conf.walt.username


@define_test("api node_set.release()")
def test_api_node_set_release():
    node = get_existing_vnode()
    nodes = api.nodes.get_nodes(node.name)
    nodes.release()
    assert node.owner == "waltplatform"


@define_test("api node_set.acquire()")
def test_api_node_set_acquire():
    node = get_existing_vnode()
    nodes = api.nodes.get_nodes(node.name)
    nodes.acquire()
    from walt.client.config import conf

    assert node.owner == conf.walt.username


@define_test("api node.run()")
def test_api_node_run():
    node = get_existing_vnode()
    # string command: interpreted by the shell of the node;
    # stdout and stderr are merged
    res = node.run("echo out; echo err >&2")
    assert res.exit_status == 0
    assert res.output == "out\nerr\n"
    # list of arguments: each argument is properly quoted
    res = node.run(["echo", "a  b", "it's", "$HOME"])
    assert res.exit_status == 0
    assert res.output == "a  b it's $HOME\n"


@define_test("api node.run() failure")
def test_api_node_run_failure():
    node = get_existing_vnode()
    # check=True (default): an exception is raised
    with expect_exception(NodeCmdFailedException) as exc_info:
        node.run("echo failing; exit 3")
    assert exc_info.exc.result.exit_status == 3
    assert exc_info.exc.result.output == "failing\n"
    # check=False: the exit status is returned
    res = node.run("echo failing; exit 3", check=False)
    assert res.exit_status == 3
    assert res.output == "failing\n"


@define_test("api node.run() without tty and stdin")
def test_api_node_run_no_tty_no_stdin():
    node = get_existing_vnode()
    # the command should not run on a tty, and its stdin should be empty
    # (otherwise "cat" would wait for input)
    res = node.run("tty; cat; echo done", check=False)
    assert res.output == "not a tty\ndone\n"


@define_test("api node_set.run()")
def test_api_node_set_run():
    node = get_existing_vnode()
    nodes = api.nodes.get_nodes(node.name)
    results = nodes.run("hostname")
    assert tuple(results.keys()) == (node.name,)
    assert results[node.name].exit_status == 0
    assert results[node.name].output.strip() == node.name
    assert "<exit status 0>" in repr(results)
    # empty set
    assert len(nodes.filter(name="__missing__node").run("true")) == 0


@define_test("api node_set.run() failure")
def test_api_node_set_run_failure():
    node = get_existing_vnode()
    nodes = api.nodes.get_nodes(node.name)
    with expect_exception(NodeCmdFailedException) as exc_info:
        nodes.run("exit 2")
    assert exc_info.exc.results[node.name].exit_status == 2
    results = nodes.run("exit 2", check=False)
    assert results[node.name].exit_status == 2


@define_test("api node.run(stream=True)")
def test_api_node_run_stream():
    node = get_existing_vnode()
    events = []
    for evt in node.run("echo first; sleep 2; echo second; printf last", stream=True):
        events.append((time.time(), evt))
    # one event per line (the last one may not end with a newline),
    # then the result (without the output)
    assert [evt.event for t, evt in events] == ["output-fragment"] * 3 + ["end-of-run"]
    assert [evt.fragment for t, evt in events[:3]] == ["first\n", "second\n", "last"]
    assert all(evt.node == node for t, evt in events)
    result = events[-1][1]
    assert result.exit_status == 0
    assert result.output is None
    # the first line is received while the command is still running
    assert events[-1][0] - events[0][0] > 1.5
    assert "self.fragment: 'first\\n'" in repr(events[0][1])


@define_test("api node.run(stream=True) failure")
def test_api_node_run_stream_failure():
    node = get_existing_vnode()
    # check=True: the exception is raised after the last event
    events = []
    with expect_exception(NodeCmdFailedException) as exc_info:
        for evt in node.run("echo failing; exit 3", stream=True):
            events.append(evt)
    assert [evt.event for evt in events] == ["output-fragment", "end-of-run"]
    assert exc_info.exc.result is events[-1]
    assert exc_info.exc.result.exit_status == 3
    # check=False: no exception
    events = list(node.run("exit 3", check=False, stream=True))
    assert len(events) == 1 and events[0].exit_status == 3


@define_test("api node_set.run(stream=True)")
def test_api_node_set_run_stream():
    node = get_existing_vnode()
    nodes = api.nodes.get_nodes(node.name)
    events = list(nodes.run("hostname", stream=True))
    assert [evt.event for evt in events] == ["output-fragment", "end-of-run"]
    assert all(evt.node == node for evt in events)
    assert events[0].fragment.strip() == node.name
    with expect_exception(NodeCmdFailedException) as exc_info:
        for evt in nodes.run("exit 2", stream=True):
            pass
    assert exc_info.exc.results[node.name].exit_status == 2
    # empty set
    assert list(nodes.filter(name="__missing__node").run("true", stream=True)) == []


@define_test("api repr(node.run) and repr(<result>)")
def test_api_node_run_repr():
    node = get_existing_vnode()
    # short description in repr(node), full docstring in repr(node.run)
    assert "self.run(cmd, check=True, force=False, stream=False):" in repr(node)
    assert "exit_status" not in repr(node)
    assert "exit_status" in repr(node.run)
    res = node.run("true")
    assert "self.exit_status: 0" in repr(res)
    assert "self.output: ''" in repr(res)


@define_test("api node.config failure")
def test_api_node_config_failure():
    node = get_existing_vnode()
    netsetup = node.config.netsetup
    with expect_exception(OperationFailedException):
        node.config.netsetup = "INVALID"
    assert node.config.netsetup == netsetup
    node.config.netsetup = netsetup  # valid value: no exception


@define_test("api node.rename() failure")
def test_api_node_rename_failure():
    node = get_existing_vnode()
    name = node.name
    with expect_exception(OperationFailedException):
        node.rename("invalid name")
    assert node.name == name
    assert name in api.nodes.get_nodes()


@define_test("api node.rename()")
def test_api_image_rename():
    node = get_existing_vnode()
    name = node.name
    new_name = f"{name}-renamed"
    node.rename(new_name)
    assert node.name == new_name
    assert new_name in api.nodes.get_nodes()
    node.rename(name)


@define_test("api node.remove()")
def test_api_node_remove():
    nodes = api.nodes.get_nodes()
    prefix = test_suite_node()
    for name, node in tuple(nodes.items()):
        if name.startswith(prefix):
            node.remove(force=True)
            if name in nodes:
                raise Exception("Node remove did not work")
    images = api.images.get_images()
    prefix = test_suite_image()
    for name, image in tuple(images.items()):
        if name.startswith(prefix):
            image.remove()
