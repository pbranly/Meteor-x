"""Published LRPT status parsing, independent of an internet connection."""
import pytest

from meteorrx.transmitter_status import parse_page


def _table(table_id, status, states):
    def row(values):
        return "<tr>" + "".join(f"<td>{value}</td>" for value in values) + "</tr>"

    return (f'<table id="{table_id}">'
            + row(("FREQUENCY", "SYMBOL RATE", "LRPT STATUS"))
            + row(("137.900MHz", "72K", status))
            + row(("APID 64", "APID 65", "APID 66"))
            + row(states[:3])
            + row(("APID 67", "APID 68", "APID 69"))
            + row(states[3:])
            + "</table>")


def test_lrpt_transmitter_and_channel_reports():
    html = (_table("tablepress-MeteorStatus", "Active",
                   ("ON", "ON", "OFF", "ON", "OFF", "OFF"))
            + _table("tablepress-16", "Off",
                     ("OFF", "OFF", "OFF", "OFF", "OFF", "OFF")))
    reports = parse_page(html)
    assert reports[57166].status == "active"
    assert reports[57166].channels_on == (1, 2, 4)
    assert reports[57166].channels_off == (3, 5, 6)
    assert reports[59051].status == "off"
    assert reports[59051].channels_on == ()


def test_missing_source_table_is_not_treated_as_active():
    with pytest.raises(ValueError, match="Missing LRPT status table"):
        parse_page(_table("tablepress-MeteorStatus", "Active",
                          ("ON", "ON", "OFF", "ON", "OFF", "OFF")))
