# -*- coding: utf-8 -*-
"""
کشف خودکار محصول و مرجع قیمت.

تفاوت این ماژول با `torob_ref`:

    torob_ref : کلاینت است. «این prk را بگیر و قیمتش را بده.»
    autoref   : تصمیم می‌گیرد *کدام* محصول باید پرسیده شود. از یک دستهٔ دیوار
                با صدها آگهیِ قاطی، مدل‌های محصول را جدا می‌کند و برای هرکدام
                خودش مرجع پیدا می‌کند.

سه سؤالی که جواب می‌دهد:

    ۱) این آگهی متعلق به کدام محصول است؟   →  product_key / group_ads
    ۲) کدام آگهی‌ها یک محصول‌اند؟            →  group_ads
    ۳) قیمت واقعی این محصول چقدر است؟       →  ReferenceResolver

اصل طراحی — مهم‌ترین تصمیم این ماژول:

    تطبیق خودکار هرگز بی‌سروصدا مبنای سود نمی‌شود.

مبنای سود همیشه میانهٔ بازار دیوار است (در `profit.py`). مرجع سایت بیرونی فقط
دو کار می‌کند: «سقف فروشگاهی» و «تأیید متقابل». پس اگر تطبیق خودکار شکست
بخورد، تحلیل به حالت دیوار-تنها برمی‌گردد و صادقانه «مرجع تأییدنشده» علامت
می‌خورد. هیچ عددی جعل نمی‌شود تا فهرست پر به نظر برسد.

منبع مرجع قابل تعویض است: `Provider` یک قرارداد کوچک است و فعلاً فقط
`TorobProvider` آن را پیاده می‌کند. افزودن سایت دیگر = یک کلاس جدید، بدون
دست‌زدن به بقیهٔ سیستم.

فقط کتابخانهٔ استاندارد.
"""
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import pricestats as ps
import textmatch as tm

__all__ = [
    "product_key", "key_label", "key_query", "group_ads", "dominant_condition",
    "is_accessory", "Provider", "TorobProvider", "RefCache", "ReferenceResolver",
    "verify_candidate", "PROVIDERS",
]

# ---------------------------------------------------------------------------
# واژگان برند
# ---------------------------------------------------------------------------
# ترتیب مهم است: خاص قبل از عام. «اپل آیفون ۱۳» باید iphone شود نه apple،
# و «ردمی نوت ۱۲» نباید شیائومی شود. پس پیمایش لیست به ترتیب انجام می‌شود و
# اولین برندِ پیداشده برنده است.
#
# (نام کانونیک، نام نمایشی برای کوئری ترب، نام‌های دیگر در متن آگهی)
_BRANDS = (
    ("iphone",      "آیفون",       ("iphone", "آیفون", "ایفون")),
    ("ipad",        "آیپد",        ("ipad", "آیپد", "ipd")),
    ("macbook",     "مک‌بوک",      ("macbook", "مکبوک", "mac بوک")),
    ("airpods",     "ایرپاد",      ("airpods", "ایرپاد", "air pod")),
    ("applewatch",  "اپل واچ",     ("applewatch", "اپل واچ", "apple watch")),
    ("redmi",       "ردمی",        ("redmi", "ردمی")),
    ("poco",        "پوکو",        ("poco", "پوکو")),
    ("xiaomi",      "شیائومی",     ("xiaomi", "شیائومی", "mi")),
    ("samsung",     "سامسونگ",     ("samsung", "سامسونگ", "galaxy", "گلکسی")),
    ("huawei",      "هواوی",       ("huawei", "هواوی")),
    ("honor",       "آنر",         ("honor", "آنر")),
    ("oneplus",     "وان‌پلاس",    ("oneplus", "وانپلاس", "one plus")),
    ("realme",      "ریلمی",       ("realme", "ریلمی")),
    ("nokia",       "نوکیا",       ("nokia", "نوکیا")),
    ("motorola",    "موتورولا",    ("motorola", "موتورولا")),
    ("google",      "گوگل پیکسل",  ("pixel", "پیکسل")),
    ("playstation", "پلی‌استیشن",  ("playstation", "پلی‌استیشن", "پلی استیشن",
                                    "ps4", "ps5")),
    ("xbox",        "ایکس‌باکس",   ("xbox", "ایکس‌باکس")),
    ("nintendo",    "نینتندو",     ("nintendo", "نینتندو", "switch", "سوییچ")),
    ("sony",        "سونی",        ("sony", "سونی")),
    ("jbl",         "جی‌بی‌ال",    ("jbl",)),
    ("bose",        "بوز",         ("bose", "بوز")),
    ("gopro",       "گوپرو",       ("gopro", "گوپرو")),
    ("canon",       "کانن",        ("canon", "کانن")),
    ("nikon",       "نیکون",       ("nikon", "نیکون")),
    ("dji",         "دی‌جی‌آی",    ("dji",)),
    ("asus",        "ایسوس",       ("asus", "ایسوس")),
    ("lenovo",      "لنوو",        ("lenovo", "لنوو", "thinkpad", "تیانک‌پد")),
    ("acer",        "ایسر",        ("acer", "ایسر")),
    ("msi",         "ام‌اس‌آی",    ("msi",)),
    ("dell",        "دل",          ("dell",)),
    ("hp",          "اچ‌پی",       ("hp",)),
    ("dyson",       "دایسون",      ("dyson", "دایسون")),
    ("bosch",       "بوش",         ("bosch", "بوش")),
    ("philips",     "فیلیپس",      ("philips", "فیلیپس")),
    ("lg",          "ال‌جی",       ("lg",)),
    ("pride",       "پراید",       ("pride", "پراید")),
    ("peugeot",     "پژو",         ("peugeot", "پژو")),
    ("saipa",       "سایپا",       ("saipa", "سایپا", "تیبا", "شاهین", "کوییک")),
    ("renault",     "رنو",         ("renault", "رنو", "تندر")),
    ("kia",         "کیا",         ("kia", "کیا")),
    ("hyundai",     "هیوندای",     ("hyundai", "هیوندای")),
    ("toyota",      "تویوتا",      ("toyota", "تویوتا")),
    ("mvm",         "ام‌وی‌ام",    ("mvm",)),
    ("chery",       "چری",         ("chery", "چری")),
    ("jac",         "جک",          ("jac",)),
    ("byd",         "بی‌وای‌دی",   ("byd",)),
    ("apple",       "اپل",         ("apple", "اپل")),   # عام — آخر
)

