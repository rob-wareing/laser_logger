from __future__ import annotations

import json
import socketserver
import threading

from .ring_buffer import SerialLineRecord, SerialLineRingBuffer


def _record_to_dict(record: SerialLineRecord) -> dict[str, str]:
	return {"timestamp": record.timestamp, "line": record.line}


class RingBufferTcpServer:
	"""Expose ring buffer data over a local TCP line protocol."""

	def __init__(self, line_buffer: SerialLineRingBuffer, host: str = "127.0.0.1", port: int = 0) -> None:
		self._line_buffer = line_buffer
		self._host = host
		self._port = port
		self._server: socketserver.ThreadingTCPServer | None = None
		self._thread: threading.Thread | None = None

	def start(self) -> int:
		if self._server is not None:
			raise RuntimeError("IPC server is already running")

		line_buffer = self._line_buffer

		class Handler(socketserver.StreamRequestHandler):
			def handle(self) -> None:
				request = self.rfile.readline().decode("utf-8", errors="replace").strip().upper()
				if request == "POP":
					record = line_buffer.pop_oldest()
					payload: dict[str, object] = {
						"record": _record_to_dict(record) if record is not None else None,
					}
				elif request == "SNAPSHOT":
					payload = {
						"records": [_record_to_dict(item) for item in line_buffer.snapshot()],
					}
				elif request == "LEN":
					payload = {"length": len(line_buffer)}
				else:
					payload = {"error": "unknown command", "supported": ["POP", "SNAPSHOT", "LEN"]}

				self.wfile.write((json.dumps(payload) + "\n").encode("utf-8"))

		class Server(socketserver.ThreadingTCPServer):
			allow_reuse_address = True

		server = Server((self._host, self._port), Handler)
		server.daemon_threads = True
		self._server = server
		thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
		thread.start()
		self._thread = thread
		return int(server.server_address[1])

	def stop(self) -> None:
		if self._server is None:
			return
		self._server.shutdown()
		self._server.server_close()
		if self._thread is not None:
			self._thread.join(timeout=1.0)
			self._thread = None
		self._server = None