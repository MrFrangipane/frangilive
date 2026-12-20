import subprocess
import threading
from pathlib import Path

SHUTDOWN_TIMEOUT_S = 3.0  # After stdin is closed, before the process is killed


class NativeLineProcess:
    """
    A running native JACK client driven over the line protocol (see ARCHITECTURE.md, "Native processes"): one
    command line on stdin, one response line on stdout, `OK` or an error. Commands are serialised, so the
    process can be shared between threads.
    """

    def __init__(self, label: str, process):
        self._label = label
        self._process = process
        self._lock = threading.Lock()

    @classmethod
    def spawn(cls, label: str, binary: Path, args: list[str], handshake: str) -> "NativeLineProcess":
        """Starts the binary and sends `handshake`, whose `OK` confirms that the JACK ports are registered."""
        try:
            process = subprocess.Popen(
                [str(binary), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
            )
        except FileNotFoundError as e:
            raise FileNotFoundError(f"{label} binary not found at {binary}: build it with `make -C native`") from e
        native = cls(label, process)
        try:
            native.send(handshake)
        except Exception as e:
            native.shutdown()
            raise RuntimeError(f"{label} failed to start") from e
        return native

    def send(self, line: str) -> None:
        """Raises RuntimeError unless the process answers `OK`."""
        with self._lock:
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()
            response = self._process.stdout.readline().strip()
        if response != "OK":
            raise RuntimeError(f"{self._label} command '{line}' failed: {response or 'process exited'}")

    def is_running(self) -> bool:
        return self._process.poll() is None

    def shutdown(self) -> None:
        """Closing stdin asks the process to quit; it is killed if it has not after SHUTDOWN_TIMEOUT_S."""
        self._process.stdin.close()
        try:
            self._process.wait(timeout=SHUTDOWN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._process.stdout.close()
