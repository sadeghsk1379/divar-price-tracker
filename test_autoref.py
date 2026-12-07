# -*- coding: utf-8 -*-
"""
تست کشف خودکار محصول و مرجع — آفلاین و قطعی.

این ماژول نقطهٔ پرخطر کل معماری است: تنها جایی که «خودکار» تصمیم می‌گیرد.
اگر کلید محصول غلط ساخته شود، دو محصول قاطی می‌شوند؛ اگر تطبیق مرجع بی‌دقت
باشد، «چقدر زیر قیمت فروشگاهی» عددی از پایه غلط می‌شود. پس محافظ رگرسیون
لازم دارد.

تمرکز روی چیزهایی است که «ظاهراً درست» ولی غلط‌اند و همه با اندازه‌گیری
واقعی پیدا شدند:

  - «اپل واچ سری ۸ ۴۵ میل»: `tm.storage` عدد ۸ را ظرفیت می‌خواند ⇒ برچسب
    «اپل ۴۵ ۸ گیگ» که ۸ گیگ حافظه را ادعا می‌کند.
  - «آیفون ۱۳ پرو مکس ۱ ترابایت»: storage عدد ۱۰۲۴ می‌دهد ولی «۱» در امضای
    عددی می‌ماند ⇒ مدل «۱ ۱۳».
  - «آیفون ۱۳ ۵G»: عدد ۵ از خودِ «5G» می‌آید ⇒ مدل «۵ ۱۳» که وجود ندارد.
  - «سامسونگ گلکسی A54»: فقط عدد می‌گرفت ⇒ کوئری «سامسونگ 54 128».
  - «اپل واچ» و «پلی استیشن» با فاصله: تطبیق برند روی متنِ به‌هم‌چسبیده یا
    روی خروجی `tm.tokens` (که واژه‌ها را ترجمه می‌کند) شکست می‌خورد.

اجرا:  python test_autoref.py
"""
import os
import sys
import tempfile

import autoref as ar
import profit

FAILS = []


def check(name, ok, info=""):
    print(("  \u2713 " if ok else "  \u2717 ") + name
          + (("  \u2192 " + str(info)) if info else ""))
    if not ok:
        FAILS.append(name)


print("\n\u25a0 کلید محصول — برند، مدل، ظرفیت، متراژ")
key_cases = [
    ("آیفون ۱۳ نرمال ۱۲۸ گیگ", ("iphone", ("13",), "normal", 128, None)),
    ("ایفون ۱۳پرومکس ۲۵۶", ("iphone", ("13",), "promax", 256, None)),
    ("آیفون ۱۳", ("iphone", ("13",), "normal", None, None)),
    ("iPhone 13 Pro Max 1TB", ("iphone", ("13",), "promax", 1024, None)),
    ("آیفون ۱۳ پرو مکس ۱ ترابایت", ("iphone", ("13",), "promax", 1024, None)),
    ("پراید ۱۳۱", ("pride", ("131",), "normal", None, None)),
    ("پلی استیشن ۵", ("playstation", ("5",), "normal", None, None)),
    ("پلی\u200cاستیشن ۵ دیجیتال", ("playstation", ("5",), "normal", None, None)),
    ("اپل واچ سری ۸ ۴۵ میل", ("applewatch", ("8", "45"), "normal", None, None)),
    ("سامسونگ گلکسی A54 128 گیگ", ("samsung", ("a54",), "normal", 128, None)),
    ("Samsung Galaxy A54 128GB", ("samsung", ("a54",), "normal", 128, None)),
    ("گلکسی S21 اولترا 256", ("samsung", ("s21",), "ultra", 256, None)),
    ("مک بوک ایر ام ۲ ۲۵۶", ("macbook", ("2",), "air", 256, None)),
    ("ردمی نوت ۱۲ پرو", ("redmi", ("12",), "pro", None, None)),
    # بدون هویت محصول — باید None باشد
    ("آپارتمان ۱۰۰ متری", None),
    ("کیف چرم دست دوز", None),
    ("خرید و فروش خودرو", None),
    ("گوشی اپل استوک", None),          # برند تنها، هویت محصول نیست
    ("لپ تاپ ایسوس", None),
]
for txt, exp in key_cases:
    got = ar.product_key(txt)
    check("%-38s → %s" % (txt[:38], exp), got == exp, got)

