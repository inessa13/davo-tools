import ctypes
import errno
import fcntl
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import termios
import time
import tty
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from davo.utils.prnt import progress_bar

_INTERVAL = 0.02
_BLUE = "\033[94m"
_YELLOW = "\033[93m"
_RESET = "\033[0m"
_INVOCATION_ERROR = re.compile(
    rb"(?:git: '.+' is not a git command\. See 'git --help'\."
    rb"|unknown option: \S.*"
    rb"|(?:fatal: unrecognized argument|error: invalid option): --?\S.*"
    rb"|error: unknown (?:option|switch) `[^']+'"
    rb"|error: (?:option|switch) `[^']+' "
    rb"(?:requires a value|takes no value|expects a numerical value)"
    rb"|error: --?\S+ requires an argument"
    rb"|no (?:directory|name) given for '.+' option"
    rb"|-c expects a configuration string"
    rb"|no config key given for --config-env"
    rb"|fatal: branch name required)"
)


def _color(text, color, stream):
    return f"{color}{text}{_RESET}" if stream.isatty() else text


def print_project(name, stream):
    print(f"[{_color(name, _YELLOW, stream)}]", file=stream, flush=True)


class _Progress:
    def __init__(self, total):
        self.enabled = sys.stdout.isatty() and sys.stderr.isatty()
        self.total = total
        self.visible = False

    def show(self, completed):
        if self.enabled:
            cols = shutil.get_terminal_size().columns
            display = progress_bar(
                completed, self.total, len_full=max(0, min(40, cols - 25))
            )
            sys.stderr.write(f"\r\033[2K{display}")
            sys.stderr.flush()
            self.visible = True

    def clear(self):
        if self.visible:
            sys.stderr.write("\r\033[2K")
            sys.stderr.flush()
            self.visible = False


class _Terminal:
    """Relay live serial I/O while Git owns a separate controlling TTY."""

    def __init__(self, resources):
        self.input = sys.stdin.fileno()
        self.attributes = termios.tcgetattr(self.input)
        self.resources = resources
        self.primary = self._pty()
        self.outputs = {}
        self.pending = b""
        self.size = None

    @property
    def slave(self):
        return self.primary[1]

    def _pty(self):
        master, slave = os.openpty()
        self.resources.callback(os.close, master)
        self.resources.callback(os.close, slave)
        os.set_blocking(master, False)
        termios.tcsetattr(slave, termios.TCSANOW, self.attributes)
        return master, slave

    def prepare(self, stdout, stderr):
        streams = []
        primary = self.primary
        for stream, capture in ((sys.stdout, stdout), (sys.stderr, stderr)):
            if stream.isatty():
                master, slave = primary or self._pty()
                primary = None
                self.outputs[master] = (stream, capture)
                streams.append(slave)
            else:
                streams.append(capture)
        self._resize()
        self.resources.callback(
            termios.tcsetattr, self.input, termios.TCSANOW, self.attributes
        )
        tty.setraw(self.input, termios.TCSANOW)
        return streams

    def claim(self):
        fcntl.ioctl(self.slave, termios.TIOCSCTTY, 0)

    def _resize(self):
        size = termios.tcgetwinsize(self.input)
        if size != self.size:
            for master in {self.primary[0], *self.outputs}:
                termios.tcsetwinsize(master, size)
            self.size = size

    def pump(self, *, drain=False):
        self._resize()
        primary_master = self.primary[0]
        readers = set(self.outputs) | {primary_master}
        if not drain and not self.pending:
            readers.add(self.input)
        writers = [primary_master] if self.pending and not drain else []
        readable, writable, _ = select.select(
            readers, writers, [], 0 if drain else _INTERVAL
        )
        if self.input in readable:
            readable.remove(self.input)
            self.pending = os.read(self.input, 4096)
            interrupt_key = self.attributes[6][termios.VINTR]
            if interrupt_key != b"\x00" and interrupt_key in self.pending:
                return True
        if writable:
            with suppress(BlockingIOError):
                written = os.write(primary_master, self.pending)
                self.pending = self.pending[written:]
        deadline = time.monotonic() + 0.1
        while readable and time.monotonic() < deadline:
            for master in readable:
                try:
                    data = os.read(master, 65536)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    continue
                if data and master in self.outputs:
                    stream, capture = self.outputs[master]
                    stream.buffer.write(data)
                    stream.flush()
                    if stream is sys.stderr:
                        capture.write(data)
            if not drain:
                break
            readable, _, _ = select.select(readers, [], [], 0)
        return False


