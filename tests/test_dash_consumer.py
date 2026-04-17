from __future__ import annotations

import unittest
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import sqlite3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_monitor.dash_consumer import (
	fetch_dashboard_state,
	fetch_latest_event_metadata,
	fetch_latest_record,
	find_most_recent_event_file,
	format_age,
	format_latest_db_entry,
	format_latest_value_display,
	load_dropdown_config,
	load_event_plot_series,
	main,
	measurement_state_from_clicks,
	MeasurementEventRecorder,
	update_event_metadata,
)


class TestDashConsumer(unittest.TestCase):
	def test_fetch_latest_record_returns_last_snapshot_entry(self) -> None:
		def request_fn(host: str, port: int, command: str, timeout: float):
			self.assertEqual(command, "SNAPSHOT")
			return {
				"records": [
					{"timestamp": "t1", "line": "A"},
					{"timestamp": "t2", "line": "B"},
				]
			}

		record = fetch_latest_record("127.0.0.1", 9900, 1.0, request_fn=request_fn)
		self.assertEqual(record, {"timestamp": "t2", "line": "B"})

	def test_fetch_latest_record_returns_none_for_empty_snapshot(self) -> None:
		def request_fn(host: str, port: int, command: str, timeout: float):
			return {"records": []}

		record = fetch_latest_record("127.0.0.1", 9900, 1.0, request_fn=request_fn)
		self.assertIsNone(record)

	def test_fetch_dashboard_state_returns_latest_and_length(self) -> None:
		def request_fn(host: str, port: int, command: str, timeout: float):
			return {
				"records": [
					{"timestamp": "t1", "line": "A"},
					{"timestamp": "t2", "line": "B"},
					{"timestamp": "t3", "line": "C"},
				]
			}

		record, length = fetch_dashboard_state("127.0.0.1", 9900, 1.0, request_fn=request_fn)
		self.assertEqual(record, {"timestamp": "t3", "line": "C"})
		self.assertEqual(length, 3)

	def test_format_age_with_valid_timestamp(self) -> None:
		def now_fn() -> datetime:
			return datetime.strptime("2026-04-16 10:00:05.000000", "%Y-%m-%d %H:%M:%S.%f")

		age = format_age("2026-04-16 10:00:03.000000", now_fn=now_fn)
		self.assertEqual(age, "2.0s")

	def test_format_age_with_invalid_timestamp(self) -> None:
		age = format_age("not-a-time")
		self.assertEqual(age, "unknown")

	def test_format_latest_value_display_with_full_data(self) -> None:
		display = format_latest_value_display("N 055 1234")
		self.assertEqual(display, "Direction: N | Speed: 055 | Distance: 1234")

	def test_format_latest_value_display_with_missing_speed(self) -> None:
		display = format_latest_value_display("   9876")
		self.assertEqual(display, "Direction: - | Speed: - | Distance: 9876")

	def test_measurement_state_is_idle_without_clicks(self) -> None:
		self.assertEqual(measurement_state_from_clicks(0, 0), "Measurement state: idle")
		self.assertEqual(measurement_state_from_clicks(None, None), "Measurement state: idle")

	def test_measurement_state_is_started_after_click(self) -> None:
		self.assertEqual(measurement_state_from_clicks(1, 0), "Measurement state: started")
		self.assertEqual(measurement_state_from_clicks(4, 2), "Measurement state: started")

	def test_measurement_state_is_stopped_when_stop_catches_up(self) -> None:
		self.assertEqual(measurement_state_from_clicks(1, 1), "Measurement state: stopped")
		self.assertEqual(measurement_state_from_clicks(3, 4), "Measurement state: stopped")

	def test_main_validates_refresh_interval(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["--ipc-port", "9900", "--refresh-ms", "0"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_validates_event_min_valid(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["--ipc-port", "9900", "--event-min-valid", "0"])
		self.assertEqual(exc.exception.code, 2)

	def test_main_validates_event_gap_seconds(self) -> None:
		with self.assertRaises(SystemExit) as exc:
			main(["--ipc-port", "9900", "--event-gap-seconds", "0"])
		self.assertEqual(exc.exception.code, 2)

	def test_event_recorder_creates_csv_after_threshold(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			timeline = [0.0, 0.1, 0.2, 0.3, 0.4]

			def monotonic_fn() -> float:
				return timeline.pop(0) if timeline else 1.0

			recorder = MeasurementEventRecorder(
				data_dir=Path(tmp_dir),
				min_valid=2,
				gap_seconds=1.0,
				monotonic_fn=monotonic_fn,
			)

			recorder.process_record({"timestamp": "2026-04-16 10:00:00.000", "line": "N 055 1000"})
			recorder.process_record({"timestamp": "2026-04-16 10:00:00.100", "line": "N 056 1005"})
			recorder.stop()

			files = list(Path(tmp_dir).glob("*.csv"))
			self.assertEqual(len(files), 1)

			content = files[0].read_text(encoding="utf-8")
			self.assertIn("timestamp,direction,speed,distance,raw_line", content)
			self.assertIn("N,055,1000", content)
			self.assertIn("N,056,1005", content)

	def test_event_recorder_closes_event_after_gap(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			timeline = [0.0, 1.5]

			def monotonic_fn() -> float:
				return timeline.pop(0) if timeline else 2.0

			recorder = MeasurementEventRecorder(
				data_dir=Path(tmp_dir),
				min_valid=1,
				gap_seconds=1.0,
				monotonic_fn=monotonic_fn,
			)

			recorder.process_record({"timestamp": "2026-04-16 10:00:00.000", "line": "N 055 1000"})
			self.assertIsNotNone(recorder.active_file)

			recorder.tick()
			self.assertIsNone(recorder.active_file)
			recorder.stop()

	def test_event_recorder_waits_for_next_event(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			timeline = [0.0, 2.0, 2.1]

			def monotonic_fn() -> float:
				return timeline.pop(0) if timeline else 3.0

			recorder = MeasurementEventRecorder(
				data_dir=Path(tmp_dir),
				min_valid=1,
				gap_seconds=1.0,
				monotonic_fn=monotonic_fn,
			)

			recorder.process_record({"timestamp": "2026-04-16 10:00:00.000", "line": "N 055 1000"})
			recorder.tick()
			recorder.process_record({"timestamp": "2026-04-16 10:00:02.100", "line": "S 060 0900"})
			recorder.stop()

			files = list(Path(tmp_dir).glob("*.csv"))
			self.assertEqual(len(files), 2)

	def test_find_most_recent_event_file_prefers_active(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			data_dir = Path(tmp_dir)
			old = data_dir / "old.csv"
			new = data_dir / "new.csv"
			old.write_text("x", encoding="utf-8")
			new.write_text("y", encoding="utf-8")

			picked = find_most_recent_event_file(data_dir, old)
			self.assertEqual(picked, old)

	def test_load_event_plot_series_reads_csv(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			data_dir = Path(tmp_dir)
			csv_path = data_dir / "event.csv"
			csv_path.write_text(
				"timestamp,direction,speed,distance,raw_line\n"
				"2026-04-16 10:00:00.000,N,055,1000,N 055 1000\n"
				"2026-04-16 10:00:00.100,N,056,1005,N 056 1005\n",
				encoding="utf-8",
			)

			x_vals, speed_vals, distance_vals = load_event_plot_series(data_dir)
			self.assertEqual(len(x_vals), 2)
			self.assertEqual(speed_vals, [55.0, 56.0])
			self.assertEqual(distance_vals, [1000.0, 1005.0])

	def test_recorder_creates_events_database_and_table(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			data_dir = Path(tmp_dir)
			recorder = MeasurementEventRecorder(data_dir=data_dir, min_valid=1, gap_seconds=1.0)
			recorder.stop()

			db_path = data_dir / "events.db"
			self.assertTrue(db_path.exists())

			conn = sqlite3.connect(db_path)
			try:
				row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
				self.assertIsNotNone(row)
				columns = [item[1] for item in conn.execute("PRAGMA table_info(events)").fetchall()]
				self.assertEqual(
					columns,
					[
						"eventId",
						"vehicleType",
						"vehicleClass",
						"lane",
						"specialCharacter",
						"notes",
						"validMeasurement",
						"dateTime",
					],
				)
			finally:
				conn.close()

	def test_recorder_inserts_event_row_on_event_creation(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			data_dir = Path(tmp_dir)
			timeline = [0.0]

			def monotonic_fn() -> float:
				return timeline.pop(0) if timeline else 1.0

			recorder = MeasurementEventRecorder(
				data_dir=data_dir,
				min_valid=1,
				gap_seconds=1.0,
				monotonic_fn=monotonic_fn,
			)
			recorder.process_record({"timestamp": "2026-04-16 10:00:00.000", "line": "N 055 1000"})
			recorder.stop()

			conn = sqlite3.connect(data_dir / "events.db")
			try:
				row = conn.execute(
					"SELECT eventId, vehicleType, vehicleClass, lane, specialCharacter, notes, validMeasurement, dateTime FROM events"
				).fetchone()
				self.assertIsNotNone(row)
				assert row is not None
				self.assertTrue(isinstance(row[0], str) and len(row[0]) > 0)
				self.assertEqual(row[1], "")
				self.assertEqual(row[2], "")
				self.assertEqual(row[3], "")
				self.assertEqual(row[4], "")
				self.assertEqual(row[5], "")
				self.assertEqual(row[6], 1)
				self.assertTrue(isinstance(row[7], str) and len(row[7]) > 0)
			finally:
				conn.close()

	def test_dropdown_config_loads_from_file(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			config_path = Path(tmp_dir) / "dropdowns.json"
			config_path.write_text(
				'{"vehicleType": ["Car"], "vehicleClass": ["Private"], "lane": ["Lane 1"], "specialCharacter": ["None"]}',
				encoding="utf-8",
			)
			loaded = load_dropdown_config(config_path)
			self.assertEqual(loaded["vehicleType"], ["Car"])
			self.assertEqual(loaded["vehicleClass"], ["Private"])
			self.assertEqual(loaded["lane"], ["Lane 1"])
			self.assertEqual(loaded["specialCharacter"], ["None"])

	def test_latest_event_metadata_can_be_updated(self) -> None:
		with tempfile.TemporaryDirectory() as tmp_dir:
			data_dir = Path(tmp_dir)
			recorder = MeasurementEventRecorder(data_dir=data_dir, min_valid=1, gap_seconds=1.0)
			recorder.process_record({"timestamp": "2026-04-16 10:00:00.000", "line": "N 055 1000"})
			recorder.stop()

			db_path = data_dir / "events.db"
			entry = fetch_latest_event_metadata(db_path)
			self.assertIsNotNone(entry)
			assert entry is not None

			updated = update_event_metadata(
				db_path,
				event_id=str(entry["eventId"]),
				vehicle_type="Car",
				vehicle_class="Private",
				lane="Lane 1",
				special_character="None",
				notes="Observed normally",
				valid_measurement=False,
			)
			self.assertTrue(updated)

			updated_entry = fetch_latest_event_metadata(db_path)
			self.assertIsNotNone(updated_entry)
			assert updated_entry is not None
			self.assertEqual(updated_entry["vehicleType"], "Car")
			self.assertEqual(updated_entry["vehicleClass"], "Private")
			self.assertEqual(updated_entry["lane"], "Lane 1")
			self.assertEqual(updated_entry["specialCharacter"], "None")
			self.assertEqual(updated_entry["notes"], "Observed normally")
			self.assertEqual(updated_entry["validMeasurement"], 0)

	def test_format_latest_db_entry_for_none_and_row(self) -> None:
		self.assertEqual(format_latest_db_entry(None), "No database entries yet.")
		text = format_latest_db_entry(
			{
				"eventId": "event-1",
				"vehicleType": "Car",
				"vehicleClass": "Private",
				"lane": "Lane 1",
				"specialCharacter": "None",
				"notes": "n",
				"validMeasurement": 1,
				"dateTime": "2026-04-16T10:00:00",
			}
		)
		self.assertIn("EventID: event-1", text)
		self.assertIn("VehicleClass: Private", text)
		self.assertIn("DateTime: 2026-04-16T10:00:00", text)


if __name__ == "__main__":
	unittest.main()
