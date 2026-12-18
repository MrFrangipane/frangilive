from dataclasses import dataclass


@dataclass(frozen=True)
class MidiPort:
    """
    A USB MIDI port. `pattern` is plain text found in the JACK MIDI port name,
    e.g. "Elektron Digitakt MIDI" (regex characters are escaped by the router).
    """
    name: str
    pattern: str
