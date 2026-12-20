import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue_list import CueList, CueListSnapshot
from frangilive.cues.infrastructure.json_cue_repository import JsonCueRepository
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockTarget
from frangilive.midi.infrastructure.jack_midi_clock import JackMidiClock, pattern_to_regex
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.ui.main_widget import MainWidget
from frangilive.ui.midi.midi_clock_widget import CLOCK_NODE, MidiClockWidget
from frangilive.ui.midi.midi_context_widget import MidiContextWidget, MidiWirePanel
from frangilive.ui.midi.transport_bar import TransportBar

os.environ["QT_QPA_PLATFORM"] = "offscreen"


def _pattern(name: str) -> str:
    return f"Elektron {name} MIDI"


def _make_library() -> DeviceLibrary:
    def elektron(name):
        return AudioInstrument(
            name=name,
            outputs=[AudioPort("Main LR", f"{name}:Main L", f"{name}:Main R")],
            midi_inputs=[MidiPort("USB", _pattern(name))],
        )
    return DeviceLibrary(name="Test", audio_instruments=[
        AudioInstrument("Main LR", inputs=[AudioPort("Main LR", "system:playback_1", "system:playback_2")]),
        elektron("Digitakt"),
        elektron("Syntakt"),
        AudioInstrument("Big Sky", inputs=[AudioPort("Main L", "system:playback_4")],
                        midi_inputs=[MidiPort("DIN", "Fireface*Port 2")]),
    ])


class _Repo(DeviceRepository):
    def load_library(self) -> DeviceLibrary:
        return _make_library()


