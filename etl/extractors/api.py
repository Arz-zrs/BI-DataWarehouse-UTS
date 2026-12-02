import time
from datetime import date, timedelta
from ..config import (TIMEZONE, WEATHER_API_URL, WEATHER_ARCHIVE_URL, FX_API_URL,
                      WEATHER_MIN_INTERVAL_MIN, FX_MIN_INTERVAL_MIN)
from .base import ApiExtractor

CITY_COORDS = {
    "Surabaya":   (-7.2575, 112.7521),
    "Yogyakarta": (-7.7956, 110.3695),
    "Bandung":    (-6.9175, 107.6191),
    "Makassar":   (-5.1477, 119.4327),
    "Denpasar":   (-8.6705, 115.2126),
}

DAILY = "temperature_2m_max,precipitation_sum"


class WeatherApiExtractor(ApiExtractor):
    name = "weather"
    min_interval_min = WEATHER_MIN_INTERVAL_MIN

    def __init__(self, writer, logger, cities=None, backfill_from=None, force=False):
        super().__init__(writer, logger)
        self.cities = cities or list(CITY_COORDS)
        self.backfill_from = backfill_from
        self.force = force

    def _daily(self, city, payload):
        daily = payload.get("daily") or {}
        times = daily.get("time") or []
        temps = daily.get("temperature_2m_max") or []
        rain = daily.get("precipitation_sum") or []
        for i, d in enumerate(times):
            t = temps[i] if i < len(temps) else None
            p = rain[i] if i < len(rain) else None
            yield (city, d, t, p, self.run_id)

    def _forecast(self, city, lat, lon):
        payload = self._get_json(WEATHER_API_URL, dict(
            latitude=lat, longitude=lon, daily=DAILY, timezone=TIMEZONE,
            past_days=7, forecast_days=7))
        yield from self._daily(city, payload)

    def _archive(self, city, lat, lon):
        # Open-Meteo archive lags real time by roughly 5 days
        limit = date.today() - timedelta(days=6)
        start = self.backfill_from
        while start <= limit:
            stop = min(date(start.year, 12, 31), limit)
            payload = self._get_json(WEATHER_ARCHIVE_URL, dict(
                latitude=lat, longitude=lon, daily=DAILY, timezone=TIMEZONE,
                start_date=start.isoformat(), end_date=stop.isoformat()))
            yield from self._daily(city, payload)
            start = date(stop.year + 1, 1, 1)
            time.sleep(0.4)

    def extract(self) -> int:
        total = 0
        for city in self.cities:
            key = f"api:weather:{city}"
            if not self.force and self._throttled(key):
                print(f"  weather {city}: throttled, skipped")
                continue
            lat, lon = CITY_COORDS[city]
            gen = (self._archive(city, lat, lon) if self.backfill_from
                   else self._forecast(city, lat, lon))
            n = self.writer.copy(
                "staging.weather",
                ["city", "date", "temperature_max_c", "precipitation_mm", "_batch_id"],
                gen)
            self._touch(key)
            total += n
            print(f"  weather {city}: {n:,} rows")
        return total


class FxApiExtractor(ApiExtractor):
    name = "fx"
    min_interval_min = FX_MIN_INTERVAL_MIN
    KEY = "api:fx:USD_IDR"

    def __init__(self, writer, logger, backfill_from=None, force=False):
        super().__init__(writer, logger)
        self.backfill_from = backfill_from
        self.force = force

    def _latest(self):
        payload = self._get_json(f"{FX_API_URL}/latest",
                                 {"from": "USD", "to": "IDR"})
        rate = (payload.get("rates") or {}).get("IDR")
        if rate is not None:
            yield (payload["date"], "USD", "IDR", rate, self.run_id)

    def _range(self):
        limit = date.today()
        start = self.backfill_from
        while start <= limit:
            stop = min(date(start.year, 12, 31), limit)
            payload = self._get_json(
                f"{FX_API_URL}/{start.isoformat()}..{stop.isoformat()}",
                {"from": "USD", "to": "IDR"})
            for d, rates in sorted((payload.get("rates") or {}).items()):
                rate = rates.get("IDR")
                if rate is not None:
                    yield (d, "USD", "IDR", rate, self.run_id)
            start = date(stop.year + 1, 1, 1)
            time.sleep(0.4)

    def extract(self) -> int:
        if not self.force and self._throttled(self.KEY):
            print("  fx: throttled, skipped")
            return 0
        gen = self._range() if self.backfill_from else self._latest()
        n = self.writer.copy(
            "staging.fx_rate",
            ["rate_date", "base_currency", "quote_currency", "rate", "_batch_id"], gen)
        self._touch(self.KEY)
        print(f"  fx USD->IDR: {n:,} rows")
        return n