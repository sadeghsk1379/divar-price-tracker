# -*- coding: utf-8 -*-
"""
تطبیق متنی فارسی برای مقایسهٔ محصول.

مشترک بین مرجع ترب و موتور سود. هر دو باید یک تعریف از «این دو آگهی یک
محصول‌اند» داشته باشند، وگرنه یک طرف «آیفون ۱۳ پرومکس» را هم‌مدل می‌شمارد
و طرف دیگر نه.

سه چیزی که بدون آن‌ها تطبیق بی‌فایده است:
  ۱) ارقام فارسی/عربی → لاتین. «۱۳» باید با «13» برابر شود.
  ۲) هم‌معنی برند. «آیفون» و «iPhone» یک چیزند.
  ۳) حذف واژه‌های بی‌اثر («گوشی»، «مدل»، «ظرفیت»). همهٔ آگهی‌ها دارند.

فقط کتابخانهٔ استاندارد.
"""
import re

__all__ = ["tokens", "similarity", "numeric_signature", "norm_digits",
           "variant", "storage", "area"]

_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate(_FA_DIGITS)}
_DIGIT_MAP.update({ord(c): str(i) for i, c in enumerate(_AR_DIGITS)})

# یک محصول در ترب هم با نام فارسی و هم انگلیسی برند ثبت می‌شود.
_SYNONYMS = {
    "آیفون": "iphone", "ایفون": "iphone", "اپل": "apple",
    "سامسونگ": "samsung", "گلکسی": "galaxy", "شیائومی": "xiaomi",
    "هواوی": "huawei", "آنر": "honor", "نوکیا": "nokia",
    "سونی": "sony", "ال‌جی": "lg", "اچ‌تی‌سی": "htc",
    "لپ‌تاپ": "laptop", "لپتاپ": "laptop", "نوت‌بوک": "notebook",
    "تبلت": "tablet", "هدفون": "headphone", "کنسول": "console",
    "پلی‌استیشن": "playstation", "ایکس‌باکس": "xbox",
}

# واژه‌هایی که همهٔ آگهی‌های یک دسته دارند و هیچ اطلاعاتی حمل نمی‌کنند.
_STOPWORDS = {
    "گوشی", "موبایل", "مدل", "ظرفیت", "حافظه", "رم", "گیگابایت", "گیگ",
    "استوک", "دست", "دوم", "کارکرده", "کار", "کرده", "نو", "صفر",
    "new", "used", "stock", "dual", "sim", "سیم", "کارت", "و", "با",
    "بدون", "فروش", "خرید", "اقساطی", "اقساط", "نقد", "سالم", "تمیز",
    "متری", "خواب", "واحد", "طبقه", "فول", "امکانات",
}

# واژه‌های فارسی که به شکل‌های مختلف نوشته می‌شوند (نیم‌فاصله، فاصله)
_NORM = [("‌", ""), ("\u200c", ""), ("ي", "ی"), ("ك", "ک")]


def norm_digits(text):
    """ارقام فارسی و عربی → لاتین."""
    return (text or "").translate(_DIGIT_MAP)


def _normalize(text):
    t = norm_digits(text or "").lower()
    for a, b in _NORM:
        t = t.replace(a, b)
    t = re.sub(r"[^\w\u0600-\u06FF]+", " ", t)
    return t


def tokens(text):
    """
    واژه‌های معنادار متن — برای تطبیق، نه نمایش.
    """
    out = []
    for w in _normalize(text).split():
        if len(w) <= 1 and not w.isdigit():
            continue
        w = _SYNONYMS.get(w, w)
        if w in _STOPWORDS:
            continue
        out.append(w)
    return out


def numeric_signature(text):
    """
    اعداد کلیدی یک عنوان: مدل، ظرفیت، متراژ.

    این‌ها تعیین‌کننده‌ترین بخش یک آگهی‌اند و به‌راحتی در تطبیق واژه‌ای گم
    می‌شوند. «آیفون ۱۳» و «آیفون ۱۳ پرومکس ۲۵۶» واژه‌های مشترک زیادی دارند
    ولی محصول یکسانی نیستند؛ اعداد جدا می‌کنند.
    """
    t = _normalize(text)
    nums = set()
    for m in re.finditer(r"\d+", t):
        v = m.group(0).lstrip("0") or "0"
        nums.add(v)
    return nums


def similarity(a, b):
    """
    شباهت دو عنوان در بازهٔ [۰،۱] — F1 واژه‌ای.

    چرا F1 و نه هم‌پوشانی ساده: با هم‌پوشانی ساده «iPhone 13 Pro Max» و
    «iPhone 13» امتیاز یکسان می‌گیرند، چون واژه‌های اضافی جریمه نمی‌شوند.
    F1 دقت را هم می‌سنجد.

    ورودی می‌تواند متن یا لیست واژه باشد.
    """
    ta = a if isinstance(a, (set, list, tuple)) else tokens(a)
    tb = b if isinstance(b, (set, list, tuple)) else tokens(b)
    sa, sb = set(ta), set(tb)
    if not sa or not sb:
        return 0.0
    hit = len(sa & sb)
    if not hit:
        return 0.0
    p = hit / len(sb)
    r = hit / len(sa)
    return 2 * p * r / (p + r)


