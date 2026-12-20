import json
import re
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device import Device
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.jack.native_line_process import NativeLineProcess
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockSnapshot, MidiClockTarget
from frangilive.midi.infrastructure.jack_midi_clock import JackMidiClock, pattern_to_regex
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.project.infrastructure.json_project_repository import JsonProjectRepository
from frangilive.ui.graph.canvas import GraphCanvas
from frangilive.ui.main_widget import MainWidget
from frangilive.ui.midi.midi_clock_model import CLOCK, MidiClockModel
from frangilive.ui.midi.midi_context_widget import MidiContextWidget, MidiWirePanel
from frangilive.ui.midi.transport_bar import TransportBar
from tests.app_fixtures import make_app


def _pattern(name: str) -> str:
    return f"Elektron {name} MIDI"


def _make_library() -> DeviceLibrary:
    def elektron(name):
        return Device(
            name=name,
            outputs=[AudioPort("Main LR", f"{name}:Main L", f"{name}:Main R")],
            midi_inputs=[MidiPort("USB", _pattern(name))],
        )
    return DeviceLibrary(name="Test", devices=[
        Device("Main LR", inputs=[AudioPort("Main LR", "system:playback_1", "system:playback_2")]),
        elektron("Digitakt"),
        elektron("Syntakt"),
        Device("Big Sky", inputs=[AudioPort("Main L", "system:playback_4")],
                        midi_inputs=[MidiPort("DIN", "Fireface*Port 2")]),
    ])


class _Repo(DeviceRepository):
    def load_library(self) -> DeviceLibrary:
        return _make_library()