_BRAND_BY_ALIAS = {}
_BRAND_DISPLAY = {}
for _c, _d, _aliases in _BRANDS:
    _BRAND_DISPLAY[_c] = _d
    for _a in _aliases:
        _BRAND_BY_ALIAS[_a.replace(" ", "")] = _c

_VARIANT_DISPLAY = {
    "normal": "", "promax": "پرومکس", "pro": "پرو", "max": "مکس",
    "plus": "پلاس", "mini": "مینی", "ultra": "اولترا", "air": "ایر",
}

# برندهایی که «ظرفیت حافظه» برایشان معنا ندارد.
#
# چرا لازم است: در «اپل واچ سری ۸ ۴۵ میل»، `tm.storage` عدد ۸ را ظرفیت
# می‌خواند (۸ ∈ فهرست ظرفیت‌ها) و «۴۵ میل» قطر بدنه است. نتیجه کلید
# `("applewatch", ("45",), "normal", 8, None)` و برچسب «اپل ۴۵ ۸ گیگ» می‌شد
# که ۸ گیگ حافظه را ادعا می‌کند. سری ساعت با ظرفیت گوشی یکی نیست.
_NO_STORAGE_BRANDS = {"applewatch"}

# واژه‌های مدل فرعی — قبل از استخراج کد مدل حذف می‌شوند.
#
# چرا حذف: «ایفون ۱۳پرومکس» بعد از یکسان‌سازی «13promax» می‌شود. اگر
# «حرف+عدد» را کد مدل بشماریم، «13promax» کد مدل می‌شود و کلید خراب می‌شود.
# ترتیب طولانی‌تر-اول است وگرنه «پرو» داخل «پرومکس» را می‌خورد.
_VARIANT_WORDS = ("پرومکس", "پرو مکس", "اولترا", "نرمال", "پلاس", "مینی",
                  "ایر", "پرو", "مکس",
                  "promax", "promx", "ultra", "plus", "mini", "normal",
                  "air", "pro", "max")

_ALNUM_RE = re.compile(r"[a-z]+\d+|\d+[a-z]+")
# واحد حافظه/شبکه — کد مدل نیست.
_CAP_UNIT_RE = re.compile(r"^\d+(gb|g|tb|t|mb|m|gig|tbyte)$")

# لوازم جانبی و قطعات — نه خودِ محصول.
#
# چرا حیاتی است: در اسکن واقعی دستهٔ «موبایل»، ۸ آگهی «قاب های ایفون ۱۳ پرو
# مکس» یک گروه محصول ساختند با میانهٔ ۱٫۴ میلیون تومان، و موتور سود با
# اطمینان گفت «+۲۲٪ سود». عدد درست حساب شده بود و کاملاً بی‌معنا: قابِ ۳۰۰
# هزار تومانی با قابِ ۴۰۰ هزار تومانی سنجیده شده بود، نه با گوشی ۲۰۰ میلیونی.
#
# دو قاعدهٔ ساخت این فهرست:
#
#   ۱) تطبیق واژه‌به‌واژه است (نه زیررشته)، چون «برند» واژهٔ «بند» را در خود
#      دارد و «قابلیت» واژهٔ «قاب» را.
#   ۲) واژه‌های دوپهلو حذف شده‌اند. کنار گذاشتن کالای واقعی از نگه‌داشتن چند
#      آگهی جانبی بدتر است: کالای حذف‌شده هرگز دیده نمی‌شود، ولی آگهی
#      جانبیِ باقی‌مانده را بررسی نسبت دو منبع می‌گیرد. پس «پلمپ»، «جعبه»،
#      «کارتن» (نشانهٔ کالای نو و سالم)، «تعمیر»، «سرویس»، «تاچ» و «قلم» در
#      فهرست نیستند — «آیفون ۱۳ جعبه پلمپ» یک گوشی واقعی است، و «لپ تاپ با
#      قابلیت تاچ» هم.
_ACCESSORY_TOKENS = {
    "قاب", "کاور", "گلس", "محافظ", "شارژر", "کابل", "آداپتور", "مبدل",
    "هولدر", "بند", "برچسب", "استیکر", "لوازم", "یدکی", "قطعات",
    "شیشه", "باطری",
    "case", "cover", "glass", "charger", "cable", "adapter", "holder",
    "sticker", "protector", "film", "accessory", "accessories",
    "parts", "spare", "battery", "lcd", "kit",
}


