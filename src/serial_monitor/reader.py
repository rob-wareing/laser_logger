from __future__ import annotations

import sys
from datetime import datetime

import serial

from .ring_buffer import SerialLineRecord, SerialLineRingBuffer


def parse_direction_speed_distance(line: str) -> tuple[str, str, str]:
    """Parse a serial line in the assumed format: direction speed distance."""
    parts = line.strip().split()
    if not parts:
        return "", "", ""

    distance = parts[-1]
    speed = parts[-2] if len(parts) >= 2 else ""
    direction = " ".join(parts[:-2]) if len(parts) >= 3 else ""
    return direction, speed, distance


def format_parsed_serial_line(direction: str, speed: str, distance: str) -> str:
    direction_display = direction if direction else "-"
    speed_display = speed if speed else "-"
    distance_display = distance if distance else "-"
    return f"Direction: {direction_display} | Speed: {speed_display} | Distance: {distance_display}"


def stream_serial_to_stdout(
    serial_port: serial.Serial,
    encoding: str = "utf-8",
    errors: str = "replace",
    line_buffer: SerialLineRingBuffer | None = None,
) -> None:
    buffer = ""
    while True:
        chunk = serial_port.read(serial_port.in_waiting or 1)
        if not chunk:
            continue

        text = chunk.decode(encoding, errors=errors)
        buffer += text

        # Only print when a carriage return is received.
        while "\r" in buffer:
            line, buffer = buffer.split("\r", 1)
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            direction, speed, distance = parse_direction_speed_distance(line)
            formatted = format_parsed_serial_line(direction, speed, distance)

            if line_buffer is not None:
                line_buffer.append(SerialLineRecord(timestamp=timestamp, line=line))

            sys.stdout.write(f"[{timestamp}] {formatted}\n")
            sys.stdout.flush()
