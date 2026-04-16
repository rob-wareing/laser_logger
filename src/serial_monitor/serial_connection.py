from __future__ import annotations

import serial


import serial.tools.list_ports

class SerialConnectionError(Exception):
	"""Raised when the serial port cannot be opened."""


def list_serial_ports() -> list[str]:
	"""Return a list of available serial port device names."""
	return [port.device for port in serial.tools.list_ports.comports()]


def open_serial_connection(port: str, baudrate: int, timeout: float) -> serial.Serial:
	try:
		return serial.Serial(port=port, baudrate=baudrate, timeout=timeout)
	except serial.SerialException as exc:
		raise SerialConnectionError(f"Unable to open serial port '{port}': {exc}") from exc
	except ValueError as exc:
		raise SerialConnectionError(f"Invalid serial settings: {exc}") from exc
