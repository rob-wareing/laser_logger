from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.reader import stream_serial_to_stdout
from serial_monitor.ring_buffer import SerialLineRingBuffer


class TestOutput(unittest.TestCase):

	def test_stream_writes_incoming_text_to_stdout(self) -> None:
		fake_serial = Mock()
		fake_serial.in_waiting = 12
		fake_serial.read.side_effect = [b"N 055 1234\r", KeyboardInterrupt()]

		stdout = io.StringIO()
		with patch("sys.stdout", new=stdout):
			with patch("serial_monitor.reader.datetime") as mock_dt:
				class FakeNow:
					def strftime(self, fmt):
						# Simulate the format: "%Y-%m-%d %H:%M:%S.%f"[:-3]
						return "2026-04-15 12:34:56.789123"
				mock_dt.now.return_value = FakeNow()
				with self.assertRaises(KeyboardInterrupt):
					stream_serial_to_stdout(fake_serial)

		output = stdout.getvalue()
		self.assertIn("[2026-04-15 12:34:56.789] Direction: N | Speed: 055 | Distance: 1234", output)


	def test_stream_decodes_with_replace_error_strategy(self) -> None:
		fake_serial = Mock()
		fake_serial.in_waiting = 3
		fake_serial.read.side_effect = [b"\xff\r", KeyboardInterrupt()]

		stdout = io.StringIO()
		with patch("sys.stdout", new=stdout):
			with patch("serial_monitor.reader.datetime") as mock_dt:
				class FakeNow:
					def strftime(self, fmt):
						return "2026-04-15 12:34:56.789123"
				mock_dt.now.return_value = FakeNow()
				with self.assertRaises(KeyboardInterrupt):
					stream_serial_to_stdout(fake_serial, encoding="utf-8", errors="replace")

		output = stdout.getvalue()
		self.assertIn("[2026-04-15 12:34:56.789] Direction: - | Speed: - | Distance: \ufffd", output)

	def test_stream_handles_missing_direction_and_speed_as_spaces(self) -> None:
		fake_serial = Mock()
		fake_serial.in_waiting = 8
		fake_serial.read.side_effect = [b"    9876\r", KeyboardInterrupt()]

		stdout = io.StringIO()
		with patch("sys.stdout", new=stdout):
			with patch("serial_monitor.reader.datetime") as mock_dt:
				class FakeNow:
					def strftime(self, fmt):
						return "2026-04-15 12:34:56.789123"

				mock_dt.now.return_value = FakeNow()
				with self.assertRaises(KeyboardInterrupt):
					stream_serial_to_stdout(fake_serial)

		output = stdout.getvalue()
		self.assertIn("[2026-04-15 12:34:56.789] Direction: - | Speed: - | Distance: 9876", output)

	def test_stream_appends_records_to_ring_buffer(self) -> None:
		fake_serial = Mock()
		fake_serial.in_waiting = 6
		fake_serial.read.side_effect = [b"A\rB\rC\r", KeyboardInterrupt()]

		ring = SerialLineRingBuffer(max_size=2)

		with patch("serial_monitor.reader.datetime") as mock_dt:
			class FakeNow:
				def __init__(self) -> None:
					self.calls = 0

				def strftime(self, fmt):
					self.calls += 1
					return f"2026-04-15 12:34:56.{self.calls:06d}"

			mock_dt.now.return_value = FakeNow()
			with patch("sys.stdout", new=io.StringIO()):
				with self.assertRaises(KeyboardInterrupt):
					stream_serial_to_stdout(fake_serial, line_buffer=ring)

		records = ring.snapshot()
		self.assertEqual(len(records), 2)
		self.assertEqual(records[0].line, "B")
		self.assertEqual(records[1].line, "C")


if __name__ == "__main__":
	unittest.main()
