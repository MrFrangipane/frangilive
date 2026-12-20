import unittest

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.ui.graph.canvas import GraphCanvas
from frangilive.ui.graph.config import GraphCanvasConfig
from frangilive.ui.graph.geometry import node_shape, trimmed_curved_path_between_shapes
from frangilive.ui.graph.port_selector import PortSelectorDialog
from frangilive.ui.metrics import WIRE_INSPECTOR_WIDTH
from frangilive.ui.patcher.audio_context_widget import AudioContextWidget, AudioWirePanel
from frangilive.ui.patcher.audio_patch_model import AudioPatchModel
from tests.app_fixtures import make_app

edge = AudioPatchModel.edge


def edges(connections):
    return [edge(c) for c in connections]


def selected_connection(canvas: GraphCanvas):
    return canvas.model.connection(canvas.selected_key)


class TestPatcherUI(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.mock_audio = MockAudioSystem()
        self.app = make_app(audio=self.mock_audio)
        self.widget = GraphCanvas(AudioPatchModel(self.app))
        self.widget.resize(800, 600)
        self.panel = AudioWirePanel(self.app, self.widget)

    def add_devices(self, *devices) -> None:
        """Adds devices to the app's rig, as if they were in devices.json."""
        self.app.device_library.devices.extend(devices)
        self.app.device_library._devices_index.update({d.name: d for d in devices})

    def test_wire_inspector_selection_level_and_delete(self):
        source = self.app.device_library.get_device("Digitakt")
        target = self.app.device_library.get_device("Main LR")
        self.assertTrue(self.app.connect(source.name, source.get_default_output().name,
                                         target.name, target.get_default_input().name))
        self.widget._calculate_node_rects()
        connection = self.app.live.patch.connections[0]
        pos = self.widget._connection_path(edge(connection)).pointAtPercent(0.5)
        self.widget._handle_press(pos)
        self.assertEqual(selected_connection(self.widget), connection)
        self.assertIn(source.name, self.panel.source_label.text())
        self.assertIn(target.name, self.panel.target_label.text())
        self.assertEqual(self.panel.level_slider.maximum(), 60)
        self.panel.level_slider.setValue(60)
        self.assertEqual(self.app.live.patch.connections[0].level_db, 6.0)
        self.assertIsNot(self.app.live.patch.connections[0], connection)
        self.assertEqual(selected_connection(self.widget), self.app.live.patch.connections[0])
        self.panel.delete_button.click()
        self.assertEqual(self.app.live.patch.connections, ())
        self.assertFalse(self.panel.level_slider.isEnabled())

    def test_tapping_wire_inspector_keeps_selection(self):
        source = self.app.device_library.get_device("Digitakt")
        target = self.app.device_library.get_device("Main LR")
        self.assertTrue(self.app.connect(source.name, source.get_default_output().name,
                                         target.name, target.get_default_input().name))
        context = AudioContextWidget(app=self.app)
        context.resize(800, 600)
        context.show()
        canvas, panel = context.canvas, context.wire_panel
        self.assertLess(panel.geometry().right(), canvas.geometry().left())  # A side panel, not on the canvas
        canvas._calculate_node_rects()
        connection = self.app.live.patch.connections[0]
        canvas._handle_press(canvas._connection_path(edge(connection)).pointAtPercent(0.5))
        for widget, pos in ((panel, QPoint(panel.width() // 2, panel.height() - 60)),
                            (panel.source_label, QPoint(5, 5))):
            QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=pos)
            self.assertEqual(selected_connection(canvas), connection)
        context.close()

    def test_repeated_wire_taps_cycle_ports_and_wrap(self):
        from frangilive.devices.domain.audio_port import AudioPort
        from frangilive.devices.domain.device import Device

        source = Device("cycle source", outputs=[AudioPort("out1", "o1"), AudioPort("out2", "o2"), AudioPort("out3", "o3")])
        target = Device("cycle target", inputs=[AudioPort("in", "i1")])
        self.add_devices(source, target)
        for port in source.outputs:
            self.assertTrue(self.app.connect(source.name, port.name, target.name, "in"))
        self.widget._calculate_node_rects()
        connections = self.app.live.patch.connections
        pos = self.widget._connection_path(edge(connections[0])).pointAtPercent(0.5)
        for connection in [*connections, connections[0]]:
            self.widget._handle_press(pos)
            self.widget._handle_release(pos)
            self.assertEqual(self.widget._selected_key, connection.key)
            self.assertEqual(self.panel.source_port_combo.currentText(), connection.source_port.name)
        self.widget._handle_press(QPointF(0, 0))
        self.assertIsNone(self.widget._selected_key)
        self.widget._handle_press(pos)
        self.assertEqual(self.widget._selected_key, connections[0].key)
        event = QMouseEvent(QEvent.MouseButtonDblClick, pos, pos, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        self.widget.mouseDoubleClickEvent(event)
        self.assertEqual(self.widget._selected_key, connections[1].key)
        self.panel._delete()
        self.widget._handle_press(pos)
        self.assertEqual(self.widget._selected_key, connections[0].key)

    def test_wire_inspector_tracks_external_patch_replacement(self):
        source = self.app.device_library.get_device("Digitakt")
        target = self.app.device_library.get_device("Main LR")
        key = (source.name, source.get_default_output().name,
               target.name, target.get_default_input().name)
        self.app.connect(*key)
        self.widget.select(key)
        self.app.set_connection_level(self.app.live.patch.find(key), -12.3)
        self.widget.refresh()
        self.assertEqual(self.panel.level_slider.value(), -123)
        self.assertIn("-12.3 dB", self.panel.level_label.text())
        self.app.disconnect(self.app.live.patch.find(key))
        self.widget.refresh()
        self.assertIsNone(self.widget._selected_key)
        self.assertFalse(self.panel.delete_button.isEnabled())

    def test_wire_inspector_follows_cue_navigation(self):
        from frangilive.ui.cues.cue_sidebar import CueSidebar

        source = self.app.device_library.get_device("Digitakt")
        target = self.app.device_library.get_device("Main LR")
        key = (source.name, source.get_default_output().name,
               target.name, target.get_default_input().name)
        self.app.connect(*key)
        context = AudioContextWidget(app=self.app)
        cues = CueSidebar(app=self.app)
        cues.create_new_cue()
        self.app.set_connection_level(self.app.live.patch.find(key), -8.0)
        cues.create_new_cue()
        context.canvas.select(key)
        cues.go_to_previous_cue()
        self.assertEqual(context.wire_panel.level_slider.value(), 0)
        cues.go()
        self.assertEqual(context.wire_panel.level_slider.value(), -80)
        cues.empty_patch()
        self.assertIsNone(context.canvas.selected_key)
        self.assertFalse(context.wire_panel.delete_button.isEnabled())

    def test_wire_inspector_port_changes_preserve_level_and_reject_duplicates(self):
        from frangilive.devices.domain.audio_port import AudioPort
        from frangilive.devices.domain.device import Device

        source = Device("test source", outputs=[AudioPort("out1", "o1"), AudioPort("out2", "o2")])
        target = Device("test target", inputs=[AudioPort("in1", "i1"), AudioPort("in2", "i2")])
        self.add_devices(source, target)
        self.assertTrue(self.app.connect(source.name, "out1", target.name, "in1"))
        self.assertTrue(self.app.set_connection_level(self.app.live.patch.find((source.name, "out1", target.name, "in1")), -7.0))
        self.widget.select((source.name, "out1", target.name, "in1"))
        self.assertEqual(self.panel.level_slider.orientation(), Qt.Vertical)
        self.assertEqual(self.panel.width(), WIRE_INSPECTOR_WIDTH)
        self.panel.source_port_combo.setCurrentText("out2")
        self.panel.target_port_combo.setCurrentText("in2")
        self.assertEqual(self.widget._selected_key, (source.name, "out2", target.name, "in2"))
        self.assertEqual(selected_connection(self.widget).level_db, -7.0)
        self.assertTrue(self.app.connect(source.name, "out1", target.name, "in2"))
        self.panel.source_port_combo.setCurrentText("out1")
        self.assertEqual(self.widget._selected_key, (source.name, "out2", target.name, "in2"))
        self.assertEqual(self.panel.source_port_combo.currentText(), "out2")
        self.assertEqual(len(self.app.live.patch.connections), 2)

        from unittest.mock import patch
        with patch.object(self.mock_audio, "set_connections", side_effect=ValueError("route conflict")):
            self.panel.target_port_combo.setCurrentText("in1")
        self.assertEqual(self.widget._selected_key, (source.name, "out2", target.name, "in2"))
        self.assertEqual(self.panel.target_port_combo.currentText(), "in2")
        self.assertEqual(selected_connection(self.widget).level_db, -7.0)

    def test_dragging_the_selected_wire_ends_moves_them_and_keeps_the_level(self):
        library = self.app.device_library
        digitakt, syntakt, main_lr = (library.get_device(n) for n in ("Digitakt", "Syntakt", "Main LR"))
        self.assertTrue(self.app.connect(digitakt.name, digitakt.get_default_output().name,
                                         main_lr.name, main_lr.get_default_input().name))
        self.app.set_connection_level(self.app.live.patch.connections[0], -6.0)
        rects = self.widget._calculate_node_rects()
        self.widget.select(self.app.live.patch.connections[0].key)

        def drag_handle(is_source, node):
            point = dict(self.widget._selected_handles())[is_source]
            self.widget._handle_press(point)
            self.assertIsNone(self.widget._press_node)  # The handle wins over the node under it
            self.widget._handle_move(rects[node].center())
            self.assertEqual(self.widget._hover_target, node)
            self.widget._handle_release(rects[node].center())

        drag_handle(True, syntakt.name)
        connection = selected_connection(self.widget)
        self.assertEqual((connection.source_device, connection.target_device, connection.level_db),
                         (syntakt, main_lr, -6.0))

        other = next(d for d in library.devices if d.name not in (syntakt.name, main_lr.name) and d.inputs
                       and not self.app.live.patch.would_create_cycle_between(syntakt.name, d.name))
        drag_handle(False, other.name)
        connection = selected_connection(self.widget)
        self.assertEqual((connection.source_device, connection.target_device), (syntakt, other))
        self.assertEqual(len(self.app.live.patch.connections), 1)

    def test_circular_layout_generation(self):
        rects = self.widget._calculate_node_rects()
        self.assertEqual(len(rects), len(self.app.device_library.devices))

        # Check all devices are positioned in the rects dict
        for inst in self.app.device_library.devices:
            self.assertIn(inst.name, rects)
            rect = rects[inst.name]
            self.assertGreater(rect.width(), 0)
            self.assertGreater(rect.height(), 0)

    def test_adjacent_devices_have_visible_cable_on_compact_screen(self):
        self.widget.resize(600, 400)
        rects = self.widget._calculate_node_rects()
        source = rects["MF-101"]
        target = rects["Main LR"]
        path = trimmed_curved_path_between_shapes(
            node_shape(source), source.center(), node_shape(target), target.center(),
            center=QPointF(self.widget.width() / 2, self.widget.height() / 2),
            curvature=self.widget.config.wire_curvature,
        )
        self.assertFalse(source.intersects(target), f"{source}, {target}, {list(rects)}")
        self.assertGreater(path.length(), self.widget.config.connection_arrow_size)

    def test_drag_and_connect_default_ports(self):
        # Digitakt (has outputs) -> Main LR (has inputs)
        rects = self.widget._calculate_node_rects()
        digitakt_rect = rects["Digitakt"]
        main_lr_rect = rects["Main LR"]

        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")

        # 1. Press on Digitakt
        press_pos = digitakt_rect.center()
        self.widget._handle_press(press_pos)
        self.assertEqual(self.widget._press_node, digitakt.name)

        # 2. Move to exceed drag threshold
        drag_pos = QPointF(press_pos.x() + 20, press_pos.y() + 20)
        self.widget._handle_move(drag_pos)
        self.assertTrue(self.widget._is_dragging)
        self.assertEqual(self.widget._drag_source, digitakt.name)
        self.assertEqual(self.widget._drag_source_port, digitakt.get_default_output().name)

        # 3. Move over Main LR
        self.widget._handle_move(main_lr_rect.center())
        self.assertEqual(self.widget._hover_target, main_lr.name)

        # 4. Release on Main LR
        self.widget._handle_release(main_lr_rect.center())
        self.assertFalse(self.widget._is_dragging)

        # Verify connection was made
        connections = self.app.live.patch.between("Digitakt", "Main LR")
        self.assertEqual(len(connections), 1)
        self.assertEqual(connections[0].source_port.name, digitakt.get_default_output().name)
        self.assertEqual(connections[0].target_port.name, main_lr.get_default_input().name)
        self.assertEqual(selected_connection(self.widget), connections[0])
        self.assertEqual(self.panel.source_port_combo.currentText(), connections[0].source_port.name)
        self.assertTrue(self.panel.level_slider.isEnabled())

    def test_configurable_timer_intervals(self):
        # Default intervals
        widget_default = GraphCanvas(AudioPatchModel(self.app))
        self.assertEqual(widget_default.long_press_interval, 400)
        self.assertEqual(widget_default.hover_long_press_interval, 500)
        self.assertEqual(widget_default.config.long_press_interval, 400)
        self.assertEqual(widget_default.config.hover_long_press_interval, 500)

        # Configured via GraphCanvasConfig in constructor
        custom_config = GraphCanvasConfig(
            long_press_interval=250,
            hover_long_press_interval=350,
        )
        widget_custom = GraphCanvas(AudioPatchModel(self.app),
            config=custom_config,
        )
        self.assertEqual(widget_custom.long_press_interval, 250)
        self.assertEqual(widget_custom.hover_long_press_interval, 350)
        self.assertEqual(widget_custom.config.long_press_interval, 250)
        self.assertEqual(widget_custom.config.hover_long_press_interval, 350)

        # Configured via setters / properties
        widget_default.long_press_interval = 600
        widget_default.hover_long_press_interval = 700
        self.assertEqual(widget_default.long_press_interval, 600)
        self.assertEqual(widget_default.hover_long_press_interval, 700)
        self.assertEqual(widget_default.config.long_press_interval, 600)
        self.assertEqual(widget_default.config.hover_long_press_interval, 700)


    def test_custom_widget_config_layout_and_painting(self):
        custom_config = GraphCanvasConfig(
            node_width=160.0,
            node_height=60.0,
            background_color="#101010",
        )
        widget = GraphCanvas(AudioPatchModel(self.app), config=custom_config)
        widget.resize(800, 600)

        rects = widget._calculate_node_rects()
        digitakt_rect = rects["Digitakt"]
        self.assertEqual(digitakt_rect.width(), 160.0)
        self.assertEqual(digitakt_rect.height(), 60.0)

        image = QImage(800, 600, QImage.Format_ARGB32)
        widget.render(image)
        self.assertFalse(image.isNull())

    def test_start_device_long_press_sets_drag_mode_and_does_not_change_default_port(self):
        # Digitakt has multiple output ports (Main LR, Track 1..8), default is Main LR
        rects = self.widget._calculate_node_rects()
        digitakt_rect = rects["Digitakt"]
        digitakt = self.app.device_library.get_device("Digitakt")

        initial_default = digitakt.get_default_output().name
        self.assertEqual(initial_default, "Main LR")

        # Press on Digitakt
        press_pos = digitakt_rect.center()
        self.widget._handle_press(press_pos)

        # Simulate start device long press timeout
        self.widget._press_node = digitakt.name

        # Select "Track 3" for dragging without changing default output
        self.widget._drag_source = digitakt.name
        self.widget._drag_source_port = "Track 3"
        self.widget._is_dragging = True

        # Ensure default output port on device is NOT modified
        self.assertEqual(digitakt.get_default_output().name, initial_default)

        # Now drag and connect to Time Factor
        time_factor_rect = rects["Time Factor"]
        time_factor = self.app.device_library.get_device("Time Factor")

        self.widget._handle_move(time_factor_rect.center())
        self.widget._handle_release(time_factor_rect.center())

        conns = self.app.live.patch.between("Digitakt", "Time Factor")
        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].source_port.name, "Track 3")
        self.assertEqual(conns[0].target_port.name, time_factor.get_default_input().name)

        # Default port of Digitakt should STILL be Main LR
        self.assertEqual(digitakt.get_default_output().name, "Main LR")

    def test_staying_long_over_target_device_does_not_change_target_default_port(self):
        # Digitakt -> Time Factor
        digitakt = self.app.device_library.get_device("Digitakt")
        time_factor = self.app.device_library.get_device("Time Factor")

        initial_target_default = time_factor.get_default_input().name
        self.assertEqual(initial_target_default, "Main L")

        # Start drag
        self.widget._is_dragging = True
        self.widget._drag_source = digitakt.name
        self.widget._drag_source_port = "Track 1"
        self.widget._hover_target = time_factor.name

        # Connect with selected target port "Main L"
        self.widget._connect_nodes(digitakt.name, "Track 1", time_factor.name, "Main L")

        conns = self.app.live.patch.between("Digitakt", "Time Factor")
        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].source_port.name, "Track 1")
        self.assertEqual(conns[0].target_port.name, "Main L")

        # Target device default input port should NOT have changed
        self.assertEqual(time_factor.get_default_input().name, initial_target_default)

    def test_disconnect_connection(self):
        # Connect Digitakt to Main LR

        self.app.connect("Digitakt", "Main LR", "Main LR", "Main LR")
        self.assertEqual(len(self.app.live.patch.connections), 1)

        # Disconnect
        conn = self.app.live.patch.connections[0]
        self.widget.disconnect(conn.key)
        self.assertEqual(len(self.app.live.patch.connections), 0)

    def test_paint_event_rendering(self):
        # Connect some devices and ensure paintEvent executes cleanly without errors
        self.app.connect("Microphone", "Out", "MF-101", "Main L")
        self.app.connect("Digitakt", "Main LR", "Main LR", "Main LR")

        image = QImage(800, 600, QImage.Format_ARGB32)
        self.widget.render(image)

        # Image should not be null
        self.assertFalse(image.isNull())

    def test_port_selector_dialog(self):
        dialog = PortSelectorDialog(
            device_name="Digitakt",
            port_names=["Main LR", "Track 1", "Track 2"],
            current_default="Main LR",
            is_output=True
        )
        dialog._on_port_clicked("Track 2")
        self.assertEqual(dialog.selected_port, "Track 2")

    def test_port_selector_dialog_max_4_rows(self):
        # Syntakt has 13 ports: Main LR + Track 1..12
        port_names = ["Main LR"] + [f"Track {i}" for i in range(1, 13)]
        dialog = PortSelectorDialog(
            device_name="Syntakt",
            port_names=port_names,
            current_default="Main LR",
            is_output=True
        )
        # Check width is wider to accommodate 4 columns
        self.assertGreaterEqual(dialog.minimumWidth(), 600)
        self.assertLessEqual(dialog.minimumHeight(), 420)

    def test_explicit_default_port_selection_still_customizes_default_port(self):
        digitakt = self.app.device_library.get_device("Digitakt")
        self.assertEqual(self.widget.model.default_output(digitakt.name), "Main LR")

        # Explicitly change default port: saved in the project, the rig is not changed
        self.assertTrue(self.app.set_default_output("Digitakt", "Track 5"))
        self.assertEqual(self.widget.model.default_output(digitakt.name), "Track 5")
        self.assertEqual(digitakt.get_default_output().name, "Main LR")

    def test_cancel_port_selection_cancels_drag_altogether(self):
        digitakt = self.app.device_library.get_device("Digitakt")
        self.widget._press_node = digitakt.name
        self.widget._is_dragging = True
        self.widget._drag_source = digitakt.name
        self.widget._drag_source_port = "Main LR"

        # Explicitly cancel drag
        self.widget._cancel_drag()
        self.assertFalse(self.widget._is_dragging)
        self.assertIsNone(self.widget._drag_source)
        self.assertIsNone(self.widget._drag_source_port)
        self.assertIsNone(self.widget._hover_target)
        self.assertIsNone(self.widget._press_node)

    def test_escape_key_cancels_drag(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        digitakt = self.app.device_library.get_device("Digitakt")
        self.widget._press_node = digitakt.name
        self.widget._is_dragging = True
        self.widget._drag_source = digitakt.name
        self.widget._drag_source_port = "Main LR"

        escape_event = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
        self.widget.keyPressEvent(escape_event)

        self.assertFalse(self.widget._is_dragging)
        self.assertIsNone(self.widget._drag_source)

    def test_wire_labels_on_multi_port_devices(self):
        # Connect Digitakt (multiple outputs) to Main LR (single input)
        self.app.connect("Digitakt", "Track 1", "Main LR", "Main LR")
        # Connect Microphone (1 output) to MF-101 (1 input)
        self.app.connect("Microphone", "Out", "MF-101", "Main L")

        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")
        mic = self.app.device_library.get_device("Microphone")
        mf101 = self.app.device_library.get_device("MF-101")

        # Digitakt has >1 outputs, so wire label should be generated
        has_digitakt_multi = (len(digitakt.outputs) > 1 or len(main_lr.inputs) > 1)
        self.assertTrue(has_digitakt_multi)

        # Mic has 1 output and MF-101 has 1 input, so wire label not needed
        has_mic_multi = (len(mic.outputs) > 1 or len(mf101.inputs) > 1)
        self.assertFalse(has_mic_multi)

    def test_custom_config_port_selector_dialog(self):
        custom_config = GraphCanvasConfig(
            port_selector_max_rows=2,
            port_selector_base_col_width=200,
            port_selector_min_width=400,
        )
        dialog = PortSelectorDialog(
            device_name="Digitakt",
            port_names=["Main LR", "Track 1", "Track 2", "Track 3"],
            current_default="Main LR",
            is_output=True,
            config=custom_config,
        )
        self.assertEqual(dialog._config.port_selector_max_rows, 2)
        self.assertGreaterEqual(dialog.minimumWidth(), 400)

    def test_custom_drag_threshold(self):
        custom_config = GraphCanvasConfig(drag_threshold=50.0)
        widget = GraphCanvas(AudioPatchModel(self.app), config=custom_config)
        widget.resize(800, 600)

        rects = widget._calculate_node_rects()
        digitakt_rect = rects["Digitakt"]
        press_pos = digitakt_rect.center()

        widget._handle_press(press_pos)
        # Move by 20px (less than custom threshold of 50px)
        widget._handle_move(QPointF(press_pos.x() + 20, press_pos.y()))
        self.assertFalse(widget._is_dragging)

        # Move beyond 50px
        widget._handle_move(QPointF(press_pos.x() + 60, press_pos.y()))
        self.assertTrue(widget._is_dragging)

    def test_wires_curvature_always_bends_towards_center(self):
        import math

        from frangilive.ui.graph.geometry import path_midpoint

        widget_center = QPointF(self.widget.width() / 2.0, self.widget.height() / 2.0)
        rects = self.widget._calculate_node_rects()

        # 1. Clockwise connection: Microphone (top, index 0) -> MF-101 (index 2)
        self.app.connect("Microphone", "Out", "MF-101", "Main L")
        conn_cw = self.app.live.patch.connections[-1]

        src_cw = rects["Microphone"].center()
        tgt_cw = rects["MF-101"].center()
        mid_cw_x = (src_cw.x() + tgt_cw.x()) / 2.0
        mid_cw_y = (src_cw.y() + tgt_cw.y()) / 2.0
        dist_straight_cw = math.hypot(mid_cw_x - widget_center.x(), mid_cw_y - widget_center.y())

        curved_path_cw = self.widget._connection_path(edge(conn_cw))
        self.assertFalse(curved_path_cw.isEmpty())
        curve_mid_cw = path_midpoint(curved_path_cw)
        dist_curve_cw = math.hypot(curve_mid_cw.x() - widget_center.x(), curve_mid_cw.y() - widget_center.y())

        # Clockwise connection must curve INWARDS (closer to center)
        self.assertLess(dist_curve_cw, dist_straight_cw)

        # 2. Counterclockwise connection: Digitakt (index 4) -> MF-101 (index 2)
        self.app.connect("Digitakt", "Main LR", "MF-101", "Main L")
        conn_ccw = self.app.live.patch.connections[-1]

        src_ccw = rects["Digitakt"].center()
        tgt_ccw = rects["MF-101"].center()
        mid_ccw_x = (src_ccw.x() + tgt_ccw.x()) / 2.0
        mid_ccw_y = (src_ccw.y() + tgt_ccw.y()) / 2.0
        dist_straight_ccw = math.hypot(mid_ccw_x - widget_center.x(), mid_ccw_y - widget_center.y())

        curved_path_ccw = self.widget._connection_path(edge(conn_ccw))
        self.assertFalse(curved_path_ccw.isEmpty())
        curve_mid_ccw = path_midpoint(curved_path_ccw)
        dist_curve_ccw = math.hypot(curve_mid_ccw.x() - widget_center.x(), curve_mid_ccw.y() - widget_center.y())

        # Counterclockwise connection must also curve INWARDS (closer to center)
        self.assertLess(dist_curve_ccw, dist_straight_ccw)

    def test_wire_control_point_geometry(self):
        import math

        from frangilive.ui.graph.geometry import wire_control_point

        center = QPointF(200.0, 200.0)
        top = QPointF(200.0, 100.0)    # 12 o'clock
        right = QPointF(300.0, 200.0)  # 3 o'clock

        straight_mid = QPointF((top.x() + right.x()) / 2.0, (top.y() + right.y()) / 2.0)
        dist_straight = math.hypot(straight_mid.x() - center.x(), straight_mid.y() - center.y())

        # Clockwise: top -> right
        ctrl_cw = wire_control_point(top, right, center=center, curvature=0.25)
        dist_cw = math.hypot(ctrl_cw.x() - center.x(), ctrl_cw.y() - center.y())
        self.assertLess(dist_cw, dist_straight)  # Inwards

        # Counterclockwise: right -> top
        ctrl_ccw = wire_control_point(right, top, center=center, curvature=0.25)
        dist_ccw = math.hypot(ctrl_ccw.x() - center.x(), ctrl_ccw.y() - center.y())
        self.assertLess(dist_ccw, dist_straight)  # Inwards

        # Center None or curvature 0 -> straight midpoint
        ctrl_straight = wire_control_point(top, right, center=None, curvature=0.25)
        self.assertEqual(ctrl_straight, straight_mid)
        ctrl_zero_curv = wire_control_point(top, right, center=center, curvature=0.0)
        self.assertEqual(ctrl_zero_curv, straight_mid)

    def test_multiple_connections_between_same_devices_distinct_curves(self):
        self.app.connect("Digitakt", "Track 1", "Main LR", "Main LR")
        self.app.connect("Digitakt", "Track 2", "Main LR", "Main LR")

        conns = self.app.live.patch.between("Digitakt", "Main LR")
        self.assertEqual(len(conns), 2)

        self.widget._calculate_node_rects()
        path1 = self.widget._connection_path(edge(conns[0]), offset_idx=0)
        path2 = self.widget._connection_path(edge(conns[1]), offset_idx=1)

        self.assertFalse(path1.isEmpty())
        self.assertFalse(path2.isEmpty())
        # Both paths should not be identical
        self.assertNotEqual(path1.pointAtPercent(0.5), path2.pointAtPercent(0.5))

    def test_labels_placement_no_overlap_multiple_connections(self):
        from frangilive.ui.graph.geometry import find_non_overlapping_label_rect

        # Connect 3 wires between Digitakt and Main LR
        self.app.connect("Digitakt", "Track 1", "Main LR", "Main LR")
        self.app.connect("Digitakt", "Track 2", "Main LR", "Main LR")
        self.app.connect("Digitakt", "Track 3", "Main LR", "Main LR")

        conns = self.app.live.patch.between("Digitakt", "Main LR")
        self.widget._calculate_node_rects()

        placed_rects = []
        for i, conn in enumerate(conns):
            path = self.widget._connection_path(edge(conn), offset_idx=i)
            rect = find_non_overlapping_label_rect(
                path=path,
                badge_width=80.0,
                badge_height=20.0,
                offset_idx=i,
                total_pair_conns=len(conns),
                existing_rects=placed_rects,
            )
            # Verify newly placed rect does not overlap with any previously placed rects
            for prev in placed_rects:
                self.assertFalse(
                    rect.intersects(prev),
                    f"Label badge {i} intersects with previously placed badge",
                )
            placed_rects.append(rect)

    def test_labels_placement_crossing_connections_no_overlap(self):
        from frangilive.ui.graph.geometry import find_non_overlapping_label_rect

        # Connect crossing paths: Digitakt -> Main LR and Microphone -> MF-101
        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")
        mic = self.app.device_library.get_device("Microphone")
        mf101 = self.app.device_library.get_device("MF-101")

        self.app.connect(digitakt.name, digitakt.outputs[0].name, main_lr.name, main_lr.inputs[0].name)
        self.app.connect(mic.name, mic.outputs[0].name, mf101.name, mf101.inputs[0].name)

        conn1 = self.app.live.patch.connections[0]
        conn2 = self.app.live.patch.connections[1]

        self.widget._calculate_node_rects()
        path1 = self.widget._connection_path(edge(conn1))
        path2 = self.widget._connection_path(edge(conn2))

        placed_rects = []
        rect1 = find_non_overlapping_label_rect(
            path=path1,
            badge_width=90.0,
            badge_height=22.0,
            offset_idx=0,
            total_pair_conns=1,
            existing_rects=placed_rects,
        )
        placed_rects.append(rect1)

        rect2 = find_non_overlapping_label_rect(
            path=path2,
            badge_width=90.0,
            badge_height=22.0,
            offset_idx=0,
            total_pair_conns=1,
            existing_rects=placed_rects,
        )

        self.assertFalse(rect1.intersects(rect2), "Crossing connection labels must not overlap")

    def test_hover_target_timer_resets_on_movement(self):
        rects = self.widget._calculate_node_rects()
        digitakt_rect = rects["Digitakt"]
        main_lr_rect = rects["Main LR"]

        main_lr = self.app.device_library.get_device("Main LR")

        # 1. Start drag from Digitakt
        press_pos = digitakt_rect.center()
        self.widget._handle_press(press_pos)
        self.widget._handle_move(QPointF(press_pos.x() + 30, press_pos.y() + 30))
        self.assertTrue(self.widget._is_dragging)

        # 2. Hover over Main LR (target device with inputs)
        hover_pos1 = main_lr_rect.center()
        self.widget._handle_move(hover_pos1)
        self.assertEqual(self.widget._hover_target, main_lr.name)
        self.assertTrue(self.widget._hover_long_press_timer.isActive())

        # 3. Moving within Main LR resets the timer so it only counts if stationary
        hover_pos2 = QPointF(hover_pos1.x() + 5, hover_pos1.y() + 5)
        self.widget._handle_move(hover_pos2)
        self.assertEqual(self.widget._hover_target, main_lr.name)
        self.assertTrue(self.widget._hover_long_press_timer.isActive())

        # 4. Moving off target stops timer
        off_pos = QPointF(0, 0)
        self.widget._handle_move(off_pos)
        self.assertIsNone(self.widget._hover_target)
        self.assertFalse(self.widget._hover_long_press_timer.isActive())

    def test_start_device_long_press_single_output_bypasses_dialog(self):
        mic = self.app.device_library.get_device("Microphone")
        self.assertEqual(len(mic.outputs), 1)

        self.widget._press_node = mic.name
        self.widget._press_pos = QPointF(100, 100)

        # Trigger long press
        self.widget._on_source_long_press()

        self.assertTrue(self.widget._is_dragging)
        self.assertEqual(self.widget._drag_source, mic.name)
        self.assertEqual(self.widget._drag_source_port, "Out")
        self.assertEqual(self.widget._current_drag_pos, QPointF(100, 100))

    def test_hover_target_long_press_single_input_bypasses_dialog(self):
        mic = self.app.device_library.get_device("Microphone")
        mf101 = self.app.device_library.get_device("MF-101")
        self.assertEqual(len(mf101.inputs), 1)

        self.widget._is_dragging = True
        self.widget._drag_source = mic.name
        self.widget._drag_source_port = "Out"
        self.widget._hover_target = mf101.name

        # Trigger hover long press
        self.widget._on_hover_long_press()

        # Should be connected directly without dialog
        self.assertFalse(self.widget._is_dragging)
        conns = self.app.live.patch.between("Microphone", "MF-101")
        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].source_port.name, "Out")
        self.assertEqual(conns[0].target_port.name, "Main L")
        self.assertEqual(selected_connection(self.widget), conns[0])

    def test_failed_connection_preserves_selection(self):
        source = self.app.device_library.get_device("Digitakt")
        target = self.app.device_library.get_device("Main LR")
        self.widget._connect_nodes(source.name, "Track 1", target.name, "Main LR")
        selected = selected_connection(self.widget)
        self.widget._connect_nodes(source.name, "Track 2", target.name, "Main LR")
        self.widget._connect_nodes(source.name, "Track 1", target.name, "Main LR")
        self.assertEqual(selected_connection(self.widget), self.app.live.patch.connections[1])
        self.assertNotEqual(selected_connection(self.widget), selected)

    def test_select_default_port_single_port_bypasses_dialog(self):
        mic = self.app.device_library.get_device("Microphone")
        self.assertEqual(len(mic.outputs), 1)
        # Calling _select_default_port with single output doesn't block or prompt
        self.widget._select_default_port(mic.name, is_output=True)
        self.assertEqual(mic.get_default_output().name, "Out")

    def test_drag_hover_target_with_no_inputs_is_highlighted_as_invalid(self):
        # MF-101 (has outputs) -> Digitakt (has no inputs)
        rects = self.widget._calculate_node_rects()
        mf101_rect = rects["MF-101"]
        digitakt_rect = rects["Digitakt"]

        digitakt = self.app.device_library.get_device("Digitakt")
        self.assertEqual(len(digitakt.inputs), 0)

        # Start drag from MF-101
        press_pos = mf101_rect.center()
        self.widget._handle_press(press_pos)
        self.widget._handle_move(QPointF(press_pos.x() + 20, press_pos.y() + 20))
        self.assertTrue(self.widget._is_dragging)

        # Hover over Digitakt
        self.widget._handle_move(digitakt_rect.center())
        self.assertIsNone(self.widget._hover_target)
        self.assertEqual(self.widget._hover_invalid_target, digitakt.name)
        self.assertFalse(self.widget._hover_long_press_timer.isActive())

        # Render during invalid hover
        image = QImage(800, 600, QImage.Format_ARGB32)
        self.widget.render(image)
        self.assertFalse(image.isNull())

        # Release on Digitakt should not connect
        self.widget._handle_release(digitakt_rect.center())
        self.assertFalse(self.widget._is_dragging)
        self.assertEqual(len(self.app.live.patch.connections), 0)

    def test_drag_hover_target_creating_cycle_is_highlighted_as_invalid(self):
        # Connect MF-101 -> MuRF
        self.app.connect("MF-101", "Main L", "MuRF", "Main L")
        self.assertEqual(len(self.app.live.patch.connections), 1)

        rects = self.widget._calculate_node_rects()
        murf_rect = rects["MuRF"]
        mf101_rect = rects["MF-101"]

        mf101 = self.app.device_library.get_device("MF-101")

        # Start drag from MuRF
        press_pos = murf_rect.center()
        self.widget._handle_press(press_pos)
        self.widget._handle_move(QPointF(press_pos.x() + 20, press_pos.y() + 20))
        self.assertTrue(self.widget._is_dragging)

        # Hover over MF-101 (would create cycle: MF-101 -> MuRF -> MF-101)
        self.widget._handle_move(mf101_rect.center())
        self.assertIsNone(self.widget._hover_target)
        self.assertEqual(self.widget._hover_invalid_target, mf101.name)
        self.assertFalse(self.widget._hover_long_press_timer.isActive())

        # Release on MF-101 should not connect and should maintain acyclic graph
        self.widget._handle_release(mf101_rect.center())
        self.assertFalse(self.widget._is_dragging)
        self.assertEqual(len(self.app.live.patch.connections), 1)

    def test_drag_hover_target_acyclic_with_inputs_is_valid(self):
        # MF-101 -> MuRF is acyclic and MuRF has inputs
        rects = self.widget._calculate_node_rects()
        mf101_rect = rects["MF-101"]
        murf_rect = rects["MuRF"]

        murf = self.app.device_library.get_device("MuRF")

        # Start drag from MF-101
        press_pos = mf101_rect.center()
        self.widget._handle_press(press_pos)
        self.widget._handle_move(QPointF(press_pos.x() + 20, press_pos.y() + 20))
        self.assertTrue(self.widget._is_dragging)

        # Hover over MuRF
        self.widget._handle_move(murf_rect.center())
        self.assertEqual(self.widget._hover_target, murf.name)
        self.assertIsNone(self.widget._hover_invalid_target)
        self.assertTrue(self.widget._hover_long_press_timer.isActive())

        # Release connects
        self.widget._handle_release(murf_rect.center())
        self.assertEqual(len(self.app.live.patch.connections), 1)

    def test_custom_invalid_hover_colors_config(self):
        custom_config = GraphCanvasConfig(
            node_invalid_hover_border_color="#FF0000",
            node_invalid_hover_background_color="#330000",
            drag_invalid_hover_cable_color="#FF0000",
        )
        widget = GraphCanvas(AudioPatchModel(self.app), config=custom_config)
        self.assertEqual(widget.config.node_invalid_hover_border_color, "#FF0000")
        self.assertEqual(widget.config.node_invalid_hover_background_color, "#330000")
        self.assertEqual(widget.config.drag_invalid_hover_cable_color, "#FF0000")

    def test_aggregated_connection_label_formatting(self):
        from frangilive.devices.domain.audio_port import AudioPort
        from frangilive.devices.domain.device import Device
        from frangilive.patcher.domain.audio_connection import AudioConnection

        # 1. Contiguous track range from multi-output device to single-input target (omits single target input)
        self.app.connect("Digitakt", "Track 2", "Time Factor", "Main L")
        self.app.connect("Digitakt", "Track 3", "Time Factor", "Main L")
        self.app.connect("Digitakt", "Track 4", "Time Factor", "Main L")
        conns_range = self.app.live.patch.between("Digitakt", "Time Factor")
        label_range = self.widget._format_aggregated_connection_label(edges(conns_range))
        self.assertEqual(label_range, "Tracks 2–4 →")

        # 2. Non-contiguous tracks from multi-output device to single-input target (omits single target input)
        self.app.connect("Digitakt", "Track 1", "Main LR", "Main LR")
        self.app.connect("Digitakt", "Track 3", "Main LR", "Main LR")
        conns_noncontig = self.app.live.patch.between("Digitakt", "Main LR")
        label_noncontig = self.widget._format_aggregated_connection_label(edges(conns_noncontig))
        self.assertEqual(label_noncontig, "Tracks 1, 3 →")

        # 3. Single connection cases:
        # 3a. Multi-output -> Single-input: omits target port
        conn_dt_mlr = [conns_noncontig[0]]
        self.assertEqual(self.widget._format_aggregated_connection_label(edges(conn_dt_mlr)), "Track 1 →")

        # 3b. Single-output -> Single-input: omits both ports (empty label)
        self.app.connect("Microphone", "Out", "Main LR", "Main LR")
        conn_mic = self.app.live.patch.between("Microphone", "Main LR")
        self.assertEqual(self.widget._format_aggregated_connection_label(edges(conn_mic)), "")

        # 3c. Single-output -> Multi-input: omits source port
        inst_single_src = Device(name="DevSingle", outputs=[AudioPort(name="Out", left="s1")])
        inst_multi_tgt = Device(name="DevMultiTgt", inputs=[AudioPort(name="In1", left="t1"), AudioPort(name="In2", left="t2")])
        self.add_devices(inst_single_src, inst_multi_tgt)
        conn_single_to_multi = [AudioConnection(inst_single_src, inst_single_src.outputs[0], inst_multi_tgt, inst_multi_tgt.inputs[1])]
        self.assertEqual(self.widget._format_aggregated_connection_label(edges(conn_single_to_multi)), "→ In2")

        # 3d. Multi-output -> Multi-input: includes both ports
        inst_a = Device(name="DevA", outputs=[AudioPort(name="OutA", left="a1"), AudioPort(name="OutB", left="a2")])
        inst_b = Device(name="DevB", inputs=[AudioPort(name="InX", left="b1"), AudioPort(name="InY", left="b2")])
        self.add_devices(inst_a, inst_b)
        conn_multi_to_multi = [AudioConnection(inst_a, inst_a.outputs[1], inst_b, inst_b.inputs[1])]
        self.assertEqual(self.widget._format_aggregated_connection_label(edges(conn_multi_to_multi)), "OutB → InY")

        # 3e. A single connection between default ports needs no label, even between multi-port devices
        conn_defaults = [AudioConnection(inst_a, inst_a.outputs[0], inst_b, inst_b.inputs[0])]
        self.assertEqual(self.widget._format_aggregated_connection_label(edges(conn_defaults)), "")

        # 4. Multiline formatting for multiple discrete connections without common pattern between multi-port devices
        conns_multiline = [
            AudioConnection(inst_a, inst_a.outputs[0], inst_b, inst_b.inputs[0]),
            AudioConnection(inst_a, inst_a.outputs[1], inst_b, inst_b.inputs[1]),
        ]
        label_multiline = self.widget._format_aggregated_connection_label(edges(conns_multiline))
        self.assertEqual(label_multiline, "OutA → InX\nOutB → InY")

        # 5. Multi-output to multi-input with aggregated target
        inst_multi_in = Device(name="Mixer", inputs=[AudioPort(name="Input 1", left="m1"), AudioPort(name="Input 2", left="m2")])
        self.add_devices(inst_multi_in)
        conns_single_to_multi_bundle = [
            AudioConnection(inst_single_src, inst_single_src.outputs[0], inst_multi_in, inst_multi_in.inputs[0]),
            AudioConnection(inst_single_src, inst_single_src.outputs[0], inst_multi_in, inst_multi_in.inputs[1]),
        ]
        label_single_to_multi = self.widget._format_aggregated_connection_label(edges(conns_single_to_multi_bundle))
        self.assertEqual(label_single_to_multi, "→ Inputs 1–2")

        # 6. Fallback cable count for large arbitrary bundles
        conns_large = [
            AudioConnection(inst_a, AudioPort(f"PortA{i}", left=f"a{i}"), inst_b, AudioPort(f"PortB{i}", left=f"b{i}"))
            for i in [1, 5, 9, 14]
        ]
        label_large = self.widget._format_aggregated_connection_label(edges(conns_large))
        self.assertEqual(label_large, "4 Cables")

    def test_rendering_bundled_connections_into_single_badge(self):
        # Connect multiple discrete wires between Digitakt and Time Factor
        self.app.connect("Digitakt", "Track 2", "Time Factor", "Main L")
        self.app.connect("Digitakt", "Track 3", "Time Factor", "Main L")
        self.app.connect("Digitakt", "Track 4", "Time Factor", "Main L")

        # Render offscreen widget to verify painter executes cleanly
        image = QImage(800, 600, QImage.Format_ARGB32)
        self.widget.render(image)
        self.assertFalse(image.isNull())

    def test_geometry_default_t_anchor_placement(self):
        from frangilive.ui.graph.geometry import find_non_overlapping_label_rect

        self.app.connect("Digitakt", "Track 1", "Main LR", "Main LR")
        conn = self.app.live.patch.connections[0]
        self.widget._calculate_node_rects()
        path = self.widget._connection_path(edge(conn))

        rect = find_non_overlapping_label_rect(
            path=path,
            badge_width=60.0,
            badge_height=18.0,
            offset_idx=0,
            total_pair_conns=1,
        )
        self.assertFalse(rect.isEmpty())
        self.assertGreater(rect.width(), 0)


if __name__ == "__main__":
    unittest.main()