print("\n\u25a0 دو موردی که «شبیه درست» ولی غلط بودند")
# «۵G» نباید مدل «۵» بسازد
k5g = ar.product_key("آیفون ۱۳ ۵G")
check("«۵G» مدل «۵» نمی‌سازد", k5g == ("iphone", ("13",), "normal", None, None), k5g)
# ساعت: عدد سری نباید ظرفیت شمرده شود
kw = ar.product_key("اپل واچ سری ۸ ۴۵ میل")
check("ساعت: سری ۸ ظرفیت نیست", kw and kw[3] is None, kw)
# واحد حافظه نباید کد مدل شود، وگرنه نسخهٔ فارسی و انگلیسی جدا می‌افتند
kp = ar.product_key("آیفون ۱۳ نرمال ۱۲۸ گیگ")
ke = ar.product_key("iPhone 13 128GB")
check("فارسی و انگلیسی یک کلید می‌دهند", kp == ke, "%s vs %s" % (kp, ke))

print("\n\u25a0 برچسب و کوئری مرجع")
k = ar.product_key("ایفون ۱۳پرومکس ۲۵۶")
check("برچسب پرومکس", ar.key_label(k) == "آیفون 13 پرومکس 256 گیگ", ar.key_label(k))
check("کوئری پرومکس", ar.key_query(k) == "آیفون 13 پرومکس 256", ar.key_query(k))
k = ar.product_key("آیفون ۱۳ پرو مکس ۱ ترابایت")
check("ترابایت در کوئری خوانا است", "1 ترابایت" in ar.key_query(k), ar.key_query(k))
check("کلید پایدار است", ar.key_str(k) == ar.key_str(ar.product_key(
    "آیفون ۱۳ پرو مکس ۱ ترابایت")), ar.key_str(k))

print("\n\u25a0 لوازم جانبی — باگ واقعی که اسکن زنده لو داد")
# در اسکن واقعی دستهٔ «موبایل»، ۸ آگهی «قاب های ایفون ۱۳ پرو مکس» یک گروه
# محصول ساختند با میانهٔ ۱٫۴ میلیون تومان و موتور سود گفت «+۲۲٪ سود».
acc_cases = [
    ("قاب های ایفون 13 پرو مکس ساده شیک", True),
    ("کاور شفاف آیفون ۱۳", True),
    ("گلس محافظ صفحه آیفون ۱۳", True),
    ("شارژر فست ۲۰ وات اپل", True),
    # این‌ها نباید حذف شوند — واژه‌های دوپهلو
    ("آیفون ۱۳ جعبه پلمپ", False),          # کالای نو و سالم
    ("لپ تاپ ایسوس سرویس شده", False),       # توصیف وضعیت
    ("کیف حمل مک بوک ۱۳ اینچ", False),      # «کیف» در فهرست نیست
    ("برند اصلی آیفون ۱۳ نرمال ۱۲۸", False),  # «برند» نباید «بند» شمرده شود
    ("آیفون ۱۳ نرمال ۱۲۸ گیگ", False),
    ("لپ تاپ ایسوس با قابلیت تاچ", False),   # «قابلیت» ≠ «قاب»، «تاچ» دوپهلو
]
for txt, exp in acc_cases:
    got = ar.is_accessory(txt)
    check("%-38s → %s" % (txt[:38], exp), got == exp, got)

# لوازم جانبی نباید گروه محصول بسازند
acc_ads = [{"title": "قاب های ایفون ۱۳ پرو مکس", "price": p, "top_text": ""}
           for p in (300_000, 350_000, 400_000)]
st = {}
check("گروه لوازم جانبی ساخته نشد",
      ar.group_ads(acc_ads, profit.condition_of, min_n=3, stats=st) == [],
      st)
check("شمارندهٔ لوازم جانبی پر شد", st.get("accessory") == 3, st)

# آگهی جانبی در میان گوشی‌های واقعی نباید میانه را آلوده کند
mixed = [{"title": "آیفون ۱۳ نرمال ۱۲۸ گیگ", "price": p, "top_text": ""}
         for p in (120_000_000, 122_000_000, 124_000_000)]
