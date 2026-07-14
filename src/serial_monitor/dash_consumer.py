from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TextIO

from .ipc_client import send_ipc_command
from .reader import parse_direction_speed_distance


EVENT_COLUMNS = [
	"eventId",
	"vehicleType",
	"vehicleClass",
	"lane",
	"specialCharacter",
	"notes",
	"validMeasurement",
	"dateTime",
]

DEFAULT_DROPDOWN_CONFIG: dict[str, list[str]] = {
	"vehicleType": ["Unknown"],
	"vehicleClass": ["Unknown"],
	"lane": ["Unknown"],
	"specialCharacter": ["None"],
}


def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(
		prog="serial-monitor-dash",
		description="Dash UI for viewing the most recent serial value from IPC ring buffer.",
	)
	parser.add_argument("--ipc-host", default="127.0.0.1", help="IPC server host (default: 127.0.0.1)")
	parser.add_argument("--ipc-port", type=int, required=True, help="IPC server port")
	parser.add_argument(
		"--ipc-timeout",
		type=float,
		default=1.0,
		help="Socket timeout to IPC server in seconds (default: 1.0)",
	)
	parser.add_argument("--web-host", default="127.0.0.1", help="Dash web host (default: 127.0.0.1)")
	parser.add_argument("--web-port", type=int, default=8050, help="Dash web port (default: 8050)")
	parser.add_argument(
		"--refresh-ms",
		type=int,
		default=500,
		help="Browser refresh interval in milliseconds (default: 500)",
	)
	parser.add_argument(
		"--event-min-valid",
		type=int,
		default=3,
		help="Minimum valid measurements required before creating an event CSV (default: 3)",
	)
	parser.add_argument(
		"--event-gap-seconds",
		type=float,
		default=1.0,
		help="End an event if no valid measurements are seen for longer than this gap (default: 1.0)",
	)
	return parser


def fetch_latest_record(
	host: str,
	port: int,
	timeout: float,
	*,
	request_fn: Callable[[str, int, str, float], dict[str, object]] = send_ipc_command,
) -> dict[str, str] | None:
	latest, _length = fetch_dashboard_state(host, port, timeout, request_fn=request_fn)
	return latest


def fetch_dashboard_state(
	host: str,
	port: int,
	timeout: float,
	*,
	request_fn: Callable[[str, int, str, float], dict[str, object]] = send_ipc_command,
) -> tuple[dict[str, str] | None, int]:
	payload = request_fn(host, port, "SNAPSHOT", timeout)
	records = payload.get("records")
	if records is None:
		return None, 0
	if not isinstance(records, list) or not records:
		return None, 0
	latest = records[-1]
	if not isinstance(latest, dict):
		raise RuntimeError("invalid latest record payload from IPC server")
	timestamp = latest.get("timestamp")
	line = latest.get("line")
	if not isinstance(timestamp, str) or not isinstance(line, str):
		raise RuntimeError("latest record is missing required fields")
	return {"timestamp": timestamp, "line": line}, len(records)


def fetch_pop_record(
	host: str,
	port: int,
	timeout: float,
	*,
	request_fn: Callable[[str, int, str, float], dict[str, object]] = send_ipc_command,
) -> dict[str, str] | None:
	payload = request_fn(host, port, "POP", timeout)
	record = payload.get("record")
	if record is None:
		return None
	if not isinstance(record, dict):
		raise RuntimeError("invalid POP payload from IPC server")
	timestamp = record.get("timestamp")
	line = record.get("line")
	if not isinstance(timestamp, str) or not isinstance(line, str):
		raise RuntimeError("POP payload is missing required fields")
	return {"timestamp": timestamp, "line": line}


def format_age(timestamp: str, *, now_fn: Callable[[], datetime] = datetime.now) -> str:
	try:
		received_at = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S.%f")
	except ValueError:
		return "unknown"
	age_seconds = max((now_fn() - received_at).total_seconds(), 0.0)
	return f"{age_seconds:.1f}s"


