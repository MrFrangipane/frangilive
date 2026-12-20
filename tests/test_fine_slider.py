import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frangilive.ui.widgets import FineSlider


class TestFineSlider(unittest.TestCase):
    """Vertical slider, 20 px wide and 230 px tall, range -200..60 (level in tenths of dB)."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.slider = FineSlider(Qt.Vertical)
        self.slider.setRange(-200, 60)
        self.slider.resize(20, 230)
        self.slider.show()
        self.values: list[int] = []
        self.slider.valueChanged.connect(self.values.append)

    def tearDown(self):
        self.slider.deleteLater()

    def drag(self, start: QPoint, *moves: QPoint) -> None:
        QTest.mousePress(self.slider, Qt.LeftButton, pos=start)
        for pos in moves:
            QTest.mouseMove(self.slider, pos)
        QTest.mouseRelease(self.slider, Qt.LeftButton, pos=moves[-1] if moves else start)

    def test_pressing_does_not_jump(self):
        self.drag(QPoint(10, 220))
        self.drag(QPoint(10, 5))
        self.assertEqual(self.slider.value(), 0)
        self.assertEqual(self.values, [])

    def test_drag_is_relative_and_up_increases(self):
        self.drag(QPoint(10, 200), QPoint(10, 190), QPoint(10, 180))
        moved = self.slider.value()
        self.assertGreater(moved, 0)
        self.slider.setValue(0)
        self.drag(QPoint(10, 50), QPoint(10, 60), QPoint(10, 70))
        self.assertEqual(self.slider.value(), -moved)

    def test_farther_across_is_finer(self):
        self.drag(QPoint(10, 100), QPoint(10, 80))
        near = self.slider.value()
        self.slider.setValue(0)
        self.drag(QPoint(150, 100), QPoint(150, 80))
        far = self.slider.value()
        self.assertGreater(near, 0)
        self.assertGreater(far, 0)
        self.assertLess(far * 3, near)

    def test_moving_across_does_not_change_value(self):
        self.drag(QPoint(10, 100), QPoint(80, 100), QPoint(200, 100), QPoint(-150, 100))
        self.assertEqual(self.slider.value(), 0)

    def test_slow_fine_moves_accumulate(self):
        far = QPoint(300, 0)
        self.assertLess(self.slider.speed_at(far), 0.2)
        self.drag(QPoint(300, 150), *(QPoint(300, 150 - y) for y in range(1, 21)))
        self.assertGreater(self.slider.value(), 0)

    def test_value_is_clamped(self):
        self.drag(QPoint(10, 220), QPoint(10, -2000))
        self.assertEqual(self.slider.value(), 60)
        self.drag(QPoint(10, 10), QPoint(10, 5000))
        self.assertEqual(self.slider.value(), -200)

    def test_double_click_resets(self):
        self.slider.reset_value = 0
        self.slider.setValue(-123)
        QTest.mouseDClick(self.slider, Qt.LeftButton, pos=QPoint(10, 30))
        self.assertEqual(self.slider.value(), 0)
        QTest.mouseRelease(self.slider, Qt.LeftButton, pos=QPoint(10, 30))  # Real devices release after
        self.assertFalse(self.slider.isSliderDown())


if __name__ == "__main__":
    unittest.main()
