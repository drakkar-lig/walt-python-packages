import os
import signal
import sys
from multiprocessing import Process, Queue
from queue import Empty


class ProgressMessageProcess(Process):
    def __init__(self, message):
        Process.__init__(self)
        self.message = message
        self.queue = Queue()
        self.parent_pid = os.getpid()
        self.failed = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, type, value, traceback):
        if type is not None and issubclass(type, KeyboardInterrupt):
            status = "interrupted"
        elif type is not None or self.failed:
            status = "failed"
        else:
            status = "done"
        self.queue.put((0, status))
        self.join()

    def print_status(self, status, termination="\r"):
        if self.message is not None:
            sys.stdout.write("%s %s%s" % (self.message, status, termination))
            sys.stdout.flush()

    def run(self):
        os.setpgrp()  # don't receive signals of others
        # the parent process handles ctrl-C, and tells us when to stop
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        idx = 0
        while True:
            self.print_status("\\|/-"[idx])
            idx = (idx + 1) % 4
            try:
                req = self.queue.get(block=True, timeout=0.2)
            except Empty:
                if os.getppid() != self.parent_pid:
                    # The parent process was killed. We inherited its
                    # connections to the server, so we must stop too:
                    # otherwise the server would not detect that the
                    # client is gone.
                    break
                continue
            # there is input in the queue
            if req[0] == 0:
                # end of processing: print the final status and stop
                self.print_status(req[1], "\n")
                break
            else:
                # print the provided msg and continue
                out = sys.stdout if req[0] == 1 else sys.stderr
                if isinstance(req[1], str):
                    out.write("%s\n" % req[1])
                elif isinstance(req[1], bytes):
                    out.buffer.write(req[1])
                out.flush()

    def set_failed(self):
        self.failed = True

    def print_stdout(self, msg):
        self.queue.put((1, msg))

    def print_stderr(self, msg):
        self.queue.put((2, msg))
