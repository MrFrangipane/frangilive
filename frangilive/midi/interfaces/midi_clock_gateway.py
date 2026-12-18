from abc import ABC, abstractmethod


class MidiClockGateway(ABC):
    """
    Sends MIDI clock, transport and program changes to device MIDI inputs.
    Each output is identified by its pattern: plain text found in the device's JACK MIDI port name,
    where `*` matches any characters (e.g. "Fireface*Port 1").
    """

    @abstractmethod
    def configure_outputs(self, patterns: list[str]) -> None:
        """Declares every output, before start()."""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    @abstractmethod
    def set_bpm(self, bpm: float) -> None:
        pass

    @abstractmethod
    def set_outputs(self, outputs: dict[str, tuple[bool, bool]]) -> None:
        """Pattern -> (clock, transport). Outputs not listed send nothing but program changes."""

    @abstractmethod
    def start_transport(self) -> None:
        pass

    @abstractmethod
    def stop_transport(self) -> None:
        pass

    @abstractmethod
    def program_change(self, pattern: str, channel: int, program: int) -> None:
        """Channel 1-16, program 0-127."""
