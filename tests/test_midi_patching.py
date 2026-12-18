import json
import os
import re
import tempfile
import unittest
from pathlib import Path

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
from frangilive.midi.infrastructure.jack_midi_router import JackMidiRouter
from frangilive.midi.infrastructure.mock_midi_router import MockMidiRouter
from frangilive.patcher.domain.midi_connection import MidiConnection
from frangilive.ui.main_widget import MainWidget
from frangilive.ui.patcher.patcher_widget import PatcherWidget

os.environ["QT_QPA_PLATFORM"] = "offscreen"


def _pattern(name: str) -> str:
    return f"Elektron {name} MIDI"


def _make_library() -> DeviceLibrary:
    def elektron(name):
        return AudioInstrument(
            name=name,
            outputs=[AudioPort("Main LR", f"{name}:Main L", f"{name}:Main R")],
            midi_inputs=[MidiPort("USB", _pattern(name))],
            midi_outputs=[MidiPort("USB", _pattern(name))],
        )
    return DeviceLibrary(name="Test", audio_instruments=[
        AudioInstrument("Main LR", inputs=[AudioPort("Main LR", "system:playback_1", "system:playback_2")]),
        elektron("Digitakt"),
        elektron("Syntakt"),
        elektron("Digitone"),
    ])


class _Repo(DeviceRepository):
    def load_library(self) -> DeviceLibrary:
        return _make_library()


