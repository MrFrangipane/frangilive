import unittest

from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device import Device
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.live.domain.live_state import LiveState
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.patcher.domain.patch import CyclicConnectionError, Patch


class TestPatch(unittest.TestCase):

    def setUp(self):
        self.inst_a = Device(
            name="SynthA",
            inputs=[AudioPort(name="In1", left="sys:in1")],
            outputs=[AudioPort(name="Out1", left="sys:out1"), AudioPort(name="Out2", left="sys:out2")]
        )
        self.inst_b = Device(
            name="EffectB",
            inputs=[AudioPort(name="In1", left="sys:in2"), AudioPort(name="In2", left="sys:in3")],
            outputs=[AudioPort(name="Out1", left="sys:out3")]
        )
        self.inst_c = Device(
            name="MixerC",
            inputs=[AudioPort(name="In1", left="sys:in4")],
            outputs=[AudioPort(name="Out1", left="sys:out4")]
        )
        self.inst_d = Device(
            name="MasterD",
            inputs=[AudioPort(name="In1", left="sys:in5")],
            outputs=[]
        )
        self.library = DeviceLibrary(name="TestLib", devices=[self.inst_a, self.inst_b, self.inst_c, self.inst_d])
        self.ab = self.conn(self.inst_a, self.inst_b)
        self.bc = self.conn(self.inst_b, self.inst_c)
        self.cd = self.conn(self.inst_c, self.inst_d)
        self.ca = self.conn(self.inst_c, self.inst_a)

    @staticmethod
    def conn(source, target, out=0, inp=0, level_db=0.0):
        return AudioConnection(source, source.outputs[out], target, target.inputs[inp], level_db)

    def test_patch_is_immutable(self):
        patch = Patch([self.ab])
        self.assertIsInstance(patch.connections, tuple)
        bigger = patch.adding(self.bc)
        self.assertEqual(patch.connections, (self.ab,))
        self.assertEqual(bigger.connections, (self.ab, self.bc))

    def test_acyclic_patches(self):
        Patch([self.ab, self.bc, self.cd])  # Chain
        Patch([self.ab, self.conn(self.inst_a, self.inst_c, out=1), self.conn(self.inst_b, self.inst_d)])  # Diamond
        Patch([self.ab, self.conn(self.inst_a, self.inst_b, out=1, inp=1)])  # Two cables between the same devices

    def test_cycles_rejected(self):
        self_loop = self.conn(self.inst_a, self.inst_a)
        for connections in ([self_loop], [self.ab, self.conn(self.inst_b, self.inst_a)], [self.ab, self.bc, self.ca]):
            with self.assertRaises(CyclicConnectionError):
                Patch(connections)
        self.assertTrue(issubclass(CyclicConnectionError, ValueError))

    def test_same_ports_rejected(self):
        with self.assertRaises(ValueError):
            Patch([self.ab, self.conn(self.inst_a, self.inst_b, level_db=-6.0)])

    def test_can_add_and_adding(self):
        patch = Patch([self.ab, self.bc])
        self.assertFalse(patch.can_add(self.ca))  # Loop
        self.assertFalse(patch.can_add(self.conn(self.inst_a, self.inst_b, level_db=3.0)))  # Ports taken
        self.assertFalse(patch.can_add(self.conn(self.inst_a, self.inst_a)))
        self.assertTrue(patch.can_add(self.cd))
        with self.assertRaises(CyclicConnectionError):
            patch.adding(self.ca)

    def test_removing_allows_previously_cyclic_connection(self):
        patch = Patch([self.ab, self.bc])
        self.assertTrue(patch.would_create_cycle_between("MixerC", "SynthA"))
        patch = patch.removing(self.ab.key)
        self.assertFalse(patch.would_create_cycle_between("MixerC", "SynthA"))
        self.assertEqual(patch.adding(self.ca).connections, (self.bc, self.ca))

    def test_find_and_replacing_by_ports(self):
        louder = self.conn(self.inst_a, self.inst_b, level_db=6.0)
        patch = Patch([self.ab, self.bc])
        self.assertIs(patch.find(louder.key), self.ab)  # Whatever the level
        self.assertEqual(patch.replacing(self.ab.key, louder).connections, (louder, self.bc))

    def test_between_and_involving(self):
        patch = Patch([self.ab, self.conn(self.inst_a, self.inst_b, out=1, inp=1), self.bc])
        self.assertEqual(len(patch.between("SynthA", "EffectB")), 2)
        self.assertEqual(patch.between("EffectB", "SynthA"), [])
        self.assertEqual(len(patch.involving("EffectB")), 3)
        self.assertEqual(patch.involving("MasterD"), [])

    def test_would_create_cycle_between_by_names(self):
        patch = Patch()
        self.assertFalse(patch.would_create_cycle_between("SynthA", "EffectB"))
        self.assertTrue(patch.would_create_cycle_between("SynthA", "SynthA"))
        patch = patch.adding(self.ab)
        self.assertFalse(patch.would_create_cycle_between("SynthA", "EffectB"))  # Another cable, same direction
        self.assertTrue(patch.would_create_cycle_between("EffectB", "SynthA"))
        patch = patch.adding(self.bc)
        self.assertTrue(patch.would_create_cycle_between("MixerC", "SynthA"))
        self.assertFalse(patch.would_create_cycle_between("SynthA", "MixerC"))

    def test_applying_keeps_existing_order_and_skips_invalid(self):
        patch = Patch([self.bc, self.ab])
        louder = self.conn(self.inst_a, self.inst_b, level_db=6.0)
        result = patch.applying([self.ab, self.cd, self.ca, louder, self.bc])
        # bc and ab kept in place, cd appended, ca (loop) and louder (ports taken by ab) skipped
        self.assertEqual(result.connections, (self.bc, self.ab, self.cd))
        self.assertEqual(Patch([self.ab]).applying([louder]).connections, (louder,))  # A new level replaces

    def test_manage_connections_use_case_prevents_cycles(self):
        live = LiveState()
        use_case = ManageConnectionsUseCase(MockAudioSystem(), live, self.library)
        self.assertTrue(use_case.connect("SynthA", "Out1", "EffectB", "In1"))
        self.assertTrue(use_case.connect("EffectB", "Out1", "MixerC", "In1"))
        self.assertFalse(use_case.connect("MixerC", "Out1", "SynthA", "In1"))  # Loop
        self.assertFalse(use_case.connect("SynthA", "Out1", "SynthA", "In1"))  # Self
        self.assertFalse(use_case.connect("SynthA", "Out1", "EffectB", "In1"))  # Ports taken
        self.assertFalse(use_case.connect("SynthA", "Nope", "EffectB", "In1"))  # Unknown port
        self.assertEqual(len(live.patch.connections), 2)


if __name__ == "__main__":
    unittest.main()
