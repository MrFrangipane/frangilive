"""Short texts for cues and their actions, shared by the cue sidebar and the cue editor."""
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import (
    ApplyAudioPatch,
    CueAction,
    SendMidiProgramChange,
    SetTempo,
    StateKey,
)

PATCH_ICON = "🔌"
TEMPO_ICON = "♩"
PROGRAM_ICON = "PC"
LIVE_MARK = "▶"
MODIFIED_MARK = "●"


def cue_badges(cue: Cue) -> str:
    """'🔌12  ♩128  PC×2': the state the cue sets, one badge per action type."""
    badges = []
    if (patch := cue.patch) is not None:
        badges.append(f"{PATCH_ICON}{len(patch.connections)}")
    if (tempo := cue.tempo) is not None:
        badges.append(f"{TEMPO_ICON}{tempo.bpm:g}")
    if programs := cue.program_changes:
        badges.append(f"{PROGRAM_ICON}×{len(programs)}")
    return "  ".join(badges)


def cue_title(index: int, cue: Cue) -> str:
    return f"{index + 1}. {cue.name}"


def cue_row_mark(live: bool = False, modified: bool = False) -> str:
    """'▶●' for a modified live cue, '▶' for the live cue, '' otherwise."""
    return (LIVE_MARK if live else "") + (MODIFIED_MARK if live and modified else "")


def cue_row_body(index: int, cue: Cue) -> str:
    """'3. Verse  🔌12  ♩128  PC×2'"""
    badges = cue_badges(cue)
    return cue_title(index, cue) + (f"  {badges}" if badges else "")


def cue_row_text(index: int, cue: Cue, live: bool = False, modified: bool = False) -> str:
    """'▶● 3. Verse  🔌12  ♩128  PC×2'"""
    mark = cue_row_mark(live, modified)
    body = cue_row_body(index, cue)
    return f"{mark} {body}" if mark else body


def key_label(key: StateKey) -> str:
    """Capture toggle text: 'Patch', 'Tempo', 'PC Digitakt' (with the channel when not 1)."""
    match key:
        case ("patch",):
            return "Patch"
        case ("tempo",):
            return "Tempo"
        case ("pc", instrument, channel):
            return f"PC {instrument}" + (f" ch{channel}" if channel != 1 else "")
    return " ".join(str(part) for part in key)


def action_icon(action: CueAction) -> str:
    match action:
        case ApplyAudioPatch():
            return PATCH_ICON
        case SetTempo():
            return TEMPO_ICON
        case SendMidiProgramChange():
            return PROGRAM_ICON
    return "?"


def action_summary(action: CueAction) -> str:
    match action:
        case ApplyAudioPatch(connections=connections):
            return f"Audio patch: {len(connections)} cable{'s' if len(connections) != 1 else ''}"
        case SetTempo(bpm=bpm):
            return f"Tempo {bpm:g} BPM"
        case SendMidiProgramChange(instrument=instrument, port=port, channel=channel, program=program):
            return f"{instrument.name} ({port.name}) ch {channel} → PC {program}"
    return type(action).__name__
