import math
from collections.abc import Hashable
from importlib.resources import as_file, files

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainterPath
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu, QWidget

from frangilive.ui.app_events import subscribe
from frangilive.ui.graph.config import GraphCanvasConfig
from frangilive.ui.graph.geometry import node_shape, stroked_path, trimmed_curved_path_between_shapes
from frangilive.ui.graph.model import CENTER, GraphEdge, GraphModel, GraphNode
from frangilive.ui.graph.painter import GraphPainterMixin
from frangilive.ui.graph.port_selector import PortSelectorDialog


class GraphCanvas(GraphPainterMixin, QWidget):
    """
    Touch-friendly graph editor: the model's nodes on a circle (and in its centre), and arrows for its edges.

    - Drag from a node to another to connect their default ports; hold on the source to choose its output,
      or hold over the target to choose its input.
    - Tap a wire to select it (tap again to cycle through wires between the same nodes): the wire panel beside
      the canvas follows `wireChanged` and edits `selected_edge()`.
    - Drag a handle at either end of the selected wire to another node to move that end there (default port;
      hold over the node to choose the port).
    - Double-tap or right-click a node for its menu (default ports, disconnect all); right-click a wire to
      disconnect it.

    Refreshes itself when the model's `changed` event fires.
    """

    wireChanged = Signal()  # The selected wire, or the edges, may have changed: the wire panel follows

    def __init__(self, model: GraphModel, config: GraphCanvasConfig | None = None, parent: QWidget | None = None):
        super().__init__(parent)

        self._model = model
        self._config = config if config is not None else GraphCanvasConfig()
        self._selected_key: Hashable | None = None

        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        # Drag & touch state: node keys
        self._is_dragging = False
        self._drag_source: str | None = None
        self._drag_source_port: str | None = None
        self._current_drag_pos = QPointF()
        self._rewire_edge: GraphEdge | None = None  # The selected wire whose end is dragged to another node
        self._rewire_source = False  # Which end of it: its source, or its target
        self._press_handle: tuple[GraphEdge, bool] | None = None  # Edge, and whether its source end

        self._press_pos = QPointF()
        self._press_node: str | None = None
        self._hover_target: str | None = None
        self._hover_invalid_target: str | None = None

        self._long_press_timer = QTimer(self)
        self._long_press_timer.setSingleShot(True)
        self._long_press_timer.setInterval(self._config.long_press_interval)
        self._long_press_timer.timeout.connect(self._on_source_long_press)

        self._hover_long_press_timer = QTimer(self)
        self._hover_long_press_timer.setSingleShot(True)
        self._hover_long_press_timer.setInterval(self._config.hover_long_press_interval)
        self._hover_long_press_timer.timeout.connect(self._on_hover_long_press)

        self._node_rects: dict[str, QRectF] = {}  # Node key -> rect, from the last layout

        self._icons: dict[str, QSvgRenderer | QImage] = {}  # Node key -> icon
        self._load_icons()

        subscribe(self, model.changed, self.refresh)

    @property
    def model(self) -> GraphModel:
        return self._model

    def _nodes(self) -> dict[str, GraphNode]:
        return {node.key: node for node in self._model.nodes()}

    def _node_label(self, key: str) -> str:
        node = self._nodes().get(key)
        return node.label if node is not None else key

    def _canvas_center(self):
        return QPointF(self.width() / 2.0, self.height() / 2.0)

    def _ring_radius(self) -> float:
        margin = max(self._config.node_width, self._config.node_height) / 2.0 + self._config.node_margin_padding
        return max(self._config.min_layout_radius, min(self.width(), self.height()) / 2.0 - margin)

    # -------------------------------------------------------------------------
    # Selection (edited by the wire panel)
    # -------------------------------------------------------------------------

    @property
    def selected_key(self) -> Hashable | None:
        return self._selected_key

    def selected_edge(self) -> GraphEdge | None:
        return next((e for e in self._model.edges() if e.key == self._selected_key), None)

    def select(self, key: Hashable | None) -> None:
        self._selected_key = key
        self.refresh()

    def refresh(self) -> None:
        """Drops a selection whose wire is gone, tells the wire panel, and repaints."""
        if self._selected_key is not None and self.selected_edge() is None:
            self._selected_key = None
        self.wireChanged.emit()
        self.update()

    def _load_icons(self):
        icons_resource = files("frangilive.resources.icons")
        for node in self._model.nodes():
            if not node.icon:
                continue
            try:
                with as_file(icons_resource.joinpath(node.icon)) as p:
                    if node.icon.lower().endswith(".svg"):
                        renderer = QSvgRenderer(str(p))
                        if renderer.isValid():
                            self._icons[node.key] = renderer
                    else:
                        image = QImage(str(p))
                        if not image.isNull():
                            self._icons[node.key] = image
            except Exception as e:
                print(f"Failed to load icon {node.icon} for {node.label}: {e}")

    @property
    def config(self) -> GraphCanvasConfig:
        return self._config

    @property
    def long_press_interval(self) -> int:
        return self._long_press_timer.interval()

    @long_press_interval.setter
    def long_press_interval(self, value: int):
        self._config.long_press_interval = value
        self._long_press_timer.setInterval(value)

    @property
    def hover_long_press_interval(self) -> int:
        return self._hover_long_press_timer.interval()

    @hover_long_press_interval.setter
    def hover_long_press_interval(self, value: int):
        self._config.hover_long_press_interval = value
        self._hover_long_press_timer.setInterval(value)

    # -------------------------------------------------------------------------
    # Layout and hit-testing
    # -------------------------------------------------------------------------

    def _calculate_node_rects(self) -> dict[str, QRectF]:
        """Ring nodes evenly on the circle, from the top, clockwise; centre nodes in the middle."""
        rects: dict[str, QRectF] = {}
        nodes = self._model.nodes()
        ring = [node for node in nodes if node.placement != CENTER]
        center = self._canvas_center()
        radius = self._ring_radius()
        width, height = self._config.node_width, self._config.node_height

        for i, node in enumerate(ring):
            angle = -math.pi / 2.0 + (2.0 * math.pi * i) / len(ring)
            x = center.x() + radius * math.cos(angle)
            y = center.y() + radius * math.sin(angle)
            rects[node.key] = QRectF(x - width / 2.0, y - height / 2.0, width, height)
        for node in nodes:
            if node.placement == CENTER:
                rects[node.key] = QRectF(center.x() - width / 2.0, center.y() - height / 2.0, width, height)

        self._node_rects = rects
        return rects

    def _get_node_at_pos(self, pos: QPointF) -> str | None:
        """The enabled node under pos, with touch padding. Centre nodes first: they are drawn on top."""
        padding = self._config.node_touch_padding
        nodes = self._nodes()
        for key in sorted(self._node_rects, key=lambda k: nodes[k].placement != CENTER if k in nodes else True):
            node = nodes.get(key)
            rect = self._node_rects[key]
            if node is not None and node.enabled and node_shape(
                    rect.adjusted(-padding, -padding, padding, padding)).contains(pos):
                return key
        return None

    def _connection_path(self, edge: GraphEdge, offset_idx: int = 0) -> QPainterPath:
        """The drawn path of an edge; offset_idx bends edges between the same two nodes apart."""
        src_rect = self._node_rects.get(edge.source)
        tgt_rect = self._node_rects.get(edge.target)
        if not src_rect or not tgt_rect:
            return QPainterPath()
        return trimmed_curved_path_between_shapes(
            start_shape=node_shape(src_rect),
            start_center=src_rect.center(),
            end_shape=node_shape(tgt_rect),
            end_point=tgt_rect.center(),
            center=self._canvas_center(),
            curvature=self._config.wire_curvature,
            offset_idx=offset_idx,
            curvature_offset=self._config.wire_curvature_offset,
        )

    def _edge_paths(self) -> list[tuple[GraphEdge, QPainterPath]]:
        """Each edge with its drawn path. Grouping must match painter._draw_connection_arrows."""
        drawn_pairs: dict[tuple[str, str], int] = {}
        paths = []
        for edge in self._model.edges():
            pair = tuple(sorted((edge.source, edge.target)))
            offset_idx = drawn_pairs.get(pair, 0)
            drawn_pairs[pair] = offset_idx + 1
            paths.append((edge, self._connection_path(edge, offset_idx=offset_idx)))
        return paths

    def _get_connection_at_pos(self, pos: QPointF, threshold: float | None = None) -> GraphEdge | None:
        """The edge whose drawn path passes near pos."""
        hit_threshold = threshold if threshold is not None else self._config.connection_hit_threshold
        for edge, path in self._edge_paths():
            if not path.isEmpty() and stroked_path(path, hit_threshold * 2.0).contains(pos):
                return edge
        return None

    def _selected_handles(self) -> list[tuple[bool, QPointF]]:
        """The grab handles of the selected wire: (whether its source end, position). None while dragging."""
        if self._is_dragging or self._selected_key is None:
            return []
        path = next((p for e, p in self._edge_paths() if e.key == self._selected_key), QPainterPath())
        if path.isEmpty():
            return []
        handles = [(False, path.pointAtPercent(1.0))]
        if self._has_other_sources():
            handles.append((True, path.pointAtPercent(0.0)))
        return handles

    def _has_other_sources(self) -> bool:
        """Whether the source end of a wire can move anywhere: another node has outputs."""
        return sum(1 for node in self._model.nodes() if node.enabled and self._model.outputs(node.key)) > 1

    def _get_handle_at_pos(self, pos: QPointF) -> tuple[GraphEdge, bool] | None:
        """The selected wire, and whether its source end, when pos is on one of its handles (nearest first)."""
        edge = self.selected_edge()
        radius = self._config.wire_handle_hit_radius
        hits = [(math.hypot(pos.x() - p.x(), pos.y() - p.y()), is_source)
                for is_source, p in self._selected_handles()]
        hits = [hit for hit in hits if hit[0] <= radius]
        return (edge, min(hits)[1]) if hits and edge is not None else None

    def _edges_involving(self, key: str) -> list[GraphEdge]:
        return [e for e in self._model.edges() if key in (e.source, e.target)]

    def _is_target_valid_for_connection(self, source: str, target: str) -> bool:
        return source != target and self._model.can_connect(source, target)

    @property
    def _drag_anchor(self) -> str | None:
        """The node the dragged wire stays attached to: its source, or its target when its source end moves."""
        if self._rewire_edge is not None and self._rewire_source:
            return self._rewire_edge.target
        return self._drag_source

    def _drag_path(self, node_rects: dict[str, QRectF]) -> QPainterPath:
        """The path of the wire being dragged, between its anchor and the hovered node, or the finger."""
        anchor_rect = node_rects.get(self._drag_anchor) if self._drag_anchor else None
        if not anchor_rect:
            return QPainterPath()

        free_shape = QPainterPath()
        free_point = self._current_drag_pos
        hovered = self._hover_target or self._hover_invalid_target
        if hovered and hovered in node_rects:
            free_shape = node_shape(node_rects[hovered])
            free_point = node_rects[hovered].center()

        if self._rewire_edge is not None and self._rewire_source:
            start_shape, start_center = free_shape, free_point
            end_shape, end_point = node_shape(anchor_rect), anchor_rect.center()
        else:
            start_shape, start_center = node_shape(anchor_rect), anchor_rect.center()
            end_shape, end_point = (free_shape if hovered else None), free_point

        return trimmed_curved_path_between_shapes(
            start_shape=start_shape,
            start_center=start_center,
            end_shape=end_shape,
            end_point=end_point,
            center=self._canvas_center(),
            curvature=self._config.wire_curvature,
        )

    def _is_drop_valid(self, node: str) -> bool:
        """Whether the dragged wire may land on node: as a new wire, or as the moved end of the selected one."""
        edge = self._rewire_edge
        if edge is None:
            return bool(self._drag_source) and self._is_target_valid_for_connection(self._drag_source, node)
        if self._rewire_source:
            return bool(self._model.outputs(node)) and self._is_target_valid_for_connection(node, edge.target)
        return self._is_target_valid_for_connection(edge.source, node)

    def _is_drop_ignored(self, node: str) -> bool:
        """The anchor, or the node the moved end is already on: no highlight, and dropping there does nothing."""
        if node == self._drag_anchor:
            return True
        edge = self._rewire_edge
        return edge is not None and node == (edge.source if self._rewire_source else edge.target)

    # -------------------------------------------------------------------------
    # Touch & mouse
    # -------------------------------------------------------------------------

    def _cancel_drag(self):
        """Cancels any in-progress dragging or pending long-press interactions."""
        self._long_press_timer.stop()
        self._hover_long_press_timer.stop()
        self._is_dragging = False
        self._drag_source = None
        self._drag_source_port = None
        self._rewire_edge = None
        self._rewire_source = False
        self._press_handle = None
        self._hover_target = None
        self._hover_invalid_target = None
        self._press_node = None
        self.update()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape and self._is_dragging:
            self._cancel_drag()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._handle_press(event.position())
        elif event.button() == Qt.RightButton:
            self._handle_right_click(event.position())

    def mouseMoveEvent(self, event: QMouseEvent):
        self._handle_move(event.position())

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._handle_release(event.position())

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            node = self._get_node_at_pos(event.position())
            if node:
                self._show_node_menu(node)
            else:
                self._handle_press(event.position())

    def _handle_press(self, pos: QPointF):
        self._press_pos = pos
        self._press_handle = self._get_handle_at_pos(pos)
        if self._press_handle is not None:  # Before nodes: the handles sit on their borders
            self._press_node = None
            self.update()
            return

        node = self._get_node_at_pos(pos)
        if node:
            self._press_node = node
            self._long_press_timer.start()
        else:
            self._press_node = None
            edge = self._get_connection_at_pos(pos)
            if edge:
                # Tapping the selected wire again selects the next one between the same nodes
                pair = {edge.source, edge.target}
                candidates = [e for e in self._model.edges() if {e.source, e.target} == pair]
                keys = [e.key for e in candidates]
                if self._selected_key in keys:
                    edge = candidates[(keys.index(self._selected_key) + 1) % len(candidates)]
            self._selected_key = edge.key if edge else None

        self.refresh()

    def _handle_move(self, pos: QPointF):
        moved = math.hypot(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y())
        if self._press_handle and not self._is_dragging and moved > self._config.drag_threshold:
            edge, is_source = self._press_handle
            self._is_dragging = True
            self._rewire_edge = edge
            self._rewire_source = is_source
            self._drag_source = None if is_source else edge.source
            self._drag_source_port = None if is_source else edge.source_port
            self._current_drag_pos = pos

        if self._press_node and not self._is_dragging and moved > self._config.drag_threshold:
            self._long_press_timer.stop()
            if self._model.outputs(self._press_node):
                self._is_dragging = True
                self._drag_source = self._press_node
                self._drag_source_port = self._model.default_output(self._press_node)
                self._current_drag_pos = pos

        if self._is_dragging:
            self._current_drag_pos = pos
            target = self._get_node_at_pos(pos)

            if target and not self._is_drop_ignored(target):
                if self._is_drop_valid(target):
                    self._hover_target = target
                    self._hover_invalid_target = None
                    self._hover_long_press_timer.start()
                else:
                    self._hover_target = None
                    self._hover_invalid_target = target
                    self._hover_long_press_timer.stop()
            else:
                self._hover_target = None
                self._hover_invalid_target = None
                self._hover_long_press_timer.stop()

            self.update()

    def _handle_release(self, pos: QPointF):
        self._long_press_timer.stop()
        self._hover_long_press_timer.stop()

        if self._is_dragging:
            node = self._get_node_at_pos(pos)
            if node and not self._is_drop_ignored(node) and self._is_drop_valid(node):
                self._drop(node, None)
            self._cancel_drag()
        else:
            self._press_node = None
            self._press_handle = None
            self.update()

    def _drop(self, node: str, port: str | None) -> None:
        """Lands the dragged wire on node, on port (its default port when None): connects, or moves the end."""
        edge = self._rewire_edge
        if edge is not None and self._rewire_source:
            port = port or self._model.default_output(node)
            if port:
                self._reconnect(edge, node, port, edge.target, edge.target_port)
            return
        port = port or self._model.default_input(node)
        if not port:
            return
        if edge is not None:
            self._reconnect(edge, edge.source, edge.source_port, node, port)
        elif self._drag_source and self._drag_source_port:
            self._connect_nodes(self._drag_source, self._drag_source_port, node, port)

    def _handle_right_click(self, pos: QPointF):
        node = self._get_node_at_pos(pos)
        if node:
            self._show_node_menu(node)
            return
        edge = self._get_connection_at_pos(pos)
        if edge:
            self.disconnect(edge.key)

    # -------------------------------------------------------------------------
    # Long press: port selection
    # -------------------------------------------------------------------------

    def _on_source_long_press(self):
        """Held on the source node: choose the output to drag from (when it has several)."""
        self._long_press_timer.stop()
        if not self._press_node:
            return

        node = self._press_node
        outputs = list(self._model.outputs(node))
        if not outputs:
            self._cancel_drag()
            return
        if len(outputs) == 1:
            self._start_drag(node, outputs[0])
            return

        dialog = PortSelectorDialog(
            device_name=self._node_label(node),
            port_names=outputs,
            current_default=self._model.default_output(node),
            is_output=True,
            config=self._config,
            parent=self,
        )
        if dialog.exec() and dialog.selected_port:
            self._start_drag(node, dialog.selected_port)
        else:
            self._cancel_drag()

    def _start_drag(self, node: str, port: str) -> None:
        self._drag_source = node
        self._drag_source_port = port
        self._is_dragging = True
        self._current_drag_pos = self._press_pos
        self.update()

    def _on_hover_long_press(self):
        """
        Held over a valid node while dragging: choose its port (when it has several), then connect, or move
        the end of the selected wire there. The port is an output when the source end moves, else an input.
        """
        self._hover_long_press_timer.stop()
        node = self._hover_target
        if not self._is_dragging or not node:
            return
        if not self._is_drop_valid(node):
            self._cancel_drag()
            return

        is_output = self._rewire_edge is not None and self._rewire_source
        ports = list(self._model.outputs(node) if is_output else self._model.inputs(node))
        if len(ports) == 1:
            self._drop(node, ports[0])
            self._cancel_drag()
            return

        dialog = PortSelectorDialog(
            device_name=self._node_label(node),
            port_names=ports,
            current_default=self._model.default_output(node) if is_output else self._model.default_input(node),
            is_output=is_output,
            config=self._config,
            parent=self,
        )
        if dialog.exec() and dialog.selected_port:
            self._drop(node, dialog.selected_port)
        self._cancel_drag()

    # -------------------------------------------------------------------------
    # Node menu
    # -------------------------------------------------------------------------

    def _show_node_menu(self, node: str):
        """Default ports (when the model allows choosing them) and Disconnect All."""
        menu = QMenu(self)
        menu.addSection(f"{self._node_label(node)} Ports")

        if self._model.editable_defaults and len(self._model.outputs(node)) > 1:
            out_action = menu.addAction(f"Select Default Output ({self._model.default_output(node) or 'None'})")
            out_action.triggered.connect(lambda: self._select_default_port(node, is_output=True))

        if self._model.editable_defaults and len(self._model.inputs(node)) > 1:
            in_action = menu.addAction(f"Select Default Input ({self._model.default_input(node) or 'None'})")
            in_action.triggered.connect(lambda: self._select_default_port(node, is_output=False))

        edges = self._edges_involving(node)
        if edges:
            menu.addSeparator()
            disconnect_action = menu.addAction(f"Disconnect All ({len(edges)} connections)")
            disconnect_action.triggered.connect(lambda: self._disconnect_node(node))

        menu.exec(self.mapToGlobal(self._node_rects.get(node, QRectF()).center().toPoint()))

    def _select_default_port(self, node: str, is_output: bool):
        ports = list(self._model.outputs(node) if is_output else self._model.inputs(node))
        set_default = self._model.set_default_output if is_output else self._model.set_default_input
        if len(ports) <= 1:
            if ports:
                set_default(node, ports[0])
            return

        dialog = PortSelectorDialog(
            device_name=self._node_label(node),
            port_names=ports,
            current_default=self._model.default_output(node) if is_output else self._model.default_input(node),
            is_output=is_output,
            config=self._config,
            parent=self,
        )
        if dialog.exec() and dialog.selected_port:
            set_default(node, dialog.selected_port)
            self.update()

    # -------------------------------------------------------------------------
    # Edits, through the model
    # -------------------------------------------------------------------------

    def _connect_nodes(self, source: str, source_port: str, target: str, target_port: str):
        key = self._model.connect(source, source_port, target, target_port)
        if key is not None:
            self._selected_key = key
        self.refresh()  # The model refreshed the canvas before the new wire was selected; a failure ends a drag

    def _reconnect(self, edge: GraphEdge, source: str, source_port: str, target: str, target_port: str):
        key = self._model.reconnect(edge.key, source, source_port, target, target_port)
        if key is not None:
            self._selected_key = key
        self.refresh()

    def disconnect(self, edge: Hashable):
        if not self._model.disconnect(edge):
            self.refresh()

    def _disconnect_node(self, node: str):
        for edge in self._edges_involving(node):
            self.disconnect(edge.key)
