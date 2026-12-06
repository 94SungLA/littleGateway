import json
import sqlite3
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path

from backend.models.config import Preferences
from backend.models.speedtest import TestResult

RANGES = {"1m": (60, 1), "1h": (3600, 60), "24h": (86400, 300), "7d": (604800, 1800), "30d": (2592000, 10800)}
DAY = 86400


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("search_fold", 1, lambda value: (value or "").casefold(), deterministic=True)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA busy_timeout=2000;
            CREATE TABLE IF NOT EXISTS traffic (
                minute INTEGER NOT NULL, interface TEXT NOT NULL, rx INTEGER NOT NULL,
                tx INTEGER NOT NULL, observed REAL NOT NULL, PRIMARY KEY (minute, interface)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, at INTEGER NOT NULL, source TEXT NOT NULL,
                level TEXT NOT NULL, message TEXT NOT NULL, actor TEXT
            );
            CREATE INDEX IF NOT EXISTS events_by_time ON events(at);
            CREATE TABLE IF NOT EXISTS speedtests (
                id TEXT PRIMARY KEY, at INTEGER NOT NULL, mode TEXT NOT NULL, result TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS speedtests_by_time ON speedtests(at DESC, id DESC);
            CREATE INDEX IF NOT EXISTS speedtests_by_mode ON speedtests(mode, at DESC, id DESC);
            CREATE TABLE IF NOT EXISTS settings (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1), document TEXT NOT NULL
            );
        """)

    def preferences(self, defaults: Preferences) -> Preferences:
        row = self.db.execute("SELECT document FROM settings WHERE singleton = 1").fetchone()
        if not row:
            return defaults
        return Preferences.model_validate(defaults.model_dump() | json.loads(row["document"]))

    def event(self, source: str, level: str, message: str, actor: str | None = None):
        with self.db:
            self._event(source, level, message, actor)

    def _event(self, source, level, message, actor):
        self.db.execute(
            "INSERT INTO events (at, source, level, message, actor) VALUES (?, ?, ?, ?, ?)",
            (int(time.time()), source, level, message, actor),
        )

    def set_preferences(self, preferences: Preferences, actor: str):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (1, ?)", (preferences.model_dump_json(),))
            self._event("audit", "info", "Dashboard settings updated", actor)

    def events(
        self, since: int, until: int, limit: int, sources: set[str], *, level="all", term="", order="desc"
    ) -> list[dict]:
        if not sources:
            return []
        placeholders = ",".join("?" for _ in sources)
        direction = "ASC" if order == "asc" else "DESC"
        return [
            dict(row)
            for row in self.db.execute(
                f"""SELECT * FROM events WHERE at BETWEEN ? AND ? AND source IN ({placeholders})
                AND (? = 'all' OR level = ?)
                AND (instr(search_fold(message), ?) > 0 OR instr(search_fold(actor), ?) > 0
                     OR instr(search_fold(source), ?) > 0)
                ORDER BY at {direction}, id {direction} LIMIT ?""",
                (
                    since,
                    until,
                    *sorted(sources),
                    level,
                    level,
                    term.casefold(),
                    term.casefold(),
                    term.casefold(),
                    limit,
                ),
            )
        ]

    def write_traffic(self, rows):
        with self.db:
            self.db.executemany(
                """
                INSERT INTO traffic VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(minute, interface) DO UPDATE SET
                    rx = rx + excluded.rx, tx = tx + excluded.tx,
                    observed = observed + excluded.observed
            """,
                rows,
            )

    def save_speedtest(self, result: TestResult):
        with self.db:
            self.db.execute(
                "INSERT INTO speedtests VALUES (?, ?, ?, ?)",
                (str(result.id), result.at, result.mode, result.model_dump_json()),
            )
            self._event(
                "audit",
                "warning" if result.status == "failed" else "info",
                f"Speed test {result.mode} {result.status} ({result.id})",
                result.client,
            )

    def speedtest(self, id: str) -> TestResult | None:
        row = self.db.execute("SELECT result FROM speedtests WHERE id = ?", (id,)).fetchone()
        return TestResult.model_validate_json(row["result"]) if row else None

    def speed_history(self, mode: str | None, limit: int, before: tuple[int, str] | None = None):
        filters, params = [], []
        if mode:
            filters.append("mode = ?")
            params.append(mode)
        if before:
            filters.append("(at, id) < (?, ?)")
            params.extend(before)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        rows = self.db.execute(
            f"SELECT result FROM speedtests{where} ORDER BY at DESC, id DESC LIMIT ?",
            (*params, limit),
        )
        return [TestResult.model_validate_json(row["result"]) for row in rows]

    def prune(self, cutoff: int):
        with self.db:
            self.db.execute("DELETE FROM traffic WHERE minute < ?", (cutoff // 60 * 60,))
            self.db.execute("DELETE FROM events WHERE at < ?", (cutoff,))
            self.db.execute("DELETE FROM speedtests WHERE at < ?", (cutoff,))

    def history(self, interface: str, start: int, size: int) -> list[dict]:
        return [
            dict(row)
            for row in self.db.execute(
                """
            SELECT minute / ? * ? AS at, SUM(rx) AS rx, SUM(tx) AS tx, SUM(observed) AS observed
            FROM traffic WHERE interface = ? AND minute >= ? GROUP BY at ORDER BY at
        """,
                (size, size, interface, start),
            )
        ]

    def totals(self, interface: str, start: int) -> dict:
        result = {}
        for name, expression in (
            ("daily", "date(minute,'unixepoch')"),
            ("monthly", "strftime('%Y-%m',minute,'unixepoch')"),
        ):
            result[name] = [
                dict(row)
                for row in self.db.execute(
                    f"""
                SELECT {expression} AS period, SUM(rx) AS rx, SUM(tx) AS tx
                FROM traffic WHERE interface = ? AND minute >= ? GROUP BY period ORDER BY period DESC
            """,
                    (interface, start),
                )
            ]
        return result


class Traffic:
    def __init__(self, store: Store):
        self.store = store
        self.pending = defaultdict(lambda: [0, 0, 0.0])
        self.live = deque(maxlen=256)
        self.previous = {}
        self.previous_at: float | None = None
        self.last_flush = time.monotonic()

    def sample(self, counters, now: float, elapsed_clock: float) -> dict:
        previous_at = self.previous_at
        self.previous_at, previous_counters = elapsed_clock, self.previous
        self.previous = counters
        rates = {}
        if previous_at is None or not 0 < elapsed_clock - previous_at <= 60:
            return rates
        elapsed = elapsed_clock - previous_at
        for interface, counts in counters.items():
            old = previous_counters.get(interface)
            if not old:
                continue
            rx, tx = counts.bytes_recv - old.bytes_recv, counts.bytes_sent - old.bytes_sent
            if rx < 0 or tx < 0:
                continue
            rates[interface] = {"rx_bps": rx / elapsed, "tx_bps": tx / elapsed}
            # Split deltas at UTC minute boundaries so restarts and partial minutes aggregate safely.
            start = max(0, now - elapsed)
            last_rx = last_tx = 0
            edge = start
            while edge < now:
                minute = int(edge // 60) * 60
                stop = min(now, minute + 60)
                whole_rx = round(rx * (stop - start) / elapsed)
                whole_tx = round(tx * (stop - start) / elapsed)
                row = self.pending[(minute, interface)]
                row[0] += whole_rx - last_rx
                row[1] += whole_tx - last_tx
                row[2] += stop - edge
                edge, last_rx, last_tx = stop, whole_rx, whole_tx
        self.live.append((now, rates))
        if elapsed_clock - self.last_flush >= 60:
            self.flush()
        return rates

    def flush(self):
        self.store.write_traffic(
            (minute, interface, *values) for (minute, interface), values in self.pending.items()
        )
        self.pending.clear()
        self.last_flush = time.monotonic()

    def report(self, interface: str, window: str, retention: int, now: float) -> dict:
        span, bucket = RANGES[window]
        cutoff = int(now - span)
        if window == "1m":
            rows = [
                {"at": int(at), **rates[interface]}
                for at, rates in self.live
                if at >= cutoff and interface in rates
            ]
        else:
            first_minute = (cutoff + 59) // 60 * 60
            combined = {row["at"]: row for row in self.store.history(interface, first_minute, bucket)}
            for (minute, name), (rx, tx, observed) in self.pending.items():
                if name == interface and minute >= first_minute:
                    at = minute // bucket * bucket
                    row = combined.setdefault(at, {"at": at, "rx": 0, "tx": 0, "observed": 0})
                    row["rx"] += rx
                    row["tx"] += tx
                    row["observed"] += observed
            rows = []
            for row in sorted(combined.values(), key=lambda row: row["at"]):
                observed = row["observed"]
                if observed > 0:
                    rows.append(row | {"rx_bps": row["rx"] / observed, "tx_bps": row["tx"] / observed})
        totals = self.store.totals(interface, int(now - retention * DAY) // 60 * 60)
        for (minute, name), (rx, tx, _) in self.pending.items():
            if name != interface:
                continue
            date = datetime.fromtimestamp(minute, tz=UTC)
            for group, fmt in (("daily", "%Y-%m-%d"), ("monthly", "%Y-%m")):
                period = date.strftime(fmt)
                entry = next((entry for entry in totals[group] if entry["period"] == period), None)
                if entry is None:
                    entry = {"period": period, "rx": 0, "tx": 0}
                    totals[group].insert(0, entry)
                entry["rx"] += rx
                entry["tx"] += tx
        return {"interface": interface, "range": window, "bucket_seconds": bucket, "points": rows, **totals}
