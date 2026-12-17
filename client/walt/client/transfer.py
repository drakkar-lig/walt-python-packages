import io
import select
import socket
import tarfile

from walt.client.interactive import ExitStatusFilter, new_exit_status_marker
from walt.client.link import connect_to_tcp_server
from walt.client.progress import ProgressMessageProcess
from walt.common.tcp import Requests, write_pickle, MyPickle as pickle


def run_transfer_with_image(client_operand_index, **kwargs):
    if client_operand_index == 0:
        req_id = Requests.REQ_TAR_TO_IMAGE
    else:
        req_id = Requests.REQ_TAR_FROM_IMAGE
    return run_file_transfer(
        req_id=req_id, client_operand_index=client_operand_index, **kwargs
    )


def run_transfer_with_node(client_operand_index, **kwargs):
    if client_operand_index == 0:
        req_id = Requests.REQ_TAR_TO_NODE
    else:
        req_id = Requests.REQ_TAR_FROM_NODE
    return run_file_transfer(
        req_id=req_id, client_operand_index=client_operand_index, **kwargs
    )


def run_transfer_for_image_build(src_dir, **kwargs):
    req_id = Requests.REQ_TAR_FOR_IMAGE_BUILD

    # we must record the directory entries at the root of the archive,
    # thus the arcname='' option.
    def add_archive_member(archive):
        archive.add(src_dir, arcname="", filter=set_root)

    def on_message(msg_thread, msg):
        if msg[0] == "stdout":
            msg_thread.print_stdout(msg[1])
        elif msg[0] == "stderr":
            msg_thread.print_stderr(msg[1])
        elif msg[0] == "retcode":
            return msg[1] == 0

    return run_transfer(
        req_id=req_id,
        client_operand_index=0,
        add_archive_member=add_archive_member,
        read_message=PickleMessageReader.read_message,
        on_message=on_message,
        progress_message=None,
        **kwargs
    )


class CommandOutputReader:
    """Display the output of the remote command receiving our data, and
       retrieve the exit status the server writes at its end."""

    def __init__(self, message_thread, marker):
        self.message_thread = message_thread
        self.status_filter = ExitStatusFilter(self, marker)
        self.partial_line = b""

    def read_message(self, sock_file):
        chunk = sock_file.read(4096)
        return None if len(chunk) == 0 else chunk

    def on_message(self, message_thread, chunk):
        self.status_filter.write(chunk)

    # methods called by the filter
    def write(self, data):
        # print complete lines only, otherwise the progress indicator could
        # be displayed in the middle of a line
        lines, eol, self.partial_line = (
                self.partial_line + data).rpartition(b"\n")
        if len(eol) > 0:
            self.message_thread.print_stdout(lines + eol)

    def flush(self):
        if len(self.partial_line) > 0:
            self.message_thread.print_stdout(self.partial_line + b"\n")
            self.partial_line = b""

    def succeeded(self):
        self.status_filter.end()
        return self.status_filter.exit_status == 0


class ArchiveReader:
    """File object for reading the archive the remote command sends, and
       then the exit status the server writes after it."""

    def __init__(self, sock_file, marker):
        self.sock_file = sock_file
        self.marker = marker
        self.tail = b""

    def read(self, size):
        # the tarfile module reads large blocks, so it may read the exit
        # status together with the end of the archive: save the last bytes.
        data = self.sock_file.read(size)
        self.tail = (self.tail + data)[-2 * len(self.marker):]
        return data

    def succeeded(self):
        while len(self.read(4096)) > 0:
            pass
        status_filter = ExitStatusFilter(io.BytesIO(), self.marker)
        status_filter.write(self.tail)
        status_filter.end()
        return status_filter.exit_status == 0


class PickleMessageReader:
    @staticmethod
    def read_message(sock_file):
        try:
            return pickle.load(sock_file)
        except Exception:
            return None


class SmartWriter:
    """SmartWriter class allows to write data on a socket while
    still keeping track of any data (typically error message)
    sent the other way."""

    def __init__(self, sock_file, message_thread, read_message, on_message):
        self.sock_file = sock_file
        self.message_thread = message_thread
        self.read_message = read_message
        self.on_message = on_message
        self.ended = False
        self.status_ok = True

    def read_available(self, timeout=0):
        while not self.ended:
            r, w, e = select.select([self.sock_file], [], [], timeout)
            if len(r) == 0:
                return  # timed out
            msg = self.read_message(self.sock_file)
            if msg is None:
                self.ended = True
                return  # ended
            else:
                if self.on_message(self.message_thread, msg) is False:
                    self.status_ok = False
                    break
                continue

    def write(self, s):
        # poll for readable data
        self.read_available(0)
        return self.sock_file.write(s)

    def wait_remote_close(self):
        # use a loop with a small timeout to allow keyboard interrupts
        while not self.ended:
            self.read_available(0.1)

    def shutdown_write(self):
        self.flush()
        self.sock_file.shutdown(socket.SHUT_WR)

    def flush(self):
        self.sock_file.flush()

    def close(self):
        self.sock_file.close()

    def get_status(self):
        return self.status_ok


def set_root(tarinfo):
    tarinfo.uid = tarinfo.gid = 0
    tarinfo.uname = tarinfo.gname = "root"
    return tarinfo


def run_file_transfer(
    req_id, dst_dir, dst_name, src_path, client_operand_index, **entity_params
):
    params = dict(
        dst_dir=dst_dir, dst_name=dst_name, src_path=src_path, **entity_params
    )

    def add_archive_member(archive):
        archive.add(src_path, arcname=dst_name, filter=set_root)

    return run_transfer(req_id, client_operand_index, add_archive_member, **params)


def run_transfer(
    req_id,
    client_operand_index,
    add_archive_member,
    read_message=None,
    on_message=None,
    progress_message="Transfering...",
    **params
):
    """Run the transfer and return True if it succeeded, False otherwise."""
    # if the caller does not handle the messages of the server, then the
    # server runs a plain command: request its exit status.
    use_exit_status = (read_message is None)
    if use_exit_status:
        marker_param, marker = new_exit_status_marker()
        params.update(exit_status_marker=marker_param)
    # connect to server
    f = connect_to_tcp_server()
    # send the request id
    Requests.send_id(f, req_id)
    # wait for the READY message from the server
    f.readline()
    # write the parameters
    write_pickle(params, f)
    # handle client-side archiving / unarchiving
    try:
        with ProgressMessageProcess(progress_message) as message_thread:
            if client_operand_index == 0:
                # client is sending
                # ensure we know how to handle incoming messages
                if use_exit_status:
                    output_reader = CommandOutputReader(message_thread, marker)
                    read_message = output_reader.read_message
                    on_message = output_reader.on_message
                writer = SmartWriter(f, message_thread, read_message, on_message)
                with tarfile.open(mode="w|", fileobj=writer) as archive:
                    add_archive_member(archive)
                # let the other end know we are done writing
                writer.shutdown_write()
                # wait the other end to close
                writer.wait_remote_close()
                # ok done
                writer.close()
                ok = writer.get_status()
                if use_exit_status:
                    ok = output_reader.succeeded()
            else:
                # client is receiving
                reader = ArchiveReader(f, marker)
                with tarfile.open(mode="r|", fileobj=reader) as archive:
                    archive.extractall(path=params["dst_dir"])
                ok = reader.succeeded()
            if not ok:
                message_thread.set_failed()
            return ok
    except (OSError, tarfile.TarError) as e:
        print(e)
        return False
    finally:
        f.close()
