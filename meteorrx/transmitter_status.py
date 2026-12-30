"""Parse the published Meteor LRPT transmitter and channel status table."""
from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser


SOURCE_URL = "https://usradioguy.com/meteor-satellite/"
_TABLES = {57166: "tablepress-MeteorStatus", 59051: "tablepress-16"}


@dataclass(frozen=True)
class TransmitterReport:
    status: str
    channels_on: tuple[int, ...]
    channels_off: tuple[int, ...]


class _StatusTables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, list[list[str]]] = {}
        self.active: str | None = None
        self.row: list[str] | None = None
        self.cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.active is None:
            table_id = dict(attrs).get("id")
            if table_id in _TABLES.values():
                self.active = table_id
                self.tables[table_id] = []
        elif self.active is not None:
            if tag == "tr":
                self.row = []
            elif tag in ("th", "td") and self.row is not None:
                self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.active is None:
            return
        if tag in ("th", "td") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.tables[self.active].append(self.row)
            self.row = None
        elif tag == "table":
            self.active = None


def parse_page(html: str) -> dict[int, TransmitterReport]:
    """Return the site's reported LRPT state; it is not live satellite telemetry."""
    parser = _StatusTables()
    parser.feed(html)
    reports = {}
    for norad, table_id in _TABLES.items():
        rows = parser.tables.get(table_id)
        if not rows or len(rows) < 4:
            raise ValueError(f"Missing LRPT status table for {norad}")
        try:
            status_col = next(i for i, value in enumerate(rows[0])
                              if value.upper() == "LRPT STATUS")
            raw_status = rows[1][status_col].strip().lower()
        except (StopIteration, IndexError) as exc:
            raise ValueError(f"Invalid LRPT status table for {norad}") from exc
        if raw_status in ("active", "on"):
            status = "active"
        elif raw_status in ("inactive", "off"):
            status = "off"
        else:
            status = "unknown"
        channels = {}
        for index, row in enumerate(rows[:-1]):
            for column, value in enumerate(row):
                match = re.fullmatch(r"APID\s+(6[4-9])", value, re.I)
                if match and column < len(rows[index + 1]):
                    state = rows[index + 1][column].strip().upper()
                    if state in ("ON", "OFF"):
                        channels[int(match.group(1)) - 63] = state
        if not channels:
            raise ValueError(f"Missing LRPT channel states for {norad}")
        reports[norad] = TransmitterReport(
            status,
            tuple(sorted(channel for channel, state in channels.items() if state == "ON")),
            tuple(sorted(channel for channel, state in channels.items() if state == "OFF")),
        )
    return reports