mixed.append({"title": "قاب آیفون ۱۳ نرمال ۱۲۸", "price": 400_000, "top_text": ""})
st2 = {}
g_mixed = ar.group_ads(mixed, profit.condition_of, min_n=3, stats=st2)
check("گروه گوشی سالم ماند", len(g_mixed) == 1 and g_mixed[0]["n"] == 3,
      [(g["label"], g["n"]) for g in g_mixed])
check("میانه با قاب آلوده نشد",
      g_mixed and g_mixed[0]["median"] == 122_000_000,
      g_mixed[0]["median"] if g_mixed else None)

print("\n\u25a0 وضعیت غالب گروه")
ads_cond = [{"top_text": "کارکرده"}, {"top_text": "کارکرده"}, {"top_text": "نو"}]
check("غالب = کارکرده", ar.dominant_condition(ads_cond, profit.condition_of) == "used",
      ar.dominant_condition(ads_cond, profit.condition_of))
check("همه نامشخص", ar.dominant_condition([{"top_text": ""}],
                                          profit.condition_of) == "unknown")

print("\n\u25a0 گروه‌بندی کلیددار")
ads = []
for p in (120_000_000, 125_000_000, 130_000_000):
    ads.append({"title": "آیفون ۱۳ نرمال ۱۲۸ گیگ", "price": p,
                "top_text": "کارکرده", "token": "a%d" % p})
for p in (150_000_000, 155_000_000, 160_000_000):
    ads.append({"title": "ایفون ۱۳پرومکس ۲۵۶", "price": p,
                "top_text": "کارکرده", "token": "b%d" % p})
# این دو گروه کوچک‌اند و باید حذف شوند
for p in (90_000_000, 95_000_000):
    ads.append({"title": "آیفون ۱۲ نرمال ۶۴ گیگ", "price": p,
                "top_text": "کارکرده", "token": "c%d" % p})
# بی‌قیمت — اصلاً وارد نمی‌شود
ads.append({"title": "آیفون ۱۳ نرمال ۱۲۸ گیگ", "price": None, "top_text": ""})

groups = ar.group_ads(ads, profit.condition_of, min_n=3)
labels = [g["label"] for g in groups]
check("دو گروه کلیددار ساخته شد", len(groups) == 2, labels)
check("گروه کوچک حذف شد", all(g["n"] >= 3 for g in groups), [g["n"] for g in groups])
g13 = next((g for g in groups if "پرومکس" not in g["label"]), None)
check("گروه آیفون ۱۳ پیدا شد", g13 is not None, labels)
if g13:
    check("همهٔ اعضا قیمت‌دار", g13["n"] == 3 and g13["n_priced"] == 3,
          "%s/%s" % (g13["n"], g13["n_priced"]))
    check("میانه = ۱۲۵ میلیون", g13["median"] == 125_000_000, g13["median"])
    check("نوع = کلیددار", g13["kind"] == "key", g13["kind"])
    check("وضعیت = کارکرده", g13["condition"] == "used", g13["condition"])
    check("کوئری از کلید ساخته شده", g13["query"] == "آیفون 13 128", g13["query"])
    check("کران معتبر محاسبه شده",
          g13["min_valid"] and g13["max_valid"]
          and g13["min_valid"] <= g13["median"] <= g13["max_valid"],
          (g13["min_valid"], g13["max_valid"]))

print("\n\u25a0 گروه‌بندی شباهتی — کالاهای بی‌هویت")
furn = [
    {"title": "مبل راحتی استیل هفت نفره", "price": 30_000_000, "top_text": ""},
    {"title": "مبل راحتی استیل ۷ نفره", "price": 32_000_000, "top_text": ""},
    {"title": "مبل راحتی استیل هفت نفره سالم", "price": 28_000_000, "top_text": ""},
]
g_furn = ar.group_ads(furn, profit.condition_of, min_n=3)
check("مبلمان یک خوشه شد", len(g_furn) == 1 and g_furn[0]["n"] == 3,
      [(g["label"], g["n"]) for g in g_furn])
if g_furn:
    check("نوع = شباهتی", g_furn[0]["kind"] == "sim", g_furn[0]["kind"])
    check("خوشهٔ شباهتی کلید ندارد", g_furn[0]["key"] is None)
    check("شناسهٔ خوشه با sim: شروع می‌شود",
          g_furn[0]["key_str"].startswith("sim:"), g_furn[0]["key_str"])

