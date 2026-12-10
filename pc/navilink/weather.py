"""
NaviLink PC - The weather on the clock screen, from Open-Meteo (Weather), and its demo.
"""

import threading
import time

from .common import SETTINGS_NAME, http_json


# ---- weather -------------------------------------------------------------------

# icons of the Navigon: 0 sun, 1 moon, 2 sun and cloud, 3 moon and cloud, 4 cloud, 5 fog, 6 rain, 7 snow, 8 storm
WMO = {
    0: (0, 'Clear'), 1: (2, 'Mainly clear'), 2: (2, 'Partly cloudy'), 3: (4, 'Overcast'),
    45: (5, 'Fog'), 48: (5, 'Freezing fog'),
    51: (6, 'Light drizzle'), 53: (6, 'Drizzle'), 55: (6, 'Heavy drizzle'), 56: (6, 'Freezing drizzle'),
    57: (6, 'Freezing drizzle'), 61: (6, 'Light rain'), 63: (6, 'Rain'), 65: (6, 'Heavy rain'),
    66: (6, 'Freezing rain'), 67: (6, 'Freezing rain'), 71: (7, 'Light snow'), 73: (7, 'Snow'),
    75: (7, 'Heavy snow'), 77: (7, 'Snow grains'), 80: (6, 'Showers'), 81: (6, 'Showers'),
    82: (6, 'Heavy showers'), 85: (7, 'Snow showers'), 86: (7, 'Snow showers'),
    95: (8, 'Thunderstorm'), 96: (8, 'Thunderstorm, hail'), 99: (8, 'Thunderstorm, hail'),
}


def weather_icon(code, day=True):
    icon, text = WMO.get(int(code), (4, 'Cloudy'))
    if not day and icon in (0, 2):
        icon += 1               # the moon instead of the sun
    return icon, text


class Weather(threading.Thread):
    """the weather now and for the next three days, every 15 minutes"""

    EVERY = 15 * 60.0
    RETRY = 120.0

    def __init__(self, out, city='', units='C', fetch=None):
        threading.Thread.__init__(self)
        self.daemon = True
        self.out = out
        self.city = (city or '').strip()
        self.units = 'F' if (units or '').strip().upper().startswith('F') else 'C'
        self.fetch = fetch or http_json
        self.changed = threading.Event()
        self.stop_flag = False
        self.place = None           # (latitude, longitude, name)
        self.state = None           # replaced as a whole: (icons and numbers, text, place)
        self.failures = 0

    def stop(self):
        self.stop_flag = True
        self.changed.set()

    def locate(self):
        from urllib.parse import quote
        if self.city:
            data = self.fetch('https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&format=json&name='
                              + quote(self.city))
            found = (data or {}).get('results') or []
            if not found:
                raise ValueError('the town "%s" was not found' % self.city)
            r = found[0]
            return float(r['latitude']), float(r['longitude']), r.get('name') or self.city
        data = self.fetch('http://ip-api.com/json/?fields=status,city,lat,lon')
        if data.get('status') != 'success':
            raise ValueError('the place of this PC is not known')
        return float(data['lat']), float(data['lon']), data.get('city') or ''

    def once(self):
        if self.place is None:
            self.place = self.locate()
            self.out.event('Weather: for %s (%.2f, %.2f)%s.' % (
                self.place[2] or 'this place', self.place[0], self.place[1],
                '' if self.city else '; to choose the town, set weather_city in ' + SETTINGS_NAME))
        lat, lon, name = self.place
        url = ('https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f'
               '&current=temperature_2m,weather_code,is_day'
               '&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=4' % (lat, lon))
        if self.units == 'F':
            url += '&temperature_unit=fahrenheit'
        data = self.fetch(url)
        cur, daily = data['current'], data['daily']
        icon, text = weather_icon(cur['weather_code'], bool(cur.get('is_day', 1)))

        def num(v):
            return '-' if v is None else str(int(round(float(v))))
        parts = [str(icon), num(cur.get('temperature_2m')), num(daily['temperature_2m_max'][0]),
                 num(daily['temperature_2m_min'][0])]
        for i in range(1, 4):
            if i < len(daily['weather_code']) and daily['weather_code'][i] is not None:
                parts += [str(weather_icon(daily['weather_code'][i])[0]), num(daily['temperature_2m_max'][i]),
                          num(daily['temperature_2m_min'][i])]
        self.state = ('W ' + ' '.join(parts), text, name)
        self.changed.set()

    def run(self):
        while not self.stop_flag:
            try:
                self.once()
                self.failures = 0
                wait = self.EVERY
            except Exception as e:
                self.failures += 1
                if self.failures <= 2 or self.failures % 20 == 0:
                    self.out.event('Weather: not available (%s); trying again later.' % (str(e)[:100] or repr(e)))
                wait = self.RETRY
            end = time.time() + wait
            while not self.stop_flag and time.time() < end:
                time.sleep(1.0)


class DemoWeather(object):
    """made-up weather (--demo)"""

    def __init__(self):
        self.changed = None
        self.state = ('W 2 9 12 3 6 11 4 0 14 2 7 8 -1', 'Partly cloudy', 'Demo town')

    def start(self):
        pass

    def stop(self):
        pass
