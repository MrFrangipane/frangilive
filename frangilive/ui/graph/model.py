"""
What a GraphCanvas draws and edits: nodes on a ring (and in its centre), and directed edges between their ports.
The canvas knows nothing of devices, patches or clocks: a GraphModel adapts the app to it.
"""
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from frangilive.events import Event

RING = "ring"
CENTER = "center"


@dataclass(frozen=True)
class GraphNode:
    key: str
    label: str
    icon: str | None = None  # File name in frangilive.resources.icons
    enabled: bool = True  # A disabled node is drawn faded, and cannot be pressed, dragged from or dropped on
    placement: Literal["ring", "center"] = RING
    caption: str | None = None  # A second line under the label, e.g. the tempo on the clock node
    caption_icon: str | None = None  # pyside6helpers icon name drawn before the caption
    accent: bool = False  # Draws the caption in the cable colour (e.g. while the transport plays)


@dataclass(frozen=True)
class GraphEdge:
    key: Hashable  # Identifies the edge for the model; opaque to the canvas
    source: str
    source_port: str
    target: str
    target_port: str


class GraphModel(Protocol):
    changed: Event  # Emitted after the nodes or edges may have changed: the canvas refreshes
    editable_defaults: bool  # Offer "Select Default Output/Input" in the node menu

    def nodes(self) -> Sequence[GraphNode]: ...

    def edges(self) -> Sequence[GraphEdge]: ...

    def outputs(self, node: str) -> Sequence[str]:
        """Port names an edge can start from (none: the node cannot be dragged from)."""

    def inputs(self, node: str) -> Sequence[str]:
        """Port names an edge can land on."""

    def default_output(self, node: str) -> str | None: ...

    def default_input(self, node: str) -> str | None: ...

    def can_connect(self, source: str, target: str) -> bool:
        """Whether a drag from `source` may land on `target`: highlights the target, or marks it invalid."""

    def connect(self, source: str, source_port: str, target: str, target_port: str) -> Hashable | None:
        """Adds an edge; returns its key (the canvas selects it), or None when refused."""

    def reconnect(self, edge: Hashable, source: str, source_port: str, target: str, target_port: str
                  ) -> Hashable | None:
        """Moves an edge to other nodes or ports, keeping its settings; returns its new key, or None when refused."""

    def disconnect(self, edge: Hashable) -> bool: ...

    def set_default_output(self, node: str, port: str) -> bool: ...

    def set_default_input(self, node: str, port: str) -> bool: ...
