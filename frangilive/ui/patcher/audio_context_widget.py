from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QVBoxLayout, QWidget
from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.ui import icons
from frangilive.ui.graph.canvas import GraphCanvas
from frangilive.ui.graph.config import GraphCanvasConfig
from frangilive.ui.graph.context_widget import GraphContextWidget, WirePanel
from frangilive.ui.patcher.audio_patch_model import AudioPatchModel
from frangilive.ui.widgets import FineSlider


class AudioWirePanel(WirePanel):
    """Selected audio wire: source and target ports, level, delete."""

    def __init__(self, app: FrangiliveApp, canvas: GraphCanvas, parent: QWidget | None = None):
        super().__init__(canvas, parent)
        self._app = app
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.source_label = QLabel()
        self.target_label = QLabel()
        self.source_port_combo = QComboBox()
        self.target_port_combo = QComboBox()
        for label, combo in ((self.source_label, self.source_port_combo),
                             (self.target_label, self.target_port_combo)):
            label.setWordWrap(True)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(1)
            layout.addWidget(label)
            layout.addWidget(combo)
            combo.currentTextChanged.connect(self._set_ports)
        self.level_label = QLabel()
        layout.addWidget(self.level_label)
        self.level_slider = FineSlider(Qt.Vertical, reset_value=0)  # 0.0 dB
        self.level_slider.setRange(-200, 60)
        self.level_slider.valueChanged.connect(self._set_level)
        layout.addWidget(self.level_slider, 1, Qt.AlignHCenter)
        self.delete_button = QPushButton("Delete wire")
        set_style_property(self.delete_button, "accent", "2")
        icons.set_button_icon(self.delete_button, "trash")
        self.delete_button.clicked.connect(self._delete)
        layout.addWidget(self.delete_button)
        self._follow_canvas()

    def selected_connection(self) -> AudioConnection | None:
        return self._canvas.model.connection(self._canvas.selected_key)

    def sync(self) -> None:
        connection = self.selected_connection()
        for control in (self.source_port_combo, self.target_port_combo, self.level_slider, self.delete_button):
            control.setEnabled(connection is not None)
        if connection is None:
            self.source_label.setText("")
            self.target_label.setText("")
            self.level_label.setText("Level")
            for combo in (self.source_port_combo, self.target_port_combo):
                with QSignalBlocker(combo):
                    combo.clear()
            return
        self.source_label.setText(connection.source_device.name)
        self.target_label.setText(connection.target_device.name)
        for combo, ports, selected in ((self.source_port_combo, connection.source_device.outputs, connection.source_port),
                                       (self.target_port_combo, connection.target_device.inputs, connection.target_port)):
            with QSignalBlocker(combo):
                names = [port.name for port in ports]
                if [combo.itemText(i) for i in range(combo.count())] != names:
                    combo.clear()
                    combo.addItems(names)
                combo.setCurrentText(selected.name)
        self.level_label.setText(f"Level: {connection.level_db:+.1f} dB")
        with QSignalBlocker(self.level_slider):
            self.level_slider.setValue(round(connection.level_db * 10))

    def _set_ports(self) -> None:
        connection = self.selected_connection()
        if connection is None:
            return
        source = self.source_port_combo.currentText()
        target = self.target_port_combo.currentText()
        try:
            success = self._app.set_connection_ports(connection, source, target)
        except ValueError:
            success = False
        if success:
            self._canvas.select((connection.source_device.name, source, connection.target_device.name, target))
        else:
            self._canvas.refresh()  # Puts the combos back

    def _set_level(self, value: int) -> None:
        connection = self.selected_connection()
        if connection is None or not self._app.set_connection_level(connection, value / 10.0):
            self._canvas.refresh()  # Puts the slider back

    def _delete(self) -> None:
        connection = self.selected_connection()
        if connection is not None:
            self._canvas.disconnect(connection.key)
        else:
            self._canvas.refresh()


class AudioContextWidget(GraphContextWidget):
    """Audio context: [ wire panel | patch canvas ]."""

    def __init__(self, app: FrangiliveApp, config: GraphCanvasConfig | None = None, parent: QWidget | None = None):
        canvas = GraphCanvas(AudioPatchModel(app), config=config)
        super().__init__(canvas, AudioWirePanel(app, canvas), parent)
