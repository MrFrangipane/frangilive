import unittest

from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import ApplyAudioPatch, SetTempo
from frangilive.cues.domain.cue_list import CueList
from tests.app_fixtures import InMemoryCueRepository, add_cue, make_app

PATCH, CLOCK, CUES, LIVE = "patch", "clock", "cues", "live"
RECALL = [LIVE, CUES, PATCH, CLOCK]


class TestAppEvents(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryCueRepository()
        self.app = make_app(cue_repo=self.repo)
        self.events: list[str] = []
        for name, event in ((PATCH, self.app.patch_changed), (CLOCK, self.app.clock_changed),
                            (CUES, self.app.cues_changed), (LIVE, self.app.live_changed)):
            event.subscribe(lambda n=name: self.events.append(n))
        digitakt = self.app.device_library.get_instrument("Digitakt")
        main_lr = self.app.device_library.get_instrument("Main LR")
        self.key = ("Digitakt", digitakt.get_default_output().name, "Main LR", main_lr.get_default_input().name)

    def emitted(self, command) -> list[str]:
        self.events.clear()
        command()
        return list(self.events)

    def test_patch_commands(self):
        app = self.app
        self.assertEqual(self.emitted(lambda: app.connect(*self.key)), [PATCH])
        self.assertEqual(self.emitted(lambda: app.connect(*self.key)), [])  # Already there: nothing changed
        self.assertEqual(self.emitted(lambda: app.set_connection_level(*self.key, -6.0)), [PATCH])
        self.assertEqual(self.emitted(lambda: app.set_connection_level("Nope", "x", "Main LR", "y", 0.0)), [])
        connection = app.connections[0]
        output = next(p for p in connection.source_instrument.outputs if p != connection.source_port)
        self.assertEqual(self.emitted(
            lambda: app.set_connection_ports(connection, output.name, connection.target_port.name)), [PATCH])
        self.assertEqual(self.emitted(lambda: app.disconnect(*self.key)), [])  # Moved: the old ports are free
        self.assertEqual(self.emitted(app.empty_patch), [PATCH])
        self.assertEqual(self.emitted(app.clear_connections), [PATCH])

    def test_midi_commands(self):
        app = self.app
        self.assertEqual(self.emitted(lambda: app.connect_midi_clock("Digitakt")), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.connect_midi_clock("Digitakt")), [])
        self.assertEqual(self.emitted(lambda: app.set_midi_clock_flags("Digitakt", transport=False)), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.set_midi_channel("Digitakt", 17)), [])
        self.assertEqual(self.emitted(lambda: app.set_midi_channel("Digitakt", 2)), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.send_midi_program_change("Digitakt", 4)), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.send_program_change_to("Syntakt", 3, 9)), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.send_program_change_to("Main LR", 1, 9)), [])
        self.assertEqual(self.emitted(lambda: app.set_midi_bpm(99)), [CLOCK])
        self.assertEqual(self.emitted(app.start_midi_transport), [CLOCK])
        self.assertEqual(self.emitted(app.stop_midi_transport), [CLOCK])
        self.assertEqual(self.emitted(lambda: app.disconnect_midi_clock("Digitakt")), [CLOCK])

    def test_playback_commands(self):
        app = self.app
        for name in ("A", "B", "C"):
            add_cue(app, Cue(name, actions=[SetTempo(100)]))
        self.assertEqual(self.emitted(lambda: app.select_cue(1)), [CUES])
        self.assertEqual(self.emitted(lambda: app.select_cue(9)), [])
        self.assertEqual(self.emitted(app.go), RECALL)
        self.assertEqual(self.emitted(lambda: app.jump_to_cue(2)), RECALL)
        self.assertEqual(self.emitted(app.go), [])  # End of the list: nothing to fire
        self.assertEqual(self.emitted(app.go_to_previous_cue), RECALL)
        self.assertEqual(self.emitted(app.go_to_first_cue), RECALL)
        self.assertEqual(self.emitted(app.recall_live_cue), RECALL)

    def test_recall_without_a_live_cue_emits_nothing(self):
        self.assertEqual(self.emitted(self.app.recall_live_cue), [])
        self.assertEqual(self.emitted(self.app.go), [])

    def test_editing_commands(self):
        app = self.app
        self.assertEqual(self.emitted(lambda: app.create_cue(name="A")), [CUES, LIVE])
        cue = app.cues.live_cue
        self.assertEqual(self.emitted(app.save_live_cue), [CUES])
        self.assertEqual(self.emitted(lambda: app.add_cue_action(cue, SetTempo(90))), [CUES])
        self.assertEqual(self.emitted(lambda: app.replace_cue_action(cue, len(cue.actions) - 1, SetTempo(91))),
                         [CUES])
        self.assertEqual(self.emitted(lambda: app.replace_cue_action(cue, 99, SetTempo(91))), [])
        self.assertEqual(self.emitted(lambda: app.move_cue_action(cue, 0, len(cue.actions) - 1)), [CUES])
        self.assertEqual(self.emitted(lambda: app.remove_cue_action(cue, 0)), [CUES])
        self.assertEqual(self.emitted(lambda: app.remove_cue_action(cue, 99)), [])
        self.assertEqual(self.emitted(lambda: app.rename_cue(cue, "Intro")), [CUES])
        self.assertEqual(self.emitted(lambda: app.set_cue_color(cue, CueColor.GREEN)), [CUES])

    def test_delete(self):
        app = self.app
        add_cue(app, Cue("A", actions=[ApplyAudioPatch(())]))
        add_cue(app, Cue("B"))
        app.go()  # Live: A, standby: B
        self.assertEqual(self.emitted(app.delete_cue), [CUES])  # Standby B: the live cue stays
        self.assertEqual(self.emitted(app.delete_cue), [CUES, LIVE, PATCH, CLOCK])  # Live A: nothing left
        self.assertEqual(self.emitted(app.delete_cue), [])

    def test_load_cues(self):
        self.repo.save_cues(CueList(cues=[Cue("Loaded")], live_index=0))
        self.assertEqual(self.emitted(self.app.load_cues), RECALL)

    def test_queries_emit_nothing(self):
        app = self.app
        self.assertEqual(self.emitted(lambda: (app.connections, app.cues, app.live_state(), app.live_bpm,
                                               app.is_playing, app.is_live_cue_modified(), app.capture_keys(),
                                               app.save_cues())), [])


if __name__ == "__main__":
    unittest.main()
