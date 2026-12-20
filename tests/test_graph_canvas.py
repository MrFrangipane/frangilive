import ast
import unittest
from pathlib import Path

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from frangilive.events import Event
from frangilive.ui.graph import CENTER, GraphCanvas, GraphEdge, GraphNode


class FakeModel:
    """Hub in the centre feeding three ring nodes; 'c' is disabled."""

    editable_defaults = False

    def __init__(self):
        self.changed = Event()
        self.edge_list: list[GraphEdge] = []

    def nodes(self):
        return [GraphNode("a", "A"), GraphNode("b", "B"), GraphNode("c", "C", enabled=False),
                GraphNode("hub", "Hub", placement=CENTER, caption="42", accent=True)]

    def edges(self):
        return list(self.edge_list)

    def outputs(self, node):
        return ["out"] if node == "hub" else []

    def inputs(self, node):
        return [] if node == "hub" else ["in"]

    def default_output(self, node):
        return next(iter(self.outputs(node)), None)

    def default_input(self, node):
        return next(iter(self.inputs(node)), None)

    def can_connect(self, source, target):
        return source == "hub" and all(e.target != target for e in self.edge_list)

    def connect(self, source, source_port, target, target_port):
        self.edge_list.append(GraphEdge(target, source, source_port, target, target_port))
        self.changed.emit()
        return target

    def disconnect(self, edge):
        self.edge_list = [e for e in self.edge_list if e.key != edge]
        self.changed.emit()
        return True

    def set_default_output(self, node, port):
        return False

    def set_default_input(self, node, port):
        return False


class TestGraphCanvas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.model = FakeModel()
        self.canvas = GraphCanvas(self.model)
        self.canvas.resize(600, 400)
        self.rects = self.canvas._calculate_node_rects()

    def drag(self, source, target):
        self.canvas._handle_press(self.rects[source].center())
        self.canvas._handle_move(self.rects[target].center())
        self.canvas._handle_release(self.rects[target].center())

    def test_layout_and_hit_testing(self):
        self.assertEqual(self.rects["hub"].center(), self.canvas._canvas_center())
        self.assertEqual(self.canvas._get_node_at_pos(self.rects["hub"].center()), "hub")
        self.assertIsNone(self.canvas._get_node_at_pos(self.rects["c"].center()))  # Disabled

    def test_drag_connects_through_the_model_and_selects_the_edge(self):
        self.drag("hub", "a")
        self.assertEqual([e.target for e in self.model.edges()], ["a"])
        self.assertEqual(self.canvas.selected_key, "a")
        self.drag("hub", "a")  # The model refuses a second edge to 'a'
        self.assertEqual(len(self.model.edges()), 1)
        self.drag("a", "b")  # 'a' has no outputs: no drag
        self.assertEqual(len(self.model.edges()), 1)

    def test_selection_follows_the_model(self):
        self.drag("hub", "b")
        self.model.disconnect("b")
        self.assertIsNone(self.canvas.selected_key)

    def test_renders(self):
        self.drag("hub", "a")
        image = QImage(600, 400, QImage.Format_ARGB32)
        self.canvas.render(image)
        self.assertFalse(image.isNull())

    def test_the_graph_package_knows_nothing_of_the_domain(self):
        allowed = ("frangilive.ui", "frangilive.events", "frangilive.resources")
        for path in Path(__file__).parent.parent.joinpath("frangilive", "ui", "graph").glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("frangilive"):
                    self.assertTrue(node.module.startswith(allowed), f"{path.name} imports {node.module}")


if __name__ == "__main__":
    unittest.main()