@dataclass
class _Job:
    name: str
    stdout: Path
    stderr: Path
    process: subprocess.Popen | None = None
    terminal: _Terminal | None = None
    resources: ExitStack | None = None
    status: int = 1

    def invocation_error(self):
        if not self.status:
            return False
        if self.process is None:
            return True
        with self.stderr.open("rb") as diagnostic:
            first_line = diagnostic.readline(8192).rstrip(b"\r\n")
        return bool(_INVOCATION_ERROR.fullmatch(first_line))

    def emit(self):
        if self.terminal is None:
            print_project(self.name, sys.stdout)
        streams = (self.stdout, sys.stdout), (self.stderr, sys.stderr)
        for path, stream in streams:
            if self.terminal is not None and stream.isatty():
                continue
            with path.open("rb") as captured:
                if not os.fstat(captured.fileno()).st_size:
                    continue
                if stream is sys.stderr and not (
                    sys.stdout.isatty() and sys.stderr.isatty()
                ):
                    print_project(self.name, stream)
                shutil.copyfileobj(captured, stream.buffer, 65536)
                captured.seek(-1, os.SEEK_END)
                if captured.read(1) != b"\n":
                    stream.buffer.write(b"\n")
                stream.flush()
        self.stdout.unlink()
        self.stderr.unlink()


def _launch(job, path, arguments, workers, interactive):
    with ExitStack() as resources, ExitStack() as process_scope:
        stdout = resources.enter_context(job.stdout.open("wb", buffering=0))
        stderr = resources.enter_context(job.stderr.open("wb", buffering=0))
        stdin = None if workers == 1 else subprocess.DEVNULL
        options = {}
        if interactive:
            print_project(job.name, sys.stdout)
            job.terminal = _Terminal(resources)
            stdin = job.terminal.slave
            options["preexec_fn"] = job.terminal.claim
        elif sys.stdout.isatty():
            # Git can use its normal pager colors while we capture stdout.
            options["env"] = {**os.environ, "GIT_PAGER_IN_USE": "true"}
        try:
            outputs = stdout, stderr
            if job.terminal is not None:
                outputs = job.terminal.prepare(stdout, stderr)
            job.process = process_scope.enter_context(subprocess.Popen(
                ["git", "-C", path, *arguments], stdin=stdin,
                stdout=outputs[0], stderr=outputs[1], start_new_session=True,
                **options,
            ))
        except (OSError, subprocess.SubprocessError) as exc:
            stderr.write(os.fsencode(f"Could not launch Git: {exc}\n"))
            job.terminal = None
        else:
            job.resources = resources.pop_all() if interactive else ExitStack()
            child_context = process_scope.pop_all()
            job.resources.callback(_close_process, job.process, child_context)


def _close_process(process, context):
    if process.returncode is not None:
        context.close()


def _signal_group(group, signum):
    try:
        os.killpg(group, signum)
    except ProcessLookupError:
        return False
    return True


@contextmanager
def _adopt_helpers():
    """On Linux, reap helpers orphaned by group cancellation ourselves."""
    if sys.platform != "linux":
        yield
        return
    get_subreaper, set_subreaper = 37, 36
    prctl = ctypes.CDLL(None).prctl
    previous = ctypes.c_int(0)
    changed = (
        prctl(get_subreaper, ctypes.byref(previous), 0, 0, 0) == 0
        and not previous.value
        and prctl(set_subreaper, 1, 0, 0, 0) == 0
    )
    try:
        yield
    finally:
        if changed:
            prctl(set_subreaper, 0, 0, 0, 0)


def _reap_helpers(processes):
    groups = {process.pid for process in processes}
    deadline = time.monotonic() + 0.25
    while groups and time.monotonic() < deadline:
        for group in tuple(groups):
            try:
                while os.waitpid(-group, os.WNOHANG)[0]:
                    pass
            except ChildProcessError:
                if not _signal_group(group, 0):
                    groups.remove(group)
        if groups:
            time.sleep(_INTERVAL)


