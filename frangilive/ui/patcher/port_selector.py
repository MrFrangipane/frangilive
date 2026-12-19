import math
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QGridLayout, QSizePolicy
)

from pyside6helpers.css import set_style_property

from frangilive.ui import icons
from frangilive.ui.patcher.config import PatcherWidgetConfig
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT


class PortSelectorDialog(QDialog):
    """
    Touch-friendly dialog for selecting an input or output port of an audio instrument.
    Lays out buttons in at most max_rows rows across dynamic columns for optimal touch ergonomics.
    """

    def __init__(
        self,
        instrument_name: str,
        port_names: list[str],
        current_default: str | None = None,
        is_output: bool = True,
        config: PatcherWidgetConfig | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._config = config if config is not None else PatcherWidgetConfig()
        self.setWindowTitle(f"Select {'Output' if is_output else 'Input'} Port")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_DeleteOnClose, False)

        self._selected_port: str | None = None

        set_style_property(self, "role", "popup")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            self._config.port_selector_layout_margin_left,
            self._config.port_selector_layout_margin_top,
            self._config.port_selector_layout_margin_right,
            self._config.port_selector_layout_margin_bottom,
        )
        layout.setSpacing(self._config.port_selector_layout_spacing)

        # Header
        title_type = "Output" if is_output else "Input"
        title_label = QLabel(f"{instrument_name} — Select {title_type} Port", self)
        set_style_property(title_label, "role", "title")
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)

        sub_label = QLabel("Tap a port to select", self)
        set_style_property(sub_label, "role", "header")
        sub_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(sub_label)

        # Scroll area for ports
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.NoFrame)

        container = QWidget()
        grid = QGridLayout(container)
        grid.setSpacing(self._config.port_selector_grid_spacing)
        grid.setContentsMargins(
            self._config.port_selector_grid_margin,
            self._config.port_selector_grid_margin,
            self._config.port_selector_grid_margin,
            self._config.port_selector_grid_margin,
        )

        # Ensure at most max_rows button rows max
        max_rows = self._config.port_selector_max_rows
        num_ports = len(port_names)
        cols = max(1, math.ceil(num_ports / max_rows)) if num_ports > 0 else 1

        for idx, port_name in enumerate(port_names):
            btn = QPushButton(port_name, container)
            btn.setMinimumHeight(BUTTON_HEIGHT)
            if port_name == current_default:
                # Current default: shown as a checked toggle
                btn.setCheckable(True)
                btn.setChecked(True)
                icons.set_button_icon(btn, "star")

            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            btn.clicked.connect(lambda checked=False, p=port_name: self._on_port_clicked(p))
            row = idx // cols
            col = idx % cols
            grid.addWidget(btn, row, col)

        scroll_area.setWidget(container)
        layout.addWidget(scroll_area)

        # Cancel button
        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setMinimumHeight(BUTTON_HEIGHT)
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(cancel_btn)

        # Sizing: wider window to fit grid with max rows
        base_col_width = self._config.port_selector_base_col_width
        computed_width = max(
            self._config.port_selector_min_width,
            cols * base_col_width + self._config.port_selector_width_padding,
        )
        if parent and hasattr(parent, "width") and parent.width() > 200:
            computed_width = min(
                computed_width,
                max(self._config.port_selector_min_width, parent.width() - self._config.port_selector_parent_margin),
            )

        actual_rows = min(max_rows, math.ceil(num_ports / cols)) if num_ports > 0 else 1
        computed_height = self._config.port_selector_base_height + actual_rows * self._config.port_selector_row_height

        self.setMinimumWidth(computed_width)
        self.setMaximumWidth(min(self._config.port_selector_max_width, computed_width + self._config.port_selector_extra_width))
        self.setMinimumHeight(min(self._config.port_selector_max_height, computed_height))
        self.adjustSize()

    def _on_port_clicked(self, port_name: str):
        self._selected_port = port_name
        self.accept()

    @property
    def selected_port(self) -> str | None:
        return self._selected_port
