"""Weather from Open-Meteo (free, no key): current conditions and a 7-day forecast.

Only Open-Meteo is contacted, with a place name and its coordinates. Plain urllib,
so no extra dependency. Units are °F and mph.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 5
MAX_PLACE = 80

# WMO weather codes, as Open-Meteo documents them.
CODES = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "heavy rain showers",
    85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with heavy hail",
}

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}
COUNTRY_ALIASES = {"UK": "GB", "USA": "US", "AMERICA": "US", "ENGLAND": "GB", "BRITAIN": "GB"}


class WeatherError(Exception):
    """The place wasn't found or Open-Meteo couldn't be reached."""


@dataclass
class Place:
    name: str
    region: str
    country: str
    latitude: float
    longitude: float


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
        return r.read()


def describe(code: int) -> str:
    return CODES.get(int(code), "unknown conditions")


def _split(place: str) -> tuple[str, str]:
    """"Flint, Michigan" or "Flint MI" -> ("Flint", "Michigan" / "MI")."""
    if "," in place:
        city, _, rest = place.partition(",")
        return city.strip(), rest.strip()
    words = place.split()
    if len(words) > 1:
        last = words[-1].upper()
        if last in US_STATES or last in COUNTRY_ALIASES or len(last) == 2:
            return " ".join(words[:-1]), words[-1]
    return place.strip(), ""


def _matches(result: dict, qualifier: str) -> bool:
    q = qualifier.strip().lower()
    upper = qualifier.strip().upper()
    names = {str(result.get(k, "")).lower() for k in ("admin1", "country", "country_code")}
    if q in names:
        return True
    if upper in US_STATES and US_STATES[upper].lower() in names:
        return True
    return COUNTRY_ALIASES.get(upper, "").lower() in names


def find_place(place: str, get=_get) -> Place:
    city, qualifier = _split(place[:MAX_PLACE])
    query = urllib.parse.urlencode({"name": city, "count": 10, "language": "en", "format": "json"})
    try:
        results = json.loads(get(f"{GEOCODE_URL}?{query}")).get("results") or []
    except WeatherError:
        raise
    except Exception as e:
        raise WeatherError("unreachable") from e
    if not results:
        raise WeatherError("not found")
    if qualifier:
        results = [r for r in results if _matches(r, qualifier)] or results
    r = results[0]
    return Place(r["name"], r.get("admin1", ""), r.get("country", ""),
                 float(r["latitude"]), float(r["longitude"]))


def forecast(place: str, get=_get) -> str:
    """Current conditions and 7 daily lines for a place, as plain text."""
    p = find_place(place, get)
    query = urllib.parse.urlencode({
        "latitude": p.latitude, "longitude": p.longitude,
        "current": "temperature_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,wind_speed_10m_max",
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
        "timezone": "auto", "forecast_days": 7,
    })
    try:
        data = json.loads(get(f"{FORECAST_URL}?{query}"))
        now, daily = data["current"], data["daily"]
        where = ", ".join(x for x in (p.name, p.region, p.country) if x)
        lines = [f"{where}. Now: {round(now['temperature_2m'])}°F, {describe(now['weather_code'])}, "
                 f"wind {round(now['wind_speed_10m'])} mph."]
        for i, day in enumerate(daily["time"]):
            d = date.fromisoformat(day)
            rain = daily["precipitation_probability_max"][i]
            lines.append(
                f"{d:%a} {d.day} {d:%b}: {describe(daily['weather_code'][i])}, "
                f"high {round(daily['temperature_2m_max'][i])}°F, "
                f"low {round(daily['temperature_2m_min'][i])}°F, "
                f"{0 if rain is None else rain}% chance of rain or snow, "
                f"wind up to {round(daily['wind_speed_10m_max'][i])} mph")
    except Exception as e:
        raise WeatherError("unreachable") from e
    return "\n".join(lines)