def _cancel(jobs):
    processes = [job.process for job in jobs if job.process is not None]
    for process in processes:
        _signal_group(process.pid, signal.SIGINT)
    deadline = time.monotonic() + 0.25
    while time.monotonic() < deadline:
        for process in processes:
            process.poll()
        if not any(_signal_group(process.pid, 0) for process in processes):
            break
        time.sleep(_INTERVAL)
    for process in processes:
        _signal_group(process.pid, signal.SIGKILL)
    deadline = time.monotonic() + 0.5
    for process in processes:
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=max(0, deadline - time.monotonic()))
    _reap_helpers(processes)
    for job in jobs:
        if job.resources:
            job.resources.close()
        if job.terminal:
            stream = sys.stdout if sys.stdout.isatty() else sys.stderr
            print(file=stream, flush=True)


@dataclass(frozen=True)
class _Plan:
    projects: list[tuple[str, str]]
    arguments: list[str]
    workers: int
    directory: Path


@dataclass
class _Cursor:
    started: int = 0
    emitted: int = 0
    interrupted: bool = False
    failed: bool = False
    stopped: bool = False


class _Dispatch:
    def __init__(self, plan):
        self.plan = plan
        self.progress = _Progress(len(plan.projects))
        self.interactive = plan.workers == 1 and sys.stdin.isatty() and (
            sys.stdout.isatty() or sys.stderr.isatty()
        )
        self.active = {}
        self.results = {}
        self.cursor = _Cursor()

    def interrupt(self, *_):
        self.cursor.interrupted = True

    def _start(self):
        index = self.cursor.started
        name, path = self.plan.projects[index]
        job = _Job(
            name, self.plan.directory / f"{index}.out",
            self.plan.directory / f"{index}.err",
        )
        if self.interactive:
            self.progress.clear()
        if self.cursor.interrupted:
            return
        _launch(
            job, path, self.plan.arguments, self.plan.workers, self.interactive
        )
        self.active[index] = job
        self.cursor.started += 1

    def _collect(self):
        for index, job in list(self.active.items()):
            if job.process is not None:
                status = job.process.poll()
                if status is None or (
                    self.cursor.interrupted and status == -signal.SIGINT
                ):
                    continue
                job.status = status
            if job.resources:
                try:
                    if job.terminal:
                        job.terminal.pump(drain=True)
                finally:
                    job.resources.close()
                if job.terminal and self.progress.enabled:
                    print(flush=True)
            del self.active[index]
            self.results[index] = job
            self.cursor.failed |= bool(job.status)
            self.cursor.stopped |= job.invocation_error()
            self._emit()
            self.progress.show(self.cursor.started - len(self.active))

    def _emit(self, *, final=False):
        while self.cursor.emitted < self.cursor.started:
            job = self.results.pop(self.cursor.emitted, None)
            if job is None and not final:
                break
            if job is not None:
                self.progress.clear()
                job.emit()
            self.cursor.emitted += 1

    def run(self):
        previous = signal.signal(signal.SIGINT, self.interrupt)
        try:
            command = shlex.join(["git", *self.plan.arguments])
            print(f">{_color(command, _BLUE, sys.stdout)}", flush=True)
            if self.plan.projects:
                self.progress.show(0)
            while not self.cursor.interrupted:
                self._collect()
                gated = self.cursor.started == len(self.active)
                limit = 1 if gated else self.plan.workers
                while (
                    not self.cursor.interrupted and not self.cursor.stopped
                    and self.cursor.started < len(self.plan.projects)
                    and len(self.active) < limit
                ):
                    self._start()
                if not self.active:
                    break
                if self.interactive:
                    job = next(iter(self.active.values()))
                    if job.terminal and job.terminal.pump():
                        self.interrupt()
                else:
                    time.sleep(_INTERVAL)
            if self.cursor.interrupted:
                self._collect()
        finally:
            try:
                _cancel(list(self.active.values()))
                self.progress.clear()
                self._emit(final=True)
            finally:
                signal.signal(signal.SIGINT, previous)
        return 130 if self.cursor.interrupted else int(self.cursor.failed)


def dispatch(projects, arguments, workers):
    with _adopt_helpers(), TemporaryDirectory(prefix="cit-") as directory:
        plan = _Plan(projects, arguments, workers, Path(directory))
        return _Dispatch(plan).run()