def is_accessory(title):
    """
    آیا این آگهی لوازم جانبی/خدمات است، نه خودِ محصول؟

    فقط برای گروه‌های کلیددار استفاده می‌شود. در خوشه‌بندی شباهتی لازم نیست:
    آنجا خودِ «قاب» یک بازار واقعی است و کاندید مرجعش با بررسی نسبت دو منبع
    رد می‌شود.
    """
    toks = _norm_raw(title)
    if not toks:
        return False
    return bool({t.replace(" ", "") for t in toks} & _ACCESSORY_TOKENS)


def _norm_raw(text):
    """یکسان‌سازی بدون نگاشت هم‌معنی و بدون حذف واژه — برای تشخیص برند.

    `tm.tokens` واژه‌ها را ترجمه می‌کند («اپل» → «apple») و «اپل واچ» دیگر
    «اپلواچ» نمی‌شود. برای تشخیص برند به شکل خامِ متن نیاز داریم.
    """
    t = tm.norm_digits(text or "").lower()
    for a, b in (("\u200c", ""), ("\u200d", ""), ("ي", "ی"), ("ك", "ک")):
        t = t.replace(a, b)
    t = re.sub(r"[^\w\u0600-\u06FF]+", " ", t)
    return t.split()


def _model_codes(title):
    """
    کدهای مدل «حرف+عدد»: A54، S21، X90، M2.

    چرا لازم است: `numeric_signature` فقط عدد را می‌گیرد، پس «سامسونگ گلکسی
    A54» به «54» تبدیل می‌شد و کوئری ترب «سامسونگ 54 128» ساخته می‌شد که
    محصول درستی برنمی‌گرداند. حرف، بخش هویتی مدل است.

    خروجی: (کدهای مدل، رقم‌های کدهای واحد)

    فیلترهایی که بدونشان استخراج کد آسیب می‌زند:

      ۱) واحد حافظه/شبکه کد مدل نیست: «256GB» و «5G» کنار گذاشته می‌شوند.
         وگرنه «iPhone 13 256GB» کلید `("iphone",("13","256gb"))` می‌گرفت و
         از معادل فارسی خودش (`("iphone",("13",))`) جدا می‌افتاد.
      ۲) رقم‌های همان واحدها هم باید برگردانده شوند تا از امضای عددی حذف
         شوند: در «آیفون ۱۳ ۵G» عدد ۵ از خودِ «5G» می‌آید و بی‌این حذف،
         کلید `("iphone",("5","13"),...)` می‌شود — یعنی مدل «۵» که وجود ندارد.
      ۳) واژه‌های مدل فرعی حذف می‌شوند تا «13promax» کد مدل شمرده نشود.
    """
    t = tm.norm_digits(title or "").lower()
    for a, b in (("\u200c", ""), ("\u200d", ""), ("ي", "ی"), ("ك", "ک")):
        t = t.replace(a, b)
    for w in _VARIANT_WORDS:
        t = t.replace(w, " ")
    codes, unit_digits = set(), set()
    for m in _ALNUM_RE.finditer(t):
        code = m.group(0)
        digits = {d.lstrip("0") or "0" for d in re.findall(r"\d+", code)}
        if _CAP_UNIT_RE.match(code):
            unit_digits |= digits
            continue
        codes.add(code)
    return codes, unit_digits


def _cap_text(cap):
    """ظرفیت برای نمایش و کوئری: ۱۰۲۴ → «1 ترابایت»."""
    if not cap:
        return ""
    if cap >= 1024 and cap % 1024 == 0:
        return f"{cap // 1024} ترابایت"
    return str(cap)


def _brand_of(tokens):
    """
    نام کانونیک برند از لیست واژه‌های آگهی، یا None.

    تطبیق روی n-gram (یک واژه و دو واژهٔ مجاور) انجام می‌شود، نه روی کل متنِ
    به‌هم‌چسبیده. دلیلش همان درس گرانِ `textmatch.variant` است: «گوشی اپل
    استوک» اگر یکجا چسبانده شود «اپلاستوک» می‌شود و واژه‌های ناخواسته را در
    خود دارد. اینجا هم فقط دنبالهٔ واقعی واژه‌ها شمرده می‌شود.

    دو واژه لازم است چون «پلی استیشن» و «اپل واچ» در متن با فاصله می‌آیند.
    ورودی باید واژه‌های خام باشد (`_norm_raw`)، نه خروجی `tm.tokens` — آن
    واژه‌ها را ترجمه می‌کند و «اپل واچ» به «apple واچ» می‌رسد.
    """
    flat = [t.replace(" ", "") for t in tokens]
    grams = set(flat)
    for i in range(len(flat) - 1):
        grams.add(flat[i] + flat[i + 1])
    for canon, _disp, aliases in _BRANDS:
        for a in aliases:
            if a.replace(" ", "") in grams:
                return canon
    return None


