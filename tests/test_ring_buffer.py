from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.ring_buffer import SerialLineRecord, SerialLineRingBuffer


class TestRingBuffer(unittest.TestCase):
	def test_keeps_insertion_order(self) -> None:
		ring = SerialLineRingBuffer(max_size=3)
		ring.append(SerialLineRecord(timestamp="t1", line="one"))
		ring.append(SerialLineRecord(timestamp="t2", line="two"))

		records = ring.snapshot()
		self.assertEqual([rec.line for rec in records], ["one", "two"])

	def test_discards_oldest_when_full(self) -> None:
		ring = SerialLineRingBuffer(max_size=2)
		ring.append(SerialLineRecord(timestamp="t1", line="one"))
		ring.append(SerialLineRecord(timestamp="t2", line="two"))
		ring.append(SerialLineRecord(timestamp="t3", line="three"))

		records = ring.snapshot()
		self.assertEqual([rec.line for rec in records], ["two", "three"])

	def test_pop_oldest(self) -> None:
		ring = SerialLineRingBuffer(max_size=2)
		ring.append(SerialLineRecord(timestamp="t1", line="one"))

		first = ring.pop_oldest()
		second = ring.pop_oldest()

		self.assertIsNotNone(first)
		self.assertEqual(first.line, "one")
		self.assertIsNone(second)


if __name__ == "__main__":
	unittest.main()
