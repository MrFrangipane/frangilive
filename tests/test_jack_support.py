import io
import logging
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from frangilive.audio.infrastructure.jack_server import JackServer
from frangilive.audio.infrastructure.overwitch_service import OverwitchService
from frangilive.jack.native_binaries import native_binary
from frangilive.jack.native_line_process import SHUTDOWN_TIMEOUT_S, NativeLineProcess
from frangilive.jack.port_wiring_worker import PortWiringWorker

_ROOT = Path(__file__).resolve().parents[1]
_APLAY = """**** List of PLAYBACK Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
card 2: UCX23694932 [Fireface UCX (23694932)], device 0: USB Audio [USB Audio]
"""


class NativeBinariesTest(unittest.TestCase):
    def test_from_source_binaries_are_in_the_repository(self):
        self.assertEqual(native_binary("jack-matrix"), _ROOT / "native" / "jack-matrix")

    def test_frozen_binaries_are_in_the_bundle(self):
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "_MEIPASS", "/opt/frangilive-app", create=True):
            self.assertEqual(native_binary("midi-clock"), Path("/opt/frangilive-app") / "native" / "midi-clock")


def _process(responses: str = "OK\n"):
    return SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(responses), wait=Mock(), kill=Mock(),
                           poll=Mock(return_value=None))


class NativeLineProcessTest(unittest.TestCase):
    def test_spawn_sends_the_handshake(self):
        process = _process()
        with patch("frangilive.jack.native_line_process.subprocess.Popen", return_value=process) as popen:
            native = NativeLineProcess.spawn("clock", Path("bin/clock"), ["--outputs", "2"], handshake="BPM 120")
        self.assertEqual(popen.call_args.args[0], [str(Path("bin/clock")), "--outputs", "2"])
        self.assertEqual(process.stdin.getvalue(), "BPM 120\n")
        self.assertTrue(native.is_running())

    def test_missing_binary_says_how_to_build_it(self):
        with patch("frangilive.jack.native_line_process.subprocess.Popen", side_effect=FileNotFoundError),              self.assertRaisesRegex(FileNotFoundError, "make -C native"):
            NativeLineProcess.spawn("clock", Path("bin/clock"), [], handshake="BPM 120")

    def test_failed_handshake_shuts_down(self):
        process = _process("ERR invalid command\n")
        with patch("frangilive.jack.native_line_process.subprocess.Popen", return_value=process),              self.assertRaisesRegex(RuntimeError, "clock failed to start"):
            NativeLineProcess.spawn("clock", Path("bin/clock"), [], handshake="BPM 120")
        process.wait.assert_called_once_with(timeout=SHUTDOWN_TIMEOUT_S)

    def test_errors_and_exit_raise(self):
        native = NativeLineProcess("clock", _process("ERR busy\n"))
        with self.assertRaisesRegex(RuntimeError, "'START' failed: ERR busy"):
            native.send("START")
        with self.assertRaisesRegex(RuntimeError, "process exited"):
            native.send("STOP")

    def test_shutdown_kills_a_process_that_does_not_quit(self):
        process = _process()
        process.wait.side_effect = [subprocess.TimeoutExpired("clock", SHUTDOWN_TIMEOUT_S), None]
        NativeLineProcess("clock", process).shutdown()
        process.kill.assert_called_once()
        self.assertTrue(process.stdin.closed and process.stdout.closed)


class PortWiringWorkerTest(unittest.TestCase):
    def test_missing_and_restored_are_logged_once(self):
        missing = {"a -> b", "c -> d"}
        logger = logging.getLogger("tests.wiring")
        worker = PortWiringWorker(lambda: set(missing), logger, "missing %s", "restored %s")
        with self.assertLogs(logger, logging.INFO) as logs:
            worker.wire()
            worker.wire()
            missing.discard("a -> b")
            worker.wire()
        self.assertEqual([r.getMessage() for r in logs.records], ["missing a -> b", "missing c -> d", "restored a -> b"])
        self.assertEqual(worker.missing, {"c -> d"})

    def test_start_wires_at_once_and_stop_forgets_missing(self):
        connect_all = Mock(return_value={"a -> b"})
        worker = PortWiringWorker(connect_all, logging.getLogger("tests.wiring"), "missing %s", interval_s=3600)
        with self.assertLogs("tests.wiring", logging.WARNING):
            worker.start()
        connect_all.assert_called_once()
        worker.stop()
        self.assertEqual(worker.missing, frozenset())


class JackServerTest(unittest.TestCase):
    def test_detects_the_card_by_label(self):
        with patch("frangilive.audio.infrastructure.jack_server.subprocess.check_output", return_value=_APLAY):
            self.assertEqual(JackServer.detect_hardware_name("fireface"), "hw:2")
            with self.assertRaisesRegex(RuntimeError, "Babyface"):
                JackServer.detect_hardware_name("Babyface")

    def test_start_configures_jack_control(self):
        server = JackServer()
        with patch.object(server, "detect_hardware_name", return_value="hw:2"), \
             patch.object(server, "_run") as run:
            self.assertEqual(server.start("Fireface", 128, "alsa", "USB"), "hw:2")
        self.assertEqual(run.call_args_list, [
            call("stop"), call("ds", "alsa"), call("dps", "device", "hw:2"), call("dps", "period", "128"),
            call("dps", "nperiods", "3"), call("dps", "rate", "48000"), call("start")])
        with patch.object(server, "detect_hardware_name", return_value="hw:2"), \
             patch.object(server, "_run") as run:
            server.start("Fireface", 128, "alsa", "PCI")
        self.assertIn(call("dps", "nperiods", "2"), run.call_args_list)


class OverwitchServiceTest(unittest.TestCase):
    def test_failure_is_only_logged(self):
        with patch("frangilive.audio.infrastructure.overwitch_service.subprocess.check_output",
                   side_effect=FileNotFoundError("systemctl")), \
             self.assertLogs("frangilive.audio.infrastructure.overwitch_service", logging.WARNING):
            OverwitchService().restart()


if __name__ == "__main__":
    unittest.main()
