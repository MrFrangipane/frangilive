"""
Composition root: the only place that picks infrastructure and knows the startup order.

    config = default_config()
    app = build_app(config)   # Starts nothing
    start_app(app, config)    # Engine, matrix, clock, then the live cue
"""
import atexit
import sys
from dataclasses import dataclass
from pathlib import Path

from frangilive.app import FrangiliveApp
from frangilive.audio.interfaces.audio_engine import AudioEngineGateway
from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from frangilive.project.infrastructure.json_project_repository import JsonProjectRepository


@dataclass(frozen=True)
class AppConfig:
    audio_router: AudioRouterGateway
    audio_engine: AudioEngineGateway
    midi_clock: MidiClockGateway
    interface_name: str = "Fireface"
    buffer_size: int = 128
    connection_type: str = "USB"
    driver: str = "alsa"
    project_file: Path = Path("project.json")  # Relative to the working directory

    def engine_settings(self) -> dict:
        return {
            "interface_name": self.interface_name,
            "buffer_size": self.buffer_size,
            "connection_type": self.connection_type,
            "driver": self.driver,
        }


def select_adapters(platform: str = sys.platform) -> tuple[AudioRouterGateway, AudioEngineGateway, MidiClockGateway]:
    """JACK on Linux (the Pi), mocks elsewhere. One audio system plays both the router and the engine."""
    if platform == "linux":
        from frangilive.audio.infrastructure.jack_audio_system import JackAudioSystem
        from frangilive.midi.infrastructure.jack_midi_clock import JackMidiClock
        audio_system, midi_clock = JackAudioSystem(), JackMidiClock()
    else:
        from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
        from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
        audio_system, midi_clock = MockAudioSystem(), MockMidiClock()
    return audio_system, audio_system, midi_clock


def default_config(platform: str = sys.platform) -> AppConfig:
    audio_router, audio_engine, midi_clock = select_adapters(platform)
    return AppConfig(audio_router=audio_router, audio_engine=audio_engine, midi_clock=midi_clock)


def build_app(config: AppConfig, save_at_exit: bool = True) -> FrangiliveApp:
    """Wires the app. Starts nothing and recalls no cue: start_app() does that."""
    app = FrangiliveApp(
        device_repo=JsonDeviceRepository(),
        audio_router=config.audio_router,
        audio_engine=config.audio_engine,
        project_repo=JsonProjectRepository(config.project_file),
        midi_clock=config.midi_clock,
    )
    if save_at_exit:
        atexit.register(app.save_project)  # Safety net next to the UI's save on quit
    return app


def start_app(app: FrangiliveApp, config: AppConfig) -> None:
    """
    Startup sequence. The live cue is recalled last, and only here: program changes sent before the
    clock outputs run are dropped.
    """
    app.start_audio_engine(**config.engine_settings())
    app.empty_patch()
    app.start_clock_output()
    app.recall_live_cue()
