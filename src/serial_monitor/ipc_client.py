from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from typing import Callable


def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(
		prog="serial-monitor-pop",
		description="Consume records from a running serial-monitor IPC server.",
	)
	parser.add_argument("--host", default="127.0.0.1", help="IPC server host (default: 127.0.0.1)")
	parser.add_argument("--port", type=int, required=True, help="IPC server port")
	parser.add_argument(
		"--poll-interval",
		type=float,
		default=0.1,
		help="Seconds to wait between empty POP polls (default: 0.1)",
	)
	parser.add_argument(
		"--timeout",
		type=float,
		default=1.0,
		help="Socket timeout in seconds (default: 1.0)",
	)
	return parser


def send_ipc_command(host: str, port: int, command: str, timeout: float) -> dict[str, object]:
	with socket.create_connection((host, port), timeout=timeout) as conn:
		conn.sendall((command + "\n").encode("utf-8"))
		raw = conn.recv(65536).decode("utf-8", errors="replace")
	if not raw:
		raise RuntimeError("empty response from IPC server")
	return json.loads(raw)


def fetch_pop_record(host: str, port: int, timeout: float) -> dict[str, str] | None:
	payload = send_ipc_command(host, port, "POP", timeout)
	record = payload.get("record")
	if record is None:
		return None
	if not isinstance(record, dict):
		raise RuntimeError("invalid record payload from IPC server")
	timestamp = record.get("timestamp")
	line = record.get("line")
	if not isinstance(timestamp, str) or not isinstance(line, str):
		raise RuntimeError("record payload is missing required fields")
	return {"timestamp": timestamp, "line": line}


def run_pop_client(
	host: str,
	port: int,
	poll_interval: float,
	timeout: float,
	*,
	fetcher: Callable[[str, int, float], dict[str, str] | None] = fetch_pop_record,
	sleeper: Callable[[float], None] = time.sleep,
	writer: Callable[[str], None] | None = None,
) -> None:
	write = writer if writer is not None else sys.stdout.write
	while True:
		record = fetcher(host, port, timeout)
		if record is None:
			sleeper(poll_interval)
			continue
		write(f"[{record['timestamp']}] {record['line']}\n")
		sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
	parser = build_parser()
	args = parser.parse_args(argv)

	if args.port <= 0 or args.port > 65535:
		parser.error("--port must be between 1 and 65535")
	if args.poll_interval < 0:
		parser.error("--poll-interval must be zero or greater")
	if args.timeout <= 0:
		parser.error("--timeout must be greater than zero")

	try:
		run_pop_client(
			host=args.host,
			port=args.port,
			poll_interval=args.poll_interval,
			timeout=args.timeout,
		)
		return 0
	except KeyboardInterrupt:
		return 0
	except (OSError, json.JSONDecodeError, RuntimeError) as exc:
		print(f"IPC client error: {exc}", file=sys.stderr)
		return 2


if __name__ == "__main__":
	raise SystemExit(main())