def format_latest_value_display(line: str) -> str:
	direction, speed, distance = parse_direction_speed_distance(line)
	direction_display = direction if direction else "-"
	speed_display = speed if speed else "-"
	distance_display = distance if distance else "-"
	return f"Direction: {direction_display} | Speed: {speed_display} | Distance: {distance_display}"


def measurement_state_from_clicks(start_clicks: int | None, stop_clicks: int | None) -> str:
	start_count = start_clicks or 0
	stop_count = stop_clicks or 0
	if start_count == 0 and stop_count == 0:
		return "Measurement state: idle"
	if stop_count >= start_count:
		return "Measurement state: stopped"
	return "Measurement state: started"


def is_valid_measurement(direction: str, speed: str, distance: str) -> bool:
	return bool(direction and speed and distance)


def load_dropdown_config(config_path: Path) -> dict[str, list[str]]:
	try:
		with open(config_path, encoding="utf-8") as fh:
			loaded = json.load(fh)
	except (FileNotFoundError, json.JSONDecodeError, OSError):
		return DEFAULT_DROPDOWN_CONFIG.copy()

	config = DEFAULT_DROPDOWN_CONFIG.copy()
	for key in DEFAULT_DROPDOWN_CONFIG:
		values = loaded.get(key)
		if isinstance(values, list):
			cleaned = [str(value) for value in values if str(value).strip()]
			if cleaned:
				config[key] = cleaned
	return config


def _normalize_column_name(name: str) -> str:
	return "".join(ch for ch in name.lower() if ch.isalnum())


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
	row = conn.execute(
		"SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
		(table_name,),
	).fetchone()
	return row is not None


def _create_events_table(conn: sqlite3.Connection) -> None:
	conn.execute(
		"""
		CREATE TABLE IF NOT EXISTS events (
			eventId TEXT PRIMARY KEY,
			vehicleType TEXT,
			vehicleClass TEXT,
			lane TEXT,
			specialCharacter TEXT,
			notes TEXT,
			validMeasurement INTEGER,
			dateTime TEXT
		)
		"""
	)


def _event_columns(conn: sqlite3.Connection) -> list[str]:
	rows = conn.execute("PRAGMA table_info(events)").fetchall()
	return [str(row[1]) for row in rows]


def _row_value(row: dict[str, Any], *candidates: str, default: Any = "") -> Any:
	normalized = {_normalize_column_name(key): value for key, value in row.items()}
	for candidate in candidates:
		key = _normalize_column_name(candidate)
		if key in normalized:
			return normalized[key]
	return default


def _as_int_bool(value: Any) -> int:
	if isinstance(value, bool):
		return 1 if value else 0
	if isinstance(value, (int, float)):
		return 1 if value else 0
	text = str(value).strip().lower()
	return 1 if text in {"1", "true", "yes", "y"} else 0


def _map_legacy_event_row(row: dict[str, Any]) -> tuple[Any, ...]:
	event_id = str(_row_value(row, "eventId", default=str(uuid.uuid4())))
	vehicle_type = str(_row_value(row, "vehicleType", default=""))
	vehicle_class = str(_row_value(row, "vehicleClass", default=""))
	lane = str(_row_value(row, "lane", default=""))
	special_character = str(_row_value(row, "specialCharacter", default=""))
	notes = str(_row_value(row, "notes", default=""))
	valid_measurement = _as_int_bool(_row_value(row, "validMeasurement", default=0))
	date_time = str(_row_value(row, "dateTime", default=datetime.now().isoformat()))
	return (
		event_id,
		vehicle_type,
		vehicle_class,
		lane,
		special_character,
		notes,
		valid_measurement,
		date_time,
	)


