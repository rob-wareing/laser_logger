from __future__ import annotations

import argparse
import sys


from .ipc_server import RingBufferTcpServer
from .reader import stream_serial_to_stdout
from .ring_buffer import SerialLineRingBuffer
from .serial_connection import SerialConnectionError, open_serial_connection, list_serial_ports



def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(
		prog="serial-monitor",
		description="Connect to a serial port and print incoming data.",
	)
	parser.add_argument(
		"--list-ports",
		action="store_true",
		help="List available serial ports and exit."
	)
	parser.add_argument(
		"port",
		nargs="?",
		help="Serial port (for example COM3 or /dev/ttyUSB0)"
	)
	parser.add_argument(
		"-b",
		"--baud",
		type=int,
		default=9600,
		help="Baud rate (default: 9600)",
	)
	parser.add_argument(
		"-t",
		"--timeout",
		type=float,
		default=1.0,
		help="Read timeout in seconds (default: 1.0)",
	)
	parser.add_argument(
		"--encoding",
		default="utf-8",
		help="Text decoding encoding (default: utf-8)",
	)
	parser.add_argument(
		"--errors",
		default="replace",
		help="Text decoding error strategy (default: replace)",
	)
	parser.add_argument(
		"--buffer-size",
		type=int,
		default=0,
		help="Enable an in-memory ring buffer with this max line count (default: 0, disabled)",
	)
	parser.add_argument(
		"--ipc-port",
		type=int,
		default=0,
		help="Expose the ring buffer on localhost TCP at this port (0 disables)",
	)
	parser.add_argument(
		"--ipc-host",
		default="127.0.0.1",
		help="Host to bind IPC server (default: 127.0.0.1)",
	)
	return parser



def main(argv: list[str] | None = None) -> int:
	parser = build_parser()
	args = parser.parse_args(argv)

	if args.list_ports:
		ports = list_serial_ports()
		if not ports:
			print("No serial ports found.")
		else:
			for port in ports:
				print(port)
		return 0

	if not args.port:
		parser.error("the following arguments are required: port (unless --list-ports is used)")

	if args.baud <= 0:
		parser.error("--baud must be a positive integer")
	if args.timeout < 0:
		parser.error("--timeout must be zero or greater")
	if args.buffer_size < 0:
		parser.error("--buffer-size must be zero or greater")
	if args.ipc_port < 0 or args.ipc_port > 65535:
		parser.error("--ipc-port must be between 0 and 65535")
	if args.ipc_port > 0 and args.buffer_size <= 0:
		parser.error("--buffer-size must be greater than 0 when --ipc-port is set")

	try:
		serial_port = open_serial_connection(
			port=args.port,
			baudrate=args.baud,
			timeout=args.timeout,
		)
	except SerialConnectionError as exc:
		print(str(exc), file=sys.stderr)
		return 2

	try:
		line_buffer = None
		ipc_server = None
		if args.buffer_size > 0:
			line_buffer = SerialLineRingBuffer(max_size=args.buffer_size)

		if args.ipc_port > 0 and line_buffer is not None:
			ipc_server = RingBufferTcpServer(line_buffer=line_buffer, host=args.ipc_host, port=args.ipc_port)
			bound_port = ipc_server.start()
			print(f"IPC server listening on {args.ipc_host}:{bound_port}", file=sys.stderr)

		stream_serial_to_stdout(
			serial_port,
			encoding=args.encoding,
			errors=args.errors,
			line_buffer=line_buffer,
		)
		return 0
	except KeyboardInterrupt:
		print("\nStopping serial monitor.", file=sys.stderr)
		return 0
	finally:
		if "ipc_server" in locals() and ipc_server is not None:
			ipc_server.stop()
		if serial_port.is_open:
			serial_port.close()


if __name__ == "__main__":
	raise SystemExit(main())
