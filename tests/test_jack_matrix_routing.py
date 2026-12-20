import io
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from frangilive.audio.infrastructure.jack_audio_system import JackAudioSystem
from frangilive.audio.infrastructure.jack_matrix_router import JackMatrixRouter
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.jack.native_line_process import NativeLineProcess
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.patcher.domain.patcher import Patcher


class MatrixRoutingTest(unittest.TestCase):
    def setUp(self):
        self.system = JackMatrixRouter()
        self.system.configure_ports(DeviceLibrary("test", [AudioInstrument(
            "device", inputs=[AudioPort("input", "sink:1", "sink:2")],
            outputs=[AudioPort("output", "source:1", "source:2")],
        )]))
        self.process = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO("OK\n" * 20))

    def test_connection_levels_apply_to_both_channels_and_update(self):
        source = AudioInstrument("source", outputs=[AudioPort("out", "source:1", "source:2")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1", "sink:2")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        connection = AudioConnection(source, source.outputs[0], target, target.inputs[0], level_db=-6.0)
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        use_case.apply_connections([connection])
        gain = 10 ** (-6.0 / 20)
        self.assertEqual(self.process.stdin.getvalue(), f"MATRIX 0,0,{gain} 1,1,{gain}\n")
        self.assertTrue(use_case.set_level("source", "out", "target", "in", 3.0))
        self.assertEqual(patcher.connections[0].level_db, 3.0)
        self.assertTrue(use_case.disconnect("source", "out", "target", "in"))

    def test_six_db_boost_reaches_both_matrix_channels(self):
        source = AudioInstrument("source", outputs=[AudioPort("out", "source:1", "source:2")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1", "sink:2")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.assertTrue(use_case.connect("source", "out", "target", "in"))
        self.assertTrue(use_case.set_level("source", "out", "target", "in", 6.0))
        gain = 10 ** (6.0 / 20)
        self.assertEqual(self.process.stdin.getvalue().splitlines()[-1],
                         f"MATRIX 0,0,{gain} 1,1,{gain}")
        self.assertEqual(patcher.connections[0].level_db, 6.0)

    def test_invalid_level_does_not_change_patch(self):
        source = AudioInstrument("source", outputs=[AudioPort("out", "source:1")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        self.assertTrue(use_case.connect("source", "out", "target", "in"))
        with self.assertRaises(ValueError):
            use_case.set_level("source", "out", "target", "in", math.nan)
        self.assertEqual(patcher.connections[0].level_db, 0.0)

    def test_level_change_failure_keeps_previous_connection(self):
        source = AudioInstrument("source", outputs=[AudioPort("out", "source:1")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        use_case.connect("source", "out", "target", "in")
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.process.stdout = io.StringIO("ERR invalid command\n")
        with self.assertRaises(RuntimeError):
            use_case.set_level("source", "out", "target", "in", -6.0)
        self.assertEqual(patcher.connections[0].level_db, 0.0)
        self.assertEqual(self.system._levels[("source:1", "sink:1")], 0.0)

    def test_routes_are_queued_until_matrix_runs(self):
        self.system.set_connections([("source:1", "sink:1"), ("source:1", "sink:1")])
        self.assertEqual(self.system._levels, {("source:1", "sink:1"): 0.0})
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.assertEqual(self.process.stdin.getvalue(), "")
        self.system.set_connections([("source:2", "sink:2")])
        self.assertEqual(self.process.stdin.getvalue(), "MATRIX 1,1\n")

    def test_cue_transition_sends_one_complete_matrix(self):
        source = AudioInstrument("source", outputs=[AudioPort("out", "source:1", "source:2")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1", "sink:2")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        connection = AudioConnection(source, source.outputs[0], target, target.inputs[0])
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        use_case.apply_connections([connection])
        self.assertEqual(self.process.stdin.getvalue(), "MATRIX 0,0 1,1\n")
        self.process.stdin.seek(0)
        self.process.stdin.truncate()
        use_case.apply_connections([])
        self.assertEqual(self.process.stdin.getvalue(), "MATRIX\n")

    def test_cue_replacement_is_one_command_and_failure_keeps_patch(self):
        source = AudioInstrument("source", outputs=[AudioPort("first", "source:1"),
                                                    AudioPort("second", "source:2")])
        target = AudioInstrument("target", inputs=[AudioPort("in", "sink:1")])
        patcher = Patcher(DeviceLibrary("test", [source, target]))
        use_case = ManageConnectionsUseCase(self.system, patcher)
        first = AudioConnection(source, source.outputs[0], target, target.inputs[0])
        second = AudioConnection(source, source.outputs[1], target, target.inputs[0])
        use_case.apply_connections([first])
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.process.stdout = io.StringIO("ERR invalid command\nOK\n")
        with self.assertRaises(RuntimeError):
            use_case.apply_connections([second])
        self.assertEqual(patcher.connections, [first])
        use_case.apply_connections([second])
        self.assertEqual(self.process.stdin.getvalue(), "MATRIX 1,0\nMATRIX 1,0\n")
        self.assertEqual(patcher.connections, [second])

    def test_clear_only_disables_matrix_routes(self):
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.system.set_connections([("source:1", "sink:1"), ("source:2", "sink:1")])
        self.system.remove_all_connections()
        self.assertEqual(self.process.stdin.getvalue(), "MATRIX 0,0 1,0\nMATRIX\n")
        self.assertFalse(self.system._levels)

    def test_bulk_update_failure_leaves_state_unchanged(self):
        route = ("source:1", "sink:1")
        self.system.set_connections([route, route])
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        self.process.stdout = io.StringIO("ERR invalid command\n")
        with self.assertRaises(RuntimeError):
            self.system.set_connections([("source:2", "sink:2")])
        self.assertEqual(self.system._levels, {route: 0.0})

    def test_failure_does_not_change_route_state(self):
        self.process.stdout = io.StringIO("ERR invalid command\n")
        self.system._matrix = NativeLineProcess("jack-matrix", self.process)
        with self.assertRaises(RuntimeError):
            self.system.set_connections([("source:1", "sink:1")])
        self.assertFalse(self.system._levels)

    def test_device_wiring_is_independent_of_routes(self):
        client = Mock()
        client.get_all_connections.return_value = []
        self.system._client = client
        with patch("frangilive.audio.infrastructure.jack_matrix_router.jack", SimpleNamespace(JackError=Exception)):
            self.system._wiring.wire()
        self.assertEqual(client.connect.call_count, 4)
        client.connect.assert_any_call("source:1", "jack-matrix:in_0")
        client.connect.assert_any_call("jack-matrix:out_1", "sink:2")
        self.assertFalse(self.system._levels)

    def test_wiring_verifies_every_connection_and_retries_missing_ones(self):
        connections = set()
        unavailable = {"source:2", "sink:2"}
        client = Mock()
        client.get_port_by_name.side_effect = lambda name: name
        client.get_all_connections.side_effect = lambda port: [
            SimpleNamespace(name=target) for source, target in connections if source == port
        ]

        class JackError(Exception):
            pass

        def connect(source, target):
            if source in unavailable or target in unavailable:
                raise JackError("port unavailable")
            connections.add((source, target))

        client.connect.side_effect = connect
        self.system._client = client
        with patch("frangilive.audio.infrastructure.jack_matrix_router.jack", SimpleNamespace(JackError=JackError)):
            with self.assertLogs("frangilive.audio.infrastructure.jack_matrix_router", level="WARNING") as logs:
                self.system._wiring.wire()
            self.assertIn("source:2", " ".join(logs.output))
            self.assertIn("sink:2", " ".join(logs.output))
            self.assertEqual(len(connections), 2)
            unavailable.clear()
            self.system._wiring.wire()
            self.assertEqual(len(connections), 4)
            connections.remove(("source:1", "jack-matrix:in_0"))
            self.system._wiring.wire()
            self.assertEqual(len(connections), 4)

    def test_wiring_reports_connection_not_observed_after_connect(self):
        client = Mock()
        client.get_all_connections.return_value = []
        self.system._client = client
        with (patch("frangilive.audio.infrastructure.jack_matrix_router.jack", SimpleNamespace(JackError=Exception)),
              self.assertLogs("frangilive.audio.infrastructure.jack_matrix_router", level="WARNING") as logs):
            self.system._wiring.wire()
        self.assertIn("source:1", " ".join(logs.output))
        self.assertIn("sink:1", " ".join(logs.output))

    def _audio_system(self):
        server, overwitch = Mock(), Mock()
        audio_system = JackAudioSystem(server=server, overwitch=overwitch, router=self.system)
        return audio_system, server, overwitch

    def test_start_replays_queued_routes_and_stop_closes_process(self):
        audio_system, server, overwitch = self._audio_system()
        audio_system.set_connections([("source:2", "sink:1")])
        client = Mock()
        client.get_all_connections.return_value = []
        self.process.wait = Mock()
        self.process.poll = Mock(return_value=None)
        fake_jack = SimpleNamespace(Client=Mock(return_value=client), JackError=Exception)
        with patch("frangilive.audio.infrastructure.jack_matrix_router.jack", fake_jack), \
             patch("frangilive.jack.native_line_process.subprocess.Popen", return_value=self.process) as popen:
            audio_system.start(interface_name="Fireface", buffer_size=64, driver="alsa", connection_type="PCI")
            self.assertTrue(audio_system.is_running())
            self.assertEqual(self.process.stdin.getvalue(), "SET 0 0 0\nMATRIX 1,0\n")
            audio_system.stop()
        server.start.assert_called_once_with("Fireface", 64, "alsa", "PCI")
        overwitch.restart.assert_called_once()
        self.assertEqual(popen.call_args.args[0][1:],
                         ["--inputs", "2", "--outputs", "2", "--name", "jack-matrix"])
        client.close.assert_called_once()
        self.process.wait.assert_called_once()
        server.stop.assert_called_once()
        self.assertFalse(audio_system.is_running())

    def test_failed_matrix_start_stops_the_server(self):
        audio_system, server, _ = self._audio_system()
        client = Mock()
        self.process.stdout = io.StringIO("")  # The process exits before the handshake
        self.process.wait = Mock()
        fake_jack = SimpleNamespace(Client=Mock(return_value=client), JackError=Exception)
        with patch("frangilive.audio.infrastructure.jack_matrix_router.jack", fake_jack), \
             patch("frangilive.jack.native_line_process.subprocess.Popen", return_value=self.process),              self.assertRaises(RuntimeError):
            audio_system.start()
        client.close.assert_called_once()
        server.stop.assert_called_once()
        self.assertFalse(audio_system.is_running())


if __name__ == "__main__":
    unittest.main()