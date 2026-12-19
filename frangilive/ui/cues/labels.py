"""Short texts for cues and their actions, shared by the cue sidebar and the cue editor."""
from dataclasses import dataclass

from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import (
    ApplyAudioPatch,
    CueAction,
    SendMidiProgramChange,
    SetTempo,
    StateKey,
)

PATCH_ICON = "plug"  # pyside6helpers icon names
TEMPO_ICON = "metronome"
PROGRAM_ICON = "pencil"
PROGRAM_LABEL = "PC"  # In item texts, not shown: rows draw icons


@dataclass(frozen=True)
class CueBadges:
    """The state a cue sets, one badge per action type. None: the cue doesn't set it."""
    cables: int | None = None
    bpm: float | None = None
    programs: int | None = None

    @property
    def cables_text(self) -> str:
        return "" if self.cables is None else str(self.cables)

    @property
    def bpm_text(self) -> str:
        return "" if self.bpm is None else f"{self.bpm:g}"

    @property
    def programs_text(self) -> str:
        return "" if self.programs is None else str(self.programs)

    @property
    def text(self) -> str:
        """'Patch 12  Tempo 128  PC×2', for item texts (not shown: rows draw icons)"""
        parts = []
        if self.cables is not None:
            parts.append(f"Patch {self.cables_text}")
        if self.bpm is not None:
            parts.append(f"Tempo {self.bpm_text}")
        if self.programs is not None:
            parts.append(f"{PROGRAM_LABEL}×{self.programs_text}")
        return "  ".join(parts)


def cue_badges(cue: Cue) -> CueBadges:
    patch = cue.patch
    tempo = cue.tempo
    programs = cue.program_changes
    return CueBadges(
        cables=len(patch.connections) if patch is not None else None,
        bpm=tempo.bpm if tempo is not None else None,
        programs=len(programs) if programs else None,
    )


def cue_title(index: int, cue: Cue) -> str:
    return f"{index + 1}. {cue.name}"


def cue_row_text(index: int, cue: Cue, live: bool = False, modified: bool = False) -> str:
    """'3. Verse  Patch 12  Tempo 128  PC×2 (live, modified)': item text, rows are drawn from item data"""
    badges = cue_badges(cue).text
    text = cue_title(index, cue) + (f"  {badges}" if badges else "")
    if live:
        text += " (live, modified)" if modified else " (live)"
    return text


def key_label(key: StateKey) -> str:
    """Capture toggle text: 'Patch', 'Tempo', 'Digitakt' (with the channel when not 1), next to key_icon."""
    match key:
        case ("patch",):
            return "Patch"
        case ("tempo",):
            return "Tempo"
        case ("pc", instrument, channel):
            return f"{instrument}" + (f" ch{channel}" if channel != 1 else "")
    return " ".join(str(part) for part in key)


def key_text(key: StateKey) -> str:
    """key_label for plain text, where no icon tells program changes apart: 'Digitakt program'"""
    return key_label(key) + (" program" if key[0] == "pc" else "")


def key_icon(key: StateKey) -> str | None:
    """pyside6helpers icon name for a capture toggle"""
    match key[0]:
        case "patch":
            return PATCH_ICON
        case "tempo":
            return TEMPO_ICON
        case "pc":
            return PROGRAM_ICON
    return None


def action_icon(action: CueAction) -> str | None:
    """pyside6helpers icon name"""
    match action:
        case ApplyAudioPatch():
            return PATCH_ICON
        case SetTempo():
            return TEMPO_ICON
        case SendMidiProgramChange():
            return PROGRAM_ICON
    return None


def action_summary(action: CueAction) -> str:
    match action:
        case ApplyAudioPatch(connections=connections):
            return f"Audio patch: {len(connections)} cable{'s' if len(connections) != 1 else ''}"
        case SetTempo(bpm=bpm):
            return f"Tempo {bpm:g} BPM"
        case SendMidiProgramChange(instrument=instrument, port=port, channel=channel, program=program):
            return f"{instrument.name} ({port.name}) ch {channel} → PC {program}"
    return type(action).__name__