class _Base(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.cues_path = Path(self.temp_dir.name) / "cues.json"
        self.clock = MockMidiClock()
        self.app = self._make_app(self.clock)

    def _make_app(self, clock, auto_save=True):
        audio = MockAudioSystem()
        return FrangiliveApp(
            device_repo=_Repo(), audio_router=audio, audio_engine=audio,
            cue_repo=JsonCueRepository(self.cues_path), auto_save_cues_on_exit=auto_save, midi_clock=clock,
        )

    def tearDown(self):
        self.temp_dir.cleanup()


class TestMidiClock(_Base):
    def test_outputs_are_device_midi_inputs(self):
        library = _make_library()
        self.assertFalse(library.get_instrument("Main LR").has_midi)
        self.assertEqual([i.name for i in library.instruments_with_midi], ["Digitakt", "Syntakt", "Big Sky"])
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

    def test_transport_tempo_and_program_change(self):
        self.app.connect_midi_clock("Big Sky")
        self.assertEqual(self.app.set_midi_bpm(500), 300.0)
        self.assertEqual(self.app.set_midi_bpm(92.25), 92.2)
        self.assertEqual(self.clock.bpm, 92.2)
        self.app.start_midi_transport()
        self.assertTrue(self.clock.playing and self.app.manage_midi_clock.playing)
        self.app.stop_midi_transport()
        self.assertFalse(self.clock.playing or self.app.manage_midi_clock.playing)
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
        data = json.loads(self.cues_path.read_text())
        self.assertEqual(data["midi_clock"], {"bpm": 98.0, "targets": [{
            "instrument": "Syntakt", "port": "USB", "clock": False, "transport": True, "channel": 1, "program": 4,
        }]})
        clock = MockMidiClock()
        reloaded = self._make_app(clock, auto_save=False)
        self.assertEqual(reloaded.midi_clock.to_snapshot(), self.app.midi_clock.to_snapshot())
        self.assertEqual(clock.bpm, 98.0)
        self.assertEqual(clock.outputs, {_pattern("Syntakt"): (False, True)})

    def test_legacy_and_stale_project_files_load(self):
        legacy = CueListSnapshot.from_dict({"cues": [], "midi_connections": [{
            "source_instrument": "Digitakt", "source_port": "USB",
            "target_instrument": "Syntakt", "target_port": "USB"}]})
        self.assertEqual(legacy.midi_clock.targets, ())
        snapshot = CueListSnapshot.from_dict({"cues": [], "midi_clock": {"bpm": 1000, "targets": [
            {"instrument": "Gone", "port": "USB"},
            {"instrument": "Digitakt", "port": "DIN"},
            {"instrument": "Syntakt", "port": "USB", "channel": 99},
            {"instrument": "Digitakt", "port": "USB"},
            {"instrument": "Digitakt", "port": "USB"},
        ]}})
        clock = CueList.from_snapshot(snapshot, _make_library()).midi_clock
        self.assertEqual(clock.bpm, 300.0)
        self.assertEqual([t.instrument.name for t in clock.targets], ["Digitakt"])

    def test_snapshot_round_trip(self):
        library = _make_library()
        clock = MidiClock(bpm=101.5, targets=[MidiClockTarget(
            library.get_instrument("Big Sky"), MidiPort("DIN", "Fireface*Port 2"), clock=True, transport=False,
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
        gateway._process = _FakeProcess()
        gateway.set_bpm(99.5)
        gateway.set_outputs({"B": (True, False)})
        gateway.start_transport()
        gateway.stop_transport()
        gateway.program_change("B", 16, 127)
        self.assertEqual(gateway._process.lines, [
            "BPM 99.5", "OUTPUT 0 0 0", "OUTPUT 1 1 0", "START", "STOP", "PROGRAM 1 16 127"])
        with self.assertRaises(RuntimeError):
            gateway.configure_outputs(["A"])


class TestMidiClockUI(_Base):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def _widget(self):
        widget = MidiClockWidget(app=self.app)
        widget.resize(1000, 520)
        self.panel = MidiWirePanel(self.app, widget)
        return widget, widget._calculate_node_rects()

    def test_clock_in_the_middle_and_devices_without_midi_disabled(self):
        widget, rects = self._widget()
        self.assertEqual(rects[CLOCK_NODE.name].center(), widget._canvas_center())
        self.assertIs(widget._get_device_at_pos(rects[CLOCK_NODE.name].center()), CLOCK_NODE)
        self.assertIsNone(widget._get_device_at_pos(rects["Main LR"].center()))
        self.assertEqual(widget._get_device_at_pos(rects["Digitakt"].center()).name, "Digitakt")

    def test_drag_from_clock_connects_and_wire_panel_edits(self):
        widget, rects = self._widget()
        source, target = rects[CLOCK_NODE.name].center(), rects["Big Sky"].center()
        widget._handle_press(source)
        widget._handle_move(target)
        widget._handle_release(target)
        self.assertEqual([t.instrument.name for t in self.app.midi_clock.targets], ["Big Sky"])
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

        # Dragging to a device that already receives the clock, or between devices, does nothing
        widget._handle_press(source)
        widget._handle_move(target)
        self.assertEqual(widget._hover_invalid_target_device.name, "Big Sky")
        widget._handle_release(target)
        widget._handle_press(rects["Digitakt"].center())
        widget._handle_move(rects["Syntakt"].center())
        widget._handle_release(rects["Syntakt"].center())
        self.assertEqual(len(self.app.midi_clock.targets), 1)

        self.panel.delete_button.click()
        self.assertEqual(self.app.midi_clock.targets, [])
        self.assertFalse(self.panel.delete_button.isEnabled())

    def test_tapping_wire_panel_keeps_selection(self):
        context = MidiContextWidget(app=self.app)
        context.resize(1000, 520)
        context.show()
        canvas, panel = context.canvas, context.wire_panel
        rects = canvas._calculate_node_rects()
        source, target = rects[CLOCK_NODE.name].center(), rects["Big Sky"].center()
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
        bar.changed.connect(lambda: changes.append(True))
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
        self.assertTrue(main.cue_widget.isVisible())
        main._context_buttons.button(MainWidget.MIDI).click()
        self.assertEqual(main.context, MainWidget.MIDI)
        self.assertTrue(main.midi_context.isVisible())
        self.assertTrue(main.cue_widget.isVisible())  # The cue sidebar stays visible in every context
        self.assertFalse(main.audio_context.isVisible())
        main.close()


if __name__ == "__main__":
    unittest.main()
