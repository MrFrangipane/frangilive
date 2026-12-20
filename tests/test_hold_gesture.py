import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from frangilive.ui.widgets import HoldGesture


class TestHoldGesture(unittest.TestCase):
    """Left half of a widget is target "left"; the right half is nothing."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = QWidget()
        self.widget.resize(100, 40)
        self.gesture = HoldGesture(self.widget, lambda pos: "left" if pos.x() < 50 else None, 40, self.widget)
        self.progress: list[tuple[str, float]] = []
        self.held: list[str] = []
        self.gesture.progressed.connect(lambda target, value: self.progress.append((target, value)))
        self.gesture.held.connect(self.held.append)

    def tearDown(self):
        self.widget.deleteLater()

    def test_holding_fires_once_and_resets_progress(self):
        QTest.mousePress(self.widget, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        self.assertEqual(self.gesture.target, "left")
        QTest.qWait(150)
        self.assertEqual(self.held, ["left"])
        self.assertIsNone(self.gesture.target)
        self.assertEqual(self.progress[-1], ("left", 0.0))
        self.assertTrue(any(0.0 < value for _, value in self.progress))

    def test_release_or_moving_cancels(self):
        QTest.mousePress(self.widget, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        QTest.mouseRelease(self.widget, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        QTest.mousePress(self.widget, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        QTest.mouseMove(self.widget, QPoint(10 + 2 * QApplication.startDragDistance(), 10))
        QTest.qWait(150)
        self.assertEqual(self.held, [])
        self.assertEqual(self.progress[-1], ("left", 0.0))

    def test_nothing_under_the_press_starts_nothing(self):
        QTest.mousePress(self.widget, Qt.MouseButton.LeftButton, pos=QPoint(80, 10))
        QTest.qWait(150)
        self.assertIsNone(self.gesture.target)
        self.assertEqual((self.held, self.progress), ([], []))


if __name__ == "__main__":
    unittest.main()