print("\n\u25a0 اعتبارسنجی کاندید مرجع")
key13 = ar.product_key("آیفون ۱۳ نرمال ۱۲۸ گیگ")
MED = 126_500_000
ok, why = ar.verify_candidate(key13, "آیفون 13 128", {
    "name": "گوشی اپل (استوک) iPhone 13 | حافظه 128 گیگابایت",
    "price": 109_000_000, "prk": "p1"}, MED)
check("کاندید درست پذیرفته شد", ok, why)

ok, why = ar.verify_candidate(key13, "q", {
    "name": "iPhone 13 Pro Max 256GB", "price": 150_000_000}, MED)
check("پرومکس رد شد", not ok and "مدل فرعی" in why, why)

ok, why = ar.verify_candidate(key13, "q", {
    "name": "iPhone 13 256GB", "price": 140_000_000}, MED)
check("ظرفیت ناهمخوان رد شد", not ok and "ظرفیت" in why, why)

ok, why = ar.verify_candidate(key13, "q", {
    "name": "iPhone 14 128GB", "price": 150_000_000}, MED)
check("مدل ناهمخوان رد شد", not ok and "شمارهٔ مدل" in why, why)

ok, why = ar.verify_candidate(key13, "q", {
    "name": "iPhone 13 128GB", "price": 5_000_000}, MED)
check("اختلاف فاحش دو منبع رد شد", not ok and "اختلاف دو منبع" in why, why)

ok, why = ar.verify_candidate(key13, "q", {
    "name": "iPhone 13 128GB", "price": None}, MED)
check("بدون قیمت رد شد", not ok and "بدون قیمت" in why, why)

ok, why = ar.verify_candidate(key13, "q", None, MED)
check("محصول خالی رد شد", not ok, why)

# گروه شباهتی (key=None): فقط سازگاری دو منبع بررسی می‌شود
ok, why = ar.verify_candidate(None, "مبل راحتی", {
    "name": "مبل راحتی استیل", "price": 31_000_000}, 30_000_000)
check("گروه بی‌کلید: کاندید معقول پذیرفته شد", ok, why)
ok, why = ar.verify_candidate(None, "مبل راحتی", {
    "name": "مبل راحتی استیل", "price": 400_000_000}, 30_000_000)
check("گروه بی‌کلید: کاندید پرت رد شد", not ok and "اختلاف دو منبع" in why, why)

print("\n\u25a0 کش مرجع")
tmpdir = tempfile.mkdtemp(prefix="autoref_test_")
cache = ar.RefCache(os.path.join(tmpdir, "t.db"))
cache.put("k1", "fake", "stock", "ok", {"median": 100, "has_price": True})
got = cache.get("k1", "fake", "stock")
check("بازیابی از کش", got and got["status"] == "ok" and got["ref"]["median"] == 100,
      got)
check("رکورد ناموجود None می‌دهد", cache.get("nope", "fake", "stock") is None)
check("وضعیت متفاوت، رکورد جدا", cache.get("k1", "fake", "new") is None)
check("TTL صفر = منقضی",
      cache.get("k1", "fake", "stock", ttl_hours=0) is None)
cache.put("k1", "fake", "stock", "ok", {"median": 200, "has_price": True})
check("بازنویسی همان کلید", cache.get("k1", "fake", "stock")["ref"]["median"] == 200)
cache.close()


class FakeProvider(ar.Provider):
    """ارائه‌دهندهٔ تقلبی — شبکه در تست لازم نیست."""
    name = "fake"
    label = "تست"

    def __init__(self, products, ref, fail=False):
        self.products = products
        self.ref = ref
        self.fail = fail
        self.search_calls = 0
        self.ref_calls = 0

    def search(self, query, stock=None):
        self.search_calls += 1
        if self.fail:
            raise RuntimeError("شبکه قطع")
        return list(self.products), len(self.products)

    def reference(self, prk, stock=None):
        self.ref_calls += 1
        return dict(self.ref)


def make_group(title, median, min_n=3):
    ads = [{"title": title, "price": median, "top_text": "کارکرده"}]
    return ar.group_ads(ads, profit.condition_of, min_n=1)[0]


