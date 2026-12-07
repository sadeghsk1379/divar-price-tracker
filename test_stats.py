# -*- coding: utf-8 -*-
"""
تست قطعی آماره‌ها — بدون شبکه.

هدف اصلی: محافظت از رگرسیون «کران پایین منفی».
توزیع قیمت چولهٔ راست است؛ اگر فاصلهٔ معتبر خطی حساب شود، کران پایین منفی
در می‌آید و هیچ آگهی طعمه‌ای حذف نمی‌شود. این تست همان حالت را قفل می‌کند.

اجرا:  python test_stats.py
"""
import sys

import divar_tracker as dt

FAILS = []


def check(name, ok, info=""):
    print(("  \u2713 " if ok else "  \u2717 ") + name + (("  \u2192 " + str(info)) if info else ""))
    if not ok:
        FAILS.append(name)


def ads(prices):
    return [{"price": p, "title": "t", "price_raw": "", "top_text": "",
             "district": "", "city": "", "category": "", "url": "", "first_seen": ""}
            for p in prices]


print("\n\u25a0 توزیع چولهٔ راست با آگهی طعمهٔ ۱۰۰۰ تومانی")
# همان الگوی واقعی دستهٔ «دوربین مداربسته» دیوار: چند آگهی خدماتی/طعمه در پایین،
# تودهٔ اصلی بین ۵ تا ۲۲ میلیون، و یکی دو آگهی گران در بالا.
skew = [1000, 90000, 250000, 1900000, 2000000, 4800000, 5500000, 9500000,
        9950000, 10500000, 11250000, 13950000] + [17700000] * 4 + [21700000] * 6 \
       + [65000000, 220000000]
st = dt.compute_stats(ads(skew))

check("کران پایین مثبت است", st["fence_lo"] is not None and st["fence_lo"] > 0,
      "fence_lo=%s" % st["fence_lo"])
check("کران پایین از میانه کوچک‌تر است", st["fence_lo"] < st["median"],
      "%s < %s" % (st["fence_lo"], st["median"]))
check("آگهی ۱۰۰۰ تومانی حذف شد", st["min_valid"] > 1000, "min_valid=%s" % st["min_valid"])
check("آگهی ۲۲۰ میلیونی حذف شد", st["max_valid"] < 220000000, "max_valid=%s" % st["max_valid"])
check("کمینهٔ خام دست‌نخورده مانده", st["min_raw"] == 1000, "min_raw=%s" % st["min_raw"])
check("بیشینهٔ خام دست‌نخورده مانده", st["max_raw"] == 220000000, "max_raw=%s" % st["max_raw"])
check("فاصلهٔ معتبر سازگار است", st["fence_lo"] <= st["min_valid"] <= st["max_valid"] <= st["fence_hi"],
      "%s <= %s <= %s <= %s" % (st["fence_lo"], st["min_valid"], st["max_valid"], st["fence_hi"]))

print("\n\u25a0 دستهٔ ارزان — جایی که فقط فاصلهٔ لگاریتمی کافی نیست")
# در دسته‌های ارزان (لوازم جانبی موبایل، کنسول بازی) خودِ چارک اول روی ۱۰۰۰
# تومان می‌نشیند، پس کران لگاریتمی زیر آن در می‌آید. نوار نسبی باید بگیردش.
cheap = [1000] * 7 + [120000, 250000, 350000, 480000, 620000,
                      750000, 900000, 1100000, 1400000, 1800000,
                      2400000, 3100000, 4200000, 5600000]
sc = dt.compute_stats(ads(cheap))
check("دستهٔ ارزان: کران پایین بالای ۱۰۰۰ است", sc["fence_lo"] > 1000,
      "fence_lo=%s" % sc["fence_lo"])
check("دستهٔ ارزان: آگهی طعمه حذف شد", sc["min_valid"] > 1000,
      "min_valid=%s" % sc["min_valid"])
check("دستهٔ ارزان: میانه دست‌نخورده", sc["median"] == 480000, "median=%s" % sc["median"])

print("\n\u25a0 میانهٔ خودِ دسته ۱۰۰۰ است — نباید حذف شود")
# اگر واقعاً بازار همان قیمت باشد، نوار نسبی نباید آن را «پرت» بشمارد.
tiny = dt.compute_stats(ads([1000, 1000, 1000, 2000, 3000]))
check("میانهٔ کوچک معتبر می‌ماند", tiny["min_valid"] == 1000, "min_valid=%s" % tiny["min_valid"])

print("\n\u25a0 حالت‌های مرزی")
check("لیست خالی کرش نمی‌کند", dt.compute_stats([])["min_valid"] is None)
one = dt.compute_stats(ads([5000]))
check("تک‌عضو", one["min_valid"] == 5000 and one["max_valid"] == 5000,
      "%s/%s" % (one["min_valid"], one["max_valid"]))
same = dt.compute_stats(ads([7000000] * 9))
check("همه برابر — IQR صفر", same["fence_lo"] == 7000000 and same["outliers"] == 0,
      "fence=%s outliers=%s" % (same["fence_lo"], same["outliers"]))
zero = dt.compute_stats(ads([0, 0, 12000000, 15000000]))
check("قیمت صفر نادیده گرفته می‌شود", zero["n_priced"] == 2 and zero["fence_lo"] > 0,
      "n_priced=%s fence_lo=%s" % (zero["n_priced"], zero["fence_lo"]))
free = dt.compute_stats(ads([0, 0, 0]))
check("همه صفر → بدون آماره", free["n_priced"] == 0 and free["min_valid"] is None)

print("\n\u25a0 هیستوگرام لگاریتمی روی دادهٔ چوله")
counts = [b["count"] for b in st["bins"]]
check("۱۲ ستون", len(counts) == 12, len(counts))
check("بیش از یک ستون پر است", sum(1 for c in counts if c) > 1, counts)
check("جمع ستون‌ها = تعداد قیمت‌ها", sum(counts) == st["n_priced"],
      "%s vs %s" % (sum(counts), st["n_priced"]))

print("\n" + "=" * 60)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
