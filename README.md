# Serial Monitor MVP

Command line tool that connects to a serial port and prints incoming data.

## Setup

```bash
python -m venv .venv
\".venv\\Scripts\\python.exe\" -m pip install --upgrade pip
\".venv\\Scripts\\python.exe\" -m pip install -e .
```

## Usage

```bash
 COM3 --baud 9600
```

Examples:

```bash
serial-monitor COM4 --baud 115200
serial-monitor /dev/ttyUSB0 --baud 57600 --timeout 0.5
```

Enable in-memory ring buffer:

```bash
serial-monitor COM3 --baud 38400 --buffer-size 500
```

Expose ring buffer to another process over localhost TCP:

```bash
serial-monitor COM3 --baud 38400 --buffer-size 500 --ipc-port 9900
```

Consume records from another process:

```bash
serial-monitor-pop --port 9900
```

Web dashboard consumer (shows most recent value, refreshes every 0.5 seconds):

```bash
serial-monitor-dash --ipc-port 9900
```

The dashboard status panel shows:

- IPC connection health
- Last update age
- Current ring buffer length

Custom web and refresh settings:

```bash
serial-monitor-dash --ipc-host 127.0.0.1 --ipc-port 9900 --web-host 127.0.0.1 --web-port 8050 --refresh-ms 500
```

Event recording settings (in dashboard consumer):

```bash
serial-monitor-dash --ipc-port 9900 --event-min-valid 3 --event-gap-seconds 1.0
```

When measurement state is started:

- The consumer monitors buffer values from IPC.
- Valid values must include non-empty direction, speed, and distance.
- A new event CSV is created in `data/` once `--event-min-valid` valid values are observed.
- If no valid values are observed for longer than `--event-gap-seconds`, the current event is closed.
- The consumer then waits for the next event and creates a new CSV when criteria are met again.

Event database:

- The consumer creates a SQLite database at `data/events.db`.
- Table name: `events`.
- A row is inserted whenever a new event CSV is created.
- Columns:
	- Event ID (unique, CSV naming convention)
	- Vehicle type
	- Vehicle usage
	- Lane
	- Special character
	- Notes
	- Valid measurement (True/False stored as 1/0)

Optional consumer settings:

```bash
serial-monitor-pop --host 127.0.0.1 --port 9900 --poll-interval 0.05 --timeout 1.0
```

IPC line protocol commands (send one command per connection, newline-terminated):

- LEN
- SNAPSHOT
- POP

Each response is a single JSON object line.

Stop monitoring with `Ctrl+C`.
