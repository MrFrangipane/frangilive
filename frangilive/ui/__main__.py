import logging
import sys

from PySide6.QtWidgets import QApplication
from pyside6helpers.main_window import MainWindow
from pyside6helpers import css

from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
from frangilive.midi.infrastructure.mido_midi_gateway import MidoMidiGateway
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

from frangilive.ui.main_widget import MainWidget


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    #
    # App
    frangilive_app = FrangiliveApp(
        device_repo=JsonDeviceRepository(),
        audio_router=audio_system,
        audio_engine=audio_system,
        midi_gateway=MidoMidiGateway(),
        midi_router=midi_router,
    )

    # Start the audio engine
    frangilive_app.manage_engine.start_engine(
        buffer_size=128,
        connection_type="USB",
        driver="alsa",
        interface_name="Fireface"
    )
    frangilive_app.manage_connections.clear_all_connections()
    if frangilive_app.cue_list.current_cue is not None:
        frangilive_app.manage_connections.apply_connections(frangilive_app.cue_list.current_cue.connections)
    frangilive_app.midi_router.start()

    #
    # Ui
    app = QApplication(sys.argv)
    app.setApplicationName("Frangilive")
    app.setOrganizationName("Frangitron")
    app.aboutToQuit.connect(frangilive_app.save_cues)
    css.load_onto(app, "dark-touch.qss")

    main_container = MainWidget(app=frangilive_app)

    window = MainWindow()
    if sys.platform != "linux":
        window.resize(1024, 600)
    window.setCentralWidget(main_container)
    if sys.platform == "linux":
        window.showFullScreen()
    else:
        window.show()

    sys.exit(app.exec())
