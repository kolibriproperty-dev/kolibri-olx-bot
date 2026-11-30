"""
KOLIBRI - бот нових оголошень OLX у Telegram.

Кожен запуск:
  1. бере найновіші оголошення з OLX за пошуками з SEARCHES (лише приватні особи);
  2. відкидає ті, що вже надсилав (список у seen.json);
  3. нові надсилає в Telegram з фото, ціною, площею і посиланням.

Перший запуск нічого не надсилає, крім повідомлення «Бот запущено»:
він лише запам'ятовує вже наявні оголошення, щоб не засипати чат старими.

Потрібні змінні середовища:
  TELEGRAM_BOT_TOKEN - токен бота від @BotFather
  TELEGRAM_CHAT_ID   - ваш chat id (кілька - через кому)

Лише стандартна бібліотека Python 3.9+, нічого встановлювати не треба.
"""

import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# НАЛАШТУВАННЯ
# ---------------------------------------------------------------------------

CITY_ID = 132  # Івано-Франківськ

SEARCHES = [
    {
        "name": "Оренда квартир",
        "emoji": "🏠",
        "category_id": 1760,  # Довгострокова оренда квартир
    },
    {
        "name": "Комерційна нерухомість",
        "emoji": "🏢",
        "category_id": 1614,  # Оренда комерційної нерухомості (офіси, магазини, склади)
    },
]

OWNER_TYPE = "private"  # лише «Приватна особа»; "" - усі оголошення
PAGES_PER_SEARCH = 2  # по 50 оголошень на сторінку
MAX_AGE_DAYS = 7  # не надсилати оголошення, створені давніше
MAX_SEND_PER_RUN = 20  # захист від спаму, якщо щось піде не так
SEEN_FILE = Path(__file__).with_name("seen.json")
SEEN_KEEP = 3000  # скільки id пам'ятати

OLX_API = "https://www.olx.ua/api/v1/offers/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "uk",
}

# ---------------------------------------------------------------------------
# OLX
# ---------------------------------------------------------------------------


def http_get_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_offers(search):
    """Повертає список оголошень для одного пошуку (найновіші першими)."""
    offers = []
    for page in range(PAGES_PER_SEARCH):
        params = {
            "offset": page * 50,
            "limit": 50,
            "category_id": search["category_id"],
            "city_id": CITY_ID,
            "sort_by": "created_at:desc",
        }
        if OWNER_TYPE:
            params["owner_type"] = OWNER_TYPE
        url = OLX_API + "?" + urllib.parse.urlencode(params)
        data = http_get_json(url)
        batch = data.get("data") or []
        offers.extend(batch)
        if len(batch) < 50:
            break
        time.sleep(1.5)
    return offers


def param(offer, key):
    for p in offer.get("params") or []:
        if p.get("key") == key:
            return p.get("value") or {}
    return {}


