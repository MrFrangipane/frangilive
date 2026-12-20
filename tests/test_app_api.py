import unittest

from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import PATCH_KEY, TEMPO_KEY, SetTempo
from frangilive.cues.domain.cue_list import CueList, CueListView
from frangilive.live.domain.live_state import LiveStateView
from frangilive.project.domain.project import Project
from tests.app_fixtures import InMemoryProjectRepository, add_cue, make_app


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryProjectRepository()
        self.app = make_app(project_repo=self.repo)
        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")
        self.app.connect("Digitakt", digitakt.get_default_output().name, "Main LR", main_lr.get_default_input().name)

    def test_use_cases_and_mutable_domain_are_private(self):
        public = {name for name in vars(self.app) if not name.startswith("_")}
        self.assertEqual(public, {"patch_changed", "clock_changed", "cues_changed", "live_changed"})
        for name in ("patcher", "cue_list", "manage_cues", "manage_connections", "manage_midi_clock",
                     "manage_engine", "midi_clock_gateway", "project", "project_repo", "device_repo", "live_state"):
            self.assertFalse(hasattr(self.app, name), name)

    def test_live_view_is_read_only_and_follows_the_app(self):
        live = self.app.live
        self.assertIsInstance(live, LiveStateView)
        for name in ("patch", "bpm", "playing"):
            with self.assertRaises(AttributeError):
                setattr(live, name, None)
        with self.assertRaises(AttributeError):
            live.record_program  # noqa: B018
        self.app.send_program_change_to("Digitakt", 3, 9)
        self.app.start_midi_transport()
        self.assertTrue(live.playing)  # A view: no need to read app.live again
        self.assertEqual(live.last_program("Digitakt", 3), 9)
        with self.assertRaises(TypeError):
            live.programs[("Digitakt", 3)] = None

    def test_patch_is_an_immutable_value(self):
        patch = self.app.live.patch
        self.assertIsInstance(patch.connections, tuple)
        self.app.empty_patch()
        self.assertEqual(len(patch.connections), 1)
        self.assertEqual(self.app.live.patch.connections, ())

    def test_patch_queries(self):
        self.assertEqual(len(self.app.live.patch.between("Digitakt", "Main LR")), 1)
        self.assertEqual(self.app.live.patch.between("Main LR", "Digitakt"), [])
        self.assertTrue(self.app.live.patch.would_create_cycle_between("Main LR", "Digitakt"))
        self.assertFalse(self.app.live.patch.would_create_cycle_between("Digitakt", "Main LR"))

    def test_set_connection_ports(self):
        connection = self.app.live.patch.connections[0]
        output = next(p for p in connection.source_device.outputs if p != connection.source_port)
        self.assertTrue(self.app.set_connection_ports(connection, output.name, connection.target_port.name))
        self.assertEqual(self.app.live.patch.connections[0].source_port, output)
        self.assertFalse(self.app.set_connection_ports(connection, output.name, connection.target_port.name))  # Gone

    def test_move_connection_keeps_its_level(self):
        connection = self.app.live.patch.connections[0]
        self.app.set_connection_level(connection, -6.0)
        syntakt = self.app.device_library.get_device("Syntakt")
        output = syntakt.get_default_output().name
        target = connection.target_port.name
        self.assertTrue(self.app.move_connection(connection, "Syntakt", output, "Main LR", target))
        moved = self.app.live.patch.connections[0]
        self.assertEqual((moved.source_device, moved.level_db), (syntakt, -6.0))
        self.assertFalse(self.app.move_connection(connection, "Syntakt", output, "Main LR", target))  # Gone
        self.assertFalse(self.app.move_connection(moved, "Main LR", "Nope", "Main LR", target))
        self.assertEqual(self.app.live.patch.connections, (moved,))

    def test_connection_commands_find_connections_by_ports(self):
        connection = self.app.live.patch.connections[0]
        self.assertTrue(self.app.set_connection_level(connection, -6.0))
        self.assertTrue(self.app.set_connection_level(connection, -3.0))  # Read before the change: same ports
        self.assertEqual(self.app.live.patch.connections[0].level_db, -3.0)
        self.assertTrue(self.app.disconnect(connection))
        self.assertFalse(self.app.disconnect(connection))
        self.assertEqual(self.app.live.patch.connections, ())

    def test_cue_list_view_is_read_only(self):
        add_cue(self.app, Cue("A"))
        add_cue(self.app, Cue("B"))
        cues = self.app.cues
        self.assertIsInstance(cues, CueListView)
        self.assertEqual([c.name for c in cues], ["A", "B"])
        self.assertEqual((len(cues), cues.live_index, cues.standby_index), (2, None, 0))
        self.assertIs(cues.standby_cue, cues[0])
        self.assertEqual(cues.index_of(cues[1]), 1)
        for mutator in ("add_cue", "remove_cue", "go", "jump", "select", "clear", "cues"):
            self.assertFalse(hasattr(cues, mutator), mutator)
        with self.assertRaises(AttributeError):
            cues.live_index = 1

        self.app.go()
        self.assertEqual((cues.live_index, cues.live_cue.name), (0, "A"))  # A view: follows the app

    def test_live_actions(self):
        self.assertEqual(set(self.app.live_actions()), {PATCH_KEY, TEMPO_KEY})
        self.assertTrue(self.app.send_program_change_to("Digitakt", 3, 9))
        self.assertIn(("pc", "Digitakt", 3), self.app.live_actions())

    def test_transport_and_tempos(self):
        self.assertFalse(self.app.live.playing)
        self.app.start_midi_transport()
        self.assertTrue(self.app.live.playing)
        self.app.stop_midi_transport()
        self.assertFalse(self.app.live.playing)

        self.app.set_midi_bpm(100)
        self.assertEqual((self.app.live.bpm, self.app.midi_clock.bpm), (100.0, 100.0))
        add_cue(self.app, Cue("Fast", actions=[SetTempo(150)]))
        self.app.go()
        self.assertEqual((self.app.live.bpm, self.app.midi_clock.bpm), (150.0, 100.0))  # Project tempo kept

    def test_program_changes(self):
        self.assertIsNone(self.app.live.last_program("Digitakt", 3))
        saves = self.repo.save_count
        self.assertTrue(self.app.send_program_change_to("Digitakt", 3, 9))
        self.assertEqual(self.app.live.last_program("Digitakt", 3), 9)
        self.assertEqual(self.repo.save_count, saves)  # Not part of the MIDI clock setup: not saved
        self.assertFalse(self.app.send_program_change_to("Digitakt", 17, 9))
        self.assertFalse(self.app.send_program_change_to("Main LR", 1, 9))  # No MIDI input

    def test_load_project(self):
        self.assertFalse(make_app().load_project())  # Nothing saved
        self.repo.save(Project(cue_list=CueList(cues=[Cue("Loaded")], live_index=0)))
        self.assertTrue(self.app.load_project())
        self.assertEqual(self.app.cues.live_cue.name, "Loaded")

    def test_default_ports(self):
        digitakt = self.app.device_library.get_device("Digitakt")
        self.assertEqual(self.app.default_output("Digitakt"), digitakt.get_default_output())  # The rig's
        self.assertTrue(self.app.set_default_output("Digitakt", "Track 5"))
        self.assertEqual(self.app.default_output("Digitakt").name, "Track 5")
        self.assertEqual(digitakt.get_default_output().name, "Main LR")  # The rig is not changed
        self.assertFalse(self.app.set_default_output("Digitakt", "Nope"))
        self.assertFalse(self.app.set_default_input("Nope", "In"))
        self.assertIsNone(self.app.default_input("Nope"))
        self.assertEqual(self.repo.save_count, 1)  # Saved right away
        reopened = make_app(project_repo=self.repo)
        self.assertEqual(reopened.default_output("Digitakt").name, "Track 5")


if __name__ == "__main__":
    unittest.main()
