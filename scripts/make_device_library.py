import json
from dataclasses import asdict
from importlib.resources import files, as_file

from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.domain.device_library import DeviceLibrary


if __name__ == "__main__":
    device_library = DeviceLibrary(
        name="Frangilive",
        audio_instruments=[
            AudioInstrument(
                name="Microphone",
                outputs=[
                    AudioPort("Out", "system:capture_1"),
                ],
                icon_name="microphone.svg"
            ),
            AudioInstrument(
                name="Main LR",
                inputs=[
                    AudioPort("Main LR", "system:playback_1", "system:playback_2"),
                ],
                icon_name="main_lr.svg"
            ),
            AudioInstrument(
                name="MF-101",
                inputs=[
                    AudioPort("Main L", "system:playback_5"),
                ],
                outputs=[
                    AudioPort("Main L", "system:capture_2"),
                ],
                icon_name="mf-101.svg"
            ),
            AudioInstrument(
                name="MuRF",
                inputs=[
                    AudioPort("Main L", "system:playback_6"),
                ],
                outputs=[
                    AudioPort("Main LR", "system:capture_3", "system:capture_4"),
                ],
                icon_name="murf.svg"
            ),
            AudioInstrument(
                name="Digitakt",
                outputs=[
                    AudioPort("Main LR", "Digitakt:Main L", "Digitakt:Main R"),
                    AudioPort("Track 1", "Digitakt:Track 1"),
                    AudioPort("Track 2", "Digitakt:Track 2"),
                    AudioPort("Track 3", "Digitakt:Track 3"),
                    AudioPort("Track 4", "Digitakt:Track 4"),
                    AudioPort("Track 5", "Digitakt:Track 5"),
                    AudioPort("Track 6", "Digitakt:Track 6"),
                    AudioPort("Track 7", "Digitakt:Track 7"),
                    AudioPort("Track 8", "Digitakt:Track 8"),
                ],
                icon_name="digitakt.svg",
                midi_inputs=[MidiPort("USB", "Elektron Digitakt MIDI")],
            ),
            AudioInstrument(
                name="Syntakt",
                outputs=[
                    AudioPort("Main LR", "Syntakt:Main L", "Syntakt:Main R"),
                    AudioPort("Track 1", "Syntakt:Track  1"),
                    AudioPort("Track 2", "Syntakt:Track  2"),
                    AudioPort("Track 3", "Syntakt:Track  3"),
                    AudioPort("Track 4", "Syntakt:Track  4"),
                    AudioPort("Track 5", "Syntakt:Track  5"),
                    AudioPort("Track 6", "Syntakt:Track  6"),
                    AudioPort("Track 7", "Syntakt:Track  7"),
                    AudioPort("Track 8", "Syntakt:Track  8"),
                    AudioPort("Track 9", "Syntakt:Track  9"),
                    AudioPort("Track 10", "Syntakt:Track 10"),
                    AudioPort("Track 11", "Syntakt:Track 11"),
                    AudioPort("Track 12", "Syntakt:Track 12"),
                ],
                icon_name="syntakt.svg",
                midi_inputs=[MidiPort("USB", "Elektron Syntakt MIDI")],
            ),
            AudioInstrument(
                name="Digitone",
                outputs=[
                    AudioPort("Main LR", "Digitone:Main L", "Digitone:Main R"),
                    AudioPort("Track 1", "Digitone:Track 1 L", "Digitone:Track 1 R"),
                    AudioPort("Track 2", "Digitone:Track 2 L", "Digitone:Track 2 R"),
                    AudioPort("Track 3", "Digitone:Track 3 L", "Digitone:Track 3 R"),
                    AudioPort("Track 4", "Digitone:Track 4 L", "Digitone:Track 4 R"),
                ],
                icon_name="digitone.svg",
                midi_inputs=[MidiPort("USB", "Elektron Digitone MIDI")],
            ),
            AudioInstrument(
                name="Time Factor",
                inputs=[
                    AudioPort("Main L", "system:playback_3")
                ],
                outputs=[
                    AudioPort("Main LR", "system:capture_7", "system:capture_8")
                ],
                icon_name="time_factor.svg",
                # Fireface MIDI DIN output 1 is wired to the Time Factor MIDI DIN input
                midi_inputs=[MidiPort("DIN", "Fireface*Port 1")],
            ),
            AudioInstrument(
                name="Big Sky",
                inputs=[
                    AudioPort("Main L", "system:playback_4")
                ],
                outputs=[
                    AudioPort("Main LR", "system:capture_5", "system:capture_6")
                ],
                icon_name="big_sky.svg",
                # Fireface MIDI DIN output 2 is wired to the Big Sky MIDI DIN input
                midi_inputs=[MidiPort("DIN", "Fireface*Port 2")],
            )
        ]
    )

    # FIXME create a DeviceLibraryStore class
    resource_path = files("frangilive.resources").joinpath("devices.json")
    with as_file(resource_path) as p:
        with open(p, "w") as f:
            json.dump(asdict(device_library), f, indent=2)

        from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
        d = JsonDeviceRepository().load_library()
        assert d == device_library
        print("Device library successfully generated and verified.")
