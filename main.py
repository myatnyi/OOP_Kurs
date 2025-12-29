from config import BOT_TOKEN, WEATHER_API_KEY
import telebot
from telebot import types
import requests
from datetime import datetime, timedelta
import re
import pycountry
from data import MANUAL

BASE_URL = "http://api.weatherapi.com/v1"


# ===================== UTILS =====================
def hpa_to_mmhg(hpa: float) -> int:
    return round(hpa * 0.75006)


def format_ru_date(date_str: str) -> str:
    return datetime.strptime(date_str, "%Y-%m-%d").strftime("%d-%m-%Y")


def format_ru_datetime(dt_str: str) -> str:
    return datetime.strptime(dt_str, "%Y-%m-%d %H:%M").strftime("%d-%m-%Y %H:%M")


def country_to_flag(country_name: str) -> str:

    name = (country_name or "").strip()
    code = MANUAL.get(name)

    if not code:
        try:
            code = pycountry.countries.lookup(name).alpha_2
        except Exception:
            return "🏳️"

    try:
        return ''.join(chr(127397 + ord(c)) for c in code.upper())
    except Exception:
        return "🏳️"

# =================================================


# ===================== API =====================
class WeatherAPI:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def _get(self, endpoint: str, params: dict):
        params["key"] = self.api_key
        r = requests.get(f"{BASE_URL}/{endpoint}", params=params, timeout=10)
        r.raise_for_status()
        return r.json()

    def search_city(self, q: str):
        return self._get("search.json", {"q": q})

    def current(self, q: str):
        return self._get("forecast.json", {"q": q, "days": 1, "lang": "ru", "alerts": "yes"})

    def forecast(self, q: str):
        return self._get("forecast.json", {"q": q, "days": 8, "lang": "ru"})

    def history(self, q: str):
        end = datetime.now().date()
        start = end - timedelta(days=7)
        return self._get("history.json", {
            "q": q,
            "dt": start.strftime("%Y-%m-%d"),
            "end_dt": end.strftime("%Y-%m-%d"),
            "lang": "ru"
        })
# =================================================


# ===================== FORMATTER =====================
class WeatherFormatter:
    @staticmethod
    def current(data: dict) -> str:
        c = data["current"]
        l = data["location"]

        text = (
            f"📍 {l['name']}, {l.get('region','')}, {l['country']}\n"
            f"⏰ Местное время: {format_ru_datetime(l['localtime'])}\n\n"
            f"🌤 {c['condition']['text']}\n"
            f"🌡 {c['temp_c']}°C (ощущается {c['feelslike_c']}°C)\n"
            f"🧭 Давление: {hpa_to_mmhg(c['pressure_mb'])} мм рт. ст.\n"
            f"💨 Ветер: {c['wind_kph']} км/ч\n"
            f"💧 Влажность: {c['humidity']}%\n"
            f"☔ Осадки: {c['precip_mm']} мм"
        )

        alerts = data.get("alerts", {}).get("alert", [])
        if alerts:
            text += f"\n\n🚨 {alerts[0].get('headline','')}"

        return text

    @staticmethod
    def forecast(data: dict) -> str:
        l = data["location"]
        out = f"📍 {l['name']}, {l.get('region','')}, {l['country']}\n\n"
        out += "📅 Прогноз на 7 дней:\n\n"
        for d in data["forecast"]["forecastday"][1:]:
            day = d["day"]
            out += (
                f"📆 {format_ru_date(d['date'])}\n"
                f"🌤 {day['condition']['text']}\n"
                f"🌡 {day['mintemp_c']} — {day['maxtemp_c']}°C\n"
                f"☔ Вероятность дождя: {day.get('daily_chance_of_rain',0)}%\n"
                f"❄️ Вероятность снега: {day.get('daily_chance_of_snow',0)}%\n\n"
            )
        return out

    @staticmethod
    def history(data: dict) -> str:
        l = data["location"]
        out = f"📍 {l['name']}, {l.get('region','')}, {l['country']}\n\n"
        out += "📜 История погоды (7 дней):\n\n"
        for d in data["forecast"]["forecastday"][:7]:
            day = d["day"]
            out += (
                f"📆 {format_ru_date(d['date'])}\n"
                f"🌤 {day['condition']['text']}\n"
                f"🌡 {day['mintemp_c']} — {day['maxtemp_c']}°C\n"
                f"☔ Осадки: {day.get('totalprecip_mm',0)} мм\n\n"
            )
        return out
