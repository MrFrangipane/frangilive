from frangilive.cues.domain.cue_action import (
    PATCH_KEY,
    TEMPO_KEY,
    ApplyAudioPatch,
    CueAction,
    SendMidiProgramChange,
    SetTempo,
    StateKey,
)
from frangilive.live.domain.live_state import LiveState


def live_actions(live: LiveState) -> dict[StateKey, CueAction]:
    """
    What plays now, as the state actions a cue would hold: the last program per device channel, the live
    tempo and the patch. What capture records, and what the modified indicator compares with the live cue.
    """
    actions: dict[StateKey, CueAction] = {}
    for sent in live.programs.values():
        action = SendMidiProgramChange(sent.device, sent.port, sent.channel, sent.program)
        actions[action.state_key()] = action
    actions[TEMPO_KEY] = SetTempo(live.bpm)
    actions[PATCH_KEY] = ApplyAudioPatch(live.patch.connections)
    return actions
