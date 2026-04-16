from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.ipc_client import main, run_pop_client


class TestIpcClient(unittest.TestCase):
	def test_main_validates_port(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["--port", "70000"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_prints_record_from_server(self) -> None:
		stdout = io.StringIO()

		calls = {"count": 0}

		def fetcher(host: str, port: int, timeout: float):
			calls["count"] += 1
			if calls["count"] == 1:
				return {"timestamp": "2026-04-16 10:00:00.000", "line": "A"}
			raise KeyboardInterrupt()

		with patch("serial_monitor.ipc_client.run_pop_client") as run_mock:
			def side_effect(**kwargs):
				run_pop_client(
					host=kwargs["host"],
					port=kwargs["port"],
					poll_interval=kwargs["poll_interval"],
					timeout=kwargs["timeout"],
					fetcher=fetcher,
					writer=stdout.write,
				)

			run_mock.side_effect = side_effect
			rc = main(["--port", "9900"])

		self.assertEqual(rc, 0)
		self.assertIn("[2026-04-16 10:00:00.000] A", stdout.getvalue())

	def test_main_reports_ipc_errors(self) -> None:
		stderr = io.StringIO()
		with patch("serial_monitor.ipc_client.run_pop_client", side_effect=RuntimeError("boom")):
			with patch("sys.stderr", new=stderr):
				rc = main(["--port", "9900"])

		self.assertEqual(rc, 2)
		self.assertIn("IPC client error: boom", stderr.getvalue())


if __name__ == "__main__":
	unittest.main()
