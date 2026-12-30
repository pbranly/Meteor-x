from datetime import datetime, timedelta, timezone

import pytest

from meteorrx.weather import CurrentWeather, bom_request_url, parse_bom_temperature


def test_bom_temperature_uses_recent_measured_value_and_station_time():
    payload = {"observations": {
        "header": [{"name": "Example Airport"}],
        "data": [
            {"air_temp": None},
            {"air_temp": 26.4, "aifstime_utc": "20261227053000",
             "local_date_time_full": "20261227163000"},
        ],
    }}
    now = datetime(2026, 12, 27, 5, 45, tzinfo=timezone.utc)
    reading = parse_bom_temperature(payload, now=now)
    assert (reading.station, reading.local_time, reading.temperature_c) == (
        "Example Airport", "16:30", 26.4)
    assert bom_request_url("IDN60801.95748").endswith(
        "/IDN60801/IDN60801.95748.json")

    with pytest.raises(ValueError, match="not recent"):
        parse_bom_temperature(payload, now=now + timedelta(hours=2))


def test_observed_clear_sky_overrides_model_drizzle():
    from meteorrx.gui import MainWindow

    payload = {"observations": {
        "header": [{"name": "Example Airport"}],
        "data": [{"air_temp": 28.4, "aifstime_utc": "20261229033000",
                  "local_date_time_full": "20261229143000", "cloud": "Clear",
                  "cloud_oktas": 0, "weather": "-", "rain_trace": "2.0",
                  "wind_dir": "ENE",
                  "wind_spd_kmh": 26}],
    }}
    observed = parse_bom_temperature(payload,
                                     now=datetime(2026, 12, 29, 3, 43, tzinfo=timezone.utc))
    assert observed.image == "sunny"
    assert observed.wind_text == "Wind ENE 26 km/h"
    model = CurrentWeather(51, True, "2026-12-29T14:30", "drizzle", 27.0, 16, 45)

    class Header:
        _location_name = "Example Town"

        def show_condition(self, *args):
            self.displayed = args
            return True

        def setToolTip(self, value):
            self.tooltip = value

    class Window:
        weather_header = Header()
        engine = type("Engine", (), {"log": staticmethod(lambda _message: None)})()

    window = Window()
    MainWindow._show_weather(window, model, observed)
    assert window.weather_header.displayed[:4] == (
        "sunny", 28.4, "14:30", "Wind ENE 26 km/h")
    assert "Conditions: Bureau of Meteorology" in window.weather_header.tooltip
