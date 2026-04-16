from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class SerialLineRecord:
	"""A single serial line with the time it was received."""

	timestamp: str
	line: str


class SerialLineRingBuffer:
	"""Thread-safe fixed-size ring buffer for serial line records."""

	def __init__(self, max_size: int) -> None:
		if max_size <= 0:
			raise ValueError("max_size must be a positive integer")
		self._buffer: deque[SerialLineRecord] = deque(maxlen=max_size)
		self._lock = Lock()

	def append(self, record: SerialLineRecord) -> None:
		with self._lock:
			self._buffer.append(record)

	def pop_oldest(self) -> SerialLineRecord | None:
		with self._lock:
			if not self._buffer:
				return None
			return self._buffer.popleft()

	def snapshot(self) -> list[SerialLineRecord]:
		with self._lock:
			return list(self._buffer)

	def __len__(self) -> int:
		with self._lock:
			return len(self._buffer)