class _Base(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.cues_path = Path(self.temp_dir.name) / "cues.json"
        self.router = MockMidiRouter()
        self.app = self._make_app(self.router)

    def _make_app(self, router, auto_save=True):
        audio = MockAudioSystem()
        return FrangiliveApp(
            device_repo=_Repo(), audio_router=audio, audio_engine=audio,
            cue_repo=JsonCueRepository(self.cues_path), auto_save_cues_on_exit=auto_save, midi_router=router,
        )

    def tearDown(self):
        self.temp_dir.cleanup()


class TestMidiPatching(_Base):
    def test_instrument_midi_ports(self):
        library = _make_library()
        self.assertFalse(library.get_instrument("Main LR").has_midi)
        self.assertEqual([i.name for i in library.instruments_with_midi], ["Digitakt", "Syntakt", "Digitone"])
        with self.assertRaises(ValueError):
            library.get_instrument("Digitakt").get_midi_input("DIN")

    def test_connect_routes_patterns_and_rejects_duplicates_and_cycles(self):
        self.assertTrue(self.app.connect_midi("Digitakt", "USB", "Syntakt", "USB"))
        self.assertEqual(self.router.connections, {(_pattern("Digitakt"), _pattern("Syntakt"))})
        self.assertFalse(self.app.connect_midi("Digitakt", "USB", "Syntakt", "USB"))
        self.assertFalse(self.app.connect_midi("Syntakt", "USB", "Digitakt", "USB"))
        self.assertTrue(self.app.disconnect_midi("Digitakt", "USB", "Syntakt", "USB"))
        self.assertEqual(self.router.connections, set())
        self.assertEqual(self.app.midi_patcher.connections, [])

    def test_midi_is_independent_from_audio_and_cues(self):
        self.app.connect_midi("Digitakt", "USB", "Syntakt", "USB")
        self.assertEqual(self.app.patcher.connections, [])
        self.app.create_cue_from_current_patch()
        self.app.empty_patch()
        self.assertEqual(len(self.app.midi_patcher.connections), 1)

    def test_midi_connections_saved_immediately_and_reloaded(self):
        self.app.connect_midi("Digitakt", "USB", "Syntakt", "USB")
        data = json.loads(self.cues_path.read_text())
        self.assertEqual(data["midi_connections"], [{
            "source_instrument": "Digitakt", "source_port": "USB",
            "target_instrument": "Syntakt", "target_port": "USB",
        }])
        router = MockMidiRouter()
        reloaded = self._make_app(router, auto_save=False)
        self.assertEqual([c.to_snapshot() for c in reloaded.midi_patcher.connections],
                         [c.to_snapshot() for c in self.app.midi_patcher.connections])
        self.assertEqual(router.connections, {(_pattern("Digitakt"), _pattern("Syntakt"))})

    def test_legacy_and_stale_project_files_load(self):
        self.assertEqual(CueListSnapshot.from_dict({"cues": []}).midi_connections, ())
        snapshot = CueListSnapshot.from_dict({"cues": [], "midi_connections": [{
            "source_instrument": "Gone", "source_port": "USB",
            "target_instrument": "Syntakt", "target_port": "USB",
        }]})
        self.assertEqual(CueList.from_snapshot(snapshot, _make_library()).midi_connections, [])

    def test_snapshot_round_trip(self):
        library = _make_library()
        connection = MidiConnection(
            library.get_instrument("Digitone"), MidiPort("USB", _pattern("Digitone")),
            library.get_instrument("Digitakt"), MidiPort("USB", _pattern("Digitakt")),
        )
        self.assertEqual(connection.to_snapshot().to_connection(library), connection)


class _FakePort:
    def __init__(self, name):
        self.name = name


class _FakeJackClient:
    def __init__(self, outputs):
        self.outputs = outputs
        self.patterns = []

    def get_ports(self, name_pattern="", is_midi=False, is_output=False, is_input=False):
        self.patterns.append(name_pattern)
        return [_FakePort(n) for n in self.outputs if re.search(name_pattern, n)] if is_output else []


class TestJackMidiRouterPorts(unittest.TestCase):
    def setUp(self):
        self.router = JackMidiRouter()

    def test_pattern_is_escaped(self):
        self.router._client = _FakeJackClient(["Weird (Synth)+:MIDI 1", "WeirdXSynth:MIDI 1"])
        self.assertEqual(self.router._find_port("Weird (Synth)+", is_output=True), "Weird (Synth)+:MIDI 1")
        self.assertEqual(self.router._client.patterns, [re.escape("Weird (Synth)+")])

    def test_multiple_matches_warn_once_and_use_first(self):
        self.router._client = _FakeJackClient([
            "Elektron Digitone:Elektron Digitone MIDI 1", "Elektron Digitone:Elektron Digitone MIDI 2"])
        with self.assertLogs("frangilive.midi.infrastructure.jack_midi_router", "WARNING") as logs:
            for _ in range(3):
                port = self.router._find_port(_pattern("Digitone"), is_output=True)
        self.assertEqual(port, "Elektron Digitone:Elektron Digitone MIDI 1")
        self.assertEqual(len(logs.records), 1)

    def test_single_match_does_not_warn(self):
        self.router._client = _FakeJackClient(["Elektron Digitone:Elektron Digitone MIDI 1"])
        with self.assertNoLogs("frangilive.midi.infrastructure.jack_midi_router", "WARNING"):
            self.assertEqual(self.router._find_port(_pattern("Digitone"), is_output=True),
                             "Elektron Digitone:Elektron Digitone MIDI 1")


class TestMidiUI(_Base):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_devices_without_midi_are_disabled(self):
        widget = PatcherWidget(app=self.app, midi=True)
        widget.resize(800, 600)
        rects = widget._calculate_node_rects()
        self.assertIsNone(widget._get_device_at_pos(rects["Main LR"].center()))
        self.assertEqual(widget._get_device_at_pos(rects["Digitakt"].center()).name, "Digitakt")
        audio_widget = PatcherWidget(app=self.app)
        audio_widget.resize(800, 600)
        rects = audio_widget._calculate_node_rects()
        self.assertEqual(audio_widget._get_device_at_pos(rects["Main LR"].center()).name, "Main LR")

    def test_drag_connects_midi_and_delete_button_disconnects(self):
        widget = PatcherWidget(app=self.app, midi=True)
        widget.resize(800, 600)
        rects = widget._calculate_node_rects()
        source, target = rects["Digitakt"].center(), rects["Syntakt"].center()
        widget._handle_press(source)
        widget._handle_move(target)
        widget._handle_release(target)
        self.assertEqual([c.to_snapshot().to_dict() for c in self.app.midi_patcher.connections], [{
            "source_instrument": "Digitakt", "source_port": "USB",
            "target_instrument": "Syntakt", "target_port": "USB",
        }])
        self.assertEqual(self.app.patcher.connections, [])
        self.assertTrue(widget._wire_inspector.isHidden())
        self.assertTrue(widget._delete_wire_button.isEnabled())
        widget._delete_wire_button.click()
        self.assertEqual(self.app.midi_patcher.connections, [])
        self.assertFalse(widget._delete_wire_button.isEnabled())

    def test_main_widget_switches_context(self):
        main = MainWidget(app=self.app)
        main.resize(1024, 600)
        main.show()
        self.assertEqual(main.context, MainWidget.AUDIO)
        self.assertTrue(main.cue_widget.isVisible())
        main._context_buttons.button(MainWidget.MIDI).click()
        self.assertEqual(main.context, MainWidget.MIDI)
        self.assertTrue(main.midi_patcher_widget.isVisible())
        self.assertFalse(main.cue_widget.isVisible())
        self.assertFalse(main.patcher_widget.isVisible())
        main.close()


if __name__ == "__main__":
    unittest.main()
