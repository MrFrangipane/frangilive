from dataclasses import dataclass


@dataclass(frozen=True)
class MidiPort:
    """
    A device MIDI input. `pattern` is plain text found in the JACK MIDI port name, where `*`
    matches any characters, e.g. "Elektron Digitakt MIDI" or "Fireface*Port 1".
    """
    name: str
    pattern: str
