from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.cli import build_parser, main
from serial_monitor.serial_connection import SerialConnectionError


class TestCli(unittest.TestCase):
	def test_build_parser_defaults(self) -> None:
		parser = build_parser()
		args = parser.parse_args(["COM3"])

		self.assertEqual(args.port, "COM3")
		self.assertEqual(args.baud, 9600)
		self.assertEqual(args.timeout, 1.0)
		self.assertEqual(args.encoding, "utf-8")
		self.assertEqual(args.errors, "replace")
		self.assertEqual(args.buffer_size, 0)
		self.assertEqual(args.ipc_port, 0)
		self.assertEqual(args.ipc_host, "127.0.0.1")

	def test_main_invalid_baud_exits(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["COM3", "--baud", "0"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_returns_2_on_connection_error(self) -> None:
		stderr = io.StringIO()
		with patch("serial_monitor.cli.open_serial_connection", side_effect=SerialConnectionError("boom")):
			with patch("sys.stderr", new=stderr):
				rc = main(["COM3"])

		self.assertEqual(rc, 2)
		self.assertIn("boom", stderr.getvalue())

	def test_main_handles_keyboard_interrupt_and_closes_port(self) -> None:
		fake_serial = Mock()
		fake_serial.is_open = True

		stderr = io.StringIO()
		with patch("serial_monitor.cli.open_serial_connection", return_value=fake_serial):
			with patch("serial_monitor.cli.stream_serial_to_stdout", side_effect=KeyboardInterrupt):
				with patch("sys.stderr", new=stderr):
					rc = main(["COM3"])

		self.assertEqual(rc, 0)
		fake_serial.close.assert_called_once()
		self.assertIn("Stopping serial monitor.", stderr.getvalue())

	def test_main_passes_custom_encoding_and_errors_to_stream(self) -> None:
		fake_serial = Mock()
		fake_serial.is_open = True

		with patch("serial_monitor.cli.open_serial_connection", return_value=fake_serial):
			with patch("serial_monitor.cli.stream_serial_to_stdout") as stream_mock:
				rc = main(["COM3", "--encoding", "latin-1", "--errors", "ignore"])

		self.assertEqual(rc, 0)
		stream_mock.assert_called_once_with(fake_serial, encoding="latin-1", errors="ignore", line_buffer=None)
		fake_serial.close.assert_called_once()

	def test_main_enables_ring_buffer_when_buffer_size_set(self) -> None:
		fake_serial = Mock()
		fake_serial.is_open = True
		fake_buffer = object()

		with patch("serial_monitor.cli.open_serial_connection", return_value=fake_serial):
			with patch("serial_monitor.cli.SerialLineRingBuffer", return_value=fake_buffer) as ring_ctor:
				with patch("serial_monitor.cli.stream_serial_to_stdout") as stream_mock:
					rc = main(["COM3", "--buffer-size", "100"])

		self.assertEqual(rc, 0)
		ring_ctor.assert_called_once_with(max_size=100)
		stream_mock.assert_called_once_with(fake_serial, encoding="utf-8", errors="replace", line_buffer=fake_buffer)
		fake_serial.close.assert_called_once()

	def test_main_invalid_buffer_size_exits(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["COM3", "--buffer-size", "-1"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_invalid_ipc_port_exits(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["COM3", "--ipc-port", "70000"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_ipc_requires_enabled_buffer(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["COM3", "--ipc-port", "9000"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_starts_and_stops_ipc_server(self) -> None:
		fake_serial = Mock()
		fake_serial.is_open = True
		fake_buffer = object()
		fake_server = Mock()
		fake_server.start.return_value = 9900

		stderr = io.StringIO()
		with patch("serial_monitor.cli.open_serial_connection", return_value=fake_serial):
			with patch("serial_monitor.cli.SerialLineRingBuffer", return_value=fake_buffer):
				with patch("serial_monitor.cli.RingBufferTcpServer", return_value=fake_server) as server_ctor:
					with patch("serial_monitor.cli.stream_serial_to_stdout", side_effect=KeyboardInterrupt):
						with patch("sys.stderr", new=stderr):
							rc = main(["COM3", "--buffer-size", "100", "--ipc-port", "9900", "--ipc-host", "127.0.0.1"])

		self.assertEqual(rc, 0)
		server_ctor.assert_called_once_with(line_buffer=fake_buffer, host="127.0.0.1", port=9900)
		fake_server.start.assert_called_once()
		fake_server.stop.assert_called_once()
		self.assertIn("IPC server listening on 127.0.0.1:9900", stderr.getvalue())

	def test_main_passes_baud_and_timeout_to_connection(self) -> None:
		fake_serial = Mock()
		fake_serial.is_open = True

		with patch("serial_monitor.cli.open_serial_connection", return_value=fake_serial) as open_conn:
			with patch("serial_monitor.cli.stream_serial_to_stdout"):
				main(["COM3", "--baud", "38400", "--timeout", "2.5"])

		open_conn.assert_called_once_with(port="COM3", baudrate=38400, timeout=2.5)
		fake_serial.close.assert_called_once()

	def test_main_list_ports_prints_ports_and_exits(self) -> None:
		with patch("serial_monitor.cli.list_serial_ports", return_value=["COM1", "COM2"]):
			stdout = io.StringIO()
			with patch("sys.stdout", new=stdout):
				rc = main(["--list-ports"])

		self.assertEqual(rc, 0)
		output = stdout.getvalue().splitlines()
		self.assertIn("COM1", output)
		self.assertIn("COM2", output)

	def test_main_list_ports_prints_nothing_if_none(self) -> None:
		with patch("serial_monitor.cli.list_serial_ports", return_value=[]):
			stdout = io.StringIO()
			with patch("sys.stdout", new=stdout):
				rc = main(["--list-ports"])

		self.assertEqual(rc, 0)
		self.assertIn("No serial ports found.", stdout.getvalue())


if __name__ == "__main__":
	unittest.main()
