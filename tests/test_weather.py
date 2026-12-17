import json

import pytest

from assistant.weather import WeatherError, describe, forecast, find_place

FLINTS = {"results": [
    {"name": "Flint", "admin1": "Wales", "country": "United Kingdom", "country_code": "GB",
     "latitude": 53.2, "longitude": -3.1, "timezone": "Europe/London"},
    {"name": "Flint", "admin1": "Michigan", "country": "United States", "country_code": "US",
     "latitude": 43.0, "longitude": -83.7, "timezone": "America/Detroit"},
]}
FORECAST = {
    "current": {"temperature_2m": 30.6, "weather_code": 3, "wind_speed_10m": 9.2},
    "daily": {"time": ["2026-12-16", "2026-12-17"], "weather_code": [3, 85],
              "temperature_2m_max": [33.1, 35.6], "temperature_2m_min": [25.0, 27.9],
              "precipitation_probability_max": [10, 45], "wind_speed_10m_max": [12.0, 18.4]},
}


def fake_get(responses):
    calls = []

    def get(url):
        calls.append(url)
        for key, body in responses.items():
            if key in url:
                return json.dumps(body).encode()
        raise AssertionError(url)
    get.calls = calls
    return get


def test_place_prefers_matching_region():
    get = fake_get({"geocoding": FLINTS})
    p = find_place("Flint, Michigan", get)
    assert (p.name, p.region, p.latitude) == ("Flint", "Michigan", 43.0)
    assert "name=Flint" in get.calls[0]  # searched by the city alone


def test_place_matches_state_abbreviation_and_country():
    get = fake_get({"geocoding": FLINTS})
    assert find_place("Flint MI", get).region == "Michigan"
    assert find_place("Flint, UK", get).region == "Wales"


def test_unknown_place_raises():
    with pytest.raises(WeatherError):
        find_place("Nowhereville", fake_get({"geocoding": {}}))


def test_forecast_text():
    get = fake_get({"geocoding": FLINTS, "api.open-meteo.com": FORECAST})
    text = forecast("Flint, Michigan", get)
    assert text.splitlines()[0] == "Flint, Michigan, United States. Now: 31°F, overcast, wind 9 mph."
    assert "Wed 16 Dec: overcast, high 33°F, low 25°F, 10% chance of rain or snow, wind up to 12 mph" in text
    assert "Thu 17 Dec: snow showers, high 36°F, low 28°F, 45% chance of rain or snow, wind up to 18 mph" in text
    url = [c for c in get.calls if "/v1/forecast" in c][0]
    assert "temperature_unit=fahrenheit" in url and "wind_speed_unit=mph" in url and "timezone=auto" in url


def test_place_name_is_capped_and_url_encoded():
    get = fake_get({"geocoding": FLINTS})
    find_place("Flint & Co " + "x" * 200, get)
    assert "&Co" not in get.calls[0] and len(get.calls[0]) < 300


def test_describe_unknown_code():
    assert describe(999) == "unknown conditions"
