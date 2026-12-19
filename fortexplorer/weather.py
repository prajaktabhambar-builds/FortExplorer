"""Weather & Sahyadri mountain travel advisory helper using Open-Meteo API."""

import hashlib
import json
import os
import tempfile
import time
import requests

WMO_DESCRIPTIONS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Misty / Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Rain showers",
    81: "Moderate rain showers",
    82: "Heavy rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Severe thunderstorm",
}


def get_destination_weather(lat: float, lon: float) -> dict:
    fallback = {
        "available": False,
        "temperature": 26,
        "weather_code": 0,
        "weather_description": "Pleasant Sahyadri Climate",
        "wind_speed": 12,
        "precipitation_probability": 10,
        "temp_max": 30,
        "temp_min": 20,
        "advisory": "Check local ranger advisories and carry sufficient drinking water before ascending.",
        "advisory_level": "info",
    }
    try:
        lat_f = float(lat or 0)
        lon_f = float(lon or 0)
    except (TypeError, ValueError):
        return fallback

    if lat_f == 0 or lon_f == 0:
        return fallback

    cache_key = hashlib.md5(f"{round(lat_f, 2)}_{round(lon_f, 2)}".encode()).hexdigest()
    cache_dir = os.path.join(tempfile.gettempdir(), "fe_weather_cache")
    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, f"{cache_key}.json")

    if os.path.exists(cache_file) and (time.time() - os.path.getmtime(cache_file) < 1800):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            pass

    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat_f:.4f}&longitude={lon_f:.4f}"
        f"&current=temperature_2m,weather_code,wind_speed_10m,precipitation"
        f"&daily=precipitation_probability_max,temperature_2m_max,temperature_2m_min"
        f"&timezone=Asia%2FKolkata"
    )
    try:
        resp = requests.get(
            url,
            timeout=2.5,
            headers={"User-Agent": "FortExplorer-Python/2.0 (Heritage & Tourism Platform)"},
        )
        data = resp.json()
        if "current" not in data:
            return fallback
    except Exception:
        return fallback

    cur = data["current"]
    daily = data.get("daily", {})
    wcode = int(cur.get("weather_code", 0))
    temp = round(float(cur.get("temperature_2m", 26)))
    wind = round(float(cur.get("wind_speed_10m", 10)))
    rain_prob = int((daily.get("precipitation_probability_max") or [0])[0] or 0)
    temp_max = round(float((daily.get("temperature_2m_max") or [temp + 3])[0] or temp))
    temp_min = round(float((daily.get("temperature_2m_min") or [temp - 4])[0] or temp))

    if wcode >= 95:
        advisory = "Severe thunderstorm warning! Postpone exposed ridge ascents and seek lower shelter immediately."
        level = "danger"
    elif wcode in (63, 65, 81, 82) or rain_prob >= 70:
        advisory = "High rain probability. Basalt rock steps may be extremely slippery; wear high-grip trekking footwear."
        level = "warning"
    elif temp >= 36:
        advisory = "Extreme heat advisory. Start your trek at dawn and carry 3+ liters of water with electrolytes."
        level = "warning"
    elif wcode in (45, 48):
        advisory = "Foggy conditions expected on summits. Stay strictly on marked trails and avoid cliff edges."
        level = "warning"
    else:
        advisory = "Favorable weather for heritage exploration. Carry water, sun protection, and basic first aid."
        level = "info"

    result = {
        "available": True,
        "temperature": temp,
        "weather_code": wcode,
        "weather_description": WMO_DESCRIPTIONS.get(wcode, "Clear to Partly Cloudy"),
        "wind_speed": wind,
        "precipitation_probability": rain_prob,
        "temp_max": temp_max,
        "temp_min": temp_min,
        "advisory": advisory,
        "advisory_level": level,
    }
    try:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(result, f)
    except OSError:
        pass
    return result