# ترتیب مهم است: «پرومکس» باید قبل از «پرو» چک شود، وگرنه پرومکس «پرو»
# شمرده می‌شود.
_VARIANTS = (
    ("promax", ("پرومکس", "پرو مکس", "promax", "pro max", "promx")),
    ("plus",   ("پلاس", "plus")),
    ("mini",   ("مینی", "mini")),
    ("ultra",  ("اولترا", "ultra")),
    ("pro",    ("پرو", "pro")),
    ("max",    ("مکس", "max")),
    ("normal", ("نرمال", "normal")),
    ("air",    ("ایر", "air")),
)

# ظرفیت‌های رایج حافظه. برای تفکیک «۱۲۸» از «۲۵۶» که دو برابر قیمت فرق دارند.
_STORAGE = (8, 16, 32, 64, 128, 256, 512, 1024, 2048)


def _variant_hit(word, key):
    """
    آیا این واژه مدل فرعی را نشان می‌دهد؟

    برابری دقیق، یا واژهٔ چسبیده به عدد («۱۳پرومکس»، «promax256»).

    چرا نه جست‌وجوی ساده: «گوشی اپل استوک» بعد از حذف فاصله می‌شود
    «اپلاستوک» که «پلاس» را در خود دارد — مدل پایه اشتباهی «پلاس» شمرده
    می‌شد و از هم‌مدل‌های خودش جدا می‌افتاد.
    """
    if word == key:
        return True
    return key in word and any(ch.isdigit() for ch in word)


def variant(text):
    """
    مدل فرعی محصول: نرمال / پرومکس / مینی / پلاس / پرو.

    این واژه‌ها تعیین‌کننده‌ترین بخش قیمت‌اند و در تطبیق واژه‌ای گم می‌شوند:
    «آیفون ۱۳ نرمال» و «آیفون ۱۳ پرومکس» بیشتر واژه‌هایشان مشترک است
    (F1 = ۰٫۶۷) ولی محصول یکسانی نیستند و قیمتشان تا دو برابر فرق دارد.

    جست‌وجو واژه‌به‌واژه است، نه روی کل متنِ به‌هم‌چسبیده (دلیلش در
    `_variant_hit`). واژه‌های چندبخشی («پرو مکس») به‌صورت دنبالهٔ مجاور
    بررسی می‌شوند تا با «پرو» تنها اشتباه نشوند.
    """
    toks = _normalize(text).split()
    if not toks:
        return None
    for name, keys in _VARIANTS:
        for k in keys:
            parts = k.split()
            if len(parts) == 1:
                if any(_variant_hit(w, parts[0]) for w in toks):
                    return name
            else:
                for i in range(len(toks) - len(parts) + 1):
                    if toks[i:i + len(parts)] == parts:
                        return name
    return None


def storage(text):
    """ظرفیت حافظه (گیگابایت) اگر در عنوان آمده باشد، وگرنه None."""
    t = _normalize(text)
    found = set()
    for m in re.finditer(r"\d+", t):
        v = int(m.group(0))
        if v in _STORAGE:
            found.add(v)
    # «۱ ترابایت» / «1TB» / «یک ترابایت» — در آگهی‌های آیفون رایج است و بدون
    # این، ظرفیت نادیده گرفته می‌شد و نسخهٔ ۱ ترابایتی با نسخهٔ ۱۲۸ گیگی
    # هم‌ظرفیت شمرده می‌شد، در حالی که قیمتشان حدود دو برابر فرق دارد.
    for m in re.finditer(r"(\d+)\s*(?:ترابایت|tb|tbyte)", t):
        v = int(m.group(1))
        if 1 <= v <= 8:
            found.add(v * 1024)
    if not found and "ترابایت" in t:
        found.add(1024)                 # «یک ترابایت» — بدون رقم
    # اگر چند عدد ظرفیت‌مانند بود (مثلاً «۱۲۸ گیگ و رم ۸»)، بزرگ‌ترین
    # محتملاً ظرفیت است.
    return max(found) if found else None


def area(text):
    """
    متراژ (متر مربع) اگر در عنوان آمده باشد.

    برای املاک حیاتی است: قیمت آپارتمان با متراژ مقیاس می‌گیرد و مقایسهٔ
    ۴۶ متری با ۱۲۰ متری کاملاً بی‌معناست.
    """
    t = _normalize(text)
    m = re.search(r"(\d+)\s*(?:متر|متری|مترمربع)", t)
    if m:
        return int(m.group(1))
    return None
