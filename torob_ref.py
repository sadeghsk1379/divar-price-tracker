# -*- coding: utf-8 -*-
"""
مرجع قیمت از ترب (torob.com).

ترب قیمتِ *فروشگاه‌های ثبت‌شده* را جمع می‌کند. پس عددی که از اینجا می‌آید
«سقف فروشگاهی» است، نه «قیمتی که من می‌توانم بفروشم». برای محاسبهٔ سود واقعی
باید از بازار خود دیوار استفاده کرد؛ ترب فقط می‌گوید یک آگهی چقدر زیر قیمت
فروشگاهی است. این تفکیک در `profit.py` اعمال می‌شود.

دو endpoint، بدون احراز هویت و بدون کوکی:
  POST/GET  https://api.torob.com/v4/base-product/search/?q=…
  GET       https://api.torob.com/v4/base-product/details/?prk=…

سه تلهٔ واقعی که همه تجربی تأیید شده‌اند:
  ۱) در `products_info.result` مقدار `price == 0` یعنی «قیمت اعلام نشده»
     (تماس بگیرید)، نه «رایگان». در یک محصول واقعی ۹۵ از ۱۲۹ پیشنهاد صفر
     بودند — اگر فیلتر نشوند میانهٔ قیمت حدود صفر در می‌آید.
  ۲) `is_price_unreliable` و `availability == False` هم باید حذف شوند.
  ۳) جست‌وجوی متنی ترب برای *تطبیق محصول* قابل اعتماد نیست. جست‌وجوی
     «آیفون ۱۳ حافظه ۱۲۸» مرتب‌شده بر اساس قیمت، دوربین ۶۲ هزار تومانی را
     اول می‌آورد. پس نتیجهٔ جست‌وجو فقط «پیشنهاد» است و باید دستی تأیید شود؛
     تطبیق خودکار هرگز نباید بی‌سروصدا مبنای محاسبهٔ سود شود.

فقط کتابخانهٔ استاندارد.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import textmatch as tm
from pricestats import compute_stats

__all__ = ["Torob", "TorobError", "parse_prk", "clean_offers",
           "reference_from_details", "rank_candidates", "STOCK_LABELS"]

API_SEARCH = "https://api.torob.com/v4/base-product/search/"
API_DETAILS = "https://api.torob.com/v4/base-product/details/"
WEB_BASE = "https://torob.com"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

STOCK_LABELS = {"new": "نو", "stock": "کارکرده", None: "نامشخص"}

# نشانه‌های متنی وضعیت — فقط برای *نمایش* و کمک به انتخاب دستی.
# برای دسته‌بندی واقعی از فیلتر stock_status خود ترب استفاده کن، نه این‌ها:
# «کار کرده» با فاصله از «کارکرده» رد می‌شود و «استوک» روی آگهی کارکرده هم می‌آید.
USED_MARKERS = ("کارکرده", "کار کرده", "دست دوم", "دست‌دوم", "استوک",
                "ریفربیش", "رفربیش", "refurbished")

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                      r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class TorobError(Exception):
    """خطای قابل نمایش به کاربر (شبکه، ۴۰۴، پاسخ نامعتبر)."""


# ----------------------------------------------------------------------------
# ابزار
# ----------------------------------------------------------------------------
def parse_prk(value):
    """
    استخراج prk از هر شکلی که کاربر می‌دهد.

    می‌پذیرد: UUID خام، `https://torob.com/p/<prk>/<slug>/`،
    `https://api.torob.com/v4/base-product/details/?prk=<prk>&…`،
    یا `/p/<prk>/<slug>` نسبی.
    """
    if not value:
        return None
    s = str(value).strip()
    if "prk=" in s:
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(s).query)
        cand = (qs.get("prk") or [""])[0]
        m = _UUID_RE.search(cand)
        if m:
            return m.group(0)
    m = _UUID_RE.search(s)
    return m.group(0) if m else None


def web_url(prk, slug=""):
    """
    URL عمومی صفحهٔ محصول در ترب.

    اسلاگی که از `web_client_absolute_url` می‌آید از قبل percent-encoded است،
    پس `quote` دوباره آن را خراب می‌کند (`%` → `%25`). کاراکتر `%` را امن
    بگذار و فقط چیزهایی را کد کن که واقعاً کد نشده‌اند.
    """
    return f"{WEB_BASE}/p/{prk}/" + urllib.parse.quote(slug or "", safe="%")


def _is_used_name(text):
    t = (text or "").lower()
    return any(m.lower() in t for m in USED_MARKERS)


def clean_offers(offers):
    """
    حذف پیشنهادهای بی‌قیمت و نامعتبر.

    خروجی: (پیشنهادهای معتبر، تعداد حذف‌شده به‌خاطر قیمت صفر،
            تعداد حذف‌شده به‌خاطر نامعتبر بودن)
    """
    good, zero, bad = [], 0, 0
    for o in offers or []:
        if not isinstance(o, dict):
            bad += 1
            continue
        p = o.get("price")
        if p in (None, 0, "", "0"):
            zero += 1                      # «قیمت اعلام نشده» — تلهٔ اصلی
            continue
        if not isinstance(p, (int, float)) or p <= 0:
            zero += 1
            continue
        if o.get("is_price_unreliable"):
            bad += 1
            continue
        if o.get("availability") is False:
            bad += 1
            continue
        good.append({
            "price": int(p),
            "price_text": o.get("price_text") or "",
            "shop": (o.get("shop_name") or "").strip(),
            "shop_city": (o.get("shop_name2") or "").strip(),
            "name": (o.get("name1") or "").strip(),
            "shop_id": o.get("shop_id"),
            "prk": o.get("prk"),
            "url": o.get("page_url") or "",
            "is_adv": bool(o.get("is_adv")),
            "postage": (o.get("postage_fee") or "").strip(),
            "last_change": (o.get("last_price_change_date") or "").strip(),
            "used_hint": _is_used_name(o.get("name1")),
        })
    return good, zero, bad


# ----------------------------------------------------------------------------
# کلاینت
# ----------------------------------------------------------------------------
class Torob:
    def __init__(self, timeout=20, use_system_proxy=False, retries=3, delay=0.4):
        self.timeout = timeout
        self.retries = max(1, retries)
        self.delay = delay
        if use_system_proxy:
            self._opener = urllib.request.build_opener()
        else:
            # پروکسی سیستم نادیده گرفته می‌شود — مثل موتور دیوار. یک پروکسی
            # شرکتی اسکرپ سالم را بی‌دلیل به خطا تبدیل می‌کند.
            self._opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}))

    def _get(self, url, params):
        full = url + "?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(self.retries):
            req = urllib.request.Request(full, headers={
                "User-Agent": UA,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
                "Referer": WEB_BASE + "/",
                "Origin": WEB_BASE,
            })
            try:
                with self._opener.open(req, timeout=self.timeout) as r:
                    raw = r.read()
                return json.loads(raw.decode("utf-8"))
            except urllib.error.HTTPError as e:
                last = TorobError(f"ترب HTTP {e.code}")
                if e.code in (429, 500, 502, 503, 504) and attempt < self.retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if e.code == 404:
                    raise TorobError("محصول در ترب پیدا نشد (۴۰۴)") from e
                raise last from e
            except urllib.error.URLError as e:
                last = TorobError(f"اتصال به ترب برقرار نشد: {e.reason}")
                if attempt < self.retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
            except (ValueError, UnicodeDecodeError) as e:
                raise TorobError(f"پاسخ ترب قابل خواندن نبود: {e}") from e
        raise last or TorobError("درخواست ترب ناموفق بود")

    # -- search ---------------------------------------------------------------
    def search(self, q, page=0, stock_status=None, sort=None, city=None,
               size=24):
        """
        جست‌وجوی محصول. `stock_status` یکی از `new` / `stock` / None.

        `sort`: '' محبوب‌ترین | 'price' ارزان‌ترین | '-price' گران‌ترین.
        توجه: با sort=price نتیجه پرت می‌شود (ارزان‌ترین «تطبیق»ها آشغال‌اند).
        """
        params = {"q": q, "source": "next_desktop", "page": max(0, int(page))}
        if stock_status in ("new", "stock"):
            params["stock_status"] = stock_status
        if sort:
            params["sort"] = sort
        if city:
            params["city"] = city
        if size:
            params["size"] = size
        d = self._get(API_SEARCH, params)
        if not isinstance(d, dict):
            raise TorobError("ساختار پاسخ جست‌وجوی ترب غیرمنتظره بود")
        d["_query"] = q
        return d

    def search_products(self, q, **kw):
        """همان search، ولی نتیجه‌ها پاک‌شده و مرتب‌شده."""
        d = self.search(q, **kw)
        return [{
            "prk": r.get("random_key"),
            "name": (r.get("name1") or "").strip(),
            "name2": (r.get("name2") or "").strip(),
            "price": r.get("price") if isinstance(r.get("price"), int) else None,
            "price_text": r.get("price_text") or "",
            "prefix": r.get("price_prefix") or "",
            "shop": (r.get("shop_text") or "").strip(),
            "is_adv": bool(r.get("is_adv")),
            "slug": (r.get("web_client_absolute_url") or "").split("/")[3]
                    if r.get("web_client_absolute_url") else "",
            "url": (WEB_BASE + r["web_client_absolute_url"]
                    if r.get("web_client_absolute_url") else ""),
            "used_hint": _is_used_name(r.get("name1")),
        } for r in (d.get("results") or [])], d.get("count") or 0

    # -- details --------------------------------------------------------------
    def details(self, prk):
        if not prk:
            raise TorobError("prk لازم است")
        d = self._get(API_DETAILS, {"prk": prk, "source": "next_desktop"})
        if not isinstance(d, dict):
            raise TorobError("ساختار پاسخ جزئیات ترب غیرمنتظره بود")
        return d

    def reference(self, prk, name=None, stock=None):
        """
        مرجع قیمت کامل برای یک محصول.

        `stock` وضعیت کالا در *بایند* ذخیره می‌شود، نه از عنوان پیشنهادها
        استخراج شود: خودِ ترب محصول را به نو/کارکرده تفکیک می‌کند و همهٔ
        پیشنهادهای یک محصول هم‌وضعیت‌اند.
        """
        d = self.details(prk)
        ref = reference_from_details(d, stock=stock)
        if name:
            ref["bound_name"] = name
        return ref


# ----------------------------------------------------------------------------
# محاسبهٔ مرجع از پاسخ جزئیات (خالص — قابل تست آفلاین)
# ----------------------------------------------------------------------------
def reference_from_details(d, stock=None):
    """از پاسخ خام `details` یک مرجع قیمت تمیز بساز."""
    pi = d.get("products_info") or {}
    raw = pi.get("result") or []
    good, n_zero, n_bad = clean_offers(raw)
    stats = compute_stats(good)
    prices = sorted(o["price"] for o in good)

    # نام محصول از خود محصول، نه از پیشنهادها (پیشنهادها نام فروشگاهی دارند)
    name = (d.get("name1") or "").strip()
    name2 = (d.get("name2") or "").strip()
    if stock is None:
        stock = "stock" if _is_used_name(name + " " + name2) else None

    cheapest = sorted(good, key=lambda o: o["price"])[:5]
    return {
        "ok": True,
        # `has_price` صریح است چون بعضی محصولات ترب هیچ پیشنهاد قیمت‌داری
        # ندارند (اندازه‌گیری‌شده: ۷ پیشنهاد، همه «تماس بگیرید»). در آن حالت
        # min/median هر دو None می‌شوند و نباید به‌عنوان صفر وارد ریاضیات سود شوند.
        "has_price": bool(prices),
        "prk": d.get("random_key"),
        "name": name,
        "name2": name2,
        "stock": stock,
        "stock_label": STOCK_LABELS.get(stock, "نامشخص"),
        "url": web_url(d.get("random_key") or "",
                       (d.get("web_client_absolute_url") or "").split("/")[3]
                       if d.get("web_client_absolute_url") else ""),
        # عددهایی که خود ترب می‌دهد — برای مقایسه با محاسبهٔ ما
        "api_min_price": d.get("min_price"),
        "api_max_price": d.get("max_price"),
        # شمارش پیشنهادها
        "n_offers": len(raw),
        "n_priced": len(good),
        "n_zero": n_zero,
        "n_dropped": n_bad,
        # آماره‌ها
        "min": prices[0] if prices else None,
        "max": prices[-1] if prices else None,
        "median": stats["median"],
        "p25": stats["p25"],
        "p75": stats["p75"],
        "stats": stats,
        "cheapest": cheapest,
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }


# ----------------------------------------------------------------------------
# رتبه‌بندی پیشنهادهای جست‌وجو (کمک به انتخاب دستی — نه تطبیق خودکار)
# ----------------------------------------------------------------------------
def _tokens(text):
    """واژه‌سازی — پیاده‌سازی مشترک در textmatch است."""
    return tm.tokens(text)


def rank_candidates(query, products):
    """
    امتیاز شباهت هر محصول به کوئری.

    این یک *راهنما* است. جست‌وجوی متنی ترب برای تطبیق قابل اعتماد نیست، پس
    امتیاز هرگز نباید خودکار مبنای محاسبهٔ سود شود — کاربر محصول را تأیید می‌کند.

    امتیاز = F1 واژه‌ای + پاداش تطبیق اعداد (مدل/حافظه) + پاداش داشتن قیمت.

    چرا F1 و نه هم‌پوشانی ساده: با هم‌پوشانی ساده، «iPhone 13 Pro Max» و
    «iPhone 13» امتیاز یکسان می‌گیرند، چون واژه‌های اضافیِ «Pro Max» جریمه
    نمی‌شوند. F1 دقت را هم می‌سنجد، پس مدل دقیق‌تر بالاتر می‌آید.
    """
    q_set = set(tm.tokens(query))
    q_num = tm.numeric_signature(query)
    out = []
    for p in products:
        name = (p.get("name") or "") + " " + (p.get("name2") or "")
        f1 = tm.similarity(q_set, tm.tokens(name))
        n_num = tm.numeric_signature(name)
        num_hit = (len(q_num & n_num) / len(q_num)) if q_num else 1.0
        score = 0.65 * f1 + 0.35 * num_hit
        # محصولی که هیچ قیمت قابل‌استفاده‌ای ندارد مرجع بی‌فایده است
        if not p.get("price"):
            score *= 0.6
        if p.get("is_adv"):
            score -= 0.03
        out.append(dict(p, score=round(max(0.0, min(1.0, score)), 3)))
    out.sort(key=lambda x: (-x["score"], x.get("price") or 0))
    return out
