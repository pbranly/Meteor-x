"""Current-weather lookup and image selection for the station header."""
from __future__ import annotations

import math
import gzip
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode


API_URL = "https://api.open-meteo.com/v1/forecast"
REFRESH_MS = 10 * 60 * 1000
BOM_MAX_AGE = timedelta(minutes=75)
TOWNS_FILE = os.path.join(os.path.dirname(__file__), "data", "towns.tsv.gz")

# Vertical crop position in each panoramic image. Moon and lightning need a
# higher crop than the daytime landscapes when shown in the shallow header.
CROP_TOP = {
    "sunny": 0.48,
    "partly_cloudy": 0.38,
    "overcast": 0.50,
    "fog": 0.48,
    "fog_night": 0.44,
    "drizzle": 0.48,
    "drizzle_night": 0.34,
    "rain": 0.40,
    "storm": 0.36,
    "storm_night": 0.48,
    "hail": 0.40,
    "hail_night": 0.42,
    "snow": 0.48,
    "snow_night": 0.11,
    "clear_night": 0.11,
    "cloudy_night": 0.12,
    "rain_night": 0.12,
}

CONDITION_ICONS = {
    "sunny": "sun", "clear_night": "moon",
    "partly_cloudy": "cloud", "overcast": "cloud", "cloudy_night": "cloud",
    "fog": "cloud", "fog_night": "cloud",
    "drizzle": "rain", "drizzle_night": "rain",
    "rain": "rain", "rain_night": "rain", "storm": "rain", "storm_night": "rain",
    "snow": "snow", "snow_night": "snow",
    "hail": "hail", "hail_night": "hail",
}


def icon_for(image_name: str) -> str:
    """Photographic condition artwork shown over the weather banner."""
    return CONDITION_ICONS[image_name]


@dataclass(frozen=True)
class CurrentWeather:
    code: int
    is_day: bool
    valid_time: str
    image: str
    temperature_c: float
    wind_kmh: float
    wind_direction_deg: float


@dataclass(frozen=True)
class ObservedTemperature:
    station: str
    local_time: str
    temperature_c: float
    image: str | None = None
    wind_text: str | None = None


def _bom_condition_image(row: dict, is_day: bool) -> str | None:
    """Use a stated BOM sky or weather observation, never cumulative rain totals."""
    description = str(row.get("weather") or "").strip().lower()
    cloud = str(row.get("cloud") or "").strip().lower()
    for value in (description, cloud):
        if value in ("", "-"):
            continue
        if "thunder" in value or "storm" in value:
            return "storm" if is_day else "storm_night"
        if "hail" in value:
            return "hail" if is_day else "hail_night"
        if "snow" in value:
            return "snow" if is_day else "snow_night"
        if "drizzle" in value:
            return "drizzle" if is_day else "drizzle_night"
        if "rain" in value or "shower" in value:
            return "rain" if is_day else "rain_night"
        if "fog" in value or "mist" in value:
            return "fog" if is_day else "fog_night"
        if "overcast" in value or "cloudy" in value and "partly" not in value:
            return "overcast" if is_day else "cloudy_night"
        if "partly" in value or "scattered" in value:
            return "partly_cloudy" if is_day else "cloudy_night"
        if value in ("clear", "fine", "sunny"):
            return "sunny" if is_day else "clear_night"
    oktas = row.get("cloud_oktas")
    if isinstance(oktas, (int, float)) and 0 <= oktas <= 8:
        if oktas == 0:
            return "sunny" if is_day else "clear_night"
        if oktas < 6:
            return "partly_cloudy" if is_day else "cloudy_night"
        return "overcast" if is_day else "cloudy_night"
    return None