# ---------------------------------------------------------------------------
# کلید محصول
# ---------------------------------------------------------------------------
def product_key(title):
    """
    هویت محصول از عنوان آگهی.

    خروجی یک تاپل پنج‌تایی است:

        (برند، اعداد مدل، مدل فرعی، ظرفیت، متراژ)

    مثال‌های واقعی:

        «آیفون ۱۳ نرمال ۱۲۸ گیگ»    → ("iphone", ("13",), "normal", 128, None)
        «ایفون ۱۳پرومکس ۲۵۶»        → ("iphone", ("13",), "promax", 256, None)
        «پراید ۱۳۱»                 → ("pride",  ("131",), "normal", None, None)
        «آپارتمان ۱۰۰ متری»         → None

    چرا اعداد مدل از اعداد دیگر جدا می‌شوند: ظرفیت و متراژ جای خودشان را
    دارند. اگر «۱۲۸» هم داخل اعداد مدل بماند، `("iphone",("13","128"),...)`
    با `("iphone",("13","256"),...)` دو محصول جدا می‌شوند که درست است، ولی
    مدل دیگر «۱۳» خوانده نمی‌شود و کوئری ترب خراب می‌شود.

    چرا املاک و کالاهای بی‌مدل None برمی‌گردانند: «آپارتمان ۱۰۰ متری» هویت
    محصول ندارد — دو آپارتمان ۱۰۰ متری در دو محلهٔ تهران دو بازار کاملاً
    متفاوت‌اند. این‌ها به خوشه‌بندی شباهتی می‌روند، نه کلید.

    محدودیت شناخته‌شده: کلید متن‌محور است، پس «مک بوک ایر ام ۲» و
    «MacBook Air M2» دو کلید متفاوت می‌گیرند. این عمداً پذیرفته شده: هزینهٔ
    آن فقط یک گروه کوچک‌تر است، و بر اساس تصمیم طراحی، تطبیق خودکار هرگز
    مبنای سود نمی‌شود — فقط «سقف فروشگاهی» و «تأیید متقابل».
    """
    toks = _norm_raw(title)
    if not toks:
        return None
    brand = _brand_of(toks)
    cap = tm.storage(title)
    area = tm.area(title)
    if brand in _NO_STORAGE_BRANDS:
        cap = None          # سری ساعت/دستگاه ≠ ظرفیت حافظه
    var = tm.variant(title) or "normal"

    nums = set(tm.numeric_signature(title))
    for v in (cap, area):
        if v:
            nums.discard(str(v))
    if cap and cap >= 1024 and cap % 1024 == 0:
        # «۱ ترابایت» → storage عدد ۱۰۲۴ می‌دهد ولی عدد «۱» در امضا می‌ماند.
        nums.discard(str(cap // 1024))

    codes, unit_digits = _model_codes(title)
    nums -= unit_digits
    for c in codes:
        # اگر کد حرف‌دار همان عدد را دارد، شکل خالیِ آن حذف می‌شود:
        # «A54» و «54» یک چیزند و نباید هر دو در کلید بیایند.
        for d in re.findall(r"\d+", c):
            nums.discard(d.lstrip("0") or "0")

    model = tuple(sorted(nums | codes, key=lambda s: (len(s), s)))

    # کلید فقط با «برند + شمارهٔ مدل/ظرفیت» ساخته می‌شود. دو دلیل، هر دو با
    # اندازه‌گیری واقعی:
    #
    #   ۱) بدون برند، هر عددی «شمارهٔ مدل» می‌شود: «مبل راحتی استیل ۷ نفره»
    #      کلید `(None,("7",))` می‌گرفت و از «مبل راحتی استیل هفت نفره» جدا
    #      می‌افتاد — همان دو آگهیِ یک محصول، در دو گروه دو نفره، هر دو حذف.
    #   ۲) بدون شمارهٔ مدل، «برند» هویت محصول نیست: «گوشی اپل استوک» و
    #      «کیف اپل» هر دو «اپل» می‌شدند.
    #
    # املاک هم همین‌جا حذف می‌شوند: «آپارتمان ۱۰۰ متری» فقط متراژ دارد و
    # متراژ هویت محصول نیست — دو آپارتمان ۱۰۰ متری در دو محلهٔ تهران دو
    # بازار متفاوت‌اند. این‌ها به خوشه‌بندی شباهتی می‌روند که متراژ را با
    # تلورانس ۱۵٪ می‌سنجد.
    if not brand or (not model and not cap):
        return None
    return (brand, model, var, cap, area)


def key_str(key):
    """کلید را به رشتهٔ پایدار برای دیتابیس و دیکشنری تبدیل کن."""
    b, m, v, c, a = key
    return "|".join([b or "", ",".join(m), v, str(c or ""), str(a or "")])


def key_label(key):
    """نام خوانا برای نمایش در جدول."""
    brand, model, var, cap, area = key
    parts = []
    if brand:
        parts.append(_BRAND_DISPLAY.get(brand, brand))
    if model:
        parts.append(" ".join(model))
    if var and var != "normal":
        parts.append(_VARIANT_DISPLAY.get(var, var))
    if cap:
        parts.append(_cap_text(cap) + " گیگ" if cap < 1024 else _cap_text(cap))
    if area:
        parts.append(f"{area} متر")
    return " ".join(parts) or "نامشخص"


def key_query(key):
    """
    کوئری جست‌وجو برای سایت مرجع.

    از خود کلید ساخته می‌شود، نه از عنوان یک آگهی خاص. عنوان‌های واقعی
    آشغال دارند («بدون بازشدگی باطری ۸۱») و کوئری را مسموم می‌کنند.
    """
    brand, model, var, cap, area = key
    parts = []
    if brand:
        parts.append(_BRAND_DISPLAY.get(brand, brand))
    parts.extend(model)
    if var and var != "normal":
        parts.append(_VARIANT_DISPLAY.get(var, var))
    if cap:
        parts.append(_cap_text(cap))
    if area:
        parts.append(f"{area} متر")
    return " ".join(parts).strip()


# ---------------------------------------------------------------------------
# گروه‌بندی
# ---------------------------------------------------------------------------
def _price_of(ad):
    p = ad.get("price")
    return p if isinstance(p, (int, float)) and p > 0 else None


def dominant_condition(ads, condition_of):
    """
    وضعیت غالب یک گروه: new / used / unknown.

    مرجع سایت باید با همان وضعیتی پرسیده شود که بازار گروه در آن است.
    قیمت نو و کارکردهٔ یک محصول تا دو برابر فرق دارد، پس پرسیدن اشتباهی
    سود را دو برابر نشان می‌دهد.
    """
    tally = {"new": 0, "used": 0, "unknown": 0}
    for a in ads:
        tally[condition_of(a)] += 1
    if tally["new"] == 0 and tally["used"] == 0:
        return "unknown"
    return "new" if tally["new"] > tally["used"] else "used"


def group_ads(ads, condition_of, min_n=3, sim_threshold=0.55, stats=None):
    """
    آگهی‌ها را به گروه‌های محصول تقسیم کن.

    دو مسیر، چون دو نوع داده داریم:

      ۱) **کلیددار** — آگهی هویت محصول دارد (برند + شمارهٔ مدل). دقیق است و
         همان چیزی که برای پرسیدن قیمت از سایت مرجع لازم داریم. آگهی‌های
         لوازم جانبی از این مسیر حذف می‌شوند (دلیلش در `is_accessory`).
      ۲) **شباهتی** — بی‌هویت (مبلمان، پوشاک، خدمات). با شباهت واژه‌ای
         خوشه‌بندی می‌شود تا ابزار فقط به کالای دیجیتال محدود نماند.

    گروه‌های کوچک‌تر از `min_n` حذف می‌شوند: میانهٔ دو آگهی مبنای قابل اتکا
    نیست و پرسیدن قیمت برایشان فقط سایت مرجع را بی‌دلیل می‌کوبد.

    `stats` یک دیکشنری اختیاری است که شمارنده‌های حذف در آن نوشته می‌شود تا
    خروجی قابل حسابرسی باشد — «چند آگهی و چرا کنار رفت» نباید پنهان بماند.
    """
    if stats is not None:
        stats.update({"total": len(ads), "no_price": 0, "accessory": 0,
                      "unkeyed": 0, "too_small": 0})
    keyed = {}
    orphan = []
    for a in ads:
        if _price_of(a) is None:
            if stats is not None:
                stats["no_price"] += 1
            continue                      # بدون قیمت، در تحلیل سود هم نمی‌آید
        title = a.get("title") or ""
        k = product_key(title)
        if k is None:
            orphan.append(a)
            if stats is not None:
                stats["unkeyed"] += 1
        elif is_accessory(title):
            if stats is not None:
                stats["accessory"] += 1
        else:
            keyed.setdefault(k, []).append(a)

    groups = []
    for k, members in keyed.items():
        if len(members) >= min_n:
            g = _make_group("key", k, members, condition_of)
            if g:
                groups.append(g)
        elif stats is not None:
            stats["too_small"] += 1

    # --- خوشه‌بندی شباهتی برای باقی‌مانده‌ها -------------------------------
    # تک‌گذر روی آگهی‌ها با بذرِ اولین عضو. وابسته به ترتیب ورودی است، پس
    # بعدش یک گذر ادغام می‌زنیم تا گروه‌هایی که یک محصول‌اند ولی در دو گذر
    # جدا افتاده‌اند به هم برسند.
    clusters = []
    for a in orphan:
        txt = a.get("title") or ""
        toks = set(tm.tokens(txt))
        if not toks:
            continue
        var = tm.variant(txt) or "normal"
        area = tm.area(txt)
        best, best_s = None, 0.0
        for c in clusters:
            if c["var"] != var:
                continue
            if c["area"] and area and abs(c["area"] - area) > max(5, c["area"] * 0.15):
                continue
            s = tm.similarity(toks, c["tokens"])
            if s > best_s:
                best, best_s = c, s
        if best is not None and best_s >= sim_threshold:
            best["members"].append(a)
            best["tokens"] &= toks            # هستهٔ مشترک تنگ‌تر می‌شود
        else:
            clusters.append({"members": [a], "tokens": set(toks),
                             "var": var, "area": area})

    clusters = _merge_clusters(clusters, sim_threshold)
    for c in clusters:
        if len(c["members"]) >= min_n:
            g = _make_group("sim", None, c["members"], condition_of,
                            common=c["tokens"])
            if g:
                groups.append(g)
        elif stats is not None:
            stats["too_small"] += 1

    groups.sort(key=lambda g: -g["n"])
    return groups


def _merge_clusters(clusters, threshold):
    """ادغام گروه‌های شباهتی که یک محصول‌اند."""
    merged = True
    while merged:
        merged = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                a, b = clusters[i], clusters[j]
                if a["var"] != b["var"]:
                    continue
                if a["area"] and b["area"] and \
                        abs(a["area"] - b["area"]) > max(5, a["area"] * 0.15):
                    continue
                if tm.similarity(a["tokens"], b["tokens"]) >= threshold:
                    a["members"].extend(b["members"])
                    a["tokens"] &= b["tokens"]
                    del clusters[j]
                    merged = True
                    break
            if merged:
                break
    return clusters


def _make_group(kind, key, members, condition_of, common=None):
    """ساخت شیء گروه + محاسبهٔ آماره‌های پایه."""
    # مرتب‌سازی اجباری است: `quantile` میان‌یابی خطی می‌کند و روی لیست
    # نامرتب عدد غلط می‌دهد. `compute_stats` خودش مرتب می‌کند ولی
    # `valid_range` نه — پس مسئولیت اینجا است.
    prices = sorted(p for p in (_price_of(a) for a in members) if p is not None)
    if not prices:
        return None
    lo, hi, med = ps.valid_range(prices)
    if kind == "key":
        label = key_label(key)
        query = key_query(key)
    else:
        # کوئری از واژه‌های مشترک خوشه ساخته می‌شود. واژه‌های تکرارشده در
        # همهٔ اعضا هویت محصول‌اند؛ واژه‌های یکی‌دو آگهی نویزند.
        toks = common or set()
        label = " ".join(sorted(toks)[:3]) or "نامشخص"
        query = label
    return {
        "kind": kind,
        "key": key,
        "key_str": key_str(key) if key else ("sim:" + label),
        "label": label,
        "query": query,
        "n": len(members),
        "n_priced": len(prices),
        "median": med,
        "min_valid": int(lo) if lo else None,
        "max_valid": int(hi) if hi else None,
        "condition": dominant_condition(members, condition_of),
        "ads": members,
    }


# ---------------------------------------------------------------------------
# منبع مرجع — قرارداد قابل تعویض
# ---------------------------------------------------------------------------
class Provider:
    """
    قرارداد یک منبع قیمت بیرونی.

    امروز ترب است. فردا هر سایت دیگری: کافی است همین دو متد را پیاده کنی و
    در `PROVIDERS` ثبت کنی. بقیهٔ سیستم (تحلیل سود، داشبورد، کش) تغییر
    نمی‌کند، چون همه فقط با دیکشنری «مرجع» کار می‌کنند.
    """
    name = "?"
    label = "?"

    def search(self, query, stock=None):
        """→ (لیست محصولات کاندید، تعداد کل نتایج)"""
        raise NotImplementedError

    def reference(self, prk, stock=None):
        """→ دیکشنری مرجع با کلیدهای has_price/min/median/max/..."""
        raise NotImplementedError


class TorobProvider(Provider):
    name = "torob"
    label = "ترب"

    def __init__(self, client):
        self.client = client

    def search(self, query, stock=None):
        return self.client.search_products(query, stock_status=stock)

    def reference(self, prk, stock=None):
        return self.client.reference(prk, stock=stock)


PROVIDERS = {"torob": TorobProvider}


# ---------------------------------------------------------------------------
# اعتبارسنجی کاندید
# ---------------------------------------------------------------------------
def verify_candidate(key, query, product, divar_median=None,
                     ratio_lo=0.35, ratio_hi=3.0):
    """
    آیا این محصول ترب همان محصولی است که دنبالش بودیم؟

    چرا اعتبارسنجی لازم است: جست‌وجوی متنی ترب برای تطبیق قابل اعتماد نیست.
    جست‌وجوی «آیفون ۱۳ حافظه ۱۲۸» مرتب‌شده بر اساس قیمت، دوربین ۶۲ هزار
    تومانی را اول می‌آورد. اگر نتیجهٔ اول را بی‌چون‌وچرا مرجع بگیریم،
    «چقدر زیر قیمت فروشگاهی است» عددی می‌دهد که از پایه غلط است.

    چهار سیگنال، همه باید پاس شوند:

      ۱) **مدل فرعی** — پرومکس ≠ نرمال. تا دو برابر اختلاف قیمت.
      ۲) **ظرفیت** — ۱۲۸ ≠ ۲۵۶. تا دو برابر اختلاف قیمت.
      ۳) **اعداد مدل** — همهٔ اعداد مدل کلید باید در نام محصول باشند.
      ۴) **سازگاری دو منبع** — اگر قیمت سایت مرجع بیش از `ratio_hi` برابر یا
         کمتر از `ratio_lo` برابر میانهٔ دیوار باشد، یک جای کار می‌لنگد.

    سیگنال ۴ عمداً پهن است (۰٫۳۵ تا ۳). تنگ‌ترش غلط است: «قیمت فروشگاهی
    همیشه بالاتر از بازار فردی است» فرض درستی نیست — اندازه‌گیری واقعی روی
    آیفون ۱۳ کارکرده نشان داد میانهٔ دیوار (۱۲۶٫۵ میلیون) از میانهٔ ترب
    (۱۰۹ میلیون) بالاتر است، چون فروشنده‌های فردی قیمت *درخواستی* می‌گذارند
    نه قیمت معامله‌شده.

    خروجی: (پذیرفته؟، دلیل)
    """
    if not product:
        return False, "محصولی برنگشت"
    if not product.get("price"):
        return False, "بدون قیمت اعلام‌شده"

    name = ((product.get("name") or "") + " " + (product.get("name2") or "")).strip()
    if not name:
        return False, "نام محصول خالی است"

    # ۱) مدل فرعی
    if key:
        want_var = key[2] or "normal"
        got_var = tm.variant(name) or "normal"
        if want_var != got_var:
            return False, f"مدل فرعی ناهمخوان ({want_var} در برابر {got_var})"

        # ۲) ظرفیت
        want_cap, got_cap = key[3], tm.storage(name)
        if want_cap and got_cap and want_cap != got_cap:
            return False, f"ظرفیت ناهمخوان ({want_cap} در برابر {got_cap})"

        # ۳) اعداد مدل
        got_nums = tm.numeric_signature(name)
        missing = [n for n in key[1] if n not in got_nums]
        if missing:
            return False, "شمارهٔ مدل در نام نیست (" + "، ".join(missing) + ")"

        if key[0] and _brand_of(_norm_raw(name)) not in (None, key[0]):
            return False, "برند ناهمخوان"

    # ۴) سازگاری دو منبع
    if divar_median:
        ratio = float(product["price"]) / float(divar_median)
        if ratio > ratio_hi or ratio < ratio_lo:
            return False, (f"اختلاف دو منبع {ratio:.1f} برابر "
                           f"(میانهٔ دیوار {int(divar_median):,} در برابر "
                           f"{int(product['price']):,})")
    return True, "تأیید شد"


# ---------------------------------------------------------------------------
# کش
# ---------------------------------------------------------------------------
class RefCache:
    """
    کش مرجع‌ها در همان دیتابیس پروژه.

    چرا کش لازم است: یک اسکن دسته‌ای ممکن است ۴۰ گروه محصول بسازد. بدون کش،
    هر اجرا ۴۰ درخواست تازه به سایت مرجع می‌زند — بی‌ادبانه و کند. با کش،
    اجرای دوم و سوم تقریباً بدون شبکه تمام می‌شود.
    """

    def __init__(self, path):
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS ref_cache (
              key_str    TEXT NOT NULL,
              provider   TEXT NOT NULL,
              stock      TEXT NOT NULL,
              status     TEXT,
              payload    TEXT,
              fetched_at TEXT,
              PRIMARY KEY (key_str, provider, stock)
            );
            """)
            self.db.commit()

    def get(self, key_str, provider, stock, ttl_hours=24):
        with self.lock:
            row = self.db.execute(
                "SELECT status, payload, fetched_at FROM ref_cache "
                "WHERE key_str=? AND provider=? AND stock=?",
                (key_str, provider, stock)).fetchone()
        if row is None:
            return None
        try:
            age = datetime.now() - datetime.fromisoformat(row["fetched_at"])
            if age > timedelta(hours=ttl_hours):
                return None
        except Exception:
            return None
        try:
            payload = json.loads(row["payload"]) if row["payload"] else None
        except Exception:
            payload = None
        return {"status": row["status"], "ref": payload,
                "fetched_at": row["fetched_at"], "cached": True}

    def put(self, key_str, provider, stock, status, ref):
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO ref_cache "
                "(key_str,provider,stock,status,payload,fetched_at) VALUES (?,?,?,?,?,?)",
                (key_str, provider, stock, status,
                 json.dumps(ref, ensure_ascii=False, default=str) if ref else None,
                 datetime.now().isoformat(timespec="seconds")))
            self.db.commit()

    def close(self):
        with self.lock:
            try:
                self.db.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# حل‌کنندهٔ مرجع
# ---------------------------------------------------------------------------
class ReferenceResolver:
    """
    برای هر گروه محصول، خودش مرجع قیمت پیدا می‌کند.

    جریان کار برای هر گروه:

        کش → جست‌وجو در سایت مرجع → اعتبارسنجی کاندیدها → دریافت قیمت کامل
           → ذخیره در کش

    سه وضعیت خروجی:

        ok          مرجع تأییدشده و قیمت‌دار. قابل استفاده.
        unverified  چیزی پیدا شد ولی اعتبارسنجی رد شد. در تحلیل استفاده
                    نمی‌شود و دلیلش ثبت می‌شود.
        none        هیچ کاندیدی برنگشت (محصول در سایت مرجع نیست).
    """

    def __init__(self, provider, cache, stock_for=None, ttl_hours=24,
                 delay=0.9, max_lookups=60, verbose=True):
        self.provider = provider
        self.cache = cache
        self.ttl_hours = ttl_hours
        self.delay = delay
        self.max_lookups = max_lookups
        self.verbose = verbose
        self.lookups = 0                 # تعداد پرس‌وجوهای تازه (بدون کش)
        self.cache_hits = 0
        self._last_call = 0.0

    def _throttle(self):
        gap = time.time() - self._last_call
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last_call = time.time()

    def resolve(self, group, stock=None):
        """مرجع یک گروه را برگردان. هیچ‌وقت استثنا پرت نمی‌کند."""
        key = group.get("key")
        key_s = group.get("key_str") or ""
        stock = stock or group.get("condition") or "stock"
        if stock == "unknown":
            stock = "stock"              # پیش‌فرض محافظه‌کارانه: بازار کارکرده

        cached = self.cache.get(key_s, self.provider.name, stock, self.ttl_hours)
        if cached is not None:
            self.cache_hits += 1
            out = dict(cached)
            out["query"] = group.get("query")
            out["stock"] = stock
            return out

        if self.lookups >= self.max_lookups:
            return {"status": "none", "ref": None, "stock": stock,
                    "query": group.get("query"),
                    "reason": f"سقف پرس‌وجو ({self.max_lookups}) پر شد"}

        query = group.get("query") or ""
        if not query:
            self.cache.put(key_s, self.provider.name, stock, "none", None)
            return {"status": "none", "ref": None, "stock": stock, "query": query,
                    "reason": "کوئری قابل ساخت نبود"}

        try:
            self._throttle()
            products, _total = self.provider.search(query, stock=stock)
            self.lookups += 1
        except Exception as e:
            # خطای شبکه را کش نمی‌کنیم — ممکن است موقتی باشد.
            return {"status": "none", "ref": None, "stock": stock, "query": query,
                    "reason": f"جست‌وجو ناموفق: {e}"}

        ranked = _rank(query, products)
        if not ranked:
            # «محصول در سایت مرجع نیست» با «پیدا شد ولی تأیید نشد» دو چیز
            # متفاوت است. اولی یعنی جست‌وجو را عوض کن، دومی یعنی کوئری درست
            # بوده ولی کاندیدها با کلید نمی‌خوانند.
            self.cache.put(key_s, self.provider.name, stock, "none", None)
            return {"status": "none", "ref": None, "stock": stock,
                    "query": query, "reason": "محصول در سایت مرجع پیدا نشد"}

        chosen, reason = None, "هیچ کاندیدی برنگشت"
        for p in ranked[:8]:
            ok, why = verify_candidate(key, query, p, group.get("median"))
            if ok:
                chosen = p
                break
            if reason == "هیچ کاندیدی برنگشت":
                reason = why

        if chosen is None:
            self.cache.put(key_s, self.provider.name, stock, "unverified", None)
            return {"status": "unverified", "ref": None, "stock": stock,
                    "query": query, "reason": reason}

        try:
            self._throttle()
            ref = self.provider.reference(chosen["prk"], stock=stock)
            self.lookups += 1
        except Exception as e:
            return {"status": "unverified", "ref": None, "stock": stock,
                    "query": query, "reason": f"دریافت قیمت ناموفق: {e}"}

        if not ref.get("has_price"):
            # محصول پیدا شد ولی همهٔ پیشنهادها «تماس بگیرید» بودند.
            self.cache.put(key_s, self.provider.name, stock, "unverified", ref)
            return {"status": "unverified", "ref": ref, "stock": stock,
                    "query": query,
                    "reason": "همهٔ پیشنهادها بدون قیمت اعلام‌شده بودند"}

        self.cache.put(key_s, self.provider.name, stock, "ok", ref)
        return {"status": "ok", "ref": ref, "stock": stock, "query": query,
                "matched": chosen.get("name"), "reason": "تأیید شد"}

    def stats(self):
        return {"lookups": self.lookups, "cache_hits": self.cache_hits}


def _rank(query, products):
    """رتبه‌بندی کاندیدها — همان معیار `torob_ref.rank_candidates`."""
    import torob_ref
    return torob_ref.rank_candidates(query, products)
