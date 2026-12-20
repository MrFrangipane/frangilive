"""
A fixed device library for tests, so they do not depend on the rig in scripts/make_device_library.py
(renaming or rewiring a device there must not break UI tests). Tests that validate the shipped rig on purpose
(devices.json, icons) use JsonDeviceRepository instead.

Layout-sensitive tests rely on the device order and port counts below: change them with care.
"""
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.interfaces.device_repository import DeviceRepository


def _elektron(name: str, tracks: list[AudioPort], icon_name: str) -> AudioInstrument:
    return AudioInstrument(
        name=name,
        outputs=[AudioPort("Main LR", f"{name}:Main L", f"{name}:Main R"), *tracks],
        icon_name=icon_name,
        midi_inputs=[MidiPort("USB", f"Elektron {name} MIDI")],
    )


def make_test_library() -> DeviceLibrary:
    """A new library each call: tests mutate instruments (default ports)."""
    return DeviceLibrary(name="Test", audio_instruments=[
        AudioInstrument(
            "Microphone", outputs=[AudioPort("Out", "system:capture_1")], icon_name="microphone.svg"),
        AudioInstrument(
            "Main LR", inputs=[AudioPort("Main LR", "system:playback_1", "system:playback_2")],
            icon_name="main_lr.svg"),
        AudioInstrument(
            "MF-101", inputs=[AudioPort("Main L", "system:playback_5")],
            outputs=[AudioPort("Main L", "system:capture_2")], icon_name="mf-101.svg"),
        AudioInstrument(
            "MuRF", inputs=[AudioPort("Main L", "system:playback_6")],
            outputs=[AudioPort("Main LR", "system:capture_3", "system:capture_4")], icon_name="murf.svg"),
        _elektron("Digitakt", [AudioPort(f"Track {n}", f"Digitakt:Track {n}") for n in range(1, 9)],
                  "digitakt.svg"),
        _elektron("Syntakt", [AudioPort(f"Track {n}", f"Syntakt:Track {n:2d}") for n in range(1, 13)],
                  "syntakt.svg"),
        _elektron("Digitone", [AudioPort(f"Track {n}", f"Digitone:Track {n} L", f"Digitone:Track {n} R")
                               for n in range(1, 5)], "digitone.svg"),
        AudioInstrument(
            "Time Factor", inputs=[AudioPort("Main L", "system:playback_3")],
            outputs=[AudioPort("Main LR", "system:capture_7", "system:capture_8")], icon_name="time_factor.svg",
            midi_inputs=[MidiPort("DIN", "Fireface*Port 1")]),
        AudioInstrument(
            "Big Sky", inputs=[AudioPort("Main L", "system:playback_4")],
            outputs=[AudioPort("Main LR", "system:capture_5", "system:capture_6")], icon_name="big_sky.svg",
            midi_inputs=[MidiPort("DIN", "Fireface*Port 2")]),
    ])


class FixtureDeviceRepository(DeviceRepository):
    def load_library(self) -> DeviceLibrary:
        return make_test_library()