def parse_time(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def photo_url(offer):
    photos = offer.get("photos") or []
    if not photos:
        return None
    link = photos[0].get("link") or ""
    return link.replace("{width}", "1000").replace("{height}", "750") or None


def format_offer(offer, search):
    """Текст повідомлення в Telegram (HTML)."""
    e = html.escape
    lines = [f"{search['emoji']} <b>{e(offer.get('title', '').strip())}</b>", ""]

    price = param(offer, "price")
    if price.get("label"):
        price_line = f"💰 {e(price['label'])}"
        if price.get("currency") and price.get("currency") != "UAH" and price.get("value"):
            price_line += f" ({price['value']} {e(price['currency'])})"
        if price.get("negotiable"):
            price_line += ", торг"
        lines.append(price_line)

    details = []
    rooms = param(offer, "number_of_rooms_string").get("label")
    if rooms:
        details.append(rooms)
    area = param(offer, "total_area").get("label")
    if area:
        details.append(area)
    floor = param(offer, "floor").get("label")
    floors = param(offer, "total_floors").get("label")
    if floor:
        details.append(f"поверх {floor}" + (f"/{floors}" if floors else ""))
    if details:
        lines.append("📐 " + e(", ".join(details)))

    if param(offer, "commission").get("key") == "1":
        lines.append("✅ Без комісії")

    loc = offer.get("location") or {}
    place = ", ".join(
        x for x in [(loc.get("city") or {}).get("name"), (loc.get("district") or {}).get("name")] if x
    )
    if place:
        lines.append(f"📍 {e(place)}")

    contact = (offer.get("contact") or {}).get("name") or (offer.get("user") or {}).get("name")
    if contact:
        lines.append(f"👤 {e(contact)}")

    created = parse_time(offer.get("created_time"))
    if created:
        try:
            from zoneinfo import ZoneInfo

            created = created.astimezone(ZoneInfo("Europe/Kyiv"))
        except Exception:
            pass
        lines.append(f"🕒 Створено {created.strftime('%d.%m.%Y %H:%M')}")

    lines.append("")
    lines.append(f"<a href=\"{e(offer.get('url', ''))}\">Відкрити на OLX</a>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


def telegram(method, payload):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat_ids():
    raw = os.environ.get("TELEGRAM_CHAT_ID", "")
    return [c.strip() for c in raw.split(",") if c.strip()]


def send_text(text):
    for chat in chat_ids():
        telegram(
            "sendMessage",
            {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
        )


def send_offer(offer, search):
    text = format_offer(offer, search)
    photo = photo_url(offer)
    for chat in chat_ids():
        sent = False
        if photo and len(text) <= 1024:
            try:
                telegram(
                    "sendPhoto",
                    {"chat_id": chat, "photo": photo, "caption": text, "parse_mode": "HTML"},
                )
                sent = True
            except urllib.error.HTTPError as err:
                print(f"  фото не надіслалось ({err.code}), надсилаю текстом")
        if not sent:
            telegram(
                "sendMessage",
                {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "false"},
            )


# ---------------------------------------------------------------------------
# Пам'ять про надіслані оголошення
# ---------------------------------------------------------------------------


def load_seen():
    if not SEEN_FILE.exists():
        return None  # перший запуск
    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        return [str(x) for x in data.get("ids", [])]
    except (OSError, ValueError):
        return []


def save_seen(ids):
    ids = ids[-SEEN_KEEP:]
    SEEN_FILE.write_text(
        json.dumps({"updated": datetime.now(timezone.utc).isoformat(), "ids": ids}, indent=0),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Головний цикл
# ---------------------------------------------------------------------------


def run():
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not chat_ids():
        sys.exit("Не задано TELEGRAM_BOT_TOKEN або TELEGRAM_CHAT_ID")

    seen = load_seen()
    first_run = seen is None
    seen = seen or []
    seen_set = set(seen)
    now = datetime.now(timezone.utc)
    min_created = now - timedelta(days=MAX_AGE_DAYS)

    new_items = []
    total = 0
    errors = []
    for search in SEARCHES:
        try:
            offers = fetch_offers(search)
        except Exception as err:  # мережа, блокування, зміна API
            errors.append(f"{search['name']}: {err}")
            print(f"[{search['name']}] помилка: {err}")
            continue
        total += len(offers)
        print(f"[{search['name']}] отримано {len(offers)} оголошень")
        for offer in offers:
            oid = str(offer.get("id"))
            if oid in seen_set:
                continue
            seen_set.add(oid)
            created = parse_time(offer.get("created_time"))
            if first_run or (created and created < min_created) or offer.get("business"):
                seen.append(oid)  # запам'ятати без надсилання
                continue
            new_items.append((created or now, offer, search))

    if errors and total == 0:
        # Нічого не отримали - не чіпаємо seen.json і повідомляємо помилку в лог.
        sys.exit("OLX не відповів: " + "; ".join(errors))

    if first_run:
        save_seen(seen)
        send_text(
            "🐦 <b>KOLIBRI OLX-бот запущено</b>\n"
            f"Запам'ятав {len(seen)} наявних оголошень. "
            "Далі надсилатиму лише нові від власників."
        )
        print(f"Перший запуск: запам'ятав {len(seen)} оголошень")
        return

    new_items.sort(key=lambda x: x[0])  # старші спершу, найсвіжіше - останнім у чаті
    if len(new_items) > MAX_SEND_PER_RUN:
        print(f"Нових {len(new_items)}, надсилаю останні {MAX_SEND_PER_RUN}")
        for _, offer, _ in new_items[:-MAX_SEND_PER_RUN]:
            seen.append(str(offer.get("id")))
        new_items = new_items[-MAX_SEND_PER_RUN:]

    sent = 0
    for _, offer, search in new_items:
        try:
            send_offer(offer, search)
            seen.append(str(offer.get("id")))  # лише успішно надіслані
            sent += 1
            time.sleep(1.1)  # ліміт Telegram
        except Exception as err:
            print(f"Не вдалося надіслати {offer.get('id')}, спробую наступного разу: {err}")
    save_seen(seen)
    print(f"Готово: нових {len(new_items)}, надіслано {sent}")


if __name__ == "__main__":
    run()