class _Base(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.project_path = Path(self.temp_dir.name) / "project.json"
        self.clock = MockMidiClock()
        self.app = self._make_app(self.clock)

    def _make_app(self, clock):
        return make_app(device_repo=_Repo(), project_repo=JsonProjectRepository(self.project_path), midi_clock=clock)

    def tearDown(self):
        self.temp_dir.cleanup()


class TestMidiClock(_Base):
    def test_outputs_are_device_midi_inputs(self):
        library = _make_library()
        self.assertFalse(library.get_device("Main LR").has_midi)
        self.assertEqual([i.name for i in library.devices_with_midi], ["Digitakt", "Syntakt", "Big Sky"])
        self.assertEqual(self.clock.patterns, [_pattern("Digitakt"), _pattern("Syntakt"), "Fireface*Port 2"])
        self.assertEqual(self.clock.bpm, 120.0)
        self.assertEqual(self.clock.outputs, {})

    def test_connect_enables_clock_and_transport(self):
        self.assertTrue(self.app.connect_midi_clock("Digitakt"))
        self.assertEqual(self.clock.outputs, {_pattern("Digitakt"): (True, True)})
        self.assertFalse(self.app.connect_midi_clock("Digitakt"))
        self.assertFalse(self.app.connect_midi_clock("Main LR"))
        self.assertFalse(self.app.connect_midi_clock("Syntakt", "DIN"))
        self.assertTrue(self.app.set_midi_clock_flags("Digitakt", transport=False))
        self.assertEqual(self.clock.outputs, {_pattern("Digitakt"): (True, False)})
        self.assertTrue(self.app.disconnect_midi_clock("Digitakt"))
        self.assertEqual(self.clock.outputs, {})
        self.assertFalse(self.app.disconnect_midi_clock("Digitakt"))

    def test_move_keeps_the_target_settings(self):
        self.app.connect_midi_clock("Digitakt")
        self.app.set_midi_clock_flags("Digitakt", transport=False)
        self.app.set_midi_channel("Digitakt", 5)
        self.app.connect_midi_clock("Syntakt")
        self.assertFalse(self.app.move_midi_clock("Digitakt", "Syntakt"))  # Already a target
        self.assertFalse(self.app.move_midi_clock("Digitakt", "Main LR"))  # No MIDI
        self.assertTrue(self.app.move_midi_clock("Digitakt", "Big Sky"))
        target = self.app.midi_clock.targets[0]
        self.assertEqual((target.device.name, target.transport, target.channel), ("Big Sky", False, 5))
        self.assertEqual(self.clock.outputs, {_pattern("Syntakt"): (True, True), "Fireface*Port 2": (True, False)})

    def test_transport_tempo_and_program_change(self):
        self.app.connect_midi_clock("Big Sky")
        self.assertEqual(self.app.set_midi_bpm(500), 300.0)
        self.assertEqual(self.app.set_midi_bpm(92.25), 92.2)
        self.assertEqual(self.clock.bpm, 92.2)
        self.app.start_midi_transport()
        self.assertTrue(self.clock.playing and self.app.live.playing)
        self.app.stop_midi_transport()
        self.assertFalse(self.clock.playing or self.app.live.playing)
        self.assertTrue(self.app.set_midi_channel("Big Sky", 3))
        self.assertFalse(self.app.set_midi_channel("Big Sky", 17))
        self.assertTrue(self.app.send_midi_program_change("Big Sky", 12))
        self.assertFalse(self.app.send_midi_program_change("Big Sky", 128))
        self.assertFalse(self.app.send_midi_program_change("Syntakt", 1))
        self.assertEqual(self.clock.program_changes, [("Fireface*Port 2", 3, 12)])

    def test_midi_clock_is_independent_from_cues(self):
        self.app.connect_midi_clock("Digitakt")
        self.app.create_cue()
        self.app.empty_patch()
        self.assertEqual(len(self.app.midi_clock.targets), 1)

    def test_saved_immediately_and_reloaded(self):
        self.app.connect_midi_clock("Syntakt")
        self.app.set_midi_clock_flags("Syntakt", clock=False)
        self.app.set_midi_bpm(98)
        self.app.send_midi_program_change("Syntakt", 4)
        data = json.loads(self.project_path.read_text())
        self.assertEqual(data["midi_clock"], {"bpm": 98.0, "targets": [{
            "device": "Syntakt", "port": "USB", "clock": False, "transport": True, "channel": 1, "program": 4,
        }]})
        clock = MockMidiClock()
        reloaded = self._make_app(clock)
        self.assertEqual(reloaded.midi_clock.to_snapshot(), self.app.midi_clock.to_snapshot())
        self.assertEqual(clock.bpm, 98.0)
        self.assertEqual(clock.outputs, {_pattern("Syntakt"): (False, True)})

    def test_stale_clock_setup_loads(self):
        snapshot = MidiClockSnapshot.from_dict({"bpm": 1000, "targets": [
            {"device": "Gone", "port": "USB"},
            {"device": "Digitakt", "port": "DIN"},
            {"device": "Syntakt", "port": "USB", "channel": 99},
            {"device": "Digitakt", "port": "USB"},
            {"device": "Digitakt", "port": "USB"},
        ]})
        clock = MidiClock.from_snapshot(snapshot, _make_library())
        self.assertEqual(clock.bpm, 300.0)
        self.assertEqual([t.device.name for t in clock.targets], ["Digitakt"])

    def test_snapshot_round_trip(self):
        library = _make_library()
        clock = MidiClock(bpm=101.5, targets=[MidiClockTarget(
            library.get_device("Big Sky"), MidiPort("DIN", "Fireface*Port 2"), clock=True, transport=False,
            channel=2, program=7)])
        self.assertEqual(MidiClock.from_snapshot(clock.to_snapshot(), library), clock)


class _FakePort:
    def __init__(self, name):
        self.name = name


class _FakeJackClient:
    def __init__(self, inputs):
        self.inputs = inputs
        self.patterns = []

    def get_ports(self, name_pattern="", is_midi=False, is_output=False, is_input=False):
        self.patterns.append(name_pattern)
        return [_FakePort(n) for n in self.inputs if re.search(name_pattern, n)] if is_input else []


class TestJackMidiClockPorts(unittest.TestCase):
    def setUp(self):
        self.gateway = JackMidiClock()

    def test_pattern_is_escaped_and_star_is_a_wildcard(self):
        self.assertEqual(pattern_to_regex("Weird (Synth)+"), re.escape("Weird (Synth)+"))
        self.gateway._client = _FakeJackClient([
            "Weird (Synth)+:MIDI 1", "WeirdXSynth:MIDI 1",
            "a2j:Fireface UCX (23694932) [28] (playback): Fireface UCX (23694932) Port 1",
            "a2j:Fireface UCX (23694932) [28] (playback): Fireface UCX (23694932) Port 2",
            "midi-clock:Fireface MIDI 2",
        ])
        self.assertEqual(self.gateway._find_port("Weird (Synth)+"), "Weird (Synth)+:MIDI 1")
        self.assertEqual(self.gateway._find_port("Fireface*Port 2"),
                         "a2j:Fireface UCX (23694932) [28] (playback): Fireface UCX (23694932) Port 2")

    def test_multiple_matches_warn_once_and_use_first(self):
        self.gateway._client = _FakeJackClient([
            "Elektron Digitone:Elektron Digitone MIDI 1", "Elektron Digitone:Elektron Digitone MIDI 2"])
        with self.assertLogs("frangilive.midi.infrastructure.jack_midi_clock", "WARNING") as logs:
            for _ in range(3):
                port = self.gateway._find_port(_pattern("Digitone"))
        self.assertEqual(port, "Elektron Digitone:Elektron Digitone MIDI 1")
        self.assertEqual(len(logs.records), 1)

    def test_outputs_and_program_changes_need_known_patterns(self):
        self.gateway.configure_outputs(["A", "B"])
        with self.assertRaises(ValueError):
            self.gateway.set_outputs({"C": (True, True)})
        with self.assertRaises(ValueError):
            self.gateway.program_change("C", 1, 1)
        self.gateway.set_outputs({"B": (True, False)})
        self.gateway.program_change("B", 1, 1)  # Not running: nothing sent


class _FakeProcess:
    def __init__(self):
        self.lines = []
        self.stdin = self
        self.stdout = self

    def write(self, text):
        self.lines.append(text.strip())

    def flush(self):
        pass

    def readline(self):
        return "OK\n"


class TestJackMidiClockCommands(unittest.TestCase):
    def test_commands_address_output_indices(self):
        gateway = JackMidiClock()
        gateway.configure_outputs(["A", "B"])
        process = _FakeProcess()
        gateway._process = NativeLineProcess("midi-clock", process)
        gateway.set_bpm(99.5)
        gateway.set_outputs({"B": (True, False)})
        gateway.start_transport()
        gateway.stop_transport()
        gateway.program_change("B", 16, 127)
        self.assertEqual(process.lines, [
            "BPM 99.5", "OUTPUT 0 0 0", "OUTPUT 1 1 0", "START", "STOP", "PROGRAM 1 16 127"])
        with self.assertRaises(RuntimeError):
            gateway.configure_outputs(["A"])


class TestMidiClockUI(_Base):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def _widget(self):
        widget = GraphCanvas(MidiClockModel(self.app))
        widget.resize(1000, 520)
        self.panel = MidiWirePanel(self.app, widget)
        return widget, widget._calculate_node_rects()

    def test_clock_in_the_middle_and_devices_without_midi_disabled(self):
        widget, rects = self._widget()
        self.assertEqual(rects[CLOCK].center(), widget._canvas_center())
        self.assertEqual(widget._get_node_at_pos(rects[CLOCK].center()), CLOCK)
        self.assertIsNone(widget._get_node_at_pos(rects["Main LR"].center()))
        self.assertEqual(widget._get_node_at_pos(rects["Digitakt"].center()), "Digitakt")

    def test_drag_from_clock_connects_and_wire_panel_edits(self):
        widget, rects = self._widget()
        source, target = rects[CLOCK].center(), rects["Big Sky"].center()
        widget._handle_press(source)
        widget._handle_move(target)
        widget._handle_release(target)
        self.assertEqual([t.device.name for t in self.app.midi_clock.targets], ["Big Sky"])
        self.assertEqual(self.clock.outputs, {"Fireface*Port 2": (True, True)})
        self.assertTrue(self.panel.delete_button.isEnabled())
        self.assertIn("Big Sky", self.panel.target_label.text())

        self.panel.transport_button.click()
        self.assertEqual(self.clock.outputs, {"Fireface*Port 2": (True, False)})
        self.panel.channel_stepper.plus_button.click()
        self.assertEqual(self.clock.program_changes, [])
        for _ in range(2):
            self.panel.program_stepper.plus_button.click()
        self.assertEqual(self.clock.program_changes, [("Fireface*Port 2", 2, 1), ("Fireface*Port 2", 2, 2)])
        self.panel.program_stepper.minus_button.click()
        self.assertEqual(self.clock.program_changes[-1], ("Fireface*Port 2", 2, 1))

        # Turning the PC dial only shows the value: the program change is sent on release
        self.panel.program_stepper.show_dial()
        dial_popup = self.panel.program_stepper.dial_popup
        sent = len(self.clock.program_changes)
        dial_popup.dial.setSliderDown(True)
        for position in (10, 20, 30):
            dial_popup.dial.setSliderPosition(position)
        self.assertEqual(dial_popup.value_label.text(), "PC 30")
        self.assertEqual(len(self.clock.program_changes), sent)
        dial_popup.dial.setSliderDown(False)
        self.assertEqual(self.clock.program_changes[sent:], [("Fireface*Port 2", 2, 30)])
        self.assertEqual(self.panel.program_stepper.value(), 30)
        dial_popup.close()

        # Dragging to a device that already receives the clock, or between devices, does nothing
        widget._handle_press(source)
        widget._handle_move(target)
        self.assertEqual(widget._hover_invalid_target, "Big Sky")
        widget._handle_release(target)
        widget._handle_press(rects["Digitakt"].center())
        widget._handle_move(rects["Syntakt"].center())
        widget._handle_release(rects["Syntakt"].center())
        self.assertEqual(len(self.app.midi_clock.targets), 1)

        self.panel.delete_button.click()
        self.assertEqual(self.app.midi_clock.targets, [])
        self.assertFalse(self.panel.delete_button.isEnabled())

    def test_drag_the_selected_wire_end_to_another_device(self):
        widget, rects = self._widget()
        self.app.connect_midi_clock("Big Sky")
        self.app.set_midi_channel("Big Sky", 3)
        widget.select("Big Sky")
        handles = widget._selected_handles()
        self.assertEqual([is_source for is_source, _ in handles], [False])  # The clock is the only source
        end = handles[0][1]
        widget._handle_press(end)
        widget._handle_move(rects["Digitakt"].center())
        self.assertEqual(widget._hover_target, "Digitakt")
        widget._handle_release(rects["Digitakt"].center())
        self.assertEqual([(t.device.name, t.channel) for t in self.app.midi_clock.targets], [("Digitakt", 3)])
        self.assertEqual(widget.selected_key, "Digitakt")

    def test_tapping_wire_panel_keeps_selection(self):
        context = MidiContextWidget(app=self.app)
        context.resize(1000, 520)
        context.show()
        canvas, panel = context.canvas, context.wire_panel
        rects = canvas._calculate_node_rects()
        source, target = rects[CLOCK].center(), rects["Big Sky"].center()
        canvas._handle_press(source)
        canvas._handle_move(target)
        canvas._handle_release(target)
        selected = canvas.selected_key
        self.assertIsNotNone(selected)
        QTest.mouseClick(panel, Qt.MouseButton.LeftButton, pos=QPoint(panel.width() // 2, panel.height() - 120))
        QTest.mouseClick(panel.target_label, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
        self.assertEqual(canvas.selected_key, selected)
        context.close()

    def test_transport_bar(self):
        bar = TransportBar(app=self.app)
        button = bar.play_button
        self.assertEqual(button.text(), "Start")
        button.click()
        self.assertTrue(self.clock.playing)
        self.assertTrue(button.isChecked())
        self.assertEqual(button.text(), "Stop")
        button.click()
        self.assertFalse(self.clock.playing)
        self.assertFalse(button.isChecked())
        self.assertEqual(button.text(), "Start")
        bar.bpm_stepper.minus_button.click()
        self.assertEqual(self.clock.bpm, 119.0)
        self.assertEqual(self.app.midi_clock.bpm, 119.0)  # The project tempo

    def test_tapping_tempo_opens_dial(self):
        bar = TransportBar(app=self.app)
        bar.show()
        changes = []
        self.app.clock_changed.subscribe(lambda: changes.append(True))
        self.assertIsNone(bar.bpm_stepper.dial_popup)
        QTest.mouseClick(bar.bpm_stepper._label, Qt.MouseButton.LeftButton)
        dial_popup = bar.bpm_stepper.dial_popup
        self.assertTrue(dial_popup.isVisible())
        self.assertEqual(dial_popup.dial.value(), 120)

        dial_popup.dial.setValue(140)
        self.assertEqual(self.clock.bpm, 140.0)
        self.assertEqual(self.app.midi_clock.bpm, 140.0)
        self.assertEqual(bar.bpm_stepper.value(), 140)
        self.assertEqual(dial_popup.value_label.text(), "140 BPM")
        self.assertEqual(len(changes), 1)

        bar.bpm_stepper.plus_button.click()
        self.assertEqual(dial_popup.dial.value(), 141)
        dial_popup.close()
        bar.close()

    def test_wire_panel_is_a_left_column(self):
        context = MidiContextWidget(app=self.app)
        context.resize(1000, 520)
        context.show()
        panel, canvas = context.wire_panel.geometry(), context.canvas.geometry()
        self.assertEqual((panel.x(), panel.y(), panel.height()), (0, 0, context.height()))
        self.assertLess(panel.right(), canvas.left())
        self.assertEqual(canvas.right(), context.width() - 1)
        context.close()

    def test_paints(self):
        widget, _ = self._widget()
        self.app.connect_midi_clock("Digitakt")
        self.app.start_midi_transport()
        widget.grab()

    def test_main_widget_switches_context(self):
        main = MainWidget(app=self.app)
        main.resize(1024, 600)
        main.show()
        self.assertEqual(main.context, MainWidget.AUDIO)
        self.assertTrue(main.cue_sidebar.isVisible())
        main._context_buttons.button(MainWidget.MIDI).click()
        self.assertEqual(main.context, MainWidget.MIDI)
        self.assertTrue(main.midi_context.isVisible())
        self.assertTrue(main.cue_sidebar.isVisible())  # The cue sidebar stays visible in every context
        self.assertFalse(main.audio_context.isVisible())
        main.close()


if __name__ == "__main__":
    unittest.main()
