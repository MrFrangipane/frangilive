import sys
import logging
import threading
from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
from frangilive.app import FrangiliveApp

if sys.platform == "linux":
    from frangilive.audio.infrastructure.jack_audio_system import JackAudioSystem
    from frangilive.midi.infrastructure.jack_midi_router import JackMidiRouter
    audio_system = JackAudioSystem()
    midi_router = JackMidiRouter()
else:
    from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
    from frangilive.midi.infrastructure.mock_midi_router import MockMidiRouter
    audio_system = MockAudioSystem()
    midi_router = MockMidiRouter()

logging.basicConfig(level=logging.INFO)

app = FrangiliveApp(
    device_repo=JsonDeviceRepository(),
    audio_router=audio_system,
    audio_engine=audio_system,
    midi_router=midi_router,
    auto_save_cues_on_exit=False,
)

#
# AUDIO ENGINE
#
app.manage_engine.start_engine(
    interface_name="Fireface",
    buffer_size=128,
    driver="alsa",
    connection_type="USB"
)

#
# DEMO PATCH
#
app.connect("Digitakt", "Track 8", "MF-101", "Main L")
app.connect("Syntakt", "Main LR", "MF-101", "Main L")

app.connect("MF-101", "Main L", "Time Factor", "Main L")

app.connect("Digitone", "Main LR", "Big Sky", "Main L")
app.connect("Syntakt", 'Track 12', "Big Sky", "Main L")

app.connect("Syntakt", 'Track 11', "MuRF", "Main L")

app.connect("Big Sky", "Main LR", "Main LR", "Main LR")
app.connect("Digitakt", "Main LR", "Main LR", "Main LR")
app.connect("MuRF", "Main LR", "Main LR", "Main LR")
app.connect("Time Factor", "Main LR", "Main LR", "Main LR")

#
# MIDI
#
app.midi_router.start()
app.connect_midi("Digitakt", "USB", "Syntakt", "USB")
app.connect_midi("Digitakt", "USB", "Digitone", "USB")

print("Press Ctrl-C to exit")
try:
    threading.Event().wait()
except KeyboardInterrupt:
    app.midi_router.stop()
