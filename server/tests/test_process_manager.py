"""Unit tests of the exit procedure of the walt-server daemon processes."""
from multiprocessing import Pipe

from walt.server.process import EvProcessesManager


class FakeProcess:
    # the manager only uses these attributes and methods of EvProcess
    def __init__(self, manager, name, level):
        self.name = name
        self.pipe_manager, self.pipe_process = Pipe()
        self.killed = False
        manager.register_process(self, level)

    def terminate(self):
        pass

    def kill(self):
        self.killed = True


def test_cleanup_continues_after_dead_process():
    # A process which ended without sending "END_EXIT" (e.g., it crashed
    # in its cleanup function, as happened when "make install" replaced
    # the python files of the running daemon) closes its pipe. The manager
    # must still propagate the exit to the other processes; formerly,
    # EOFError interrupted the cleanup, the other processes kept running,
    # and "systemctl stop walt-server" waited for the 90s timeout.
    manager = EvProcessesManager()
    dead = FakeProcess(manager, "dead", 2)
    alive = FakeProcess(manager, "alive", 1)
    dead.pipe_process.close()
    alive.pipe_process.send("END_EXIT")  # answer to "PROPAGATED_EXIT"
    manager.cleanup()
    assert dead.killed
    assert alive.pipe_process.recv() == "PROPAGATED_EXIT"
    assert not alive.killed
