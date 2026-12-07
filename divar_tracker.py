#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
divar_tracker.py — استخراج و پایش زندهٔ قیمت آگهی‌های دیوار
=================================================================
بدون هیچ وابستگی خارجی (فقط کتابخانهٔ استاندارد پایتون).

  python divar_tracker.py            # حالت پیش‌فرض: حلقهٔ بی‌پایان + گزارش زنده
  python divar_tracker.py --once     # فقط یک بار
  python divar_tracker.py --serve    # حلقه + وب‌سرور محلی (به‌روزرسانی بدون رفرش)
  python divar_tracker.py --selftest # اعتبارسنجی کانفیگ و تست اتصال

نکتهٔ فنی مهم: صفحه‌بندی دیوار cursor-based است. پارامتر page تنها بی‌اثر است؛
باید last_post_date پاسخ قبلی در درخواست بعدی فرستاده شود.
"""

import argparse
import json
import math
import os
import random
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone

import profit
import torob_ref as torob

# ----------------------------------------------------------------------------
# تنظیمات پایه
# ----------------------------------------------------------------------------
API_SEARCH = "https://api.divar.ir/v8/postlist/w/search"
API_CITIES = "https://api.divar.ir/v8/places/cities"
POST_BASE = "https://divar.ir/v/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
PAGE_TYPE = "type.googleapis.com/post_list.PaginationData"

HERE = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------------------
# ارقام و پول
# ----------------------------------------------------------------------------
FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
FA_THOUSAND = "\u066c"  # ٬ جداکنندهٔ هزارگان فارسی

_NORM_MAP = {ord(c): str(i) for i, c in enumerate(FA_DIGITS)}
_NORM_MAP.update({ord(c): str(i) for i, c in enumerate(AR_DIGITS)})
_NORM_MAP[0x066B] = "."   # ٫ ممیز عربی
_NORM_MAP[0x066C] = ""    # ٬ جداکنندهٔ هزارگان
_NORM_MAP[0x060C] = ""    # ، ویرگول عربی
_NORM_MAP[0x200C] = ""    # نیم‌فاصله


def normalize_digits(s):
    """ارقام فارسی/عربی -> ASCII و حذف جداکننده‌ها."""
    if s is None:
        return ""
    return str(s).translate(_NORM_MAP)


def to_fa_digits(s):
    return re.sub(r"[0-9]", lambda m: FA_DIGITS[int(m.group())], str(s))


def parse_price(text):
    """
    متن قیمت دیوار -> عدد صحیح تومان. اگر قابل تبدیل نباشد None.
      '۹۵۰,۰۰۰,۰۰۰ تومان'        -> 950000000
      '۲ میلیارد و ۳۰۰ میلیون'    -> 2300000000
      'توافقی'                    -> None
      'رایگان'                    -> 0
    """
    if not text:
        return None
    t = normalize_digits(text).replace(",", "").strip()
    if not t:
        return None
    low = t.replace(" ", "")
    if any(k in low for k in ("توافقی", "مذاکره", "مقطوعنیست", "نامشخص", "تماس")):
        return None
    if "رایگان" in low or "مجانی" in low:
        return 0
    total = 0.0
    found = False
    m = re.search(r"([\d.]+)\s*میلیارد", t)
    if m:
        try:
            total += float(m.group(1)) * 1_000_000_000
            found = True
        except ValueError:
            pass
    m = re.search(r"([\d.]+)\s*میلیون", t)
    if m:
        try:
            total += float(m.group(1)) * 1_000_000
            found = True
        except ValueError:
            pass
    if found:
        return int(round(total))
    m = re.search(r"([\d.]+)\s*(?:هزار|تومان|ریال)?", t)
    if m and m.group(1):
        try:
            return int(round(float(m.group(1))))
        except ValueError:
            return None
    return None


def money_text(n):
    if n is None:
        return "—"
    return to_fa_digits(f"{n:,}").replace(",", FA_THOUSAND) + " تومان"


def money_short(n):
    if n is None:
        return "—"
    if n >= 1_000_000_000:
        v = n / 1_000_000_000
        s = f"{v:.2f}".rstrip("0").rstrip(".")
        return to_fa_digits(s) + " میلیارد"
    if n >= 1_000_000:
        v = n / 1_000_000
        s = f"{v:.1f}".rstrip("0").rstrip(".")
        return to_fa_digits(s) + " میلیون"
    if n >= 1_000:
        return to_fa_digits(f"{int(n/1000):,}".replace(",", FA_THOUSAND)) + " هزار"
    return to_fa_digits(f"{n:,}".replace(",", FA_THOUSAND))


# ----------------------------------------------------------------------------
# تاریخ شمسی (بدون وابستگی)
# ----------------------------------------------------------------------------
J_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
            "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
J_WEEKDAYS = ["شنبه", "یک‌شنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه"]


def g2j(gy, gm, gd):
    """میلادی -> شمسی (الگوریتم بورکوفسکی)."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100)
            + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1])
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_str(dt, with_time=True, with_weekday=False):
    jy, jm, jd = g2j(dt.year, dt.month, dt.day)
    out = f"{to_fa_digits(jd)} {J_MONTHS[jm-1]} {to_fa_digits(jy)}"
    if with_weekday:
        out = J_WEEKDAYS[(dt.weekday() + 2) % 7] + " " + out
    if with_time:
        out += f" – {to_fa_digits(dt.strftime('%H:%M'))}"
    return out


def relative_time(dt, now=None):
    now = now or datetime.now().astimezone()
    secs = (now - dt).total_seconds()
    if secs < 0:
        secs = 0
    if secs < 60:
        return "همین حالا"
    if secs < 3600:
        return f"{to_fa_digits(int(secs // 60))} دقیقه پیش"
    if secs < 86400:
        return f"{to_fa_digits(int(secs // 3600))} ساعت پیش"
    return f"{to_fa_digits(int(secs // 86400))} روز پیش"


def iso(dt):
    return dt.isoformat(timespec="seconds")