print("\n\u25a0 حل‌کنندهٔ مرجع")
cache2 = ar.RefCache(os.path.join(tmpdir, "r.db"))
group = make_group("آیفون ۱۳ نرمال ۱۲۸ گیگ", MED)

prov = FakeProvider(
    [{"prk": "p1", "name": "iPhone 13 128GB", "name2": "",
      "price": 109_000_000, "is_adv": False}],
    {"has_price": True, "median": 109_000_000, "min": 105_000_000,
     "max": 115_000_000, "name": "iPhone 13 128GB", "n_priced": 20,
     "stock": "stock", "stock_label": "کارکرده", "prk": "p1"})
res = ar.ReferenceResolver(prov, cache2, delay=0.0)
out = res.resolve(group)
check("مرجع تأییدشده", out["status"] == "ok", out)
check("قیمت مرجع برگشت", (out["ref"] or {}).get("median") == 109_000_000, out.get("ref"))
out2 = res.resolve(group)
check("اجرای دوم از کش می‌آید", out2["status"] == "ok" and res.cache_hits == 1,
      res.stats())
check("کش شبکه را تکرار نکرد", prov.search_calls == 1, prov.search_calls)

# کاندیدی که تأیید نمی‌شود — ظرفیت می‌خواند ولی مدل نه
cache3 = ar.RefCache(os.path.join(tmpdir, "u.db"))
prov_u = FakeProvider([{"prk": "p2", "name": "iPhone 14 128GB", "name2": "",
                        "price": 150_000_000, "is_adv": False}], {})
res_u = ar.ReferenceResolver(prov_u, cache3, delay=0.0)
out = res_u.resolve(group)
check("کاندید ناهمخوان → unverified", out["status"] == "unverified", out)
check("دلیل رد ثبت شده", "شمارهٔ مدل" in (out.get("reason") or ""), out.get("reason"))

# ظرفیت ناهمخوان هم باید رد شود (قبل از بررسی مدل)
cache3b = ar.RefCache(os.path.join(tmpdir, "u2.db"))
prov_u2 = FakeProvider([{"prk": "p3", "name": "iPhone 13 256GB", "name2": "",
                         "price": 150_000_000, "is_adv": False}], {})
out = ar.ReferenceResolver(prov_u2, cache3b, delay=0.0).resolve(group)
check("ظرفیت ناهمخوان رد شد", out["status"] == "unverified"
      and "ظرفیت" in (out.get("reason") or ""), out.get("reason"))

# محصولی که در سایت مرجع نیست
cache4 = ar.RefCache(os.path.join(tmpdir, "n.db"))
res_n = ar.ReferenceResolver(FakeProvider([], {}), cache4, delay=0.0)
out = res_n.resolve(group)
check("بدون کاندید → none", out["status"] == "none", out)
check("دلیل none روشن است", "پیدا نشد" in (out.get("reason") or ""), out.get("reason"))

# خطای شبکه نباید کش شود — ممکن است موقتی باشد
cache5 = ar.RefCache(os.path.join(tmpdir, "f.db"))
prov_f = FakeProvider([], {}, fail=True)
res_f = ar.ReferenceResolver(prov_f, cache5, delay=0.0)
out = res_f.resolve(group)
check("خطای شبکه استثنا پرت نکرد", out["status"] == "none", out)
check("خطای شبکه دلیل دارد", "جست‌وجو ناموفق" in (out.get("reason") or ""),
      out.get("reason"))
out = res_f.resolve(group)
check("خطای شبکه کش نشد (تلاش دوباره)", prov_f.search_calls == 2,
      prov_f.search_calls)

# سقف پرس‌وجو
cache6 = ar.RefCache(os.path.join(tmpdir, "m.db"))
res_m = ar.ReferenceResolver(prov, cache6, delay=0.0, max_lookups=0)
out = res_m.resolve(make_group("آیفون ۱۲ نرمال ۶۴ گیگ", 90_000_000))
check("سقف پرس‌وجو رعایت شد", out["status"] == "none" and "سقف" in out["reason"],
      out.get("reason"))

cache2.close()
cache3.close()
cache3b.close()
cache4.close()
cache5.close()
cache6.close()

print("\n" + "=" * 62)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