def _insert_event_row(conn: sqlite3.Connection, values: tuple[Any, ...]) -> None:
	conn.execute(
		"""
		INSERT OR REPLACE INTO events (
			eventId,
			vehicleType,
			vehicleClass,
			lane,
			specialCharacter,
			notes,
			validMeasurement,
			dateTime
		)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)
		""",
		values,
	)


def _migrate_events_table(conn: sqlite3.Connection) -> None:
	conn.row_factory = sqlite3.Row
	legacy_rows = [dict(row) for row in conn.execute("SELECT * FROM events").fetchall()]
	conn.execute("ALTER TABLE events RENAME TO events_legacy")
	_create_events_table(conn)
	for row in legacy_rows:
		_insert_event_row(conn, _map_legacy_event_row(row))
	conn.execute("DROP TABLE events_legacy")


def fetch_latest_event_metadata(db_path: Path) -> dict[str, Any] | None:
	if not db_path.exists():
		return None
	conn = sqlite3.connect(db_path)
	conn.row_factory = sqlite3.Row
	try:
		row = conn.execute(
			"""
			SELECT eventId, vehicleType, vehicleClass, lane, specialCharacter, notes, validMeasurement, dateTime
			FROM events
			ORDER BY dateTime DESC, rowid DESC
			LIMIT 1
			"""
		).fetchone()
		if row is None:
			return None
		return {key: row[key] for key in EVENT_COLUMNS}
	finally:
		conn.close()


def fetch_event_metadata_by_id(db_path: Path, event_id: str) -> dict[str, Any] | None:
	if not db_path.exists():
		return None
	conn = sqlite3.connect(db_path)
	conn.row_factory = sqlite3.Row
	try:
		row = conn.execute(
			"""
			SELECT eventId, vehicleType, vehicleClass, lane, specialCharacter, notes, validMeasurement, dateTime
			FROM events
			WHERE eventId = ?
			LIMIT 1
			""",
			(event_id,),
		).fetchone()
		if row is None:
			return None
		return {key: row[key] for key in EVENT_COLUMNS}
	finally:
		conn.close()


def fetch_event_ids(db_path: Path) -> list[str]:
	if not db_path.exists():
		return []
	conn = sqlite3.connect(db_path)
	try:
		rows = conn.execute(
			"""
			SELECT eventId
			FROM events
			ORDER BY dateTime DESC, rowid DESC
			"""
		).fetchall()
		return [str(row[0]) for row in rows if row and isinstance(row[0], str)]
	finally:
		conn.close()


def resolve_event_csv_path(data_dir: Path, event_id: str | None) -> Path | None:
	if not event_id:
		return None
	path = data_dir / f"{event_id}.csv"
	return path if path.exists() else None


def update_event_metadata(
	db_path: Path,
	*,
	event_id: str,
	vehicle_type: str,
	vehicle_class: str,
	lane: str,
	special_character: str,
	notes: str,
	valid_measurement: bool,
) -> bool:
	if not db_path.exists():
		return False
	conn = sqlite3.connect(db_path)
	try:
		cursor = conn.execute(
			"""
			UPDATE events
			SET vehicleType = ?,
				vehicleClass = ?,
				lane = ?,
				specialCharacter = ?,
				notes = ?,
				validMeasurement = ?
			WHERE eventId = ?
			""",
			(
				vehicle_type,
				vehicle_class,
				lane,
				special_character,
				notes,
				1 if valid_measurement else 0,
				event_id,
			),
		)
		conn.commit()
		return cursor.rowcount > 0
	finally:
		conn.close()


def format_latest_db_entry(entry: dict[str, Any] | None) -> str:
	if entry is None:
		return "No database entries yet."
	return (
		f"EventID: {entry['eventId']} | "
		f"VehicleType: {entry['vehicleType'] or '-'} | "
		f"VehicleClass: {entry['vehicleClass'] or '-'} | "
		f"Lane: {entry['lane'] or '-'} | "
		f"SpecialCharacter: {entry['specialCharacter'] or '-'} | "
		f"ValidMeasurement: {bool(entry['validMeasurement'])} | "
		f"DateTime: {entry['dateTime'] or '-'}"
	)


