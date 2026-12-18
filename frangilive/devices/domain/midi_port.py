from dataclasses import dataclass


@dataclass(frozen=True)
class MidiPort:
    """A USB MIDI port, resolved at runtime against JACK MIDI port names with a regex `pattern`."""
    name: str
    pattern: str
