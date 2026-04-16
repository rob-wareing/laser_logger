from __future__ import annotations

import json
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.ipc_server import RingBufferTcpServer
from serial_monitor.ring_buffer import SerialLineRecord, SerialLineRingBuffer


class TestIpcServer(unittest.TestCase):
	def _send_command(self, host: str, port: int, command: str) -> dict[str, object]:
		with socket.create_connection((host, port), timeout=1.0) as conn:
			conn.sendall((command + "\n").encode("utf-8"))
			raw = conn.recv(4096).decode("utf-8")
		return json.loads(raw)

	def test_len_snapshot_and_pop_commands(self) -> None:
		ring = SerialLineRingBuffer(max_size=4)
		ring.append(SerialLineRecord(timestamp="t1", line="A"))
		ring.append(SerialLineRecord(timestamp="t2", line="B"))

		server = RingBufferTcpServer(line_buffer=ring, host="127.0.0.1", port=0)
		port = server.start()
		try:
			length_payload = self._send_command("127.0.0.1", port, "LEN")
			self.assertEqual(length_payload["length"], 2)

			snapshot_payload = self._send_command("127.0.0.1", port, "SNAPSHOT")
			records = snapshot_payload["records"]
			self.assertEqual(records[0]["line"], "A")
			self.assertEqual(records[1]["line"], "B")

			pop1 = self._send_command("127.0.0.1", port, "POP")
			self.assertEqual(pop1["record"]["line"], "A")

			pop2 = self._send_command("127.0.0.1", port, "POP")
			self.assertEqual(pop2["record"]["line"], "B")

			pop3 = self._send_command("127.0.0.1", port, "POP")
			self.assertIsNone(pop3["record"])
		finally:
			server.stop()

	def test_unknown_command_returns_error(self) -> None:
		ring = SerialLineRingBuffer(max_size=2)
		server = RingBufferTcpServer(line_buffer=ring, host="127.0.0.1", port=0)
		port = server.start()
		try:
			payload = self._send_command("127.0.0.1", port, "BAD")
			self.assertEqual(payload["error"], "unknown command")
		finally:
			server.stop()


if __name__ == "__main__":
	unittest.main()