def parse_iso(s):
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------
class Fetcher:
    def __init__(self, use_system_proxy=False, timeout=30, retries=3, verbose=True):
        handlers = [] if use_system_proxy else [urllib.request.ProxyHandler({})]
        self.opener = urllib.request.build_opener(*handlers)
        self.timeout = timeout
        self.retries = retries
        self.verbose = verbose
        self.requests = 0
        self.errors = 0

    def _log(self, *a):
        if self.verbose:
            print(*a, flush=True)

    def _call(self, url, body=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
        req.add_header("User-Agent", UA)
        req.add_header("Accept", "application/json, text/plain, */*")
        req.add_header("Accept-Language", "fa-IR,fa;q=0.9,en;q=0.8")
        if data:
            req.add_header("Content-Type", "application/json")
            req.add_header("Origin", "https://divar.ir")
            req.add_header("Referer", "https://divar.ir/")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        last = None
        for attempt in range(1, self.retries + 1):
            try:
                self.requests += 1
                with self.opener.open(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    wait = (2 ** attempt) + random.uniform(0, 1.5)
                    self._log(f"   ! {last} — تلاش دوباره در {wait:.1f} ثانیه")
                    time.sleep(wait)
                    continue
                try:
                    last += " | " + e.read().decode("utf-8", "replace")[:200]
                except Exception:
                    pass
                break
            except Exception as e:
                last = repr(e)
                if attempt < self.retries:
                    time.sleep((2 ** attempt) + random.uniform(0, 1.0))
                    continue
                break
        self.errors += 1
        raise RuntimeError(f"درخواست ناموفق: {last}")

    def search(self, city_ids, form_data, page=1, last_post_date=None):
        pd = {"@type": PAGE_TYPE, "page": page, "layer_page": page}
        if last_post_date:
            pd["last_post_date"] = last_post_date
        return self._call(API_SEARCH, {
            "city_ids": list(city_ids),
            "search_data": {"form_data": {"data": form_data}},
            "pagination_data": pd,
        })

    def cities(self):
        return self._call(API_CITIES)

    def get_json(self, url):
        return self._call(url)


# ----------------------------------------------------------------------------
# نگاشت شهر و ساخت کوئری
# ----------------------------------------------------------------------------
_CITY_CACHE = {"slug2id": {}, "name2id": {}, "id2name": {}, "top": [], "loaded": False}
CITY_CACHE_FILE = os.path.join(HERE, "data", "cities.json")


def load_cities(fetcher, force=False):
    if _CITY_CACHE["loaded"] and not force:
        return _CITY_CACHE
    if not force and os.path.exists(CITY_CACHE_FILE):
        try:
            with open(CITY_CACHE_FILE, encoding="utf-8") as f:
                raw = json.load(f)
            _fill_city_cache(raw)
            return _CITY_CACHE
        except Exception:
            pass
    try:
        raw = fetcher.cities()
        os.makedirs(os.path.dirname(CITY_CACHE_FILE), exist_ok=True)
        with open(CITY_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False)
        _fill_city_cache(raw)
    except Exception as e:
        print(f"   ! دریافت فهرست شهرها ناموفق: {e}")
        _fill_city_cache({"cities": []})
    return _CITY_CACHE


def _fill_city_cache(raw):
    """cities: لیستی از دیکشنری‌ها — top_cities: لیستی از اسلاگ (رشته)."""
    _CITY_CACHE["slug2id"] = {}
    _CITY_CACHE["name2id"] = {}
    _CITY_CACHE["id2name"] = {}
    _CITY_CACHE["id2slug"] = {}
    _CITY_CACHE["top"] = []
    if not isinstance(raw, dict):
        _CITY_CACHE["loaded"] = True
        return
    for c in (raw.get("cities") or []):
        if not isinstance(c, dict) or c.get("id") is None:
            continue
        cid = str(c.get("id"))
        _CITY_CACHE["id2name"][cid] = c.get("name") or cid
        if c.get("slug"):
            _CITY_CACHE["id2slug"][cid] = c["slug"]
        for key in ("slug", "second_slug"):
            if c.get(key):
                _CITY_CACHE["slug2id"][c[key]] = cid
        if c.get("name"):
            _CITY_CACHE["name2id"][c["name"]] = cid
    for t in (raw.get("top_cities") or []):
        if isinstance(t, str):
            _CITY_CACHE["top"].append(t)
        elif isinstance(t, dict):
            if t.get("slug"):
                _CITY_CACHE["top"].append(t["slug"])
            if t.get("id") is not None:
                cid = str(t["id"])
                _CITY_CACHE["id2name"].setdefault(cid, t.get("name") or cid)
                if t.get("slug"):
                    _CITY_CACHE["slug2id"].setdefault(t["slug"], cid)
                if t.get("name"):
                    _CITY_CACHE["name2id"].setdefault(t["name"], cid)
    _CITY_CACHE["loaded"] = True


def city_options(fetcher=None, force=False):
    """فهرست شهرها برای منوی انتخاب — مرتب بر اساس نام فارسی."""
    c = load_cities(fetcher, force=force) if fetcher else _CITY_CACHE
    top_ids = {c["slug2id"].get(s) for s in (c.get("top") or [])}
    out = []
    for cid, name in (c.get("id2name") or {}).items():
        out.append({"id": cid, "name": name,
                    "slug": (c.get("id2slug") or {}).get(cid, ""),
                    "top": cid in top_ids})
    out.sort(key=lambda x: (not x["top"], x["name"]))
    return out


# ----------------------------------------------------------------------------
# کاتالوگ دسته‌بندی‌ها (برداشت‌شده از خود دیوار)
# ----------------------------------------------------------------------------
CATEGORIES_FILE = os.path.join(HERE, "data", "categories.json")
_CAT_CACHE = {"cats": {}, "loaded": False}


def load_categories():
    if _CAT_CACHE["loaded"]:
        return _CAT_CACHE["cats"]
    if os.path.exists(CATEGORIES_FILE):
        try:
            with open(CATEGORIES_FILE, encoding="utf-8") as f:
                raw = json.load(f)
            _CAT_CACHE["cats"] = raw.get("categories") or {}
        except Exception as e:
            print(f"   ! خواندن کاتالوگ دسته‌بندی ناموفق: {e}")
            _CAT_CACHE["cats"] = {}
    _CAT_CACHE["loaded"] = True
    return _CAT_CACHE["cats"]


def category_options():
    """لیست مسطح دسته‌بندی‌ها برای منوی انتخاب، به‌همراه مسیر کامل فارسی."""
    cats = load_categories()
    out = []
    for slug, v in cats.items():
        chain, cur, guard = [], v.get("parent"), 0
        while cur and cur in cats and guard < 8:
            chain.insert(0, cats[cur].get("name") or cur)
            cur = cats[cur].get("parent")
            guard += 1
        out.append({
            "slug": slug,
            "name": v.get("name") or slug,
            "parent": v.get("parent") or "",
            "parent_name": (cats.get(v.get("parent")) or {}).get("name", "") if v.get("parent") else "",
            "level": v.get("level", 0),
            "path": " › ".join(chain + [v.get("name") or slug]),
        })
    out.sort(key=lambda x: (x["path"], x["slug"]))
    return out


def leaf_categories(root=None):
    """
    برگ‌های درخت دسته‌بندی — همان دسته‌هایی که آگهی واقعی دارند.

    برای استخراج دسته‌بندی‌شده باید برگ‌ها را جست‌وجو کرد، نه والدها: جست‌وجوی یک
    والد همهٔ فرزندانش را هم برمی‌گرداند و اگر هم والد و هم فرزند را بگیریم،
    آگهی‌ها دوباره‌شماری می‌شوند.
    """
    cats = load_categories()
    if not cats:
        return []
    children = {}
    for s, v in cats.items():
        p = v.get("parent")
        if p and p in cats:
            children.setdefault(p, []).append(s)

    if root:
        if root not in cats:
            return []
        scope, stack, guard = [], [root], 0
        while stack and guard < 5000:
            cur = stack.pop()
            if cur in scope:
                continue
            scope.append(cur)
            stack.extend(children.get(cur, []))
            guard += 1
    else:
        scope = list(cats.keys())

    leaves = [s for s in scope if not children.get(s)]
    return sorted(set(leaves)) or sorted(set(scope))


RANGE_HINTS = {"price", "size", "year", "mileage", "rooms", "credit", "weight",
               "area", "floor", "units", "capacity", "volume"}


def param_to_field(key, value):
    """تبدیل پارامتر URL دیوار به فیلد form_data در API."""
    k = key.strip().lower().replace("-", "_")
    if k in ("q", "query", "search"):
        return "query", {"str": {"value": value}}
    if k in ("has_photo", "photo"):
        return "has_photo", {"boolean": {"value": value.lower() in ("1", "true", "yes")}}
    if k in ("has_video", "video"):
        return "has_video", {"boolean": {"value": value.lower() in ("1", "true", "yes")}}
    if k in ("exchange", "has_exchange"):
        return "exchange", {"boolean": {"value": value.lower() in ("1", "true", "yes")}}
    v = normalize_digits(value).strip()
    if value.lower() in ("true", "false"):
        return k, {"boolean": {"value": value.lower() == "true"}}
    m = re.fullmatch(r"(\d+)\s*-\s*(\d*)", v) or re.fullmatch(r"-\s*(\d+)", v)
    if m:
        g = m.groups()
        if len(g) == 2:
            lo, hi = g[0], g[1]
        else:
            lo, hi = "", g[0]
        rng = {}
        if lo:
            rng["minimum"] = lo
        if hi:
            rng["maximum"] = hi
        if rng:
            return k, {"number_range": rng}
    if re.fullmatch(r"\d+", v) and k in RANGE_HINTS:
        return k, {"number_range": {"minimum": v}}
    return k, {"str": {"value": value}}


def parse_divar_url(url, cities):
    """URL جست‌وجوی دیوار -> (city_ids, form_data, warnings)"""
    warnings = []
    u = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    parts = [p for p in u.path.split("/") if p]
    city_slug, category, extra = None, None, []
    if parts and parts[0] == "s":
        parts = parts[1:]
    if parts:
        city_slug = parts[0]
        parts = parts[1:]
    if parts:
        category = parts[0]
        extra = parts[1:]
    if extra:
        warnings.append(f"بخش‌های اضافی مسیر نادیده گرفته شد: {'/'.join(extra)} "
                        f"(برای فیلتر دقیق‌تر از فیلد query یا filters استفاده کن)")

    city_ids = []
    if city_slug:
        cid = cities["slug2id"].get(city_slug) or cities["name2id"].get(city_slug)
        if cid:
            city_ids.append(cid)
        else:
            warnings.append(f"شهر «{city_slug}» در فهرست دیوار پیدا نشد؛ پیش‌فرض تهران استفاده شد.")
    if not city_ids:
        city_ids = [cities["slug2id"].get("tehran", "1")]

    form_data = {}
    if category and category not in ("s", ""):
        form_data["category"] = {"str": {"value": category}}
    for key, values in urllib.parse.parse_qs(u.query, keep_blank_values=False).items():
        if not values:
            continue
        fkey, fval = param_to_field(key, values[0])
        form_data[fkey] = fval
    return city_ids, form_data, warnings


def build_query(target, cities):
    """هدف کانفیگ -> (city_ids, form_data, label, warnings)"""
    warnings = []
    city_ids, form_data = [], {}
    if target.get("url"):
        city_ids, form_data, w = parse_divar_url(target["url"], cities)
        warnings += w

    city = target.get("city")
    if city:
        cid = cities["slug2id"].get(str(city)) or cities["name2id"].get(str(city)) or (
            str(city) if str(city).isdigit() else None)
        if cid:
            city_ids = [cid]
        else:
            warnings.append(f"شهر «{city}» پیدا نشد.")
    if target.get("city_ids"):
        city_ids = [str(x) for x in target["city_ids"]]
    if not city_ids:
        city_ids = [cities["slug2id"].get("tehran", "1")]

    if target.get("category"):
        form_data["category"] = {"str": {"value": target["category"]}}
    if target.get("query"):
        form_data["query"] = {"str": {"value": target["query"]}}
    pmin, pmax = target.get("price_min"), target.get("price_max")
    if pmin is not None or pmax is not None:
        rng = {}
        if pmin not in (None, ""):
            rng["minimum"] = str(int(pmin))
        if pmax not in (None, ""):
            rng["maximum"] = str(int(pmax))
        if rng:
            form_data["price"] = {"number_range": rng}
    for bkey in ("has_photo", "has_video", "exchange"):
        if target.get(bkey) is not None:
            form_data[bkey] = {"boolean": {"value": bool(target[bkey])}}
    for k, v in (target.get("filters") or {}).items():
        form_data[k] = v

    label = target.get("name") or "بدون نام"
    if not form_data.get("category"):
        warnings.append("دسته‌بندی تعیین نشده — همهٔ آگهی‌های شهر جست‌وجو می‌شود (کند و کم‌دقت).")
    return city_ids, form_data, label, warnings


# ----------------------------------------------------------------------------
# استخراج آگهی‌ها
# ----------------------------------------------------------------------------
def extract_ads(response, target_name):
    ads = []
    for w in response.get("list_widgets") or []:
        if w.get("widget_type") not in ("POST_ROW", "POST_FEED_SLOT"):
            continue
        d = w.get("data") or {}
        token = d.get("token")
        if not token:
            continue
        price_raw = d.get("middle_description_text") or d.get("top_description_text")
        web = ((d.get("action") or {}).get("payload") or {}).get("web_info") or {}
        ads.append({
            "token": token,
            "title": (d.get("title") or "").strip(),
            "price": parse_price(price_raw),
            "price_raw": (price_raw or "").strip(),
            "top_text": (d.get("top_description_text") or "").strip(),
            "bottom_text": (d.get("bottom_description_text") or "").strip(),
            "red_text": (d.get("red_text") or "").strip(),
            "city": (web.get("city_persian") or "").strip(),
            "district": (web.get("district_persian") or "").strip(),
            "image": d.get("image_url") or "",
            "url": POST_BASE + token,
            "target": target_name,
        })
    return ads


def fetch_listings(fetcher, city_ids, form_data, max_pages=3, delay=1.2, target_name=""):
    """با زنجیرهٔ cursor صفحه‌به‌صفحه جلو می‌رود."""
    collected, seen = [], set()
    cursor, page = None, 1
    pages_done = 0
    for _ in range(max(1, int(max_pages))):
        try:
            resp = fetcher.search(city_ids, form_data, page=page, last_post_date=cursor)
        except Exception as e:
            print(f"   ! صفحه {to_fa_digits(page)} ناموفق: {e}")
            break
        batch = extract_ads(resp, target_name)
        new = 0
        for a in batch:
            if a["token"] in seen:
                continue
            seen.add(a["token"])
            collected.append(a)
            new += 1
        pages_done += 1
        pg = (resp.get("pagination") or {}).get("data") or {}
        has_next = bool((resp.get("pagination") or {}).get("has_next_page"))
        cursor = pg.get("last_post_date")
        print(f"   · صفحه {to_fa_digits(pages_done)}: {to_fa_digits(len(batch))} آگهی "
              f"({to_fa_digits(new)} تازه)")
        if not has_next or not cursor or new == 0:
            break
        page += 1
        time.sleep(delay + random.uniform(0, 0.4))
    return collected, pages_done


# ----------------------------------------------------------------------------
# برداشت درخت دسته‌بندی از خود دیوار
# ----------------------------------------------------------------------------
SEED_CATEGORIES = [
    "vehicles", "electronic-devices", "home-kitchen", "services", "personal", "jobs",
    "real-estate", "education", "clothing", "cars", "motorcycles", "buy-apartment",
    "car", "chair-bench", "entertainment", "mobile-phones", "personal-goods",
    "pets-animals", "rent-apartment", "social-services", "tools-materials-equipment",
    "tv-projector", "industrial-machinery", "food-industry", "administrative-services",
    "beauty", "sports-entertainment", "books-stationery",
]


def _linked_categories(resp):
    """از seo_details.linked_data: (slug, نام فارسی) هر آگهی -> دستهٔ همان آگهی."""
    out = []
    for item in (resp.get("seo_details") or {}).get("linked_data") or []:
        if not isinstance(item, dict):
            continue
        slug = item.get("category")
        name = ((item.get("web_info") or {}).get("category_slug_persian") or "").strip()
        if slug:
            out.append((slug, name))
    return out


def _post_breadcrumb(fetcher, token):
    """
    زنجیرهٔ والدها از صفحهٔ یک آگهی: [(slug, نام فارسی), ...]

    توجه: بخش BREADCRUMB می‌تواند چند ویجت داشته باشد که زنجیره‌های هم‌پوشان
    برمی‌گردانند. اگر همه را پشت‌سرهم بچسبانیم، اسلاگ‌ها تکرار می‌شوند و
    «والدِ خودش» ساخته می‌شود (mobile-phones -> mobile-phones). پس تکراری‌های
    پشت‌سرهم حذف می‌شوند.
    """
    try:
        d = fetcher.get_json(f"https://api.divar.ir/v8/posts-v2/web/{token}")
    except Exception:
        return []
    for sec in d.get("sections") or []:
        if sec.get("section_name") != "BREADCRUMB":
            continue
        chain = []
        for w in sec.get("widgets") or []:
            for it in ((w.get("data") or {}).get("parent_items") or []):
                sd = (((it.get("action") or {}).get("payload") or {}).get("search_data") or {})
                cat = ((((sd.get("form_data") or {}).get("data") or {})
                        .get("category") or {}).get("str") or {}).get("value")
                if not cat:
                    continue
                if chain and chain[-1][0] == cat:
                    continue          # تکراری پشت‌سرهم — ویجت هم‌پوشان
                chain.append((cat, (it.get("title") or "").strip()))
        return chain
    return []


def harvest_categories(fetcher, max_cats=400, delay=0.45, verbose=True):
    """
    درخت دسته‌بندی دیوار را با BFS کشف می‌کند.

    مکانیزم کشف: صفحهٔ هر دسته، آگهی‌هایی برمی‌گرداند که خودشان در زیردسته‌ها هستند؛
    و هر آگهی در seo_details.linked_data اسلاگ و نام فارسی دسته‌اش را می‌دهد.
    پس زیردسته‌ها از دل نتایج همان دسته بیرون می‌آیند. نام و والد از breadcrumb آگهی.
    """
    cats, failed = {}, set()
    queue = list(dict.fromkeys(SEED_CATEGORIES))
    log = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)

    log(f"برداشت دسته‌بندی‌ها — شروع با {to_fa_digits(len(queue))} اسلاگ")
    while queue and len(cats) < max_cats:
        slug = queue.pop(0)
        if slug in cats or slug in failed or slug == "ROOT":
            continue
        try:
            resp = fetcher.search(["1"], {"category": {"str": {"value": slug}}}, page=1)
        except Exception:
            failed.add(slug)
            continue

        toks = [w["data"]["token"] for w in resp.get("list_widgets") or []
                if w.get("widget_type") in ("POST_ROW", "POST_FEED_SLOT") and (w.get("data") or {}).get("token")]
        name, parent = "", ""
        if toks:
            chain = _post_breadcrumb(fetcher, toks[0])
            # همهٔ گره‌های زنجیره را ثبت کن، نه فقط والد مستقیم.
            # بعضی دسته‌ها (مثل «موبایل و تبلت») خودشان آگهی ندارند و فقط والدند؛
            # اگر ثبت نشوند، فرزندانشان در درخت «والد آویزان» می‌شوند.
            for i, (cs, cn) in enumerate(chain):
                if not re.fullmatch(r"[a-z0-9\-]+", cs or ""):
                    continue
                if cs not in cats:
                    cats[cs] = {"name": cn or cs, "parent": "", "level": 0}
                elif cn and cats[cs]["name"] == cs:
                    cats[cs]["name"] = cn
                if i > 0 and chain[i - 1][0] != cs:
                    cats[cs]["parent"] = chain[i - 1][0]
                if cs == slug:
                    name = cn or name
                    parent = chain[i - 1][0] if i > 0 else ""
            if not name and chain:
                parent = parent or chain[-1][0]
        if not name:
            name = next((n for s, n in _linked_categories(resp) if s == slug and n), "")

        if slug not in cats:
            cats[slug] = {"name": name or slug, "parent": parent, "level": 0}
        else:
            if name:
                cats[slug]["name"] = name
            if parent:
                cats[slug]["parent"] = parent
        log(f"  ✓ {slug:34} {(name or '?')[:30]:32} parent={cats[slug]['parent'] or '-'}")

        for cs, _cn in _linked_categories(resp):
            if cs and cs not in cats and cs not in failed and cs not in queue and cs != slug:
                queue.append(cs)
        time.sleep(delay)

    # سطح‌بندی. مهم: والد هرگز پاک نمی‌شود.
    # اگر دسته‌ای زودتر از والدش کشف شود، پاک‌کردن والد در گذر اول آن را برای همیشه
    # «ریشه» می‌کند و درخت بی‌سروته می‌شود. فقط سطح را حساب می‌کنیم.
    for v in cats.values():
        v["level"] = 0
    for _ in range(10):
        changed = False
        for s, v in cats.items():
            p = v.get("parent")
            if p and p in cats and p != s:
                lv = min(cats[p]["level"] + 1, 9)
                if v["level"] != lv:
                    v["level"] = lv
                    changed = True
        if not changed:
            break
    dangling = sorted({v["parent"] for v in cats.values()
                       if v.get("parent") and v["parent"] not in cats})
    if dangling:
        log(f"  ! {to_fa_digits(len(dangling))} والد آویزان: {dangling[:6]}")

    os.makedirs(os.path.dirname(CATEGORIES_FILE), exist_ok=True)
    with open(CATEGORIES_FILE, "w", encoding="utf-8") as f:
        json.dump({"harvested_at": iso(datetime.now().astimezone()),
                   "count": len(cats), "categories": cats},
                  f, ensure_ascii=False, indent=1)
    _CAT_CACHE["cats"] = cats
    _CAT_CACHE["loaded"] = True
    log(f"\n{to_fa_digits(len(cats))} دسته ذخیره شد در {CATEGORIES_FILE}")
    return cats


# ----------------------------------------------------------------------------
# جست‌وجوی آزاد (تب کاوش)
# ----------------------------------------------------------------------------
def build_form_data(category=None, query=None, price_min=None, price_max=None,
                    has_photo=None, extra=None):
    fd = {}
    if category:
        fd["category"] = {"str": {"value": category}}
    if query:
        fd["query"] = {"str": {"value": query}}
    rng = {}
    if price_min not in (None, "", 0):
        rng["minimum"] = str(int(price_min))
    if price_max not in (None, "", 0):
        rng["maximum"] = str(int(price_max))
    if rng:
        fd["price"] = {"number_range": rng}
    if has_photo:
        fd["has_photo"] = {"boolean": {"value": True}}
    for k, v in (extra or {}).items():
        fd[k] = v
    return fd


def explorer_search(fetcher, cities, city_id, category=None, query=None,
                    pages=2, price_min=None, price_max=None, has_photo=None,
                    delay=1.0, extra=None):
    """یک جست‌وجوی آزاد + آمار، برای تب کاوش."""
    form_data = build_form_data(category, query, price_min, price_max, has_photo, extra)
    city_ids = [str(city_id)] if city_id else [cities["slug2id"].get("tehran", "1")]
    ads, pages_done = fetch_listings(fetcher, city_ids, form_data,
                                     max_pages=pages, delay=delay, target_name="_explore")
    stats = compute_stats(ads)
    label = Engine._query_label(form_data, cities, city_ids)
    return {"ads": ads, "stats": stats, "pages": pages_done, "label": label,
            "form_data": form_data, "city_ids": city_ids}


# ----------------------------------------------------------------------------
# ذخیره‌سازی
# ----------------------------------------------------------------------------
SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS ads (
  target TEXT NOT NULL,
  token  TEXT NOT NULL,
  title TEXT, price INTEGER, price_raw TEXT,
  top_text TEXT, bottom_text TEXT, red_text TEXT,
  city TEXT, district TEXT, url TEXT, image TEXT,
  first_seen TEXT, last_seen TEXT, seen_count INTEGER DEFAULT 1,
  PRIMARY KEY (target, token)
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  target TEXT NOT NULL, ts TEXT NOT NULL,
  n INTEGER, n_priced INTEGER,
  pmin INTEGER, pmax INTEGER, pavg REAL, pmed REAL,
  pages INTEGER, ok INTEGER
);
CREATE INDEX IF NOT EXISTS idx_snap ON snapshots(target, ts);
CREATE TABLE IF NOT EXISTS price_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  target TEXT, token TEXT, ts TEXT,
  old_price INTEGER, new_price INTEGER, title TEXT
);
CREATE INDEX IF NOT EXISTS idx_evt ON price_events(target, ts);
"""


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def save(self, target, ads, stats, pages, ok=True):
        now = iso(datetime.now().astimezone())
        events = []
        with self.lock:
            cur = self.db.cursor()
            for a in ads:
                row = cur.execute(
                    "SELECT price FROM ads WHERE target=? AND token=?", (target, a["token"])
                ).fetchone()
                if row is None:
                    cur.execute(
                        """INSERT INTO ads (target,token,title,price,price_raw,top_text,
                           bottom_text,red_text,city,district,url,image,first_seen,last_seen,seen_count)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
                        (target, a["token"], a["title"], a["price"], a["price_raw"],
                         a["top_text"], a["bottom_text"], a["red_text"], a["city"],
                         a["district"], a["url"], a["image"], now, now))
                else:
                    old = row["price"]
                    if (old is not None and a["price"] is not None and old != a["price"]):
                        events.append({"token": a["token"], "title": a["title"],
                                       "old": old, "new": a["price"], "ts": now})
                        cur.execute(
                            "INSERT INTO price_events (target,token,ts,old_price,new_price,title)"
                            " VALUES (?,?,?,?,?,?)",
                            (target, a["token"], now, old, a["price"], a["title"]))
                    cur.execute(
                        """UPDATE ads SET title=?, price=?, price_raw=?, top_text=?,
                           bottom_text=?, red_text=?, city=?, district=?, url=?, image=?,
                           last_seen=?, seen_count=seen_count+1 WHERE target=? AND token=?""",
                        (a["title"], a["price"], a["price_raw"], a["top_text"], a["bottom_text"],
                         a["red_text"], a["city"], a["district"], a["url"], a["image"],
                         now, target, a["token"]))
            cur.execute(
                """INSERT INTO snapshots (target,ts,n,n_priced,pmin,pmax,pavg,pmed,pages,ok)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (target, now, stats["n"], stats["n_priced"], stats["min"], stats["max"],
                 stats["avg"], stats["median"], pages, 1 if ok else 0))
            self.db.commit()
        return events

    def first_seen_map(self, target):
        with self.lock:
            rows = self.db.execute(
                "SELECT token, first_seen, seen_count FROM ads WHERE target=?", (target,)
            ).fetchall()
        return {r["token"]: (r["first_seen"], r["seen_count"]) for r in rows}

    def history(self, target, limit=400):
        with self.lock:
            rows = self.db.execute(
                "SELECT ts,n,n_priced,pmin,pmax,pavg,pmed FROM snapshots "
                "WHERE target=? AND ok=1 ORDER BY id DESC LIMIT ?", (target, limit)
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def recent_events(self, target, limit=40):
        with self.lock:
            rows = self.db.execute(
                "SELECT ts,title,token,old_price,new_price FROM price_events "
                "WHERE target=? ORDER BY id DESC LIMIT ?", (target, limit)
            ).fetchall()
        return [dict(r) for r in rows]

    def latest_ads(self, target):
        """
        آخرین وضعیت آگهی‌های یک هدف از دیتابیس.

        برای تحلیل سود لازم است — آماره‌ها را می‌شود از snapshot خواند ولی
        تحلیل سود به *خود آگهی‌ها* با وضعیت و قیمتشان نیاز دارد.
        """
        with self.lock:
            rows = self.db.execute(
                """SELECT token,title,price,price_raw,top_text,bottom_text,red_text,
                          city,district,url,image,first_seen,last_seen,seen_count
                   FROM ads WHERE target=? AND price IS NOT NULL
                   ORDER BY price DESC""", (target,)
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self):
        with self.lock:
            try:
                self.db.close()
            except Exception:
                pass


# ----------------------------------------------------------------------------
# آمار — در ماژول مشترک pricestats است تا مرجع ترب هم از همان قاعده استفاده کند
# ----------------------------------------------------------------------------
from pricestats import compute_stats, quantile, valid_range  # noqa: E402,F401


# ----------------------------------------------------------------------------
# قالب گزارش HTML
# ----------------------------------------------------------------------------
CSS = """
:root{
  --bg:#0d1117; --panel:#161b22; --panel2:#1c2230; --line:#283040;
  --text:#e6edf3; --muted:#8b949e; --accent:#2f81f7; --accent2:#58a6ff;
  --green:#3fb950; --red:#f85149; --amber:#d29922; --purple:#a371f7;
  --radius:14px;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:var(--bg); color:var(--text);
  font-family:Vazirmatn,"Vazir","IRANSans","Segoe UI",Tahoma,sans-serif;
  font-size:14px; line-height:1.75; direction:rtl;
  -webkit-font-smoothing:antialiased;
}
.wrap{max-width:1360px;margin:0 auto;padding:22px 18px 60px}
.grid>*{min-width:0}

/* ---------- header ---------- */
.top{display:flex;flex-wrap:wrap;gap:14px;align-items:center;justify-content:space-between;
  background:linear-gradient(135deg,#161b22,#1b2333);border:1px solid var(--line);
  border-radius:var(--radius);padding:16px 18px;margin-bottom:16px}
.top .t-main{display:flex;align-items:center;gap:12px;min-width:0;flex:1 1 auto}
.logo{width:42px;height:42px;flex:none;border-radius:12px;
  background:linear-gradient(135deg,var(--accent),var(--purple));
  display:flex;align-items:center;justify-content:center;font-size:20px}
.top h1{margin:0;font-size:19px;font-weight:700}
.top .sub{color:var(--muted);font-size:12.5px;margin-top:2px}
/* زیرنویس کوچک داخل جدول و کارت‌ها — تب فرصت‌ها */
.sub{color:var(--muted);font-size:11.5px;line-height:1.8}
td .sub{font-weight:400}
.sub a{color:var(--accent2);text-decoration:none}
.sub a:hover{text-decoration:underline}
.t-side{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.pill{display:inline-flex;align-items:center;gap:6px;background:var(--panel2);
  border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:12.5px;white-space:nowrap}
.pill .num{font-weight:700}
.dot{width:8px;height:8px;border-radius:50%;flex:none;background:var(--green);
  box-shadow:0 0 0 4px rgba(63,185,80,.15)}
.dot.warn{background:var(--amber);box-shadow:0 0 0 4px rgba(210,153,34,.15)}
.dot.err{background:var(--red);box-shadow:0 0 0 4px rgba(248,81,73,.15)}
.dot.live{animation:pulse 1.8s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}

/* ---------- cards ---------- */
.card{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
  padding:16px 18px;margin-bottom:16px;min-width:0}
.card h2{margin:0 0 14px;font-size:15px;font-weight:700;display:flex;align-items:center;gap:8px}
.card h2 .tag{font-size:11.5px;font-weight:400;color:var(--muted);background:var(--panel2);
  border:1px solid var(--line);border-radius:999px;padding:2px 9px}

.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.kpi{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:13px 14px;
  position:relative;overflow:hidden}
.kpi:before{content:"";position:absolute;inset-inline-start:0;top:0;bottom:0;width:3px;
  background:var(--accent);opacity:.85}
.kpi.g:before{background:var(--green)} .kpi.r:before{background:var(--red)}
.kpi.a:before{background:var(--amber)} .kpi.p:before{background:var(--purple)}
.kpi .k{color:var(--muted);font-size:12px;margin-bottom:4px}
.kpi .v{font-size:19px;font-weight:700;letter-spacing:-.2px;word-break:break-all}
.kpi .v small{font-size:12px;font-weight:400;color:var(--muted);margin-inline-start:3px}
.kpi .h{color:var(--muted);font-size:11.5px;margin-top:3px}

/* ---------- charts ---------- */
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px;align-items:start}
.bars{display:flex;align-items:flex-end;gap:5px;height:170px;padding-top:6px}
.bar{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;
  align-items:center;gap:4px;height:100%}
.bar .b{width:100%;border-radius:6px 6px 3px 3px;
  background:linear-gradient(180deg,var(--accent2),#1f6feb);min-height:2px;transition:.3s}
.bar.med .b{background:linear-gradient(180deg,#f0b429,#d29922)}
.bar .c{font-size:11px;color:var(--muted);font-weight:700}
.bar .l{font-size:9.5px;color:var(--muted);opacity:.8;white-space:nowrap;
  writing-mode:horizontal-tb;transform:rotate(-38deg);transform-origin:center;height:22px}
svg.chart{width:100%;height:190px;display:block;overflow:visible}

/* ---------- toolbar ---------- */
.toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
.toolbar>*{min-width:0}
input[type=text],input[type=number],select{
  background:var(--panel2);border:1px solid var(--line);color:var(--text);
  border-radius:10px;padding:9px 12px;font-family:inherit;font-size:13px;outline:none}
input:focus,select:focus{border-color:var(--accent)}
input[type=text]{flex:1 1 200px}
input[type=number]{width:120px}
label.chk{display:inline-flex;align-items:center;gap:7px;color:var(--muted);
  font-size:13px;cursor:pointer;user-select:none;white-space:nowrap}
label.chk input{accent-color:var(--accent);width:15px;height:15px}

/* ---------- table ---------- */
.t-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px}
table{width:100%;border-collapse:collapse;font-size:13px}
thead th{background:var(--panel2);color:var(--muted);font-weight:600;font-size:12px;
  text-align:right;padding:10px 12px;white-space:nowrap;position:sticky;top:0;z-index:2;
  border-bottom:1px solid var(--line);cursor:pointer;user-select:none}
thead th:hover{color:var(--text)}
tbody td{padding:9px 12px;border-bottom:1px solid #1e2532;vertical-align:middle}
tbody tr:hover{background:#1a2130}
tbody tr:last-child td{border-bottom:none}
td.title{max-width:340px}
td.title a{color:var(--text);text-decoration:none;font-weight:600;display:block;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
td.title a:hover{color:var(--accent2)}
td.title .meta{color:var(--muted);font-size:11.5px;margin-top:1px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
td.price{white-space:nowrap;font-weight:700;font-variant-numeric:tabular-nums}
td.price.na{color:var(--muted);font-weight:400}
.rank{color:var(--muted);font-size:12px}
.badge{display:inline-block;border-radius:999px;padding:2px 9px;font-size:11px;
  white-space:nowrap;border:1px solid transparent}
.b-new{background:rgba(63,185,80,.13);color:var(--green);border-color:rgba(63,185,80,.3)}
.b-down{background:rgba(63,185,80,.13);color:var(--green);border-color:rgba(63,185,80,.3)}
.b-up{background:rgba(248,81,73,.13);color:var(--red);border-color:rgba(248,81,73,.3)}
.b-mid{background:rgba(210,153,34,.13);color:var(--amber);border-color:rgba(210,153,34,.3)}
.b-dim{background:var(--panel2);color:var(--muted);border-color:var(--line)}
.b-hot{background:rgba(163,113,247,.15);color:var(--purple);border-color:rgba(163,113,247,.3)}

/* ---------- تحلیل سود و مرجع ---------- */
/* رنگ حکم‌ها عمداً با رنگ «قیمت نسبت به میانه» فرق دارد: یکی می‌گوید
   «گران/ارزان است»، دیگری می‌گوید «بخر/نخر». قاطی‌کردنشان کاربر را گمراه می‌کند. */
.b-buy{background:rgba(63,185,80,.16);color:var(--green);border-color:rgba(63,185,80,.38)}
.b-pass{background:rgba(248,81,73,.10);color:#ff9c94;border-color:rgba(248,81,73,.28)}
.b-susp{background:rgba(210,153,34,.16);color:var(--amber);border-color:rgba(210,153,34,.38)}
.b-unk{background:var(--panel2);color:var(--muted);border-color:var(--line)}
.marg{font-variant-numeric:tabular-nums;font-weight:700;white-space:nowrap}
.marg.pos{color:var(--green)} .marg.neg{color:var(--red)}
.marg.na{color:var(--muted);font-weight:400}
.pf-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:12px}
.pf{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.pf .h{color:var(--muted);font-size:12px;margin-bottom:6px;display:flex;
  justify-content:space-between;gap:8px;flex-wrap:wrap}
.pf .v{font-size:16px;font-weight:700;font-variant-numeric:tabular-nums;word-break:break-all}
.pf .s{color:var(--muted);font-size:11.5px;margin-top:5px;line-height:1.85}
.pf.best{border-color:rgba(63,185,80,.42);background:rgba(63,185,80,.07)}
.pfrow{display:flex;align-items:center;gap:10px;padding:9px 12px;border-radius:10px;
  background:var(--panel2);border:1px solid var(--line);margin-bottom:8px;flex-wrap:wrap}
.pfrow .t{flex:1;min-width:170px;font-weight:600;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.pfrow .t a{color:inherit;text-decoration:none}
.pfrow .t a:hover{color:var(--accent2)}
.pfrow .why{color:var(--muted);font-size:11.5px;width:100%;line-height:1.85}
.refrow{display:flex;align-items:center;gap:9px;padding:8px 11px;border-radius:9px;
  border:1px solid var(--line);background:var(--panel2);margin-bottom:7px;
  flex-wrap:wrap;font-size:12.5px}
.tf-item{display:flex;align-items:center;gap:9px;padding:8px 10px;border-radius:9px;
  border:1px solid var(--line);margin-bottom:7px;font-size:12.5px;flex-wrap:wrap}
.tf-item .sc{font-variant-numeric:tabular-nums;color:var(--muted);font-size:11.5px}
.tf-item .nm{flex:1;min-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* ---------- misc ---------- */
.notes{color:var(--muted);font-size:12.5px;line-height:1.9}
.notes b{color:var(--text)}
.empty{text-align:center;color:var(--muted);padding:34px 10px}
.err-box{background:rgba(248,81,73,.08);border:1px solid rgba(248,81,73,.3);
  color:#ffb3ae;border-radius:12px;padding:12px 14px;margin-bottom:16px;font-size:13px}
.warn-box{background:rgba(210,153,34,.08);border:1px solid rgba(210,153,34,.3);
  color:#f0d38a;border-radius:12px;padding:12px 14px;margin-bottom:16px;font-size:13px}
.foot{color:var(--muted);font-size:12px;text-align:center;margin-top:22px;line-height:2}
.foot code{background:var(--panel2);border:1px solid var(--line);border-radius:6px;
  padding:2px 7px;font-size:11.5px;direction:ltr;display:inline-block}
.ltr{direction:ltr;display:inline-block;unicode-bidi:embed}
.evt{display:flex;align-items:center;gap:10px;padding:9px 12px;border-radius:10px;
  background:var(--panel2);border:1px solid var(--line);margin-bottom:8px}
.evt .t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.evt .p{font-variant-numeric:tabular-nums;white-space:nowrap;font-size:12.5px}
@media (max-width:640px){
  .wrap{padding:14px 11px 40px}
  .top{padding:13px}
  .top h1{font-size:16px}
  .kpi .v{font-size:16px}
  td.title{max-width:190px}
  .bar .l{font-size:8.5px}
}

/* ---------- tabs ---------- */
.tabs{display:flex;gap:6px;background:var(--panel);border:1px solid var(--line);
  border-radius:12px;padding:5px;margin-bottom:16px;width:fit-content;max-width:100%}
.tabs button{background:transparent;border:none;color:var(--muted);font-family:inherit;
  font-size:13.5px;font-weight:600;padding:8px 18px;border-radius:8px;cursor:pointer;white-space:nowrap}
.tabs button:hover{color:var(--text)}
.tabs button.on{background:var(--accent);color:#fff}

/* ---------- picker ---------- */
.ex-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.pick{position:relative;min-width:0}
.pick>label{display:block;color:var(--muted);font-size:12px;margin-bottom:5px}
.pick-box{position:relative}
.pick-box input{width:100%;padding-inline-end:32px}
.pick-clear{position:absolute;inset-inline-end:6px;top:50%;transform:translateY(-50%);
  background:transparent;border:none;color:var(--muted);font-size:17px;cursor:pointer;
  line-height:1;padding:2px 6px;border-radius:6px}
.pick-clear:hover{color:var(--red);background:var(--panel2)}
.pick-menu{position:absolute;z-index:40;top:calc(100% + 5px);inset-inline:0;
  max-height:290px;overflow-y:auto;background:#111823;border:1px solid var(--line);
  border-radius:11px;box-shadow:0 14px 34px rgba(0,0,0,.55);padding:5px}
.pick-item{display:flex;align-items:center;gap:9px;padding:8px 11px;border-radius:8px;
  cursor:pointer;font-size:13px}
.pick-item:hover{background:var(--panel2)}
.pi-name{flex:none;font-weight:600}
.pi-hint{color:var(--muted);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pick-more,.pick-empty{color:var(--muted);font-size:12px;padding:9px 11px;text-align:center}

/* ---------- buttons ---------- */
.btn{background:var(--accent);color:#fff;border:none;border-radius:10px;padding:10px 18px;
  font-family:inherit;font-size:13.5px;font-weight:600;cursor:pointer;white-space:nowrap}
.btn:hover{background:var(--accent2)}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.ghost{background:var(--panel2);color:var(--text);border:1px solid var(--line)}
.btn.ghost:hover{background:#232c3d;border-color:var(--accent)}
.btn.ok{background:var(--green)}
.btn.ok:hover{background:#4ac95e}
.ex-actions{display:flex;flex-wrap:wrap;gap:9px;margin-top:14px;align-items:center}
.ex-msg{margin-top:11px;font-size:13px;line-height:1.9}
.ex-msg.err{color:#ffb3ae}
.ex-msg.ok{color:var(--green)}
.spin{display:inline-block;width:13px;height:13px;border:2px solid var(--muted);
  border-top-color:transparent;border-radius:50%;animation:sp .7s linear infinite;
  vertical-align:-2px;margin-inline-end:6px}
@keyframes sp{to{transform:rotate(360deg)}}

@media (max-width:640px){
  .tabs{width:100%}
  .tabs button{flex:1;padding:8px 10px;font-size:12.5px}
  .ex-grid{grid-template-columns:1fr}
}
"""

JS = r"""
const DATA = /*__DATA__*/;
const MODE = /*__MODE__*/;
const REFRESH = /*__REFRESH__*/;

// اگر فایل با file:// باز شده باشد، fetch به سرور محلی بی‌فایده است و
// تلاش مکرر فقط به حلقهٔ بی‌پایان رفرش می‌رسد. پس فقط روی http نظرسنجی می‌کنیم.
const CAN_POLL = MODE === 'serve' && location.protocol !== 'file:';
let OFFLINE = false;

let ti = 0, sortKey = 'price-asc', q = '', pmin = null, pmax = null, onlyNew = false;

/* ---- تحلیل سود و مرجع ترب ---- */
// PROFIT_FOR نام هدفی است که تحلیل فعلی به آن تعلق دارد. بدون این، بعد از
// عوض‌کردن هدف، حکم‌های هدف قبلی روی آگهی‌های هدف جدید می‌نشستند.
let PROFIT = null, PROFIT_BUSY = false, PROFIT_ERR = null;
let PROFIT_FOR = null, PROFIT_ERR_FOR = null;
let PF_ASSUME = {};                       // بازنویسی فرض‌ها از داشبورد
// جست‌وجوی ترب: TF = Torob Find
let TF = { q: '', stock: 'stock', res: null, busy: false, err: null, msg: '' };

/* ---- تب کاوش آزاد ---- */
let TAB = 'track';
let EXPLORE = null, EXPLORE_BUSY = false, EXPLORE_ERR = null;
let CITIES = [], CATS = [], META_ERR = null;
const EF = { city: '1', category: '', q: '', pages: 2, price_min: null, price_max: null, has_photo: false };

/* ---- تب فرصت‌ها (اسکن دسته‌ای) ---- */
// SF = Scan Filter. SCAN خروجی آخرین اسکن است. تنها تب که خودش محصول‌ها را
// تفکیک می‌کند و برای هرکدام مرجع قیمت می‌پرسد — پس گران است و دستی اجرا می‌شود.
let SCAN = null, SCAN_BUSY = false, SCAN_ERR = null, SCAN_STARTED = 0;
const SF = { city: '1', category: 'mobile-phones', q: '', pages: 2,
             min_n: 3, min_margin: 10, max_groups: 12, top: 15, use_ref: true };

const FA = '۰۱۲۳۴۵۶۷۸۹';
const fa = n => String(n).replace(/[0-9]/g, d => FA[+d]);
const num = n => fa(n.toLocaleString('en-US')).replace(/,/g, '\u066c');
function money(n){ return (n===null||n===undefined) ? '—' : num(n) + ' تومان'; }
function moneyS(n){
  if(n===null||n===undefined) return '—';
  if(n>=1e9){ return fa((n/1e9).toFixed(2).replace(/\.?0+$/,'')) + ' میلیارد'; }
  if(n>=1e6){ return fa((n/1e6).toFixed(1).replace(/\.0$/,'')) + ' میلیون'; }
  if(n>=1e3){ return num(Math.round(n/1e3)) + ' هزار'; }
  return num(n);
}
function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g, c => (
  {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function rel(iso){
  if(!iso) return '';
  const d = new Date(iso), s = (Date.now() - d.getTime())/1000;
  if(s < 60) return 'همین حالا';
  if(s < 3600) return fa(Math.floor(s/60)) + ' دقیقه پیش';
  if(s < 86400) return fa(Math.floor(s/3600)) + ' ساعت پیش';
  return fa(Math.floor(s/86400)) + ' روز پیش';
}
function faDate(iso){
  if(!iso) return '';
  const d = new Date(iso);
  try{
    return d.toLocaleString('fa-IR-u-ca-persian',
      {year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'});
  }catch(e){ return d.toLocaleString('fa-IR'); }
}

function current(){
  if(TAB === 'explore'){
    return EXPLORE || {name:'کاوش آزاد', ads:[], stats:{}, history:[], events:[], warnings:[]};
  }
  return DATA.targets[ti] || {name:'—', ads:[], stats:{}, history:[], events:[], warnings:[]};
}

function renderTop(){
  const t = current(), st = t.stats || {};
  const statusCls = DATA.last_error ? 'err' : (DATA.stale ? 'warn' : 'live');
  const statusTxt = DATA.last_error ? 'خطا در آخرین دریافت'
                  : (DATA.stale ? 'داده قدیمی' : 'در حال پایش زنده');
  return `
  <div class="top">
    <div class="t-main">
      <div class="logo">📊</div>
      <div style="min-width:0">
        <h1>پایش قیمت آگهی‌های دیوار</h1>
        <div class="sub">هدف فعال: <b>${esc(t.name||'—')}</b>
          ${t.query_label ? ' · ' + esc(t.query_label) : ''}</div>
      </div>
    </div>
    <div class="t-side">
      <span class="pill"><span class="dot ${statusCls}"></span>${statusTxt}</span>
      <span class="pill">آخرین به‌روزرسانی: <span class="num">${faDate(DATA.updated_at)}</span></span>
      <span class="pill">دریافت بعدی تا <span class="num" id="cd">—</span></span>
    </div>
  </div>`;
}

function renderTargets(){
  if(DATA.targets.length < 2) return '';
  const opts = DATA.targets.map((t,i) =>
    `<option value="${i}" ${i===ti?'selected':''}>${esc(t.name)} (${fa(t.ads.length)})</option>`).join('');
  return `<div class="card"><h2>هدف‌های پایش
      <span class="tag">${fa(DATA.targets.length)} هدف</span></h2>
    <select id="tsel" style="width:100%;max-width:520px">${opts}</select></div>`;
}

function renderAlerts(){
  const t = current();
  let h = '';
  if(OFFLINE) h += `<div class="err-box"><b>ارتباط با سرور محلی قطع شد.</b>
    پایتون را دوباره اجرا کن: <code class="ltr">python divar_tracker.py --serve</code>
    و صفحه را از <code class="ltr">http://127.0.0.1:8777</code> باز کن.</div>`;
  if(DATA.last_error) h += `<div class="err-box"><b>خطا در آخرین دریافت:</b> ${esc(DATA.last_error)}</div>`;
  if(t.error) h += `<div class="err-box"><b>خطای این هدف:</b> ${esc(t.error)}</div>`;
  if((t.warnings||[]).length){
    h += `<div class="warn-box"><b>هشدار کانفیگ:</b><ul style="margin:6px 0 0;padding-inline-start:18px">`
       + t.warnings.map(w=>`<li>${esc(w)}</li>`).join('') + `</ul></div>`;
  }
  return h;
}

function renderKpis(){
  const s = current().stats || {};
  const cells = [
    ['a','تعداد آگهی', fa(s.n||0), 'آگهی استخراج‌شده', ''],
    ['g','کمترین قیمت معتبر', moneyS(s.min_valid),
       (s.min_raw!=null && s.min_raw!==s.min_valid) ? ('خام (با داده پرت): ' + moneyS(s.min_raw)) : 'ارزان‌ترین آگهی', ''],
    ['r','بیشترین قیمت معتبر', moneyS(s.max_valid),
       (s.max_raw!=null && s.max_raw!==s.max_valid) ? ('خام (با داده پرت): ' + moneyS(s.max_raw)) : 'گران‌ترین آگهی', ''],
    ['p','میانه (واقع‌بینانه‌ترین)', moneyS(s.median), 'نصف آگهی‌ها زیر این عدد', ''],
    ['','میانگین', moneyS(s.avg), 'تحت تأثیر آگهی‌های گران', ''],
    ['','قیمت عادلانه', moneyS(s.fair), 'میانه پس از حذف داده پرت', ''],
    ['','بازهٔ میانی', s.p25!=null ? (moneyS(s.p25)+' – '+moneyS(s.p75)) : '—',
       '۵۰٪ آگهی‌ها در این بازه', ''],
    ['','بدون قیمت / مشکوک', fa((s.n||0)-(s.n_priced||0)) + ' / ' + fa((s.suspect_low||0)+(s.suspect_high||0)),
       'توافقی یا قیمت غیرواقعی', ''],
  ];
  return `<div class="card"><h2>آمار قیمت
      <span class="tag">${fa(s.n_priced||0)} آگهی دارای قیمت</span>
      ${s.outliers ? `<span class="tag">${fa(s.outliers)} داده پرت حذف شد</span>` : ''}</h2>
    <div class="kpis">${cells.map(([c,k,v,h]) => `
      <div class="kpi ${c}"><div class="k">${k}</div><div class="v">${v}</div>
      <div class="h">${h}</div></div>`).join('')}</div></div>`;
}

function renderHistogram(){
  const s = current().stats || {};
  const bins = s.bins || [];
  if(!bins.length) return '';
  const max = Math.max(1, ...bins.map(b=>b.count));
  const med = s.median;
  const bars = bins.map(b => {
    const isMed = med!=null && med>=b.from && med<b.to;
    const h = Math.max(2, Math.round(b.count/max*118));
    return `<div class="bar ${isMed?'med':''}" title="${num(b.from)} تا ${num(b.to)} تومان — ${fa(b.count)} آگهی">
      <div class="c">${b.count?fa(b.count):''}</div>
      <div class="b" style="height:${h}px"></div>
      <div class="l">${moneyS(b.from)}</div></div>`;
  }).join('');
  return `<div class="card"><h2>پراکندگی قیمت
      <span class="tag">ستون نارنجی = بازهٔ میانه</span></h2>
    <div class="bars">${bars}</div>
    <div class="notes" style="margin-top:8px">بازه‌ها بین صدک ۵ و ۹۵ قیمت‌ها و روی
      <b>مقیاس لگاریتمی</b> تقسیم شده‌اند. توزیع قیمت تقریباً همیشه چوله است؛
      روی مقیاس خطی همهٔ آگهی‌ها در یک ستون جمع می‌شدند و بقیه خالی می‌ماند.</div></div>`;
}

function renderTrend(){
  const h = current().history || [];
  if(h.length < 2){
    return `<div class="card"><h2>روند قیمت در زمان</h2>
      <div class="empty">برای رسم نمودار روند حداقل به دو نوبت دریافت نیاز است.<br>
      <span style="font-size:12px">ابزار را چند دقیقه در حال اجرا بگذار تا تاریخچه ساخته شود.</span></div></div>`;
  }
  const W=560,H=170,PL=8,PR=8,PT=14,PB=26;
  const vals = h.map(x=>x.pmed!=null?x.pmed:0);
  const lo = Math.min(...h.map(x=>x.pmin!=null?x.pmin:Infinity));
  const hi = Math.max(...h.map(x=>x.pmax!=null?x.pmax:-Infinity));
  const vlo = Math.min(...vals.filter(v=>v>0), lo);
  const vhi = Math.max(...vals, hi);
  const span = (vhi-vlo)||1;
  const X = i => PL + (W-PL-PR) * (h.length===1?0.5:i/(h.length-1));
  const Y = v => PT + (H-PT-PB) * (1 - (v-vlo)/span);
  const pts = vals.map((v,i)=>`${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ');
  const area = `${PL},${H-PB} ${pts} ${X(h.length-1).toFixed(1)},${H-PB}`;
  const grid = [0,.25,.5,.75,1].map(f=>{
    const y = PT + (H-PT-PB)*f;
    return `<line x1="${PL}" y1="${y}" x2="${W-PR}" y2="${y}" stroke="#283040" stroke-width="1"/>
      <text x="${W-PR}" y="${y-4}" fill="#8b949e" font-size="9.5" text-anchor="end">${moneyS(Math.round(vhi-(vhi-vlo)*f))}</text>`;
  }).join('');
  const dots = vals.map((v,i)=>`<circle cx="${X(i).toFixed(1)}" cy="${Y(v).toFixed(1)}" r="2.6" fill="#2f81f7"/>`).join('');
  const first = h[0], last = h[h.length-1];
  const delta = (last.pmed!=null && first.pmed!=null) ? last.pmed - first.pmed : null;
  const dPct = (delta!=null && first.pmed) ? (delta/first.pmed*100) : null;
  const cls = delta==null ? 'b-dim' : (delta<0 ? 'b-down' : (delta>0 ? 'b-up' : 'b-mid'));
  const txt = delta==null ? 'داده کافی نیست'
    : (delta===0 ? 'بدون تغییر' : (delta<0?'▼ ':'▲ ') + moneyS(Math.abs(delta)) + ' تومان');
  return `<div class="card"><h2>روند میانهٔ قیمت
      <span class="tag">${fa(h.length)} نوبت دریافت</span>
      ${dPct!=null?`<span class="badge ${cls}">${txt} (${fa(Math.abs(dPct).toFixed(1))}٪)</span>`:''}</h2>
    <svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      ${grid}
      <polygon points="${area}" fill="rgba(47,129,247,.13)"/>
      <polyline points="${pts}" fill="none" stroke="#2f81f7" stroke-width="2"
        stroke-linejoin="round" stroke-linecap="round"/>
      ${dots}
    </svg>
    <div class="notes" style="margin-top:6px">خط آبی: میانهٔ قیمت در هر نوبت دریافت.
      بازهٔ زمانی: ${faDate(first.ts)} تا ${faDate(last.ts)}.</div></div>`;
}

function renderEvents(){
  const evs = current().events || [];
  if(!evs.length) return '';
  const rows = evs.slice(0,12).map(e=>{
    const d = e.new - e.old, pct = e.old ? (d/e.old*100) : 0;
    const cls = d<0 ? 'b-down' : 'b-up';
    const arrow = d<0 ? '▼' : '▲';
    return `<div class="evt">
      <span class="badge ${cls}">${arrow} ${fa(Math.abs(pct).toFixed(1))}٪</span>
      <span class="t"><a href="${esc(e.url)}" target="_blank" style="color:inherit">${esc(e.title||e.token)}</a></span>
      <span class="p" style="color:var(--muted)">${moneyS(e.old)} → <b style="color:${d<0?'var(--green)':'var(--red)'}">${moneyS(e.new)}</b></span>
      <span class="p" style="color:var(--muted);font-size:11.5px">${rel(e.ts)}</span></div>`;
  }).join('');
  return `<div class="card"><h2>تغییرات قیمت ثبت‌شده
      <span class="tag">${fa(evs.length)} مورد</span></h2>${rows}</div>`;
}

/* ================= تحلیل سود و مرجع ترب ================= */
function profitMap(){
  const t = current();
  if(!PROFIT || PROFIT.target !== t.name) return null;
  const m = {};
  (PROFIT.rows||[]).forEach(r => { if(r.token) m[r.token] = r; });
  return m;
}

const VERDICT_CLS = {
  'ارزش دارد':'b-buy', 'ارزش ندارد':'b-pass', 'مشکوک':'b-susp', 'نامشخص':'b-unk',
};

function pct(v){
  if(v==null) return '—';
  return (v>=0?'+':'−') + fa(Math.abs(v).toFixed(1)) + '٪';
}

async function loadProfit(force){
  if(MODE !== 'serve'){
    PROFIT_ERR = 'تحلیل سود به سرور محلی نیاز دارد — با --serve اجرا کن.';
    PROFIT_ERR_FOR = (current()||{}).name; paint(); return;
  }
  const name = (current()||{}).name;
  if(!name || PROFIT_BUSY) return;
  if(!force && PROFIT && PROFIT_FOR === name) return;
  PROFIT_BUSY = true; PROFIT_ERR = null; paint();
  try{
    const p = new URLSearchParams({target: name});
    const asg = Object.entries(PF_ASSUME).map(([k,v]) => k + '=' + v).join(',');
    if(asg) p.set('assume', asg);
    const r = await fetch('api/profit?' + p.toString(), {cache:'no-store'});
    const d = await r.json();
    if(d.error) throw new Error(d.error);
    PROFIT = d; PROFIT_FOR = name; PROFIT_ERR_FOR = null;
  }catch(e){
    PROFIT = null; PROFIT_FOR = null;
    PROFIT_ERR_FOR = name;
    PROFIT_ERR = 'تحلیل سود ناموفق: ' + (e.message || e);
  }finally{
    PROFIT_BUSY = false; paint();
  }
}

function maybeLoadProfit(){
  if(TAB !== 'track' || !CAN_POLL || PROFIT_BUSY) return;
  const name = (current()||{}).name;
  if(!name) return;
  if(PROFIT && PROFIT_FOR === name) return;
  if(PROFIT_ERR && PROFIT_ERR_FOR === name) return;
  loadProfit(true);
}

function renderRefs(){
  const P = PROFIT, refs = P.refs || {}, stale = P.refs_stale || {};
  const keys = Object.keys(refs);
  if(!keys.length){
    return `<div class="refrow" style="color:var(--muted)">
      هیچ مرجع ترب بایند نشده. قیمت‌ها فقط از بازار دیوار می‌آید؛ برای دیدن
      «چقدر زیر قیمت فروشگاهی است» از جست‌وجوی ترب پایین استفاده کن.</div>`;
  }
  return keys.map(k => {
    const r = refs[k], isStale = stale[k];
    const price = r.has_price
      ? `${moneyS(r.min)} – ${moneyS(r.max)} · میانه <b>${moneyS(r.median)}</b>`
      : '<span style="color:var(--amber)">بدون پیشنهاد قیمت‌دار — در تحلیل استفاده نمی‌شود</span>';
    return `<div class="refrow">
      <span class="badge b-hot">${esc(r.stock_label || k)}</span>
      <span style="flex:1;min-width:150px">${esc((r.name||'—').slice(0,64))}</span>
      <span style="white-space:nowrap">${price}</span>
      <span style="color:var(--muted);font-size:11.5px">${fa(r.n_priced||0)} پیشنهاد</span>
      ${isStale?`<span class="badge b-mid">کهنه</span>`:''}
      ${r.url?`<a href="${esc(r.url)}" target="_blank" rel="noopener"
        style="color:var(--accent2);font-size:12px">صفحهٔ ترب ↗</a>`:''}
    </div>`;
  }).join('');
}

function renderTorobFind(){
  const r = TF.res;
  return `<div style="margin-top:14px;border-top:1px solid var(--line);padding-top:12px">
    <div class="toolbar" style="margin-bottom:8px">
      <input type="text" id="tfq" placeholder="جست‌وجو در ترب — مثلاً آیفون ۱۳ نرمال ۱۲۸"
        value="${esc(TF.q)}">
      <select id="tfstock">
        <option value="stock" ${TF.stock==='stock'?'selected':''}>کارکرده</option>
        <option value="new" ${TF.stock==='new'?'selected':''}>نو</option>
      </select>
      <button class="btn" id="tfgo" ${TF.busy?'disabled':''}>
        ${TF.busy?'<span class="spin"></span>در حال جست‌وجو…':'جست‌وجو در ترب'}</button>
    </div>
    <div class="notes"><b>مرجع ترب سقف فروشگاهی است، نه قیمت فروش تو.</b>
      سود از بازار دیوار حساب می‌شود؛ ترب فقط نشان می‌دهد آگهی چقدر زیر قیمت مغازه است.
      جست‌وجوی متنی ترب برای تطبیق دقیق قابل اعتماد نیست — محصول درست را خودت
      انتخاب و بایند کن.</div>
    ${TF.err?`<div class="ex-msg err" style="margin-top:8px">${esc(TF.err)}</div>`:''}
    ${TF.msg?`<div class="ex-msg ok" style="margin-top:8px">${esc(TF.msg)}</div>`:''}
    ${r ? `<div style="margin-top:10px">
      <div class="notes">${fa(r.total||0)} نتیجه در ترب · ${fa((r.products||[]).length)} پیشنهاد اول</div>
      ${(r.products||[]).map(p => `<div class="tf-item">
        <span class="sc">${fa(String(p.score))}</span>
        <span class="nm">${esc(p.name)}${p.name2?` <span style="color:var(--muted)">· ${esc(p.name2)}</span>`:''}</span>
        <span style="white-space:nowrap">${p.price?num(p.price)+' تومان'
          :'<span style="color:var(--muted)">بدون قیمت</span>'}</span>
        <span style="color:var(--muted);font-size:11.5px">${esc((p.shop||'').slice(0,24))}</span>
        <button class="btn ghost" style="padding:4px 11px;font-size:11.5px"
          data-bind="${esc(p.prk)}">بایند به این هدف</button>
      </div>`).join('')}</div>` : ''}
  </div>`;
}

function renderProfit(){
  const t = current();
  if(MODE !== 'serve'){
    return `<div class="card"><h2>تحلیل سود و مرجع قیمت</h2>
      <div class="empty">این بخش به سرور محلی نیاز دارد.<br>
      <span style="font-size:12px">اجرا کن:
      <code class="ltr">python divar_tracker.py --serve</code></span></div></div>`;
  }
  const head = `<h2>تحلیل سود و مرجع قیمت
      <span class="tag">مبنا: بازار دیوار</span>
      ${PROFIT && PROFIT.target===t.name ? `<span class="tag">تحلیل ${rel(PROFIT.analyzed_at)}</span>` : ''}
      <button class="btn ghost" id="pfrun" style="padding:5px 13px;font-size:12px;margin-inline-start:auto"
        ${PROFIT_BUSY?'disabled':''}>${PROFIT_BUSY?'…':'تحلیل مجدد'}</button></h2>`;
  if(PROFIT_BUSY && !(PROFIT && PROFIT.target===t.name)){
    return `<div class="card">${head}<div class="empty"><span class="spin"></span>
      در حال تحلیل سود روی آگهی‌های ذخیره‌شده…</div></div>`;
  }
  if(PROFIT_ERR && PROFIT_ERR_FOR === t.name){
    return `<div class="card">${head}<div class="err-box">${esc(PROFIT_ERR)}</div></div>`;
  }
  const P = (PROFIT && PROFIT.target===t.name) ? PROFIT : null;
  if(!P){
    // اگر تحلیل در راه است، «هنوز انجام نشده» گمراه‌کننده است.
    const willLoad = CAN_POLL && !(PROFIT_ERR && PROFIT_ERR_FOR === t.name);
    return `<div class="card">${head}` + (willLoad
      ? `<div class="empty"><span class="spin"></span> در حال تحلیل سود…</div>`
      : `<div class="empty">هنوز تحلیلی انجام نشده.</div>`) + `</div>`;
  }

  const o = P.opts||{}, s = P.summary||{};
  const cards = [['new','نو'],['used','کارکرده'],['unknown','نامشخص']].map(([k,lab])=>{
    const b = (P.benchmarks||{})[k];
    if(!b || !b.n) return '';
    return `<div class="pf">
      <div class="h"><span>${lab}</span><span>${fa(b.n_priced)} قیمت‌دار</span></div>
      <div class="v">${b.benchmark?moneyS(b.benchmark):'<span style="color:var(--muted)">—</span>'}</div>
      <div class="s">مبنای فروش (میانهٔ معتبر دیوار)
        ${b.enough?'':`<br><b style="color:var(--amber)">نمونه ناکافی — حکم داده نمی‌شود</b>`}
        ${b.min_valid!=null?`<br>بازهٔ معتبر: ${moneyS(b.min_valid)} تا ${moneyS(b.max_valid)}`:''}</div>
    </div>`;
  }).join('');

  const warns = (P.bench_warnings||[]).map(w =>
    `<div class="warn-box" style="margin:10px 0 0">⚠ ${esc(w)}</div>`).join('');

  const best = s.best;
  const bestBox = best ? `<div class="pf best" style="margin-top:12px">
      <div class="h"><span>بهترین گزینه</span>
        <span class="marg pos">${pct(best.margin_pct)}</span></div>
      <div class="v" style="font-size:14px;font-weight:600">
        <a href="${esc(best.url)}" target="_blank" rel="noopener"
          style="color:var(--text);text-decoration:none">${esc((best.title||'').slice(0,70))}</a></div>
      <div class="s">خرید <b>${moneyS(best.buy)}</b> → فروش <b>${moneyS(best.sell)}</b>
        · سود <b style="color:var(--green)">${moneyS(best.profit)}</b>
        <br>هزینه‌ها: کارمزد ${moneyS(best.fees)} + بافر ریسک ${moneyS(best.risk)}
        · مبنای حکم: ${esc(best.basis||'—')} (${fa(best.bench_n||0)} آگهی)
        ${best.vs_shop_pct!=null
          ? `<br>${fa(Math.abs(best.vs_shop_pct).toFixed(1))}٪ زیر کمینهٔ قیمت ترب`
          : (best.shop_note ? `<br><span style="color:var(--amber)">${esc(best.shop_note)}</span>` : '')}
      </div></div>` : '';

  const suspAll = P.suspicious || [];
  const suspShown = suspAll.slice(0, 8);
  const susp = suspAll.length ? `
    <div class="notes" style="margin-top:14px">
      <b style="color:var(--amber)">نیازمند بررسی دستی (${fa(s.n_suspicious)} آگهی)</b> —
      سود بزرگ نشان می‌دهند ولی حکم «ارزش دارد» نگرفتند. آگهی طعمه و معاملهٔ واقعی
      از روی قیمت قابل تفکیک نیستند؛ خودت بررسی کن.
    </div>
    ${suspShown.map(r => `<div class="pfrow">
      <span class="badge b-susp">مشکوک</span>
      <span class="marg ${r.margin_pct==null?'na':(r.margin_pct>=0?'pos':'neg')}">${pct(r.margin_pct)}</span>
      <span class="t"><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc((r.title||'').slice(0,56))}</a></span>
      <span style="white-space:nowrap">${moneyS(r.buy)}</span>
      <span class="why">${esc(r.why||'')}</span></div>`).join('')}
    ${suspAll.length > suspShown.length
      ? `<div class="notes">${fa(suspAll.length - suspShown.length)} مورد دیگر نمایش داده نشد —
         با مرتب‌سازی «سودآورترین (خام)» بقیه را ببین.</div>` : ''}` : '';

  return `<div class="card">${head}
    <div class="notes" style="margin-bottom:12px">
      آستانهٔ سود <b>${fa(o.threshold_pct)}٪</b> ·
      بافر ریسک <b>${fa(o.risk_pct)}٪</b> ·
      کارمزد فروش <b>${fa(o.sell_fee_pct)}٪</b> ·
      حداقل نمونه <b>${fa(o.min_group)}</b> آگهی<br>
      سود = میانهٔ معتبر بازار دیوار − کارمزد − بافر ریسک − هزینه‌ها − قیمت خرید.
      <b>مرجع ترب مبنای سود نیست</b> — یک فرد نمی‌تواند به قیمت فروشگاهی بفروشد.
    </div>
    <div class="pf-grid">${cards || '<div class="pf"><div class="s">آگهی قیمت‌داری برای تحلیل نیست.</div></div>'}</div>
    ${warns}
    <div style="margin-top:12px">${renderRefs()}</div>
    <div class="notes" style="margin-top:12px">
      حکم: <span class="badge b-buy">${fa(s.n_buy)} ارزش دارد</span>
      <span class="badge b-pass">${fa(s.n_pass)} ارزش ندارد</span>
      <span class="badge b-susp">${fa(s.n_suspicious)} مشکوک</span>
      <span class="badge b-unk">${fa(s.n_unknown)} نامشخص</span>
      از ${fa(s.n)} آگهی قیمت‌دار — مبنا: ${fa(s.n_peer_basis)} از هم‌مدل‌های خودش،
      ${fa(s.n_group_basis)} از کل گروه.
    </div>
    ${bestBox}
    ${susp}
    ${renderTorobFind()}
  </div>`;
}

async function runTorobFind(){
  if(TF.busy) return;
  const el = document.getElementById('tfq');
  if(el) TF.q = el.value.trim();
  const st = document.getElementById('tfstock');
  if(st) TF.stock = st.value;
  if(!TF.q){ TF.err = 'عبارت جست‌وجو خالی است.'; paint(); return; }
  TF.busy = true; TF.err = null; TF.msg = ''; paint();
  try{
    const r = await fetch('api/torob-find?' + new URLSearchParams({q: TF.q, stock: TF.stock}),
                          {cache:'no-store'});
    const d = await r.json();
    if(d.error) throw new Error(d.error);
    TF.res = d;
  }catch(e){
    TF.res = null; TF.err = 'جست‌وجوی ترب ناموفق: ' + (e.message || e);
  }finally{
    TF.busy = false; paint();
  }
}

async function bindTorob(prk){
  const t = current();
  TF.msg = ''; TF.err = '';
  try{
    const r = await fetch('api/torob-bind', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({target: t.name, prk: prk, stock: TF.stock}),
    });
    const d = await r.json();
    if(d.error) throw new Error(d.error);
    const rf = d.ref || {};
    TF.msg = rf.has_price
      ? `مرجع بایند شد [${rf.stock_label}] — کمینه ${num(rf.min)} / میانه ${num(rf.median)} تومان (${fa(rf.n_priced)} پیشنهاد)`
      : 'مرجع بایند شد ولی این محصول در ترب پیشنهاد قیمت‌دار ندارد — در تحلیل استفاده نمی‌شود.';
    PROFIT = null; PROFIT_FOR = null; PROFIT_ERR = null; PROFIT_ERR_FOR = null;
    paint();
    loadProfit(true);
  }catch(e){
    TF.err = 'بایند مرجع ناموفق: ' + (e.message || e); paint();
  }
}

function renderToolbar(){
  const track = TAB === 'track';
  const hasProfit = !!profitMap();
  return `<div class="toolbar">
    <input type="text" id="fq" placeholder="جست‌وجو در عنوان و محله…" value="${esc(q)}">
    <input type="number" id="fmin" placeholder="از قیمت (تومان)" value="${pmin??''}">
    <input type="number" id="fmax" placeholder="تا قیمت (تومان)" value="${pmax??''}">
    <select id="fsort">
      ${hasProfit?'<option value="profit-buy">بهترین فرصت (تأییدشده)</option>'
                 +'<option value="profit-desc">سودآورترین (خام)</option>'
                 +'<option value="profit-asc">کم‌سودترین اول</option>':''}
      <option value="price-asc">ارزان‌ترین اول</option>
      <option value="price-desc">گران‌ترین اول</option>
      ${track ? '<option value="new">تازه‌ترین</option>' : ''}
      <option value="title">ترتیب الفبا</option>
    </select>
    ${track ? `<label class="chk"><input type="checkbox" id="fnew" ${onlyNew?'checked':''}> فقط تازه‌ها</label>` : ''}
  </div>`;
}

function filtered(){
  const t = current();
  let ads = (t.ads||[]).slice();
  if(q){
    const s = q.trim().toLowerCase();
    ads = ads.filter(a => ((a.title||'')+' '+(a.district||'')+' '+(a.bottom_text||'')).toLowerCase().includes(s));
  }
  if(pmin!=null) ads = ads.filter(a => a.price!=null && a.price>=pmin);
  if(pmax!=null) ads = ads.filter(a => a.price!=null && a.price<=pmax);
  if(onlyNew) ads = ads.filter(a => a.is_new);
  if(sortKey==='price-asc') ads.sort((a,b)=>(a.price??Infinity)-(b.price??Infinity));
  else if(sortKey==='price-desc') ads.sort((a,b)=>(b.price??-1)-(a.price??-1));
  else if(sortKey==='new') ads.sort((a,b)=>(b.first_seen||'').localeCompare(a.first_seen||''));
  else if(sortKey==='profit-buy' || sortKey==='profit-desc' || sortKey==='profit-asc'){
    // سه حالت، عمداً متفاوت:
    //   profit-buy   «بهترین فرصت» — تأییدشده‌ها اول، بعد مشکوک، بعد رد‌شده‌ها.
    //                مرتب‌سازی خالص بر اساس درصد سود، آگهی طعمهٔ ۵۸۴٪ را
    //                می‌آورد صدر فهرست؛ همان چیزی که حکم «مشکوک» برایش ساخته شد.
    //   profit-desc  «خام» — درصد سود خالص، بی‌توجه به حکم. برای دیدن اینکه
    //                بزرگ‌ترین عددهای فهرست چه‌قدر بی‌اعتبارند.
    //   profit-asc   کم‌سودترین اول.
    //
    // آگهی‌های بدون حکم در هر سه حالت آخر می‌آیند. مقدار جایگزین عددی است،
    // نه -Infinity — تفاضل دو -Infinity در جاوااسکریپت NaN می‌شود و sort را
    // به‌هم می‌ریزد.
    const pm = profitMap() || {};
    const info = a => pm[a.token] || null;
    const has = a => { const r = info(a); return !!(r && r.margin_pct != null); };
    const marg = a => { const r = info(a); return (r && r.margin_pct != null) ? r.margin_pct : 0; };
    const rank = a => {
      const r = info(a);
      if(!r || r.margin_pct == null) return 3;
      if(r.verdict === 'ارزش دارد') return 0;
      if(r.verdict === 'مشکوک') return 1;
      if(r.verdict === 'ارزش ندارد') return 2;
      return 3;
    };
    ads.sort((a,b) => {
      if(has(a) !== has(b)) return has(a) ? -1 : 1;
      if(sortKey === 'profit-asc') return marg(a) - marg(b);
      if(sortKey === 'profit-desc') return marg(b) - marg(a);
      return (rank(a) - rank(b)) || (marg(b) - marg(a));
    });
  }
  else ads.sort((a,b)=>(a.title||'').localeCompare(b.title||'','fa'));
  return ads;
}

function renderTable(){
  const t = current(), s = t.stats||{};
  const ads = filtered();
  if(!t.ads || !t.ads.length){
    return `<div class="card"><h2>آگهی‌ها</h2><div class="empty">هیچ آگهی‌ای دریافت نشد.</div></div>`;
  }
  const med = s.median;
  const pm = profitMap();
  const rows = ads.map((a,i)=>{
    let badge = '';
    if(a.price==null) badge = `<span class="badge b-dim">بدون قیمت</span>`;
    else if(med!=null){
      const r = a.price/med;
      if(r < 0.8) badge = `<span class="badge b-down">${fa(Math.round((1-r)*100))}٪ زیر میانه</span>`;
      else if(r > 1.25) badge = `<span class="badge b-up">${fa(Math.round((r-1)*100))}٪ بالای میانه</span>`;
      else badge = `<span class="badge b-mid">نزدیک میانه</span>`;
    }
    const newBadge = a.is_new ? `<span class="badge b-new">تازه</span> ` : '';
    const meta = [a.top_text, a.district||a.city].filter(Boolean).join(' · ');
    let pcell = '';
    if(pm){
      const r = pm[a.token];
      if(!r){
        pcell = `<td class="marg na" title="این آگهی قیمت‌دار نیست یا در تحلیل نیامده">—</td>`;
      }else{
        const cls = VERDICT_CLS[r.verdict] || 'b-unk';
        // آگهی «نامشخص» سود محاسبه‌شده ندارد. اگر کلاس را از علامت بگیریم،
        // عدد نداشته «مثبت» رنگ می‌گیرد و کاربر فکر می‌کند سود دارد.
        const mcls = r.margin_pct==null ? 'na' : (r.margin_pct>=0 ? 'pos' : 'neg');
        const tip = [r.why, r.caveat, r.shop_note, r.basis?('مبنای حکم: '+r.basis+' ('+r.bench_n+' آگهی)'):'',
                     r.sell?('فروش: '+r.sell.toLocaleString('en-US')):'',
                     r.vs_shop_pct!=null?('زیر کمینهٔ ترب: '+r.vs_shop_pct+'٪'):'']
                    .filter(Boolean).join(' — ');
        pcell = `<td title="${esc(tip)}">
          <div class="marg ${mcls}">${pct(r.margin_pct)}</div>
          <div style="margin-top:3px"><span class="badge ${cls}">${esc(r.verdict)}</span></div>
        </td>`;
      }
    }
    return `<tr>
      <td class="rank">${fa(i+1)}</td>
      <td class="title">
        <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title||'(بدون عنوان)')}</a>
        <div class="meta">${esc(meta)}</div>
      </td>
      <td class="price ${a.price==null?'na':''}">${a.price==null?esc(a.price_raw||'توافقی'):num(a.price)}</td>
      ${pcell}
      <td>${newBadge}${badge}</td>
      <td style="color:var(--muted);font-size:12px;white-space:nowrap">${
        TAB === 'explore' ? esc(a.top_text || '—') : (a.first_seen ? rel(a.first_seen) : '—')}</td>
    </tr>`;
  }).join('');
  const lastCol = TAB === 'explore' ? 'وضعیت' : 'اولین مشاهده';
  const cols = 5 + (pm ? 1 : 0);
  return `<div class="card"><h2>آگهی‌ها
      <span class="tag">نمایش ${fa(ads.length)} از ${fa((t.ads||[]).length)}</span>
      ${t.label ? `<span class="tag">${esc(t.label)}</span>` : ''}
      ${pm ? '<span class="tag">حکم سود فعال</span>' : ''}</h2>
    ${renderToolbar()}
    <div class="t-wrap"><table>
      <thead><tr>
        <th data-sort="rank">#</th>
        <th data-sort="title">عنوان آگهی</th>
        <th data-sort="price">قیمت (تومان)</th>
        ${pm ? '<th>سود خالص / حکم</th>' : ''}
        <th>وضعیت نسبت به بازار</th>
        <th>${lastCol}</th>
      </tr></thead>
      <tbody>${rows || `<tr><td colspan="${cols}" class="empty">نتیجه‌ای با این فیلترها پیدا نشد.</td></tr>`}</tbody>
    </table></div></div>`;
}

function renderFoot(){
  const t = current();
  return `<div class="foot">
    منبع: <span class="ltr">api.divar.ir</span> ·
    درخواست‌های موفق این نشست: <b>${fa(DATA.requests||0)}</b> ·
    خطاها: <b>${fa(DATA.errors||0)}</b> ·
    نوبت دریافت: <b>${fa(DATA.cycle||0)}</b><br>
    دستور اجرا: <code>python divar_tracker.py</code> ·
    توقف: <code>Ctrl + C</code>
  </div>`;
}

function renderTabs(){
  const t = TAB;
  return `<div class="tabs">
    <button class="${t==='track'?'on':''}" data-tab="track">📈 پایش هدف‌ها</button>
    <button class="${t==='scan'?'on':''}" data-tab="scan">💡 فرصت‌ها</button>
    <button class="${t==='explore'?'on':''}" data-tab="explore">🔎 کاوش آزاد</button>
  </div>`;
}

function renderTrack(){
  return renderTargets() + renderKpis() + renderProfit()
    + `<div class="cols">` + renderHistogram() + renderTrend() + `</div>`
    + renderEvents() + renderTable();
}

function paint(){
  const el = document.getElementById('app');
  const y = window.scrollY;
  el.innerHTML = renderTop() + renderTabs() + renderAlerts()
    + (TAB === 'explore' ? renderExplore()
       : TAB === 'scan' ? renderScan()
       : renderTrack()) + renderFoot();
  bind();
  window.scrollTo(0, y);
  maybeLoadProfit();
}

function render(){ paint(); }

/* ================= کاوش آزاد ================= */
const cityLabel = id => (CITIES.find(c => c.id === id) || {}).name || '';
const catLabel = slug => (CATS.find(c => c.slug === slug) || {}).name || '';

function pickerHTML(id, label, placeholder, value){
  return `<div class="pick" id="${id}">
    <label>${label}</label>
    <div class="pick-box">
      <input type="text" placeholder="${esc(placeholder)}" value="${esc(value)}" autocomplete="off">
      <button type="button" class="pick-clear" title="پاک کردن">×</button>
    </div>
    <div class="pick-menu" hidden></div>
  </div>`;
}

function initPicker(id, getItems, onPick){
  const root = document.getElementById(id);
  if(!root) return;
  const input = root.querySelector('input');
  const menu = root.querySelector('.pick-menu');
  const clear = root.querySelector('.pick-clear');
  let items = [];
  const close = () => { menu.hidden = true; };
  const render_ = term => {
    const t = (term || '').trim().toLowerCase();
    const list = t ? items.filter(x => x.search.includes(t)) : items;
    const shown = list.slice(0, 80);
    menu.innerHTML = shown.length
      ? shown.map(x => `<div class="pick-item" data-key="${esc(x.key)}">
            <span class="pi-name">${esc(x.label)}</span>
            ${x.hint ? `<span class="pi-hint">${esc(x.hint)}</span>` : ''}
          </div>`).join('')
        + (list.length > shown.length
            ? `<div class="pick-more">${fa(list.length - shown.length)} مورد دیگر — دقیق‌تر تایپ کن</div>` : '')
      : `<div class="pick-empty">چیزی پیدا نشد</div>`;
    menu.hidden = false;
  };
  input.addEventListener('focus', () => { items = getItems(); render_(''); });
  input.addEventListener('input', () => { root.dataset.picked = ''; items = getItems(); render_(input.value); });
  menu.addEventListener('mousedown', e => {
    const it = e.target.closest('.pick-item');
    if(!it) return;
    e.preventDefault();
    const key = it.dataset.key;
    const found = items.find(x => x.key === key);
    input.value = found ? found.label : key;
    root.dataset.picked = input.value;
    close();
    onPick(key);
  });
  clear.addEventListener('click', () => { input.value = ''; root.dataset.picked = ''; onPick(''); });
  input.addEventListener('blur', () => setTimeout(close, 160));
}

async function loadMeta(){
  if(CITIES.length && CATS.length) return;
  if(MODE !== 'serve'){ META_ERR = 'این تب به سرور محلی نیاز دارد — با --serve اجرا کن.'; return; }
  try{
    const [c, k] = await Promise.all([
      fetch('api/cities', {cache:'no-store'}).then(r => r.json()),
      fetch('api/categories', {cache:'no-store'}).then(r => r.json()),
    ]);
    CITIES = c.cities || [];
    CATS = k.categories || [];
    META_ERR = null;
    if(TAB === 'explore') paint();
  }catch(e){
    META_ERR = 'دریافت فهرست شهرها/دسته‌ها ناموفق بود: ' + e;
  }
}

function renderExplore(){
  if(!CAN_POLL){
    return `<div class="card"><h2>کاوش آزاد</h2>
      <div class="ex-empty">این تب به سرور محلی نیاز دارد تا بتواند هر شهر و هر دسته را زنده جست‌وجو کند.<br><br>
      اجرا کن: <code class="ltr">python divar_tracker.py --serve</code><br>
      بعد <code class="ltr">http://127.0.0.1:8777</code> را باز کن — نه فایل
      <code class="ltr">report.html</code> را با دابل‌کلیک.</div></div>`;
  }
  const busy = EXPLORE_BUSY;
  return `
  <div class="card">
    <h2>کاوش آزاد <span class="tag">هر شهر، هر دستهٔ دیوار</span>
      ${CITIES.length ? `<span class="tag">${fa(CITIES.length)} شهر</span>` : ''}
      ${CATS.length ? `<span class="tag">${fa(CATS.length)} دسته</span>` : ''}
    </h2>
    ${META_ERR ? `<div class="ex-msg err">${esc(META_ERR)}</div>` : ''}
    <div class="ex-grid">
      ${pickerHTML('pickCity', 'شهر', 'جست‌وجوی شهر…', cityLabel(EF.city))}
      ${pickerHTML('pickCat', 'دسته‌بندی', 'جست‌وجوی دسته… (خالی = همه)', catLabel(EF.category))}
      <div class="pick"><label>متن جست‌وجو</label>
        <input type="text" id="exq" placeholder="مثلاً آیفون ۱۳" value="${esc(EF.q)}"></div>
      <div class="pick"><label>از قیمت (تومان)</label>
        <input type="number" id="exmin" placeholder="بدون محدودیت" value="${EF.price_min ?? ''}"></div>
      <div class="pick"><label>تا قیمت (تومان)</label>
        <input type="number" id="exmax" placeholder="بدون محدودیت" value="${EF.price_max ?? ''}"></div>
      <div class="pick"><label>تعداد صفحه</label>
        <select id="expages" style="width:100%">
          ${[1,2,3,4,5].map(n => `<option value="${n}" ${EF.pages===n?'selected':''}>${fa(n)} صفحه (تا ${fa(n*24)} آگهی)</option>`).join('')}
        </select></div>
    </div>
    <div class="ex-actions">
      <button class="btn" id="exgo" ${busy?'disabled':''}>${busy?'<span class="spin"></span>در حال جست‌وجو…':'جست‌وجو'}</button>
      <label class="chk"><input type="checkbox" id="exphoto" ${EF.has_photo?'checked':''}> فقط عکس‌دار</label>
      ${EXPLORE ? `<button class="btn ghost" id="excsv">خروجی CSV</button>
        <button class="btn ghost" id="exjson">خروجی JSON</button>
        <button class="btn ok" id="exadd">افزودن به پایش</button>` : ''}
      <button class="btn ghost" id="exzip"
        title="برای هر دسته یک فایل CSV جدا می‌سازد و همه را در یک ZIP می‌دهد">📦 خروجی ZIP دسته‌بندی‌شده</button>
    </div>
    <div class="notes" style="margin-top:9px">
      <b>خروجی ZIP:</b> اگر دسته‌ای انتخاب کرده باشی، همهٔ زیردسته‌هایش را می‌گیرد؛
      وگرنه کل درخت را. برای هر دسته یک فایل CSV جدا + یک <code>_summary.csv</code>
      با خلاصهٔ آماری همه. هر دسته حدود یک‌ونیم ثانیه طول می‌کشد، پس کل درخت
      (۷۰ دسته) نزدیک دو دقیقه — تا تمام نشده صفحه را نبند.
    </div>
    <div id="exmsg"></div>
  </div>
  ${EXPLORE_ERR ? `<div class="err-box">${esc(EXPLORE_ERR)}</div>` : ''}
  ${EXPLORE ? renderKpis() + renderHistogram() + renderTable() : ''}`;
}

function exploreQS(extra){
  const p = new URLSearchParams();
  if(EF.city) p.set('city', EF.city);
  if(EF.category) p.set('category', EF.category);
  if(EF.q) p.set('q', EF.q);
  if(EF.pages) p.set('pages', EF.pages);
  if(EF.price_min) p.set('price_min', EF.price_min);
  if(EF.price_max) p.set('price_max', EF.price_max);
  if(EF.has_photo) p.set('has_photo', '1');
  Object.entries(extra || {}).forEach(([k, v]) => p.set(k, v));
  return p.toString();
}

async function runExplore(){
  if(EXPLORE_BUSY) return;
  EXPLORE_BUSY = true; EXPLORE_ERR = null;
  paint();
  try{
    const r = await fetch('api/search?' + exploreQS(), {cache:'no-store'});
    const d = await r.json();
    if(d.error) throw new Error(d.error);
    EXPLORE = {
      name: 'کاوش آزاد',
      label: d.label,
      ads: d.ads || [],
      stats: d.stats || {},
      history: [], events: [], warnings: [],
    };
  }catch(e){
    EXPLORE_ERR = 'جست‌وجو ناموفق: ' + (e.message || e);
  }finally{
    EXPLORE_BUSY = false;
    paint();
  }
}

async function addAsTarget(){
  if(!EXPLORE) return;
  const parts = [];
  if(EF.category) parts.push(catLabel(EF.category) || EF.category);
  if(EF.q) parts.push('«' + EF.q + '»');
  const name = (cityLabel(EF.city) || 'تهران') + ' — ' + (parts.join(' ') || 'همهٔ آگهی‌ها');
  const tgt = { name };
  if(EF.city) tgt.city_ids = [EF.city];
  if(EF.category) tgt.category = EF.category;
  if(EF.q) tgt.query = EF.q;
  if(EF.price_min) tgt.price_min = EF.price_min;
  if(EF.price_max) tgt.price_max = EF.price_max;
  if(EF.has_photo) tgt.has_photo = true;
  const box = document.getElementById('exmsg');
  try{
    const r = await fetch('api/targets', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({target: tgt}),
    });
    const d = await r.json();
    if(d.error){ box.className = 'ex-msg err'; box.textContent = d.error; }
    else { box.className = 'ex-msg ok';
      box.textContent = 'به فهرست پایش اضافه شد: ' + name + ' — از نوبت دریافت بعدی شروع می‌کند.'; }
  }catch(e){ box.className = 'ex-msg err'; box.textContent = 'خطا: ' + e; }
}

function bind(){
  document.querySelectorAll('.tabs button[data-tab]').forEach(b => {
    b.onclick = () => {
      TAB = b.dataset.tab;
      q = ''; pmin = null; pmax = null; onlyNew = false; sortKey = 'price-asc';
      if(TAB === 'explore') loadMeta();
      if(TAB === 'scan') loadMeta();
      paint();
    };
  });

  const tsel = document.getElementById('tsel');
  if(tsel) tsel.onchange = e => {
    ti = +e.target.value;
    q = ''; pmin = null; pmax = null; onlyNew = false;   // فیلترها با تغییر هدف پاک شوند
    // حکم سود به هدف قبلی تعلق داشت — پاکش کن وگرنه روی آگهی‌های هدف جدید
    // می‌نشیند. sortKey هم اگر «سودآورترین» بود به حالت عادی برگردد.
    PROFIT = null; PROFIT_FOR = null; PROFIT_ERR = null; PROFIT_ERR_FOR = null;
    if(sortKey.indexOf('profit-') === 0) sortKey = 'price-asc';
    render();
  };

  const pfrun = document.getElementById('pfrun');
  if(pfrun) pfrun.onclick = () => {
    PROFIT = null; PROFIT_FOR = null; PROFIT_ERR = null; PROFIT_ERR_FOR = null;
    loadProfit(true);
  };
  const tfgo = document.getElementById('tfgo');
  if(tfgo) tfgo.onclick = () => runTorobFind();
  const tfq = document.getElementById('tfq');
  if(tfq) tfq.onkeydown = e => { if(e.key === 'Enter'){ TF.q = e.target.value.trim(); runTorobFind(); } };
  const tfstock = document.getElementById('tfstock');
  if(tfstock) tfstock.onchange = e => { TF.stock = e.target.value; };
  document.querySelectorAll('[data-bind]').forEach(b => {
    b.onclick = () => bindTorob(b.dataset.bind);
  });
  const fq = document.getElementById('fq');
  if(fq){
    let tm;
    fq.oninput = e => { clearTimeout(tm); tm = setTimeout(()=>{ q = e.target.value; soft(); }, 220); };
  }
  const fmin = document.getElementById('fmin');
  if(fmin) fmin.onchange = e => { pmin = e.target.value===''?null:+e.target.value; soft(); };
  const fmax = document.getElementById('fmax');
  if(fmax) fmax.onchange = e => { pmax = e.target.value===''?null:+e.target.value; soft(); };
  const fsort = document.getElementById('fsort');
  if(fsort){ fsort.value = sortKey; fsort.onchange = e => { sortKey = e.target.value; soft(); }; }
  const fnew = document.getElementById('fnew');
  if(fnew) fnew.onchange = e => { onlyNew = e.target.checked; soft(); };
  document.querySelectorAll('thead th[data-sort]').forEach(th => {
    th.onclick = () => {
      const k = th.dataset.sort;
      sortKey = (k==='price') ? (sortKey==='price-asc'?'price-desc':'price-asc') : 'title';
      soft();
    };
  });

  if(TAB === 'explore'){
    initPicker('pickCity',
      () => CITIES.map(c => ({key: c.id, label: c.name,
              hint: c.top ? 'شهر اصلی' : c.slug,
              search: (c.name + ' ' + c.slug).toLowerCase()})),
      key => { EF.city = key; paint(); });
    initPicker('pickCat',
      () => CATS.map(c => ({key: c.slug, label: c.name, hint: c.path,
              search: (c.path + ' ' + c.slug).toLowerCase()})),
      key => { EF.category = key; paint(); });
    const wire = (id, fn) => { const el = document.getElementById(id); if(el) fn(el); };
    wire('exq', el => {
      el.onchange = e => { EF.q = e.target.value; };
      el.onkeydown = e => { if(e.key === 'Enter'){ EF.q = e.target.value; runExplore(); } };
    });
    wire('exmin', el => el.onchange = e => { EF.price_min = e.target.value === '' ? null : +e.target.value; });
    wire('exmax', el => el.onchange = e => { EF.price_max = e.target.value === '' ? null : +e.target.value; });
    wire('expages', el => el.onchange = e => { EF.pages = +e.target.value; });
    wire('exphoto', el => el.onchange = e => { EF.has_photo = e.target.checked; });
    wire('exgo', el => el.onclick = () => runExplore());
    wire('excsv', el => el.onclick = () => { window.location = 'api/export?' + exploreQS({format:'csv'}); });
    wire('exjson', el => el.onclick = () => { window.location = 'api/export?' + exploreQS({format:'json'}); });
    wire('exadd', el => el.onclick = () => addAsTarget());
    wire('exzip', el => el.onclick = () => {
      const p = new URLSearchParams();
      if(EF.city) p.set('city', EF.city);
      if(EF.category) p.set('root', EF.category);
      p.set('pages', EF.pages);
      const url = 'api/export-all?' + p.toString();
      const box = document.getElementById('exmsg');
      if(box){
        box.className = 'ex-msg';
        box.innerHTML = 'در حال استخراج دسته‌به‌دسته… تا یک دقیقه طول می‌کشد. '
          + 'دانلود خودکار شروع می‌شود؛ این پیام را نبند.'
          + '<br>اگر شروع نشد — مثلاً اگر Internet Download Manager پنجرهٔ خودش را '
          + 'باز کرد و دانلود را قاپید — '
          + '<a href="' + url + '">این لینک را دستی باز کن</a>.';
      }
      // لینک موقت با کلیک، به‌جای window.location: اگر دانلود رهگیری شود
      // (IDM پاسخ application/zip را می‌قاپد و ۲۰۴ برمی‌گرداند) ناوبری
      // window.location صفحهٔ داشبورد را به یک صفحهٔ خالی می‌برد.
      const a = document.createElement('a');
      a.href = url; a.rel = 'noopener';
      document.body.appendChild(a); a.click(); a.remove();
    });
  }

  if(TAB === 'scan'){
    initPicker('scanCity',
      () => CITIES.map(c => ({key: c.id, label: c.name,
              hint: c.top ? 'شهر اصلی' : c.slug,
              search: (c.name + ' ' + c.slug).toLowerCase()})),
      key => { SF.city = key; paint(); });
    initPicker('scanCat',
      () => CATS.map(c => ({key: c.slug, label: c.name, hint: c.path,
              search: (c.path + ' ' + c.slug).toLowerCase()})),
      key => { SF.category = key; paint(); });
    const sw = (id, fn) => { const el = document.getElementById(id); if(el) fn(el); };
    sw('scq', el => {
      el.onchange = e => { SF.q = e.target.value; };
      el.onkeydown = e => { if(e.key === 'Enter'){ SF.q = e.target.value; runScan(); } };
    });
    sw('scpages', el => el.onchange = e => { SF.pages = +e.target.value; });
    sw('scminn', el => el.onchange = e => { SF.min_n = +e.target.value; });
    sw('scmargin', el => el.onchange = e => { SF.min_margin = +e.target.value || 0; });
    sw('scgroups', el => el.onchange = e => { SF.max_groups = Math.max(1, +e.target.value || 1); });
    sw('scref', el => el.onchange = e => { SF.use_ref = e.target.checked; });
    sw('scgo', el => el.onclick = () => runScan());
  }
}

/* ================= تب فرصت‌ها (اسکن دسته‌ای) ================= */
// تفاوت این تب با «کاوش آزاد»: کاوش فقط آگهی‌ها را می‌آورد و تو خودت باید
// بفهمی کدام به کدام محصول تعلق دارد. اینجا فیلتر را می‌دهی و ابزار
//   ۱) خودش آگهی‌ها را به مدل‌های محصول تفکیک می‌کند،
//   ۲) برای هر مدل خودش قیمت واقعی را از سایت مرجع پیدا می‌کند،
//   ۳) و می‌گوید خرید کدام سودده است.
function scanQS(){
  const p = new URLSearchParams();
  p.set('city', SF.city || '1');
  if(SF.category) p.set('category', SF.category);
  if(SF.q) p.set('q', SF.q);
  p.set('pages', SF.pages);
  p.set('min_n', SF.min_n);
  p.set('min_margin', SF.min_margin);
  p.set('max_groups', SF.max_groups);
  p.set('top', SF.top);
  if(!SF.use_ref) p.set('no_ref', '1');
  return p.toString();
}

const REF_TAG = {
  ok:         ['✓ تأییدشده', 'b-buy'],
  unverified: ['? تأییدنشده', 'b-unk'],
  none:       ['× بی‌مرجع', 'b-unk'],
  off:        ['– خاموش', 'b-unk'],
};

function renderScan(){
  if(!CAN_POLL){
    return `<div class="card"><h2>فرصت‌ها</h2>
      <div class="ex-empty">این تب به سرور محلی نیاز دارد — اسکن دسته‌ای به
      دریافت زنده از دیوار و سایت مرجع وابسته است.<br><br>
      اجرا کن: <code class="ltr">run.bat</code> یا
      <code class="ltr">python divar_tracker.py --serve</code><br>
      بعد <code class="ltr">http://127.0.0.1:8777</code> را باز کن — نه فایل
      <code class="ltr">report.html</code> را با دابل‌کلیک.</div></div>`;
  }
  const busy = SCAN_BUSY;
  return `
  <div class="card">
    <h2>فرصت‌ها <span class="tag">دسته را بده، خودش همه را چک می‌کند</span>
      ${CITIES.length ? `<span class="tag">${fa(CITIES.length)} شهر</span>` : ''}
      ${CATS.length ? `<span class="tag">${fa(CATS.length)} دسته</span>` : ''}
    </h2>
    <div class="notes">
      برای هر گروه محصول، <b>مبنای سود میانهٔ بازار دیوار</b> است — نه قیمت
      سایت مرجع. سایت مرجع (ترب) فقط «سقف فروشگاهی» و «تأیید متقابل» است،
      چون قیمت فروشگاه ثبت‌شده را می‌دهد نه قیمتی که تو می‌توانی بفروشی.
      اگر تطبیق خودکار شکست بخورد، گروه با برچسب «تأییدنشده» ادامه می‌دهد و
      هیچ عددی جعل نمی‌شود.
    </div>
    <div class="ex-grid">
      ${pickerHTML('scanCity', 'شهر', 'جست‌وجوی شهر…', cityLabel(SF.city))}
      ${pickerHTML('scanCat', 'دسته‌بندی', 'جست‌وجوی دسته… (خالی = همه)', catLabel(SF.category))}
      <div class="pick"><label>متن جست‌وجو (اختیاری)</label>
        <input type="text" id="scq" placeholder="مثلاً آیفون ۱۳" value="${esc(SF.q)}"></div>
      <div class="pick"><label>تعداد صفحه</label>
        <select id="scpages" style="width:100%">
          ${[1,2,3,4,5,6].map(n => `<option value="${n}" ${SF.pages===n?'selected':''}>${fa(n)} صفحه</option>`).join('')}
        </select></div>
      <div class="pick"><label>حداقل آگهی در هر محصول</label>
        <select id="scminn" style="width:100%">
          ${[2,3,4,5,6,8].map(n => `<option value="${n}" ${SF.min_n===n?'selected':''}>${fa(n)} آگهی</option>`).join('')}
        </select></div>
      <div class="pick"><label>آستانهٔ سود (٪)</label>
        <input type="number" id="scmargin" value="${SF.min_margin}" step="1"></div>
      <div class="pick"><label>سقف محصول‌های بررسی‌شده</label>
        <input type="number" id="scgroups" value="${SF.max_groups}" min="1" max="60"></div>
    </div>
    <div class="ex-actions">
      <button class="btn" id="scgo" ${busy?'disabled':''}>${busy?'<span class="spin"></span>در حال اسکن…':'اسکن کن'}</button>
      <label class="chk"><input type="checkbox" id="scref" ${SF.use_ref?'checked':''}> قیمت واقعی را از سایت مرجع بگیر</label>
      ${SCAN ? `<span class="tag">آخرین اسکن: ${fa(SCAN.elapsed_s || 0)} ثانیه · ${fa(SCAN.fetched || 0)} آگهی</span>` : ''}
    </div>
    <div id="scmsg"></div>
  </div>
  ${SCAN_ERR ? `<div class="err-box">${esc(SCAN_ERR)}</div>` : ''}
  ${SCAN ? renderScanResult() : (busy ? '' : `<div class="card"><div class="ex-empty">
      هنوز اسکنی اجرا نشده. یک دسته انتخاب کن و «اسکن کن» را بزن.<br><br>
      <b>چقدر طول می‌کشد:</b> هر محصول بررسی‌شده یک جست‌وجو + یک دریافت از
      سایت مرجع می‌خواهد (هرکدام حدود یک ثانیه). با سقف
      ${fa(SF.max_groups)} محصول، حدود ${fa(Math.ceil(SF.max_groups * 2.2))} ثانیه.
      نتیجه در دیتابیس کش می‌شود، پس اسکن دوم همان دسته تقریباً فوری است.
    </div></div>`)}`;
}

function renderScanResult(){
  const s = SCAN;
  const r = s.resolved || {};
  const gs = s.group_stats || {};
  const opps = s.opportunities || [];
  const flat = s.top_ads || [];
  const nBuy = opps.reduce((a,o) => a + (o.n_buy||0), 0);

  let h = `<div class="card">
    <h2>نتیجهٔ اسکن <span class="tag">${esc(s.label||'')}</span></h2>
    <div class="pf-grid">
      <div class="pf"><div class="h">آگهی دریافت‌شده</div><div class="v">${fa(s.fetched||0)}</div>
        <div class="s">${fa(s.n_priced||0)} قیمت‌دار</div></div>
      <div class="pf"><div class="h">محصول تفکیک‌شده</div><div class="v">${fa(s.groups||0)}</div>
        <div class="s">${fa(gs.accessory||0)} لوازم جانبی کنار رفت</div></div>
      <div class="pf"><div class="h">مرجع تأییدشده</div><div class="v">${fa(r.ok||0)}</div>
        <div class="s">${fa(r.unverified||0)} تأییدنشده · ${fa(r.none||0)} بی‌مرجع</div></div>
      <div class="pf ${nBuy?'best':''}"><div class="h">آگهی سودده</div><div class="v">${fa(nBuy)}</div>
        <div class="s">از ${fa(opps.length)} محصول</div></div>
    </div>
    <div class="notes" style="margin-top:10px">
      ${fa(gs.unkeyed||0)} آگهی بی‌هویت (بدون برند/مدل)،
      ${fa(gs.no_price||0)} بی‌قیمت،
      ${fa(gs.too_small||0)} گروه کوچک‌تر از حد —
      همه کنار گذاشته شدند. پرس‌وجو از مرجع:
      ${fa((s.refs||{}).lookups||0)} تازه، ${fa((s.refs||{}).cache_hits||0)} از کش.
    </div>
  </div>`;

  if(flat.length){
    h += `<div class="card"><h2>آگهی‌های خریدنی <span class="tag">از همهٔ محصول‌ها، مرتب بر اساس سود</span></h2>
      <div class="pf-grid">`;
    flat.forEach(x => {
      h += `<div class="pf ${x.confirmed?'best':''}">
        <div class="h">${esc(x.group_label||'')}</div>
        <div class="v marg ${x.margin_pct>=0?'pos':'neg'}">${pct(x.margin_pct)}</div>
        <div class="s">خرید ${moneyS(x.buy)} → فروش ${moneyS(x.sell)}
          · ${esc(x.condition_label||'')} · اطمینان ${esc(x.confidence||'')}</div>
        <div class="s">${esc((x.title||'').slice(0,70))}</div>
        <div class="refrow">
          ${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">صفحهٔ آگهی ↗</a>` : ''}
          <span class="badge ${VERDICT_CLS[x.verdict]||''}">${esc(x.verdict)}</span>
        </div>
        ${x.caveat ? `<div class="s">⚠ ${esc(x.caveat)}</div>` : ''}
      </div>`;
    });
    h += `</div></div>`;
  }

  if(opps.length){
    h += `<div class="card"><h2>تفکیک محصول‌ها</h2>
      <div class="t-wrap"><table><thead><tr>
        <th>محصول</th><th>آگهی</th><th>میانهٔ بازار</th><th>بهترین سود</th>
        <th>سودده</th><th>مرجع قیمت</th><th>وضعیت مرجع</th>
      </tr></thead><tbody>`;
    opps.forEach(o => {
      const [tag, cls] = REF_TAG[o.ref.status] || ['—','b-unk'];
      const rname = o.ref.name ? esc(String(o.ref.name).slice(0,34)) : '';
      const rmed = o.ref.median ? moneyS(o.ref.median) : '—';
      h += `<tr>
        <td><b>${esc(o.label)}</b><div class="sub">${esc(o.kind==='key'?'هویت محصول':'خوشهٔ شباهتی')}
          ${o.condition_label?(' · '+esc(o.condition_label)):''}</div></td>
        <td>${fa(o.n)}<div class="sub">${fa(o.n_priced)} قیمت‌دار</div></td>
        <td>${moneyS(o.median)}</td>
        <td class="marg ${(o.best_margin||0)>=0?'pos':'neg'}">${o.best_margin==null?'—':pct(o.best_margin)}</td>
        <td>${o.n_buy ? `<span class="badge b-buy">${fa(o.n_buy)}</span>` : '<span class="sub">—</span>'}
          ${o.n_suspicious ? `<span class="badge b-susp">${fa(o.n_suspicious)} مشکوک</span>` : ''}</td>
        <td>${rname}${rmed!=='—'?`<div class="sub">میانه ${rmed}${o.ref.n_priced?(' · '+fa(o.ref.n_priced)+' پیشنهاد'):''}</div>`:''}
          ${o.ref.query?`<div class="sub">کوئری: ${esc(o.ref.query)}</div>`:''}</td>
        <td><span class="badge ${cls}">${tag}</span>
          ${o.ref.reason && o.ref.status!=='ok'?`<div class="sub">${esc(o.ref.reason)}</div>`:''}
          ${o.ref.url?`<div class="sub"><a href="${esc(o.ref.url)}" target="_blank" rel="noopener">ترب ↗</a></div>`:''}</td>
      </tr>`;
    });
    h += `</tbody></table></div>
      <div class="notes" style="margin-top:9px">
        «سودده» فقط شامل آگهی‌هایی است که حکم «ارزش دارد» گرفتند.
        «مشکوک» یعنی عدد سود درست است ولی باورش سخت — آگهی طعمه، کالای
        معیوب، یا قیمت اقساطی. آگهی طعمه و معاملهٔ واقعی از روی قیمت قابل
        تفکیک نیستند، پس برچسب می‌خورند و تصمیم به تو می‌رسد.
      </div></div>`;
  } else {
    h += `<div class="card"><div class="ex-empty">
      هیچ محصولی با حداقل ${fa(SF.min_n)} آگهی پیدا نشد. صفحات بیشتری اسکن کن،
      فیلتر را بازتر کن، یا «حداقل آگهی در هر محصول» را کم کن.
    </div></div>`;
  }
  return h;
}

async function runScan(){
  if(SCAN_BUSY) return;
  SCAN_BUSY = true; SCAN_ERR = null; SCAN_STARTED = Date.now();
  const box0 = document.getElementById('scmsg');
  if(box0){ box0.className = 'ex-msg';
    box0.textContent = 'در حال اسکن… این صفحه را نبند. (دیوار + سایت مرجع)'; }
  paint();
  try{
    const r = await fetch('api/scan?' + scanQS(), {cache:'no-store'});
    const d = await r.json();
    if(d.error) throw new Error(d.error);
    SCAN = d;
    // فهرست تخت خریدنی‌ها را سمت سرور نساخته‌ایم؛ اینجا از گروه‌ها می‌سازیم
    // تا با همان ترتیبی که کاربر می‌بیند یکی باشد.
    const rows = [];
    (d.opportunities||[]).forEach(o => (o.buys||[]).forEach(x => rows.push(
      Object.assign({}, x, {group_label: o.label, ref_status: o.ref.status, confirmed: true}))));
    rows.sort((a,b) => (b.margin_pct||0) - (a.margin_pct||0));
    SCAN.top_ads = rows.slice(0, SF.top);
  }catch(e){
    SCAN_ERR = 'اسکن ناموفق: ' + (e.message || e);
  }finally{
    SCAN_BUSY = false;
    paint();
  }
}

function soft(){ paint(); }

let left = REFRESH;
function tick(){  const cd = document.getElementById('cd');
  if(cd) cd.textContent = left > 0 ? fa(left) + ' ثانیه' : 'در حال دریافت…';
  if(left-- <= 0){
    left = REFRESH;
    if(CAN_POLL) poll(); else location.reload();
  }
}
setInterval(tick, 1000);

let pollFails = 0;
async function poll(){
  try{
    const r = await fetch('api/data', {cache:'no-store'});
    if(!r.ok) throw new Error('HTTP ' + r.status);
    const nd = await r.json();
    Object.keys(nd).forEach(k => DATA[k] = nd[k]);
    // قیمت‌ها عوض شده‌اند، پس حکم‌های سود هم باید از نو حساب شوند. تحلیل
    // روی دیتابیس محلی است و ارزان؛ ولی در paint بعدی یک‌بار بیشتر اجرا نمی‌شود.
    PROFIT = null; PROFIT_FOR = null;
    pollFails = 0;
    if(OFFLINE){ OFFLINE = false; paint(); return; }
    soft();
  }catch(e){
    // رفرش نکن — اگر سرور مرده باشد، رفرش فقط حلقهٔ بی‌پایان می‌سازد.
    if(++pollFails === 2){ OFFLINE = true; paint(); }
  }
}

render();
"""


def _script_safe_json(obj):
    """JSON that cannot break out of a <script> element.

    ``json.dumps`` leaves ``<``, ``>``, ``&`` and the line separators U+2028 /
    U+2029 untouched. A listing title is attacker-controlled text, so a title
    containing ``</script>`` would end the element early and turn the rest of
    the string into markup. Escaping to ``\\uXXXX`` keeps the value identical
    after parsing and removes every way out of the block.
    """
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(data, mode="file", refresh=30):
    payload = _script_safe_json(data)
    js = JS.replace("/*__DATA__*/", payload) \
           .replace("/*__MODE__*/", json.dumps(mode)) \
           .replace("/*__REFRESH__*/", str(int(refresh)))
    title = "پایش قیمت دیوار"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="fa" dir="rtl">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"<title>{title}</title>\n"
        "<style>" + CSS + "</style>\n"
        "</head>\n<body>\n"
        '<div class="wrap"><div id="app"></div></div>\n'
        "<script>" + js + "</script>\n"
        "</body>\n</html>\n"
    )


# ----------------------------------------------------------------------------
# موتور اصلی
# ----------------------------------------------------------------------------
class Engine:
    def __init__(self, cfg, cfg_path):
        self.cfg = cfg
        self.cfg_path = cfg_path
        self.base = os.path.dirname(os.path.abspath(cfg_path))
        self.store = Store(self._path(cfg.get("database", "data/divar.db")))
        self.fetcher = Fetcher(use_system_proxy=bool(cfg.get("use_system_proxy", False)))
        self.report_path = self._path(cfg.get("report_file", "report.html"))
        self.latest = {}
        self.lock = threading.Lock()
        self.search_lock = threading.Lock()
        self.config_lock = threading.Lock()
        # اسکن دسته‌ای دقیقه‌ها طول می‌کشد. قفل جدا لازم است تا اسکنِ در جریان،
        # کاوش/جست‌وجوی معمولی داشبورد را قفل نکند (و برعکس) — ولی دو اسکن
        # هم‌زمان هم نباید سایت مرجع را با درخواست موازی بکوبند.
        self.scan_lock = threading.Lock()
        self.last_scan = {}
        self.cycle = 0
        self.last_error = None

    def _path(self, p):
        return p if os.path.isabs(p) else os.path.join(self.base, p)

    def run_once(self, open_browser=False):
        cities = load_cities(self.fetcher)
        self.cycle += 1
        now = datetime.now().astimezone()
        targets_out = []
        interval = int(self.cfg.get("interval_seconds", 120))
        any_ok = False
        for tgt in self.cfg.get("targets", []):
            name = tgt.get("name") or "بدون نام"
            print(f"\n[{to_fa_digits(self.cycle)}] هدف: {name}")
            city_ids, form_data, label, warnings = build_query(tgt, cities)
            for w in warnings:
                print("   ! " + w)
            print(f"   شهر: {[cities['id2name'].get(c, c) for c in city_ids]} | "
                  f"کوئری: {json.dumps(form_data, ensure_ascii=False)}")
            tgt_out = {"name": name, "warnings": warnings, "ads": [], "stats": compute_stats([]),
                       "history": [], "events": [], "error": None,
                       "query_label": self._query_label(form_data, cities, city_ids)}
            try:
                ads, pages = fetch_listings(
                    self.fetcher, city_ids, form_data,
                    max_pages=tgt.get("max_pages", self.cfg.get("max_pages", 3)),
                    delay=float(self.cfg.get("request_delay_seconds", 1.2)),
                    target_name=name)
                stats = compute_stats(ads)
                events = self.store.save(name, ads, stats, pages, ok=True)
                any_ok = True
                print(f"   ✓ {to_fa_digits(len(ads))} آگهی، "
                      f"{to_fa_digits(stats['n_priced'])} قیمت‌دار | "
                      f"کمترین {money_short(stats['min'])} | میانه {money_short(stats['median'])}"
                      f" | بیشترین {money_short(stats['max'])}")
                if events:
                    print(f"   ⚡ {to_fa_digits(len(events))} تغییر قیمت ثبت شد")

                first_seen = self.store.first_seen_map(name)
                now_iso = iso(now)
                new_cut = (now - timedelta(minutes=max(30, interval * 2))).isoformat()
                for a in ads:
                    fs, cnt = first_seen.get(a["token"], (now_iso, 1))
                    a["first_seen"] = fs
                    a["seen_count"] = cnt
                    a["is_new"] = bool(fs and fs >= new_cut)
                for e in events:
                    e["url"] = POST_BASE + e["token"]
                tgt_out.update({"ads": ads, "stats": stats,
                                "history": self.store.history(name),
                                "events": events + self.store.recent_events(name, 30)})
            except Exception as e:
                self.last_error = str(e)
                print(f"   ✗ خطا: {e}")
                tgt_out["error"] = str(e)
                self.store.save(name, [], compute_stats([]), 0, ok=False)
                tgt_out["history"] = self.store.history(name)
            targets_out.append(tgt_out)

        if any_ok:
            self.last_error = None
        payload = {
            "updated_at": iso(now),
            "cycle": self.cycle,
            "interval": interval,
            "requests": self.fetcher.requests,
            "errors": self.fetcher.errors,
            "last_error": self.last_error,
            "stale": bool(self.last_error),
            "targets": targets_out,
        }
        with self.lock:
            self.latest = payload
        with open(self.report_path, "w", encoding="utf-8") as f:
            f.write(render_html(payload, mode="serve" if self.cfg.get("_serve") else "file",
                                refresh=interval))
        print(f"   → گزارش ذخیره شد: {self.report_path}")
        if open_browser:
            try:
                webbrowser.open("file:///" + self.report_path.replace("\\", "/"))
            except Exception:
                pass
        return payload

    @staticmethod
    def _query_label(form_data, cities, city_ids):
        parts = []
        cat = (form_data.get("category") or {}).get("str", {}).get("value")
        if cat and cat != "ROOT":
            parts.append(cat)
        qq = (form_data.get("query") or {}).get("str", {}).get("value")
        if qq:
            parts.append(f"«{qq}»")
        pr = (form_data.get("price") or {}).get("number_range") or {}
        if pr:
            lo = pr.get("minimum") or ""
            hi = pr.get("maximum") or ""
            if lo or hi:
                parts.append(f"قیمت {money_short(int(lo)) if lo else '—'} تا {money_short(int(hi)) if hi else '—'}")
        cities_txt = "، ".join(cities["id2name"].get(c, c) for c in city_ids)
        if cities_txt:
            parts.append(cities_txt)
        return " · ".join(parts)

    def watch(self):
        interval = int(self.cfg.get("interval_seconds", 120))
        first = True
        while True:
            try:
                self.run_once(open_browser=bool(self.cfg.get("open_browser", False)) and first)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                self.last_error = str(e)
                print(f"خطای غیرمنتظره در چرخه: {e}")
            first = False
            jitter = random.uniform(0, min(8, interval * 0.08))
            wait = interval + jitter
            print(f"   … دریافت بعدی تا {to_fa_digits(int(wait))} ثانیه دیگر (Ctrl+C برای توقف)")
            try:
                time.sleep(wait)
            except KeyboardInterrupt:
                raise


# ----------------------------------------------------------------------------
# وب‌سرور محلی (اختیاری)
# ----------------------------------------------------------------------------
def ads_to_csv(ads):
    """CSV با BOM تا اکسل فارسی را درست باز کند."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["عنوان", "قیمت (تومان)", "قیمت خام", "وضعیت", "محله", "شهر",
                "دسته", "لینک", "اولین مشاهده"])
    for a in ads:
        w.writerow([a.get("title", ""), a.get("price", ""), a.get("price_raw", ""),
                    a.get("top_text", ""), a.get("district", ""), a.get("city", ""),
                    a.get("category", ""), a.get("url", ""), a.get("first_seen", "")])
    return "\ufeff" + buf.getvalue()


ZIP_README = (
    "خروجی دسته‌بندی‌شدهٔ دیوار\r\n"
    "=========================\r\n\r\n"
    "برای هر دسته یک فایل CSV جدا ساخته شده و نام فایل همان اسلاگ دسته است.\r\n"
    "فایل _summary.csv خلاصهٔ آماری همهٔ دسته‌ها را دارد.\r\n\r\n"
    "ستون‌های _summary.csv\r\n"
    "  دسته / اسلاگ        نام فارسی و اسلاگ انگلیسی دسته\r\n"
    "  تعداد               کل آگهی‌های استخراج‌شده\r\n"
    "  قیمت‌دار             آگهی‌هایی که قیمت عددی داشتند (توافقی و بدون قیمت حذف)\r\n"
    "  کمینه معتبر          ارزان‌ترین آگهی پس از حذف دادهٔ پرت\r\n"
    "  میانه                میانهٔ قیمت\r\n"
    "  بیشینه معتبر         گران‌ترین آگهی پس از حذف دادهٔ پرت\r\n\r\n"
    "«معتبر» یعنی داخل فاصلهٔ ۱٫۵ برابر دامنهٔ چارکی، حساب‌شده در مقیاس\r\n"
    "لگاریتمی. قیمت در دیوار چوله و لگ‌نرمال است؛ در مقیاس خطی کران پایین\r\n"
    "منفی در می‌آید و آگهی‌های طعمه (مثلاً ۱٬۰۰۰ تومان) هرگز حذف نمی‌شوند.\r\n"
    "اگر می‌خواهی عدد خام را ببینی، ستون «قیمت (تومان)» در CSV هر دسته است.\r\n\r\n"
    "همهٔ فایل‌ها با BOM ذخیره شده‌اند تا اکسل فارسی را درست نشان دهد.\r\n"
    "منبع: api.divar.ir — قیمت‌ها لحظه‌ای هستند و ممکن است تا الان عوض شده باشند.\r\n"
)


def probe_port_owner(host, port, timeout=1.2):
    """
    پورت را بزن و ببین صاحبش خودمان هستیم یا برنامهٔ دیگری.

    این تفکیک لازم است چون دو حالتِ کاملاً متفاوت یک پیام خطای یکسان می‌دهند:

      «سرور از قبل بالاست»  →  نباید نمونهٔ دوم بالا بیاید. فقط مرورگر را باز کن.
      «برنامهٔ دیگری پورت را گرفته»  →  باید پورت دیگری برداریم.

    بدون این، دوبار کلیک روی run.bat یک traceback خام
    (`OSError: [WinError 10048] address already in use`) نشان می‌دهد و کاربر
    فکر می‌کند ابزار خراب است.

    خروجی: "self" / "other" / "unknown"
    """
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(f"http://{host}:{port}/api/data", timeout=timeout) as r:
            return "self" if r.headers.get("X-Divar-Tracker") == "1" else "other"
    except urllib.error.HTTPError as e:
        hdr = getattr(e, "headers", None) or {}
        return "self" if hdr.get("X-Divar-Tracker") == "1" else "other"
    except Exception:
        return "unknown"


def start_server(engine, port, host="127.0.0.1"):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    def q1(qs, key, default=None):
        v = qs.get(key)
        return v[0] if v and v[0] != "" else default

    def qint(qs, key):
        v = q1(qs, key)
        try:
            return int(v) if v is not None else None
        except ValueError:
            return None

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass                      # درخواست‌های عادی را ساکت کن

        def log_error(self, fmt, *args):
            # ولی خطاها را هرگز ساکت نکن. در همین پروژه یک هدر با مقدار فارسی
            # پاسخ را خراب می‌کرد و چون همهٔ لاگ‌ها خاموش بود هیچ اثری دیده نمی‌شد.
            try:
                print("   ! HTTP: " + (fmt % args), flush=True)
            except Exception:
                pass

        def _send(self, code, body, ctype, extra=None):
            b = body.encode("utf-8") if isinstance(body, str) else body
            hdrs = [("Content-Type", ctype), ("Content-Length", str(len(b))),
                    ("Cache-Control", "no-store"),
                    # امضای خودمان. `start_server` با همین هدر می‌فهمد پورتی که
                    # اشغال است صاحبش خودمان هستیم یا برنامهٔ دیگری.
                    ("X-Divar-Tracker", "1")]
            for k, v in (extra or {}).items():
                # send_header مقدار را با latin-1 کد می‌کند؛ مقدار غیرلاتین استثنا می‌اندازد.
                # اگر همین‌جا بترکد، except بیرونی یک پاسخ دوم روی همان بافر می‌نویسد و
                # پاسخ نهایی (۲۰۰ + بدنه) خراب می‌شود. پس همین‌جا بی‌خطرش کن.
                try:
                    str(v).encode("latin-1")
                    hdrs.append((k, str(v)))
                except UnicodeEncodeError:
                    hdrs.append((k, str(v).encode("latin-1", "replace").decode("latin-1")))
            self.send_response(code)
            for k, v in hdrs:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str),
                       "application/json; charset=utf-8")

        def _search_params(self, qs):
            return dict(
                city_id=q1(qs, "city"),
                category=q1(qs, "category"),
                query=q1(qs, "q"),
                pages=max(1, min(8, qint(qs, "pages") or 2)),
                price_min=qint(qs, "price_min"),
                price_max=qint(qs, "price_max"),
                has_photo=bool(q1(qs, "has_photo")),
            )

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            path, qs = u.path, urllib.parse.parse_qs(u.query)

            if path in ("/", "/index.html", "/report.html"):
                try:
                    with open(engine.report_path, encoding="utf-8") as f:
                        self._send(200, f.read(), "text/html; charset=utf-8")
                except Exception as e:
                    self._send(500, f"خطا: {e}", "text/plain; charset=utf-8")

            elif path == "/api/data":
                with engine.lock:
                    data = engine.latest
                self._json(data or {})

            elif path == "/api/cities":
                try:
                    cities = load_cities(engine.fetcher)
                    self._json({"cities": city_options(engine.fetcher)})
                except Exception as e:
                    self._json({"error": str(e)}, 500)

            elif path == "/api/categories":
                cats = category_options()
                self._json({"categories": cats, "count": len(cats)})

            elif path == "/api/search":
                p = self._search_params(qs)
                try:
                    with engine.search_lock:
                        cities = load_cities(engine.fetcher)
                        res = explorer_search(engine.fetcher, cities, **p)
                    cat_name = next((c["name"] for c in category_options()
                                     if c["slug"] == p["category"]), p["category"] or "همه")
                    for a in res["ads"]:
                        a["category"] = cat_name
                    self._json(res)
                except Exception as e:
                    self._json({"error": str(e)}, 500)

            elif path == "/api/export":
                p = self._search_params(qs)
                fmt = (q1(qs, "format") or "csv").lower()
                try:
                    with engine.search_lock:
                        cities = load_cities(engine.fetcher)
                        res = explorer_search(engine.fetcher, cities, **p)
                    stamp = datetime.now().strftime("%Y%m%d-%H%M")
                    cc = load_cities(engine.fetcher)
                    city_id = str(p["city_id"]) if p["city_id"] else ""
                    city_slug = (cc["id2slug"].get(city_id) or "tehran") if city_id else "tehran"
                    city_name = (cc["id2name"].get(city_id) or city_slug) if city_id else "tehran"
                    cat_slug = p["category"] or "all"
                    cat_name = next((c["name"] for c in category_options()
                                     if c["slug"] == p["category"]), cat_slug)
                    # نام فایل در هدر باید ASCII باشد؛ نام فارسی با filename* (RFC 5987) می‌آید.
                    base = re.sub(r"[^A-Za-z0-9._-]+", "-",
                                  f"divar-{city_slug}-{cat_slug}-{stamp}").strip("-")
                    friendly = urllib.parse.quote(f"{city_name}-{cat_name}-{stamp}")

                    def disp(ext):
                        return (f'attachment; filename="{base}.{ext}"; '
                                f"filename*=UTF-8''{friendly}.{ext}")

                    if fmt == "json":
                        body = json.dumps({"query": res["label"], "stats": res["stats"],
                                           "ads": res["ads"]}, ensure_ascii=False, indent=1)
                        self._send(200, body, "application/json; charset=utf-8",
                                   {"Content-Disposition": disp("json")})
                    else:
                        self._send(200, ads_to_csv(res["ads"]), "text/csv; charset=utf-8",
                                   {"Content-Disposition": disp("csv")})
                except Exception as e:
                    self._send(500, f"خطا: {e}", "text/plain; charset=utf-8")

            elif path == "/api/export-all":
                # استخراج دسته‌بندی‌شده: یک ZIP با یک CSV جدا برای هر دسته + خلاصهٔ آماری.
                city_id = q1(qs, "city") or "1"
                root = q1(qs, "root")
                pages = max(1, min(3, qint(qs, "pages") or 1))
                limit = max(1, min(120, qint(qs, "limit") or 45))
                try:
                    import csv as _csv
                    import io as _io
                    import zipfile

                    cities = load_cities(engine.fetcher)
                    leaves = leaf_categories(root)[:limit]
                    if not leaves:
                        self._send(400, "دسته‌ای برای استخراج پیدا نشد", "text/plain; charset=utf-8")
                        return
                    name_of = {c["slug"]: c["name"] for c in category_options()}
                    buf = _io.BytesIO()
                    summary, ok, failed = [], 0, []
                    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                        for slug in leaves:
                            try:
                                with engine.search_lock:
                                    res = explorer_search(engine.fetcher, cities, city_id,
                                                          slug, None, pages, None, None, None,
                                                          delay=0.35)
                            except Exception:
                                failed.append(slug)
                                continue
                            ads = res["ads"]
                            if not ads:
                                continue
                            cname = name_of.get(slug, slug)
                            for a in ads:
                                a["category"] = cname
                            z.writestr(f"{slug}.csv", ads_to_csv(ads))
                            st = res["stats"]
                            summary.append([cname, slug, st["n"], st["n_priced"],
                                            st["min_valid"], st["median"], st["max_valid"]])
                            ok += 1
                        sbuf = _io.StringIO()
                        w = _csv.writer(sbuf)
                        w.writerow(["دسته", "اسلاگ", "تعداد", "قیمت‌دار",
                                    "کمینه معتبر", "میانه", "بیشینه معتبر"])
                        w.writerows(summary)
                        z.writestr("_summary.csv", "\ufeff" + sbuf.getvalue())
                        z.writestr("_readme.txt", ZIP_README)

                    stamp = datetime.now().strftime("%Y%m%d-%H%M")
                    city_slug = cities["id2slug"].get(str(city_id), "city")
                    city_name = cities["id2name"].get(str(city_id), city_slug)
                    base = re.sub(r"[^A-Za-z0-9._-]+", "-",
                                  f"divar-{city_slug}-{root or 'all'}-{stamp}").strip("-")
                    friendly = urllib.parse.quote(f"{city_name}-{root or 'همه دسته‌ها'}-{stamp}")
                    self._send(200, buf.getvalue(), "application/zip", {
                        "Content-Disposition":
                            f'attachment; filename="{base}.zip"; '
                            f"filename*=UTF-8''{friendly}.zip",
                        "X-Categories": str(ok),
                        "X-Failed": str(len(failed)),
                    })
                except Exception as e:
                    self._send(500, f"خطا: {e}", "text/plain; charset=utf-8")

            elif path == "/api/profit":
                # تحلیل سود زنده روی آخرین آگهی‌های ذخیره‌شدهٔ یک هدف.
                name = q1(qs, "target")
                if not name:
                    with engine.lock:
                        data = engine.latest or {}
                    ts = data.get("targets") or []
                    name = ((ts[0] or {}).get("name")) if ts else None
                if not name:
                    self._json({"error": "هیچ هدفی برای تحلیل نیست — اول یک هدف پایش کن"}, 404)
                    return
                overrides = {}
                for kv in (q1(qs, "assume") or "").split(","):
                    kv = kv.strip()
                    if "=" not in kv:
                        continue
                    k, v = kv.split("=", 1)
                    try:
                        v = float(v)
                    except ValueError:
                        pass
                    overrides[k.strip()] = v
                try:
                    with engine.config_lock:
                        res = analyze_target(engine, engine.cfg, name, overrides)
                    if res is None:
                        self._json({"error": "هدف «%s» در کانفیگ نیست — تحلیل سود فقط "
                                             "برای هدف‌های پایش‌شده کار می‌کند" % name}, 404)
                        return
                    res.pop("target_obj", None)
                    # کهنگی مرجع از خودِ کانفیگ خوانده می‌شود، نه از خروجی تحلیل،
                    # چون خروجی تحلیل `fetched_at` را حفظ نمی‌کند.
                    t = _find_target(engine.cfg, name)
                    raw = refs_of(t) if t else {}
                    res["refs_stale"] = {k: ref_is_stale(v) for k, v in raw.items()}
                    res["refs_fetched_at"] = {k: v.get("fetched_at") for k, v in raw.items()}
                    res["analyzed_at"] = datetime.now().isoformat(timespec="seconds")
                    self._json(res)
                except Exception as e:
                    self._json({"error": "تحلیل سود ناموفق: %s" % e}, 500)

            elif path == "/api/scan":
                # اسکن دسته‌ای: خودش محصول‌ها را تفکیک می‌کند و برای هرکدام
                # مرجع قیمت می‌پرسد. یک درخواست طولانی است (ده‌ها ثانیه).
                if not engine.scan_lock.acquire(blocking=False):
                    self._json({"error": "یک اسکن دیگر در جریان است — "
                                         "تا تمام‌شدنش صبر کن", "busy": True}, 409)
                    return
                try:
                    try:
                        min_margin = float(q1(qs, "min_margin"))
                    except (TypeError, ValueError):
                        min_margin = None
                    spec = {
                        "city": q1(qs, "city") or "tehran",
                        "category": q1(qs, "category"),
                        "query": q1(qs, "q"),
                        "price_min": qint(qs, "price_min"),
                        "price_max": qint(qs, "price_max"),
                        "pages": max(1, min(8, qint(qs, "pages") or 2)),
                        "min_n": qint(qs, "min_n"),
                        "min_margin": min_margin,
                        "max_groups": qint(qs, "max_groups"),
                        "max_refs": qint(qs, "max_refs"),
                        "top": qint(qs, "top"),
                        "use_ref": q1(qs, "no_ref") not in ("1", "true", "yes"),
                    }
                    with engine.config_lock:
                        cfg = engine.cfg
                    res = cmd_scan(cfg, engine.cfg_path, engine, spec,
                                   verbose=False)
                    with engine.lock:
                        engine.last_scan = res
                    # آگهی‌های خام هر گروه در پاسخ نمی‌آید — داشبورد فقط
                    # حکم‌ها و سطرهای تحلیل را لازم دارد و آگهی‌های خام
                    # بارِ پاسخ را چند برابر می‌کنند.
                    for o in (res.get("opportunities") or []):
                        o.pop("ads", None)
                    self._json(res)
                except Exception as e:
                    self._json({"error": "اسکن ناموفق: %s" % e}, 500)
                finally:
                    engine.scan_lock.release()

            elif path == "/api/torob-find":
                # جست‌وجوی ترب از داخل داشبورد. خروجی فقط پیشنهاد است؛
                # بایند‌کردن با /api/torob-bind و به‌صورت دستی انجام می‌شود.
                qq = q1(qs, "q")
                if not qq:
                    self._json({"error": "عبارت جست‌وجو لازم است"}, 400)
                    return
                stock = q1(qs, "stock")
                if stock not in ("new", "stock"):
                    stock = None
                try:
                    client = torob_client(engine.cfg)
                    prods, count = client.search_products(qq, stock_status=stock)
                    ranked = torob.rank_candidates(qq, prods)
                    self._json({"query": qq, "stock": stock, "total": count,
                                "count": len(ranked), "products": ranked[:12]})
                except Exception as e:
                    self._json({"error": "جست‌وجوی ترب ناموفق: %s" % e}, 502)

            else:
                self._send(404, "not found", "text/plain; charset=utf-8")

        def _bind_torob(self):
            """POST /api/torob-bind — بایند مرجع ترب به یک هدف."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            except Exception as e:
                self._json({"error": "بدنهٔ درخواست نامعتبر: %s" % e}, 400)
                return
            name = (payload.get("target") or "").strip()
            prk = (payload.get("prk") or "").strip()
            stock = payload.get("stock") or "stock"
            if stock not in ("new", "stock"):
                stock = "stock"
            if not name or not prk:
                self._json({"error": "«target» و «prk» لازم است"}, 400)
                return
            try:
                prk = torob.parse_prk(prk) or prk
            except Exception:
                pass
            try:
                client = torob_client(engine.cfg)
                ref = None
                try:
                    ref = client.reference(prk, stock=stock)
                except torob.TorobError as e:
                    ref = {"ok": True, "prk": prk, "stock": stock,
                           "stock_label": torob.STOCK_LABELS.get(stock, "نامشخص"),
                           "has_price": False, "name": None, "min": None,
                           "median": None, "max": None, "n_priced": 0,
                           "url": torob.web_url(prk),
                           "fetched_at": datetime.now().isoformat(timespec="seconds"),
                           "warning": str(e)}
                with engine.config_lock:
                    with open(engine.cfg_path, encoding="utf-8") as f:
                        cfg = json.load(f)
                    ok, err = save_ref(engine.cfg_path, cfg, name, stock, ref)
                    if ok:
                        engine.cfg["targets"] = cfg["targets"]
                if not ok:
                    self._json({"error": err}, 404)
                    return
                self._json({"ok": True, "target": name, "stock": stock, "ref": ref})
            except Exception as e:
                self._json({"error": "بایند مرجع ناموفق: %s" % e}, 500)

        def do_POST(self):
            u = urllib.parse.urlsplit(self.path)
            if u.path == "/api/torob-bind":
                self._bind_torob()
                return
            if u.path != "/api/targets":
                self._json({"error": "not found"}, 404)
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
                tgt = payload.get("target") or {}
                if not tgt.get("name"):
                    self._json({"error": "نام هدف لازم است"}, 400)
                    return
                with engine.config_lock:
                    with open(engine.cfg_path, encoding="utf-8") as f:
                        cfg = json.load(f)
                    names = [t.get("name") for t in cfg.get("targets", [])]
                    if tgt["name"] in names:
                        self._json({"error": "هدفی با این نام از قبل هست", "duplicate": True}, 409)
                        return
                    cfg.setdefault("targets", []).append(tgt)
                    with open(engine.cfg_path, "w", encoding="utf-8") as f:
                        json.dump(cfg, f, ensure_ascii=False, indent=2)
                    engine.cfg["targets"] = cfg["targets"]
                self._json({"ok": True, "targets": len(cfg["targets"])})
            except Exception as e:
                self._json({"error": str(e)}, 500)

    class Srv(ThreadingHTTPServer):
        # روی ویندوز SO_REUSEADDR اجازه می‌دهد دو پروسه هم‌زمان به یک پورت
        # بایند شوند — کاری که روی لینوکس ممکن نیست. `http.server` به‌صورت
        # پیش‌فرض `allow_reuse_address = 1` دارد، پس بدون این خط دوبار اجرای
        # ابزار دو نمونه می‌سازد که هر دو در یک دیتابیس می‌نویسند و تاریخچهٔ
        # قیمت را به‌هم می‌ریزند. با False، بایندِ دوم واقعاً شکست می‌خورد و
        # منطق تشخیص پایین می‌تواند تصمیم بگیرد.
        allow_reuse_address = False
        daemon_threads = True

    # ------------------------------------------------------------------
    # گرفتن پورت. اگر اشغال بود، ببین صاحبش خودمان هستیم یا نه.
    # ------------------------------------------------------------------
    srv = None
    first = port
    last = first + 10
    for cand in range(first, last + 1):
        try:
            srv = Srv((host, cand), H)
            port = cand
            break
        except OSError as e:
            owner = probe_port_owner(host, cand)
            if owner == "self":
                print(f"   ℹ داشبورد از قبل روی http://{host}:{cand} فعال است.")
                print("     نمونهٔ دوم بالا نیامد — همان صفحه را استفاده کن.")
                try:
                    webbrowser.open(f"http://{host}:{cand}")
                except Exception:
                    pass
                return None
            if cand >= last:
                print(f"   ✗ هیچ پورت آزادی در بازهٔ {first} تا {last} نبود "
                      f"({e.strerror or e}).")
                return None
            print(f"   ! پورت {cand} در اختیار برنامهٔ دیگری است — "
                  f"پورت {cand + 1} امتحان می‌شود.")
    if srv is None:
        return None

    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"   🌐 سرور محلی فعال: http://{host}:{port}")
    return srv


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# مرجع قیمت ترب و تحلیل سود
# ----------------------------------------------------------------------------
def torob_client(cfg):
    return torob.Torob(use_system_proxy=bool(cfg.get("use_system_proxy")))


def analysis_opts(cfg, overrides=None):
    """گزینه‌های تحلیل: پیش‌فرض ماژول ← config ← خط فرمان."""
    o = dict(profit.DEFAULT_OPTS)
    for k, v in (cfg.get("analysis") or {}).items():
        if k in o and v is not None:
            o[k] = v
    for k, v in (overrides or {}).items():
        if k in o and v is not None:
            o[k] = v
    return o


def refs_of(target):
    """
    بایندهای ترب یک هدف، کلید `new` / `stock`.

    هر بایند یک خروجی کامل `torob_ref.reference()` است که در config ذخیره
    شده — با قیمت‌ها و تاریخ دریافت. ذخیره‌کردن قیمت‌ها یعنی تحلیل سود بدون
    شبکه هم کار می‌کند و می‌شود دید مرجع از کجا آمده.
    """
    r = target.get("ref") or {}
    out = {}
    for k in ("new", "stock"):
        v = r.get(k)
        if isinstance(v, dict) and v.get("prk"):
            out[k] = v
    return out


def ref_is_stale(ref, hours=24):
    ts = (ref or {}).get("fetched_at")
    if not ts:
        return True
    try:
        return (datetime.now() - datetime.fromisoformat(ts)).total_seconds() > hours * 3600
    except Exception:
        return True


def _find_target(cfg, name):
    for t in cfg.get("targets") or []:
        if t.get("name") == name:
            return t
    return None


def save_ref(cfg_path, cfg, target_name, stock, ref):
    """بایند مرجع را در config.json همان هدف بنویس."""
    t = _find_target(cfg, target_name)
    if t is None:
        return False, f"هدفی با نام «{target_name}» پیدا نشد."
    t.setdefault("ref", {})[stock] = ref
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return True, None


def cmd_torob_find(cfg, query, stock, limit=12):
    """جست‌وجوی ترب و نمایش پیشنهادها برای انتخاب دستی."""
    client = torob_client(cfg)
    prods, count = client.search_products(query, stock_status=stock)
    ranked = torob.rank_candidates(query, prods)
    print(f"\n■ ترب — جست‌وجو: «{query}»"
          + (f"  [{torob.STOCK_LABELS.get(stock, '')}]" if stock else "")
          + f"\n  کل نتایج ترب: {count:,}   نمایش: {len(ranked)}")
    print("\n  %-6s %-16s %-30s %s" % ("امتیاز", "قیمت", "فروشگاه", "نام محصول"))
    print("  " + "-" * 96)
    for i, p in enumerate(ranked[:limit], 1):
        price = f"{p['price']:,}" if p.get("price") else "—"
        print("  %-6s %-16s %-30s %s" % (f"{p['score']:.3f}", price,
                                         (p.get("shop") or "")[:30],
                                         (p.get("name") or "")[:52]))
        print("         %s" % p["prk"])
    print("\n  توجه: امتیاز فقط یک راهنماست. جست‌وجوی ترب برای تطبیق دقیق "
          "قابل اعتماد نیست؛\n  محصول درست را خودت انتخاب کن و با --torob-set "
          "بایند کن.\n  بعد از انتخاب، قیمت‌های واقعی را با --torob-refresh بگیر.\n")
    return ranked


def cmd_torob_set(cfg, cfg_path, target_name, prk, stock, refresh=True):
    client = torob_client(cfg)
    ref = None
    if refresh:
        try:
            ref = client.reference(prk, stock=stock)
        except torob.TorobError as e:
            print(f"  ! دریافت قیمت از ترب ناموفق: {e}")
    if ref is None:
        ref = {"ok": True, "prk": prk, "stock": stock,
               "stock_label": torob.STOCK_LABELS.get(stock, "نامشخص"),
               "has_price": False, "name": None, "min": None, "median": None,
               "max": None, "n_priced": 0,
               "url": torob.web_url(prk),
               "fetched_at": datetime.now().isoformat(timespec="seconds")}
    ok, err = save_ref(cfg_path, cfg, target_name, stock, ref)
    if not ok:
        print("  ! " + err)
        return False
    print(f"\n  ✓ مرجع بایند شد به هدف «{target_name}» [{ref['stock_label']}]")
    print(f"    {ref.get('name') or prk}")
    if ref.get("has_price"):
        print("    کمینه: %s   میانه: %s   بیشینه: %s   (%d پیشنهاد قیمت‌دار)"
              % (f"{ref['min']:,}", f"{ref['median']:,}", f"{ref['max']:,}",
                 ref["n_priced"]))
    else:
        print("    ! این محصول در ترب هیچ پیشنهاد قیمت‌داری ندارد. "
              "مرجع ذخیره شد ولی در تحلیل استفاده نمی‌شود.")
    return True


def cmd_torob_refresh(cfg, cfg_path, only=None):
    client = torob_client(cfg)
    n = 0
    for t in cfg.get("targets") or []:
        if only and t.get("name") != only:
            continue
        for stock, ref in list(refs_of(t).items()):
            try:
                fresh = client.reference(ref["prk"], stock=stock)
            except torob.TorobError as e:
                print(f"  ! {t['name']} [{stock}]: {e}")
                continue
            t.setdefault("ref", {})[stock] = fresh
            n += 1
            print(f"  ✓ {t['name']} [{fresh['stock_label']}] → "
                  + (f"کمینه {fresh['min']:,} / میانه {fresh['median']:,}"
                     if fresh.get("has_price") else "بدون قیمت"))
    if n:
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"\n  {n} مرجع به‌روز شد.\n")
    return n


def cmd_torob_show(cfg):
    ts = cfg.get("targets") or []
    if not ts:
        print("  هیچ هدفی تعریف نشده.")
        return
    for t in ts:
        refs = refs_of(t)
        print(f"\n■ {t.get('name')}")
        if not refs:
            print("   (مرجع ترب بایند نشده — با --torob-find جست‌وجو و "
                  "با --torob-set بایند کن)")
            continue
        for stock, r in refs.items():
            stale = "  ⚠ کهنه" if ref_is_stale(r) else ""
            price = (f"کمینه {r['min']:,} / میانه {r['median']:,} / بیشینه {r['max']:,}"
                     if r.get("has_price") else "بدون قیمت")
            print(f"   [{r.get('stock_label') or stock}] {price}"
                  f"  ({r.get('n_priced')} پیشنهاد){stale}")
            print(f"      {(r.get('name') or '')[:70]}")
            print(f"      دریافت: {r.get('fetched_at')}")


def analyze_target(engine, cfg, target_name, overrides=None, refs_override=None):
    t = _find_target(cfg, target_name)
    if t is None:
        return None
    ads = engine.store.latest_ads(target_name)
    refs = refs_override if refs_override is not None else refs_of(t)
    res = profit.analyze(ads, refs, analysis_opts(cfg, overrides))
    res["target"] = target_name
    res["target_obj"] = t
    return res


def cmd_analyze(cfg, engine, target_name=None, overrides=None):
    names = ([target_name] if target_name
             else [t.get("name") for t in (cfg.get("targets") or [])])
    if not names:
        print("  هیچ هدفی تعریف نشده.")
        return 1
    for name in names:
        res = analyze_target(engine, cfg, name, overrides)
        if res is None:
            print(f"  ! هدف «{name}» پیدا نشد.")
            continue
        o, s = res["opts"], res["summary"]
        print(f"\n{'=' * 78}\n■ {name}")
        print(f"  آستانهٔ سود: {o['threshold_pct']:.0f}٪   "
              f"بافر ریسک: {o['risk_pct']:.0f}٪   کارمزد: {o['sell_fee_pct']:.0f}٪")

        for cond in ("new", "used", "unknown"):
            b = res["benchmarks"][cond]
            if not b["n"]:
                continue
            mark = "" if b["enough"] else "  (نمونه ناکافی — حکم داده نمی‌شود)"
            print(f"\n  ── {profit.CONDITION_LABELS[cond]}: "
                  f"{b['n']} آگهی، {b['n_priced']} قیمت‌دار{mark}")
            if b["benchmark"]:
                print(f"     مبنای فروش (میانهٔ معتبر دیوار): {b['benchmark']:,}")

        for stock, r in (res["refs"] or {}).items():
            if r.get("has_price"):
                print(f"  ── مرجع فروشگاهی ترب [{r.get('stock_label')}]: "
                      f"کمینه {r['min']:,} / میانه {r['median']:,}  "
                      f"({r.get('n_priced')} پیشنهاد)")

        for w in (res.get("bench_warnings") or []):
            print(f"\n  ⚠ {w}")

        print(f"\n  حکم: {s['n_buy']} ارزش دارد · {s['n_pass']} ارزش ندارد · "
              f"{s['n_suspicious']} مشکوک · {s['n_unknown']} نامشخص"
              f"   (از {s['n']} آگهی)")
        print(f"  مبنای حکم: {s['n_peer_basis']} آگهی از هم‌مدل‌های خودش · "
              f"{s['n_group_basis']} از کل گروه")

        if s["best"]:
            b = s["best"]
            print(f"\n  بهترین گزینه:  {b['margin_pct']:+.1f}٪  "
                  f"(خرید {b['buy']:,} → فروش {b['sell']:,}، سود {b['profit']:,})")
            print(f"    {b['title'][:66]}")
            print(f"    {b['url']}")

        top = [r for r in res["rows"] if r["verdict"] == "ارزش دارد"][:10]
        if top:
            print(f"\n  {'حاشیه':>8}  {'خرید':>14}  {'فروش':>14}  "
                  f"{'وضعیت':<8} {'اطمینان':<7} {'مبنا':<6} عنوان")
            print("  " + "-" * 104)
            for r in top:
                print("  %+7.1f%%  %14s  %14s  %-8s %-7s %-6s %s"
                      % (r["margin_pct"], f"{r['buy']:,}", f"{r['sell']:,}",
                         r["condition_label"], r["confidence"], r["basis"],
                         r["title"][:34]))
            for r in top:
                if r.get("caveat"):
                    print(f"     ⚠ {r['title'][:40]}: {r['caveat']}")

        if res.get("suspicious"):
            print(f"\n  ── نیازمند بررسی دستی ({s['n_suspicious']} آگهی) ──")
            print("     این‌ها سود بزرگ نشان می‌دهند ولی حکم «ارزش دارد» "
                  "نگرفتند.\n     آگهی طعمه و معاملهٔ واقعی از روی قیمت قابل "
                  "تفکیک نیستند؛ خودت بررسی کن.")
            for r in res["suspicious"][:8]:
                m = ("%+.0f%%" % r["margin_pct"]) if r.get("margin_pct") is not None else "—"
                print(f"     {m:>9}  خرید {(r['buy']):>14,}  {r['title'][:38]}")
                print(f"                {r['why'][:88]}")
                print(f"                {r['url']}")
    print()
    return 0


# ----------------------------------------------------------------------------
# اسکن دسته‌ای — «دسته را بده، خودش همه را چک کن»
# ----------------------------------------------------------------------------
def cmd_scan(cfg, cfg_path, engine, spec, overrides=None, verbose=True):
    """
    یک اسکن کامل: دریافت → تفکیک محصول → مرجع قیمت → حکم سود.

    مرجع‌ها در همان دیتابیس پروژه کش می‌شوند (`ref_cache`)، پس اجرای دوم
    تقریباً بدون شبکه تمام می‌شود.
    """
    import autoref as ar
    import scan as scan_mod

    cities = load_cities(engine.fetcher)
    provider, cache = None, None
    if spec.get("use_ref", True):
        # اگر ساخت کلاینت شکست بخورد، اسکن را نمی‌کشیم: تحلیل دیوار-تنها هنوز
        # کامل است و فقط «سقف فروشگاهی» را ندارد.
        try:
            client = torob_client(cfg)
            provider = ar.TorobProvider(client)
            cache = ar.RefCache(engine.store.path)
        except Exception as e:
            provider, cache = None, None
            if verbose:
                print(f"  ! سایت مرجع در دسترس نشد ({e}) — اسکن بدون مرجع ادامه می‌دهد.")
    opts = analysis_opts(cfg, overrides)

    if verbose:
        print("=" * 78)
        print(f"  اسکن دسته‌ای: {scan_mod.spec_label(spec, cities)}")
        print(f"  مرجع قیمت: "
              + (f"{provider.label} (کش ۲۴ ساعته)" if provider else "خاموش"))
        print("=" * 78)

    def progress(ev, p):
        if not verbose:
            return
        if ev == "fetched":
            print(f"  ↓ {to_fa_digits(p['ads'])} آگهی از "
                  f"{to_fa_digits(p.get('pages') or 0)} صفحه")
        elif ev == "grouped":
            gs = p.get("stats") or {}
            print(f"  ⌗ {to_fa_digits(p['groups'])} گروه محصول پیدا شد"
                  + (f"   (کنار گذاشته شد: "
                     f"{to_fa_digits(gs.get('accessory', 0))} لوازم جانبی، "
                     f"{to_fa_digits(gs.get('unkeyed', 0))} بی‌هویت، "
                     f"{to_fa_digits(gs.get('no_price', 0))} بی‌قیمت، "
                     f"{to_fa_digits(gs.get('too_small', 0))} گروه کوچک)"
                     if gs else ""))
        elif ev == "resolved":
            mark = {"ok": "✓", "unverified": "?", "none": "×", "off": "–"}.get(
                p.get("status"), "·")
            print(f"    [{to_fa_digits(p['i'])}/{to_fa_digits(p['total'])}] {mark} "
                  f"{p['label'][:44]}  {p.get('status')}")
        elif ev == "error":
            print(f"  ✗ {p.get('message')}")

    try:
        res = scan_mod.run_scan(engine.fetcher, cities, spec, opts,
                                provider=provider, cache=cache, progress=progress)
    finally:
        if cache is not None:
            cache.close()

    if not verbose:
        return res
    if res.get("error"):
        print(f"\n  ✗ {res['error']}\n")
        return res

    r = res["resolved"]
    print(f"\n  ── نتیجه ──")
    print(f"  {to_fa_digits(res['fetched'])} آگهی · "
          f"{to_fa_digits(res['n_priced'])} قیمت‌دار · "
          f"{to_fa_digits(res['groups'])} گروه · "
          f"مرجع: {to_fa_digits(r.get('ok', 0))} تأییدشده، "
          f"{to_fa_digits(r.get('unverified', 0))} تأییدنشده، "
          f"{to_fa_digits(r.get('none', 0))} بی‌مرجع  "
          f"({to_fa_digits(res['refs'].get('lookups', 0))} پرس‌وجو، "
          f"{to_fa_digits(res['refs'].get('cache_hits', 0))} از کش)")
    print(f"  زمان: {res['elapsed_s']} ثانیه")

    opps = res["opportunities"]
    if not opps:
        print("\n  هیچ گروهی با حداقل نمونه پیدا نشد. صفحات بیشتری اسکن کن "
              "(--pages) یا فیلتر را بازتر کن.\n")
        return res

    print(f"\n  ■ فرصت‌ها (مرتب‌شده: خرید تأییدشده اول)")
    print("  " + "-" * 108)
    print("  %-34s %5s %7s %8s %5s  %s"
          % ("گروه محصول", "آگهی", "میانه", "بهترین", "خرید", "مرجع"))
    print("  " + "-" * 108)
    for o in opps[:20]:
        ref = o["ref"]
        ref_txt = {"ok": "✓ " + (ref.get("name") or "")[:18],
                   "unverified": "? " + (ref.get("reason") or "")[:18],
                   "none": "× بدون مرجع",
                   "off": "– خاموش"}.get(ref["status"], ref["status"])
        m = o.get("best_margin")
        print("  %-34s %5s %7s %8s %5s  %s"
              % (o["label"][:34], to_fa_digits(o["n"]),
                 money_short(o["median"]),
                 ("%+.0f%%" % m) if m is not None else "—",
                 to_fa_digits(o["n_buy"]), ref_txt))

    flat = scan_mod.flat_opportunities(opps, top=spec.get("top", 20))
    if flat:
        print(f"\n  ■ آگهی‌های خریدنی (تخت، از همهٔ گروه‌ها)")
        print("  " + "-" * 108)
        for r in flat:
            print("  %+7.1f%%  خرید %14s → فروش %14s  %s"
                  % (r["margin_pct"], f"{r['buy']:,}", f"{r['sell']:,}",
                     r["title"][:40]))
            print(f"           {r['group_label'][:40]}  ·  {r['url']}")
    else:
        print("\n  هیچ آگهی‌ای با سود بالای آستانه پیدا نشد. "
              "برای دیدن موارد حاشیه‌ای آستانه را کم کن (--min-margin).")
    print()
    return res


DEFAULT_CONFIG = {
    "interval_seconds": 120,
    "max_pages": 3,
    "request_delay_seconds": 1.2,
    "report_file": "report.html",
    "database": "data/divar.db",
    "open_browser": True,
    "use_system_proxy": False,
    # فرض‌های تحلیل سود — همه در خروجی نمایش داده می‌شوند تا قابل حسابرسی باشند.
    # سود = میانهٔ معتبر بازار دیوار − کارمزد − بافر ریسک − هزینه‌ها − قیمت خرید.
    "analysis": {
        "threshold_pct": 10.0,   # زیر این درصد سود، خرید رد می‌شود
        "sell_fee_pct": 0.0,     # کارمزد فروش (دیوار برای فرد صفر است)
        "risk_pct": 8.0,         # بافر ریسک: خرابی، افت قیمت، وقت
        "shipping": 0,
        "promo": 0,
        "min_group": 3,          # حداقل آگهی هم‌وضعیت برای حکم دادن
    },
    "targets": [
        {"name": "آیفون ۱۳ — تهران", "url": "https://divar.ir/s/tehran/mobile-phones?q=آیفون ۱۳"},
        {"name": "پراید — تهران", "city": "tehran", "category": "cars", "query": "پراید"},
        {"name": "آپارتمان ۱۰۰ متری — تهران",
         "city": "tehran", "category": "apartment-sell", "price_min": 5000000000},
    ],
}


def load_config(path):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        print(f"کانفیگ پیش‌فرض ساخته شد: {path}")
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    # کلیدهای تازهٔ نسخه‌های بعدی را به کانفیگ‌های قدیمی اضافه کن، بدون
    # دست‌زدن به مقادیری که کاربر خودش تنظیم کرده. (بخش `analysis` این‌طور
    # به کانفیگ‌های موجود اضافه شد.)
    changed = False
    for k, v in DEFAULT_CONFIG.items():
        if k not in cfg:
            cfg[k] = json.loads(json.dumps(v))     # کپی عمیق
            changed = True
        elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
            for kk, vv in v.items():
                if kk not in cfg[k]:
                    cfg[k][kk] = vv
                    changed = True
    if changed:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
    return cfg


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="پایش زندهٔ قیمت آگهی‌های دیوار")
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--once", action="store_true", help="فقط یک بار دریافت کن")
    ap.add_argument("--watch", action="store_true", help="حلقهٔ بی‌پایان (پیش‌فرض)")
    ap.add_argument("--interval", type=int, help="فاصلهٔ دریافت به ثانیه")
    ap.add_argument("--pages", type=int, help="حداکثر صفحه برای هر هدف")
    ap.add_argument("--target", help="فقط هدفی با این نام")
    ap.add_argument("--serve", action="store_true", help="وب‌سرور محلی برای به‌روزرسانی بدون رفرش")
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--open", action="store_true", help="باز کردن گزارش در مرورگر")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="اعتبارسنجی کانفیگ و تست اتصال")
    ap.add_argument("--dump-query", action="store_true", help="نمایش کوئری ساخته‌شده بدون دریافت")
    ap.add_argument("--harvest-categories", action="store_true",
                    help="برداشت درخت دسته‌بندی‌های دیوار در data/categories.json")
    ap.add_argument("--max-cats", type=int, default=400, help="سقف تعداد دسته در برداشت")
    # --- مرجع قیمت ترب و تحلیل سود ---
    ap.add_argument("--torob-find", metavar="QUERY",
                    help="جست‌وجوی محصول در ترب و نمایش پیشنهادها برای بایند")
    ap.add_argument("--torob-set", metavar="TARGET",
                    help="بایند مرجع ترب به یک هدف (نیاز به --prk یا --torob-url)")
    ap.add_argument("--torob-url", help="URL صفحهٔ محصول ترب (جایگزین --prk)")
    ap.add_argument("--prk", help="شناسهٔ محصول ترب")
    ap.add_argument("--stock", choices=["new", "stock"],
                    help="وضعیت کالا در ترب: new (نو) یا stock (کارکرده)")
    ap.add_argument("--torob-refresh", action="store_true",
                    help="به‌روزرسانی قیمت همهٔ مراجع بایند‌شده")
    ap.add_argument("--torob-show", action="store_true", help="نمایش مراجع بایند‌شده")
    ap.add_argument("--analyze", action="store_true", help="تحلیل سود و حکم خرید")
    ap.add_argument("--assume", action="append", metavar="KEY=VAL",
                    help="بازنویسی فرض تحلیل، مثلاً --assume risk_pct=12")
    # --- اسکن دسته‌ای ---
    ap.add_argument("--scan", action="store_true",
                    help="اسکن یک دسته: تفکیک خودکار محصول + مرجع قیمت + حکم سود")
    ap.add_argument("--city", help="شهر برای اسکن (اسلاگ یا نام، پیش‌فرض tehran)")
    ap.add_argument("--category", help="اسلاگ دستهٔ دیوار، مثلاً mobile-phones")
    ap.add_argument("--q", metavar="QUERY", help="کوئری جست‌وجو برای اسکن")
    ap.add_argument("--price-min", type=int, help="کف قیمت فیلتر (تومان)")
    ap.add_argument("--price-max", type=int, help="سقف قیمت فیلتر (تومان)")
    ap.add_argument("--min-n", type=int,
                    help="حداقل آگهی قیمت‌دار در یک گروه محصول (پیش‌فرض ۳)")
    ap.add_argument("--min-margin", type=float,
                    help="آستانهٔ سود برای «ارزش دارد» (پیش‌فرض ۱۰)")
    ap.add_argument("--max-groups", type=int, help="سقف گروه‌های تحلیل‌شده (۴۰)")
    ap.add_argument("--max-refs", type=int, help="سقف پرس‌وجو از سایت مرجع (۶۰)")
    ap.add_argument("--top", type=int, help="تعداد فرصت‌های نمایش‌داده‌شده (۲۰)")
    ap.add_argument("--no-ref", action="store_true",
                    help="بدون سایت مرجع — تحلیل فقط با بازار دیوار")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.interval:
        cfg["interval_seconds"] = args.interval
    if args.pages:
        cfg["max_pages"] = args.pages
    if args.no_open:
        cfg["open_browser"] = False
    if args.open:
        cfg["open_browser"] = True
    cfg["_serve"] = bool(args.serve)

    # --- فرض‌های تحلیل از خط فرمان ---
    overrides = {}
    for pair in (args.assume or []):
        if "=" not in pair:
            print(f"  ! قالب --assume باید KEY=VAL باشد: {pair}")
            continue
        k, v = pair.split("=", 1)
        k, v = k.strip(), v.strip()
        if k not in profit.DEFAULT_OPTS:
            print(f"  ! کلید ناشناخته در --assume: {k}  "
                  f"(مجاز: {', '.join(profit.DEFAULT_OPTS)})")
            continue
        try:
            overrides[k] = float(v) if "." in v else int(v)
        except ValueError:
            print(f"  ! مقدار نامعتبر برای {k}: {v}")

    # --- مرجع ترب و تحلیل سود ---
    # این فرمان‌ها *قبل* از فیلتر --target اجرا می‌شوند. اگر بعد از آن بودند،
    # --torob-refresh نسخهٔ فیلترشدهٔ کانفیگ را روی دیسک می‌نوشت و بقیهٔ هدف‌ها
    # را بی‌سروصدا پاک می‌کرد.
    if args.torob_find:
        cmd_torob_find(cfg, args.torob_find, args.stock)
        return 0
    if args.torob_show:
        cmd_torob_show(cfg)
        return 0
    if args.torob_set:
        prk = args.prk or torob.parse_prk(args.torob_url or "")
        if not prk:
            print("  ! --prk یا --torob-url با URL معتبر ترب لازم است.")
            return 1
        ok = cmd_torob_set(cfg, args.config, args.torob_set, prk,
                           args.stock or "stock")
        return 0 if ok else 1
    if args.torob_refresh:
        cmd_torob_refresh(cfg, args.config, only=args.target)
        return 0
    if args.analyze:
        eng = Engine(cfg, args.config)
        try:
            return cmd_analyze(cfg, eng, args.target, overrides)
        finally:
            eng.store.close()

    if args.scan:
        spec = {
            "city": args.city or "tehran",
            "category": args.category,
            "query": args.q,
            "price_min": args.price_min,
            "price_max": args.price_max,
            "pages": args.pages,
            "min_n": args.min_n,
            "min_margin": args.min_margin,
            "max_groups": args.max_groups,
            "max_refs": args.max_refs,
            "top": args.top,
            "use_ref": not args.no_ref,
        }
        eng = Engine(cfg, args.config)
        try:
            res = cmd_scan(cfg, args.config, eng, spec, overrides)
            return 0 if res and res.get("ok") else 1
        finally:
            eng.store.close()

    if args.target:
        cfg["targets"] = [t for t in cfg.get("targets", []) if t.get("name") == args.target]
        if not cfg["targets"]:
            print(f"هدفی با نام «{args.target}» پیدا نشد.")
            return 1

    engine = Engine(cfg, args.config)

    if args.dump_query or args.selftest:
        cities = load_cities(engine.fetcher)
        for t in cfg.get("targets", []):
            city_ids, fd, label, warns = build_query(t, cities)
            print(f"\n■ {label}")
            print(f"  city_ids : {city_ids} -> {[cities['id2name'].get(c,c) for c in city_ids]}")
            print(f"  form_data: {json.dumps(fd, ensure_ascii=False)}")
            for w in warns:
                print(f"  ! {w}")
            if args.selftest:
                try:
                    resp = engine.fetcher.search(city_ids, fd, page=1)
                    n = len(extract_ads(resp, label))
                    print(f"  ✓ اتصال برقرار — {to_fa_digits(n)} آگهی در صفحهٔ اول")
                except Exception as e:
                    print(f"  ✗ خطای اتصال: {e}")
        return 0

    if args.harvest_categories:
        harvest_categories(engine.fetcher, max_cats=args.max_cats)
        opts = category_options()
        print(f"\nنمونهٔ مسیرهای کامل ({to_fa_digits(len(opts))} دسته):")
        for c in opts[:20]:
            print(f"   {c['path']}   [{c['slug']}]")
        return 0

    print("=" * 66)
    print("  پایش قیمت آگهی‌های دیوار")
    print(f"  فاصلهٔ دریافت: هر {to_fa_digits(cfg['interval_seconds'])} ثانیه  |  "
          f"حداکثر {to_fa_digits(cfg.get('max_pages',3))} صفحه  |  "
          f"{to_fa_digits(len(cfg.get('targets',[])))} هدف")
    print("  توقف: Ctrl + C")
    print("=" * 66)

    if args.serve:
        srv = start_server(engine, args.port)
        if srv is None:
            # نمونهٔ دیگری از قبل بالاست (یا پورتی آزاد نبود). دوباره شروع
            # نکن — دو نمونه روی یک دیتابیس می‌نویسند و تاریخچه به‌هم می‌ریزد.
            engine.store.close()
            return 0
        actual = srv.server_address[1]
        print(f"   گزارش زنده: http://127.0.0.1:{actual}")
        if cfg.get("open_browser"):
            try:
                webbrowser.open(f"http://127.0.0.1:{actual}")
            except Exception:
                pass

    try:
        if args.once:
            engine.run_once(open_browser=bool(cfg.get("open_browser")))
        else:
            engine.watch()
    except KeyboardInterrupt:
        print("\nمتوقف شد. داده‌ها در دیتابیس ذخیره شده‌اند.")
    finally:
        engine.store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