def _to_float(value: str) -> float | None:
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def find_most_recent_event_file(data_dir: Path, active_path: Path | None) -> Path | None:
	if active_path is not None and active_path.exists():
		return active_path
	if not data_dir.exists():
		return None
	files = sorted(data_dir.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
	return files[0] if files else None


def load_event_plot_series(data_dir: Path, active_path: Path | None = None) -> tuple[list[str], list[float | None], list[float | None]]:
	event_file = find_most_recent_event_file(data_dir, active_path)
	if event_file is None:
		return [], [], []

	timestamps: list[str] = []
	speeds: list[float | None] = []
	distances: list[float | None] = []

	with open(event_file, newline="", encoding="utf-8") as fh:
		reader = csv.DictReader(fh)
		for row in reader:
			timestamps.append(row.get("timestamp", ""))
			speeds.append(_to_float(row.get("speed", "")))
			distances.append(_to_float(row.get("distance", "")))

	return timestamps, speeds, distances


def build_recent_event_figure(data_dir: Path, active_path: Path | None = None):
	from plotly.subplots import make_subplots
	import plotly.graph_objects as go

	x_values, speed_values, distance_values = load_event_plot_series(data_dir, active_path)

	fig = make_subplots(specs=[[{"secondary_y": True}]])
	fig.add_trace(
		go.Scatter(x=x_values, y=speed_values, mode="lines+markers", name="Speed"),
		secondary_y=False,
	)
	fig.add_trace(
		go.Scatter(x=x_values, y=distance_values, mode="lines+markers", name="Distance"),
		secondary_y=True,
	)
	fig.update_xaxes(title_text="Time")
	fig.update_yaxes(title_text="Speed", range=[0, 120], secondary_y=False)
	fig.update_yaxes(title_text="Distance", range=[0, 500], secondary_y=True)
	fig.update_layout(margin={"l": 40, "r": 40, "t": 30, "b": 40}, template="plotly_white")

	if not x_values:
		fig.add_annotation(
			text="No event data yet",
			x=0.5,
			y=0.5,
			xref="paper",
			yref="paper",
			showarrow=False,
		)

	return fig


class MeasurementEventRecorder:
	"""Creates CSV event files from valid measurements with threshold and gap segmentation."""

	def __init__(
		self,
		*,
		data_dir: Path,
		min_valid: int,
		gap_seconds: float,
		monotonic_fn: Callable[[], float] = time.monotonic,
		open_fn: Callable[..., TextIO] = open,
		db_path: Path | None = None,
	) -> None:
		self.data_dir = data_dir
		self.min_valid = min_valid
		self.gap_seconds = gap_seconds
		self._monotonic_fn = monotonic_fn
		self._open_fn = open_fn
		self._db_path = db_path if db_path is not None else (self.data_dir / "events.db")

		self.pending_valid: list[dict[str, str]] = []
		self.pending_last_valid_ts: float | None = None

		self.active_file: TextIO | None = None
		self.active_writer: csv.writer | None = None
		self.active_path: Path | None = None
		self.active_last_valid_ts: float | None = None

		self.last_record: dict[str, str] | None = None
		self._ensure_database()

	def _ensure_database(self) -> None:
		self.data_dir.mkdir(parents=True, exist_ok=True)
		conn = sqlite3.connect(self._db_path)
		try:
			if not _table_exists(conn, "events"):
				_create_events_table(conn)
				conn.commit()
				return

			existing_columns = _event_columns(conn)
			if set(existing_columns) != set(EVENT_COLUMNS):
				_migrate_events_table(conn)
			conn.commit()
		finally:
			conn.close()

	def _insert_event_row(self, event_id: str, valid_measurement: bool) -> None:
		conn = sqlite3.connect(self._db_path)
		try:
			_insert_event_row(
				conn,
				(
					event_id,
					"",
					"",
					"",
					"",
					"",
					1 if valid_measurement else 0,
					datetime.now().isoformat(),
				),
			)
			conn.commit()
		finally:
			conn.close()

	def _record_row(self, record: dict[str, str]) -> list[str]:
		direction, speed, distance = parse_direction_speed_distance(record["line"])
		return [record["timestamp"], direction, speed, distance, record["line"]]

	def _open_new_event(self, seed_records: list[dict[str, str]], *, last_valid_ts: float) -> None:
		self.data_dir.mkdir(parents=True, exist_ok=True)
		file_name = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + f"_{uuid.uuid4().hex}" + ".csv"
		path = self.data_dir / file_name
		event_id = path.stem
		fh = self._open_fn(path, "w", newline="", encoding="utf-8")
		writer = csv.writer(fh)
		writer.writerow(["timestamp", "direction", "speed", "distance", "raw_line"])
		for rec in seed_records:
			writer.writerow(self._record_row(rec))
		fh.flush()
		self._insert_event_row(event_id=event_id, valid_measurement=True)
		self.active_file = fh
		self.active_writer = writer
		self.active_path = path
		self.active_last_valid_ts = last_valid_ts

	def _close_event(self) -> None:
		if self.active_file is not None:
			self.active_file.close()
		self.active_file = None
		self.active_writer = None
		self.active_path = None
		self.active_last_valid_ts = None

	def stop(self) -> None:
		self.pending_valid = []
		self.pending_last_valid_ts = None
		self._close_event()

	def _reset_pending_if_stale(self, now_ts: float) -> None:
		if self.pending_last_valid_ts is None:
			return
		if now_ts - self.pending_last_valid_ts > self.gap_seconds:
			self.pending_valid = []
			self.pending_last_valid_ts = None

	def process_record(self, record: dict[str, str]) -> None:
		self.last_record = record
		now_ts = self._monotonic_fn()

		self._reset_pending_if_stale(now_ts)

		direction, speed, distance = parse_direction_speed_distance(record["line"])
		valid = is_valid_measurement(direction, speed, distance)

		if self.active_writer is not None:
			if valid:
				self.active_writer.writerow(self._record_row(record))
				if self.active_file is not None:
					self.active_file.flush()
				self.active_last_valid_ts = now_ts
			return

		if not valid:
			return

		self.pending_valid.append(record)
		self.pending_last_valid_ts = now_ts

		if len(self.pending_valid) >= self.min_valid:
			seed = list(self.pending_valid)
			self.pending_valid = []
			self.pending_last_valid_ts = None
			self._open_new_event(seed, last_valid_ts=now_ts)

	def tick(self) -> None:
		"""Close active event if valid-data gap exceeds threshold."""
		now_ts = self._monotonic_fn()
		self._reset_pending_if_stale(now_ts)
		if self.active_last_valid_ts is not None and (now_ts - self.active_last_valid_ts > self.gap_seconds):
			self._close_event()

	def process_available(
		self,
		fetcher: Callable[[], dict[str, str] | None],
		*,
		max_reads: int = 200,
	) -> int:
		count = 0
		for _ in range(max_reads):
			record = fetcher()
			if record is None:
				break
			self.process_record(record)
			count += 1
		self.tick()
		return count


def main(argv: list[str] | None = None) -> int:
	parser = build_parser()
	args = parser.parse_args(argv)

	if args.ipc_port <= 0 or args.ipc_port > 65535:
		parser.error("--ipc-port must be between 1 and 65535")
	if args.web_port <= 0 or args.web_port > 65535:
		parser.error("--web-port must be between 1 and 65535")
	if args.ipc_timeout <= 0:
		parser.error("--ipc-timeout must be greater than zero")
	if args.refresh_ms <= 0:
		parser.error("--refresh-ms must be greater than zero")
	if args.event_min_valid <= 0:
		parser.error("--event-min-valid must be greater than zero")
	if args.event_gap_seconds <= 0:
		parser.error("--event-gap-seconds must be greater than zero")

	try:
		from dash import Dash, Input, Output, State, ctx, dcc, html, no_update
	except ImportError:
		print("Dash is not installed. Install dependencies with: pip install -e .", file=sys.stderr)
		return 2

	recorder = MeasurementEventRecorder(
		data_dir=Path("data"),
		min_valid=args.event_min_valid,
		gap_seconds=args.event_gap_seconds,
	)
	db_path = Path("data") / "events.db"
	dropdown_config = load_dropdown_config(Path("config") / "dashboard_dropdowns.json")

	app = Dash(__name__)
	data_dir = Path("data")
	app.layout = html.Div(
		[
			html.H1(
				"Stalker XLR Speed Measurement Dashboard",
				style={"marginBottom": "0.5rem", "width": "100%", "textAlign": "center"},
			),
			html.Hr(style={"margin": "0 0 1rem 0", "width": "100%", "border": "1px solid #ddd"}),
			html.Div(
				[
					html.Div(
						[
							html.Div("Measurement state: idle", id="measurement-state", style={"color": "#444"}),
							html.Button(
								"Start Measurement",
								id="start-measurement",
								n_clicks=0,
								style={"padding": "0.5rem 0.9rem"},
							),
							html.Button(
								"Stop Measurement",
								id="stop-measurement",
								n_clicks=0,
								style={"padding": "0.5rem 0.9rem"},
							),
						],
						style={"display": "flex", "flexDirection": "column", "gap": "0.5rem", "width": "fit-content"},
					),
					html.Div(
						[
							html.Div("Waiting for data...", id="latest-line", style={"fontSize": "1.6rem", "fontWeight": "bold"}),
							html.Div("", id="latest-ts", style={"marginTop": "0.5rem", "color": "#555"}),
						],
						style={"display": "flex", "flexDirection": "column", "justifyContent": "center"},
					),
					html.Div(
						[
							html.Div("Connection: unknown", id="status-connection"),
							html.Div("Last update age: n/a", id="status-age"),
							html.Div("Buffer length: 0", id="status-length"),
						],
						style={
							"padding": "0.75rem",
							"border": "1px solid #ddd",
							"borderRadius": "0.5rem",
							"backgroundColor": "#f8f9fb",
							"display": "grid",
							"gap": "0.25rem",
							"minWidth": "220px",
						},
					),
				],
				style={"display": "flex", "gap": "1.25rem", "alignItems": "flex-start", "flexWrap": "wrap"},
			),
			html.Hr(style={"margin": "0 0 1rem 0", "width": "100%", "border": "1px solid #ddd"}),
			html.Div("No database entries yet.", id="db-latest-entry", style={"marginTop": "1rem", "color": "#333"}),
			html.Div(
				[
					html.Button("Previous", id="previous-event", n_clicks=0),
					html.Button("Next", id="next-event", n_clicks=0),
					html.Button("Current", id="current-event", n_clicks=0),
				],
				style={"display": "flex", "gap": "0.5rem", "marginTop": "0.5rem"},
			),
			html.Div(
				[
					html.Div(
						[
							html.Div(
								[
									html.Div("VehicleType"),
									dcc.Dropdown(
										id="input-vehicle-type",
										options=[{"label": value, "value": value} for value in dropdown_config["vehicleType"]],
									),
								],
								style={"minWidth": "180px", "flex": "1 1 180px"},
							),
							html.Div(
								[
									html.Div("VehicleClass"),
									dcc.Dropdown(
										id="input-vehicle-class",
										options=[{"label": value, "value": value} for value in dropdown_config["vehicleClass"]],
									),
								],
								style={"minWidth": "180px", "flex": "1 1 180px"},
							),
							html.Div(
								[
									html.Div("Lane"),
									dcc.Dropdown(
										id="input-lane",
										options=[{"label": value, "value": value} for value in dropdown_config["lane"]],
									),
								],
								style={"minWidth": "180px", "flex": "1 1 180px"},
							),
							html.Div(
								[
									html.Div("SpecialCharacter"),
									dcc.Dropdown(
										id="input-special-character",
										options=[{"label": value, "value": value} for value in dropdown_config["specialCharacter"]],
									),
								],
								style={"minWidth": "180px", "flex": "1 1 180px"},
							),
						],
						style={"display": "flex", "gap": "0.75rem", "flexWrap": "wrap", "alignItems": "flex-end"},
					),
					html.Div("Notes", style={"marginTop": "0.5rem"}),
					dcc.Textarea(id="input-notes", style={"width": "100%", "height": "80px"}),
					html.Div("ValidMeasurement", style={"marginTop": "0.5rem"}),
					dcc.RadioItems(
						id="input-valid-measurement",
						options=[
							{"label": "True", "value": True},
							{"label": "False", "value": False},
						],
						value=True,
						inline=True,
					),
					html.Button("Save Metadata", id="save-db-metadata", n_clicks=0, style={"marginTop": "0.75rem"}),
					html.Div("", id="db-save-status", style={"marginTop": "0.5rem", "color": "#2c3e50"}),
				],
				style={"marginTop": "1rem", "padding": "0.75rem", "border": "1px solid #ddd", "borderRadius": "0.5rem"},
			),
			dcc.Store(id="selected-event-id"),
			dcc.Graph(id="recent-event-plot", style={"marginTop": "1rem", "height": "340px"}),
			dcc.Interval(id="refresh", interval=args.refresh_ms, n_intervals=0),
		],
		style={"fontFamily": "Arial, sans-serif", "padding": "1rem"},
	)

	@app.callback(
		Output("db-latest-entry", "children"),
		Output("selected-event-id", "data"),
		Input("refresh", "n_intervals"),
		Input("previous-event", "n_clicks"),
		Input("next-event", "n_clicks"),
		Input("current-event", "n_clicks"),
		State("selected-event-id", "data"),
	)
	def _refresh_latest_db(
		_n: int,
		_previous_clicks: int,
		_next_clicks: int,
		_current_clicks: int,
		selected_event_id: str | None,
	):
		try:
			event_ids = fetch_event_ids(db_path)
			if not event_ids:
				return format_latest_db_entry(None), None

			new_selected_event_id = selected_event_id
			if new_selected_event_id not in event_ids:
				new_selected_event_id = event_ids[0]
			elif ctx.triggered_id == "current-event":
				new_selected_event_id = event_ids[0]
			elif ctx.triggered_id == "previous-event":
				current_idx = event_ids.index(new_selected_event_id)
				if current_idx < len(event_ids) - 1:
					new_selected_event_id = event_ids[current_idx + 1]
			elif ctx.triggered_id == "next-event":
				current_idx = event_ids.index(new_selected_event_id)
				if current_idx > 0:
					new_selected_event_id = event_ids[current_idx - 1]

			entry = fetch_event_metadata_by_id(db_path, new_selected_event_id)
			if entry is None:
				return format_latest_db_entry(None), None

			if new_selected_event_id == selected_event_id:
				return format_latest_db_entry(entry), no_update
			return format_latest_db_entry(entry), new_selected_event_id
		except sqlite3.Error as exc:
			return f"Database error: {exc}", None

	@app.callback(
		Output("input-vehicle-type", "value"),
		Output("input-vehicle-class", "value"),
		Output("input-lane", "value"),
		Output("input-special-character", "value"),
		Output("input-notes", "value"),
		Output("input-valid-measurement", "value"),
		Input("selected-event-id", "data"),
	)
	def _load_latest_metadata(event_id: str | None):
		if not event_id:
			return None, None, None, None, "", True
		entry = fetch_event_metadata_by_id(db_path, event_id)
		if entry is None:
			return None, None, None, None, "", True
		return (
			entry["vehicleType"] or None,
			entry["vehicleClass"] or None,
			entry["lane"] or None,
			entry["specialCharacter"] or None,
			entry["notes"] or "",
			bool(entry["validMeasurement"]),
		)

	@app.callback(
		Output("db-save-status", "children"),
		Input("save-db-metadata", "n_clicks"),
		State("selected-event-id", "data"),
		State("input-vehicle-type", "value"),
		State("input-vehicle-class", "value"),
		State("input-lane", "value"),
		State("input-special-character", "value"),
		State("input-notes", "value"),
		State("input-valid-measurement", "value"),
	)
	def _save_metadata(
		n_clicks: int | None,
		event_id: str | None,
		vehicle_type: str | None,
		vehicle_class: str | None,
		lane: str | None,
		special_character: str | None,
		notes: str | None,
		valid_measurement: bool | None,
	):
		if not n_clicks:
			return ""
		if not event_id:
			return "No event is available to update."
		updated = update_event_metadata(
			db_path,
			event_id=event_id,
			vehicle_type=vehicle_type or "",
			vehicle_class=vehicle_class or "",
			lane=lane or "",
			special_character=special_character or "",
			notes=notes or "",
			valid_measurement=bool(valid_measurement),
		)
		if not updated:
			return "No matching event found to update."
		return "Metadata saved."

	@app.callback(
		Output("measurement-state", "children"),
		Input("start-measurement", "n_clicks"),
		Input("stop-measurement", "n_clicks"),
	)
	def _measurement_state(start_clicks: int | None, stop_clicks: int | None):
		return measurement_state_from_clicks(start_clicks, stop_clicks)

	@app.callback(
		Output("latest-line", "children"),
		Output("latest-ts", "children"),
		Output("status-connection", "children"),
		Output("status-age", "children"),
		Output("status-length", "children"),
		Output("recent-event-plot", "figure"),
		Input("refresh", "n_intervals"),
		Input("start-measurement", "n_clicks"),
		Input("stop-measurement", "n_clicks"),
		Input("selected-event-id", "data"),
	)
	def _refresh(_n: int, start_clicks: int | None, stop_clicks: int | None, selected_event_id: str | None):
		state = measurement_state_from_clicks(start_clicks, stop_clicks)
		try:
			if state == "Measurement state: started":
				recorder.process_available(
					lambda: fetch_pop_record(args.ipc_host, args.ipc_port, args.ipc_timeout),
				)
			else:
				recorder.stop()

			record, buffer_length = fetch_dashboard_state(args.ipc_host, args.ipc_port, args.ipc_timeout)
			plot_path = resolve_event_csv_path(data_dir, selected_event_id) or recorder.active_path
			display_record = record or recorder.last_record
			if display_record is None:
				return (
					"No data available",
					"",
					"Connection: connected",
					"Last update age: n/a",
					f"Buffer length: {buffer_length}",
					build_recent_event_figure(data_dir=data_dir, active_path=plot_path),
				)
			return (
				format_latest_value_display(display_record["line"]),
				f"Received: {display_record['timestamp']}",
				"Connection: connected",
				f"Last update age: {format_age(display_record['timestamp'])}",
				f"Buffer length: {buffer_length}",
				build_recent_event_figure(data_dir=data_dir, active_path=plot_path),
			)
		except (OSError, json.JSONDecodeError, RuntimeError) as exc:
			return (
				"IPC error",
				str(exc),
				"Connection: error",
				"Last update age: n/a",
				"Buffer length: n/a",
				build_recent_event_figure(data_dir=data_dir, active_path=resolve_event_csv_path(data_dir, selected_event_id) or recorder.active_path),
			)

	try:
		app.run(host=args.web_host, port=args.web_port, debug=False)
		recorder.stop()
		return 0
	except KeyboardInterrupt:
		recorder.stop()
		return 0


if __name__ == "__main__":
	raise SystemExit(main())