# =================================================


# ===================== VALIDATOR =====================
class CityValidator:
    _pattern = re.compile(r"^[A-Za-zА-Яа-яЁё\s\-\.'’]{2,}$")

    @classmethod
    def valid(cls, city: str) -> bool:
        city = (city or "").strip()
        return city and not any(ch.isdigit() for ch in city) and bool(cls._pattern.fullmatch(city))
# =================================================


# ===================== BOT =====================
class WeatherBot:

    def __init__(self, token: str, api: WeatherAPI):
        self.bot = telebot.TeleBot(token)
        self.api = api
        self.state = {}
        self._handlers()

    # ---------- Keyboards ----------
    def reply_kb(self):
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
        kb.row("🏠 /start", "⚙️ Настройки")
        kb.row("🌤 Погода", "📅 Прогноз")
        kb.row("📜 История")
        return kb

    def main_inline_kb(self):
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🌤 Текущая погода", callback_data="act:current"),
            types.InlineKeyboardButton("📅 Прогноз", callback_data="act:forecast"),
            types.InlineKeyboardButton("📜 История", callback_data="act:history"),
            types.InlineKeyboardButton("⚙️ Настройки", callback_data="nav:settings"),
        )
        return kb

    def back_to_main_kb(self):
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⬅ Назад", callback_data="nav:main"))
        return kb

    def settings_inline_kb(self):
        kb = types.InlineKeyboardMarkup()
        kb.add(
            types.InlineKeyboardButton("🏙 Сменить город", callback_data="set:city"),
            types.InlineKeyboardButton("⬅ Назад", callback_data="nav:main"),
        )
        return kb

    def back_to_settings_kb(self):
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⬅ Назад", callback_data="nav:settings"))
        return kb

    # ---------- Text ----------
    def _main_text(self, chat_id: int) -> str:
        st = self.state.get(chat_id, {})
        if st.get("city_name") and st.get("country"):
            flag = country_to_flag(st["country"])
            city_line = f"📍 Текущий город: {flag} {st['city_name']}\n\n"
        else:
            city_line = "📍 Текущий город: не выбран\n\n"

        return (
            "👋 Привет!\n"
            "Я погодный бот 🌦🤖\n"
            "Показываю текущую погоду, прогноз и историю 💯\n\n"
            f"{city_line}"
            "🫵 Выберите действие: "
        )

    def _settings_text(self, chat_id: int) -> str:
        st = self.state.get(chat_id, {})
        if st.get("city_name") and st.get("country"):
            flag = country_to_flag(st["country"])
            city_line = f"Текущий город: {flag} {st['city_name']}\n"
        else:
            city_line = "Текущий город: не выбран\n"


        return (
            "⚙️ Настройки\n\n"
            f"{city_line}"
            "✍️ Выберите, что изменить:"
        )

    # ---------- Core helpers ----------
    def _ensure(self, cid):
        self.state.setdefault(cid, {})

    def _edit_or_send(self, cid, text, kb=None, replace=True):
        self._ensure(cid)
        msg_id = self.state[cid].get("msg_id")

        if replace and msg_id:
            try:
                self.bot.edit_message_text(text, cid, msg_id, reply_markup=kb)
                return
            except Exception:
                pass

        sent = self.bot.send_message(cid, text, reply_markup=kb)
        self.state[cid]["msg_id"] = sent.message_id

    # ---------- Screens ----------
    def show_main(self, cid):
        self._edit_or_send(cid, self._main_text(cid), self.main_inline_kb())

    def show_settings(self, cid):
        self._edit_or_send(cid, self._settings_text(cid), self.settings_inline_kb())

    # ---------- Handlers ----------
    def _handlers(self):
        @self.bot.message_handler(commands=["start"])
        def start(m):
            self.show_main(m.chat.id)

        @self.bot.message_handler(func=lambda m: m.text in ("🏠 /start", "⚙️ Настройки", "🌤 Погода", "📅 Прогноз", "📜 История"))
        def reply_menu(m):
            if m.text == "🏠 /start":
                self.show_main(m.chat.id)
            elif m.text == "⚙️ Настройки":
                self.show_settings(m.chat.id)
            else:
                mapping = {
                    "🌤 Погода": "current",
                    "📅 Прогноз": "forecast",
                    "📜 История": "history"
                }
                self._handle_action(m.chat.id, mapping[m.text], replace=False)

        @self.bot.callback_query_handler(func=lambda c: True)
        def callbacks(call):
            cid = call.message.chat.id
            data = call.data

            if data == "nav:main":
                self.show_main(cid)
            elif data == "nav:settings":
                self.show_settings(cid)
            elif data == "set:city":
                self.state[cid]["await_city"] = True
                self._edit_or_send(cid, "🏙 Введите название города:", self.back_to_settings_kb())
            elif data.startswith("act:"):
                self._handle_action(cid, data.split(":")[1], replace=True)
            elif data.startswith("pick:"):
                idx = int(data.split(":")[1])
                r = self.state[cid]["city_variants"][idx]
                self._set_city(cid, r)
                self.show_main(cid)

            self.bot.answer_callback_query(call.id)

        @self.bot.message_handler(func=lambda m: True)
        def city_input(m):
            cid = m.chat.id
            if not self.state.get(cid, {}).get("await_city"):
                return

            self.bot.delete_message(cid, m.message_id)

            if not CityValidator.valid(m.text):
                self._edit_or_send(cid, "❌ Некорректное название города", self.back_to_settings_kb())
                return

            results = self.api.search_city(m.text)
            self.state[cid]["city_variants"] = results[:8]

            kb = types.InlineKeyboardMarkup()
            for i, r in enumerate(results[:8]):
                kb.add(types.InlineKeyboardButton(
                    f"{country_to_flag(r['country'])} {r['name']}, {r['country']}",
                    callback_data=f"pick:{i}"
                ))
            kb.add(types.InlineKeyboardButton("⬅ Назад", callback_data="nav:settings"))

            self._edit_or_send(cid, "🔎 Выберите город:", kb)

    def _set_city(self, cid, r):
        self.state[cid]["city"] = f"{r['lat']},{r['lon']}"
        self.state[cid]["city_name"] = r["name"]
        self.state[cid]["country"] = r["country"]
        self.state[cid].pop("await_city", None)
        self.state[cid].pop("city_variants", None)

    def _handle_action(self, cid, action, replace=True):
        if "city" not in self.state.get(cid, {}):
            self._edit_or_send(cid, "❗ Сначала выберите город", self.main_inline_kb(), replace)
            return

        q = self.state[cid]["city"]
        try:
            if action == "current":
                text = WeatherFormatter.current(self.api.current(q))
            elif action == "forecast":
                text = WeatherFormatter.forecast(self.api.forecast(q))
            else:
                text = WeatherFormatter.history(self.api.history(q))
        except Exception:
            text = "⚠️ Ошибка получения данных"

        self._edit_or_send(cid, text, self.back_to_main_kb(), replace)

    def run(self):
        self.bot.infinity_polling()


if __name__ == "__main__":
    WeatherBot(BOT_TOKEN, WeatherAPI(WEATHER_API_KEY)).run()