def _bom_wind_text(row: dict) -> str | None:
    try:
        speed = float(row.get("wind_spd_kmh"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(speed) or speed < 0:
        return None
    if speed < 1:
        return "Wind calm"
    direction = str(row.get("wind_dir") or "").strip().upper()
    if direction not in ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
                         "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"):
        return None
    return f"Wind {direction} {speed:.0f} km/h"


def bom_request_url(station_code: str) -> str:
    """Build the Bureau's public latest-observations JSON URL."""
    match = re.fullmatch(r"(ID[A-Z][0-9]{5})\.([0-9]{5})", station_code.strip().upper())
    if not match:
        raise ValueError("BOM observation code must look like IDN60801.95748")
    product, station = match.groups()
    return f"https://www.bom.gov.au/fwo/{product}/{product}.{station}.json"


def parse_bom_temperature(payload: dict, *, now: datetime | None = None,
                          is_day: bool = True) -> ObservedTemperature:
    """Use the newest valid, recent air temperature from a BOM station feed."""
    observations = payload["observations"]
    station = str(observations["header"][0]["name"]).strip()
    if not station:
        raise ValueError("BOM observation has no station name")
    current_time = now or datetime.now(timezone.utc)
    for row in observations["data"]:
        value = row.get("air_temp")
        if value is None:
            continue
        try:
            temperature = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(temperature):
            continue
        observed_at = datetime.strptime(str(row["aifstime_utc"]), "%Y%m%d%H%M%S").replace(
            tzinfo=timezone.utc)
        age = current_time - observed_at
        if not timedelta(minutes=-5) <= age <= BOM_MAX_AGE:
            raise ValueError("BOM temperature observation is not recent")
        local_timestamp = str(row["local_date_time_full"])
        if not re.fullmatch(r"[0-9]{14}", local_timestamp):
            raise ValueError("BOM observation has no local time")
        return ObservedTemperature(station, local_timestamp[8:10] + ":" +
                                   local_timestamp[10:12], temperature,
                                   _bom_condition_image(row, is_day), _bom_wind_text(row))
    raise ValueError("BOM feed has no air temperature")


def nearest_town(latitude: float, longitude: float) -> str:
    """Find the closest populated place from the bundled GeoNames towns."""
    if not (math.isfinite(latitude) and math.isfinite(longitude) and
            -90 <= latitude <= 90 and -180 <= longitude <= 180):
        return ""
    if latitude == 0 and longitude == 0:  # the sample station coordinates
        return ""
    cosine = math.cos(math.radians(latitude))
    closest = float("inf")
    name = ""
    try:
        with gzip.open(TOWNS_FILE, "rt", encoding="utf-8") as source:
            for line in source:
                place, lat_text, lon_text, region, country = line.rstrip("\n").split("\t")
                lat_delta = float(lat_text) - latitude
                if lat_delta * lat_delta >= closest:
                    continue
                lon_delta = (float(lon_text) - longitude + 180) % 360 - 180
                distance = lat_delta * lat_delta + (lon_delta * cosine) ** 2
                if distance < closest:
                    closest = distance
                    name = ", ".join(part for part in (place, region, country) if part)
    except (OSError, ValueError):
        return ""
    return f"Near {name}" if closest > (25.0 / 111.32) ** 2 else name


def location_name(latitude: float, longitude: float, town: str = "") -> str:
    """Use the configured town when supplied, retaining the nearby region and country."""
    nearby = nearest_town(latitude, longitude)
    town = town.strip()
    if not town:
        return nearby
    if "," in town:
        return town
    _, separator, region_country = nearby.partition(", ")
    return f"{town}, {region_country}" if separator else town


def wind_text(speed_kmh: float, direction_deg: float) -> str:
    """Show wind speed and the direction it comes from."""
    if speed_kmh < 1:
        return "Wind calm"
    points = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
              "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
    point = points[int((direction_deg % 360 + 11.25) // 22.5) % 16]
    return f"Wind {point} {speed_kmh:.0f} km/h"


def image_for(code: int, is_day: bool) -> str | None:
    """Map Open-Meteo WMO codes onto the approved weather images."""
    if code in (0, 1):
        return "sunny" if is_day else "clear_night"
    if code == 2:
        return "partly_cloudy" if is_day else "cloudy_night"
    if code == 3:
        return "overcast" if is_day else "cloudy_night"
    if code in (45, 48):
        return "fog" if is_day else "fog_night"
    if code in (51, 53, 55, 56, 57):
        return "drizzle" if is_day else "drizzle_night"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "rain" if is_day else "rain_night"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow" if is_day else "snow_night"
    if code in (95, 97):
        return "storm" if is_day else "storm_night"
    if code in (96, 99):
        return "hail" if is_day else "hail_night"
    return None


def request_url(latitude: float, longitude: float) -> str:
    if not (math.isfinite(latitude) and math.isfinite(longitude) and
            -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Station latitude/longitude are invalid")
    query = urlencode({"latitude": f"{latitude:.6f}",
                       "longitude": f"{longitude:.6f}",
                       "current": "weather_code,is_day,temperature_2m,wind_speed_10m,wind_direction_10m",
                       "wind_speed_unit": "kmh",
                       "timezone": "auto"})
    return f"{API_URL}?{query}"


def parse_current(payload: dict) -> CurrentWeather:
    current = payload["current"]
    code = int(current["weather_code"])
    day = int(current["is_day"])
    if day not in (0, 1):
        raise ValueError("Weather service returned an invalid day/night value")
    image = image_for(code, bool(day))
    if image is None:
        raise ValueError(f"Weather service returned unsupported code {code}")
    temperature_c = float(current["temperature_2m"])
    if not math.isfinite(temperature_c):
        raise ValueError("Weather service returned an invalid temperature")
    wind_kmh = float(current["wind_speed_10m"])
    wind_direction_deg = float(current["wind_direction_10m"])
    if not (math.isfinite(wind_kmh) and wind_kmh >= 0 and
            math.isfinite(wind_direction_deg) and 0 <= wind_direction_deg <= 360):
        raise ValueError("Weather service returned invalid wind data")
    return CurrentWeather(code, bool(day), str(current.get("time", "")), image,
                          temperature_c, wind_kmh, wind_direction_deg)
