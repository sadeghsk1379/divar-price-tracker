# -*- coding: utf-8 -*-
"""
تست موتور سود — آفلاین و قطعی.

این ماژول عددی تولید می‌کند که ممکن است کاربر بر اساسش پول خرج کند، پس
تست‌ها باید محافظ رگرسیون باشند، نه نمایش. تمرکز روی چیزهایی است که
«ظاهراً درست» ولی غلط‌اند:

  - مقایسهٔ آگهی کارکرده با مبنای نو (سود را دو برابر می‌کند)
  - «در حد نو» که «نو» شمرده شود
  - حکم دادن با نمونهٔ ناکافی
  - علامت سود وقتی قیمت خرید بالای بازار است

اجرا:  python test_profit.py
"""
import os
import sys

import profit as pf

FAILS = []


def check(name, ok, info=""):
    print(("  \u2713 " if ok else "  \u2717 ") + name + (("  \u2192 " + str(info)) if info else ""))
    if not ok:
        FAILS.append(name)


def ad(price, top="", title="t", token=None):
    return {"price": price, "top_text": top, "title": title,
            "token": token or ("tok%d" % price), "url": "u", "district": "d",
            "city": "تهران"}


print("\n\u25a0 تشخیص وضعیت از top_text (فیلد مخلوط)")
cases = [
    ("نو", "new"), ("صفر", "new"), ("۰ کیلومتر", "new"), ("0 کیلومتر", "new"),
    ("کارکرده", "used"), ("در حد نو", "used"), ("در حدنو", "used"),
    ("۳۰۰,۰۰۰ کیلومتر", "used"), ("۱۰ کیلومتر", "used"), ("۵۰ کیلومتر", "used"),
    ("", "unknown"), ("تهران", "unknown"),
]
for txt, want in cases:
    got = pf.condition_of({"top_text": txt})
    check("«%s» → %s" % (txt or "(خالی)", pf.CONDITION_LABELS[want]), got == want,
          pf.CONDITION_LABELS[got])
check("«در حد نو» نو شمرده نمی‌شود", pf.condition_of({"top_text": "در حد نو"}) == "used")

print("\n\u25a0 تلهٔ اصلی: وضعیت‌ها نباید با هم مخلوط شوند")
# ۶ آگهی نو (میانه ~۱۰۰M) و ۶ آگهی کارکرده (میانه ~۵۰M).
# یک آگهی کارکردهٔ ۴۰M باید با مبنای ۵۰M سنجیده شود، نه ۱۰۰M.
ads = ([ad(95_000_000, "نو"), ad(100_000_000, "نو"), ad(105_000_000, "نو"),
        ad(110_000_000, "نو"), ad(115_000_000, "نو"), ad(120_000_000, "نو")] +
       [ad(45_000_000, "کارکرده"), ad(50_000_000, "کارکرده"),
        ad(52_000_000, "کارکرده"), ad(55_000_000, "کارکرده"),
        ad(58_000_000, "کارکرده"), ad(40_000_000, "کارکرده", token="CHEAP")])
r = pf.analyze(ads, opts={"threshold_pct": 10, "risk_pct": 0})
b = r["benchmarks"]
check("مبنای نو جدا از کارکرده", b["new"]["benchmark"] != b["used"]["benchmark"],
      "نو=%s کارکرده=%s" % (b["new"]["benchmark"], b["used"]["benchmark"]))
check("مبنای نو بزرگ‌تر است", b["new"]["benchmark"] > b["used"]["benchmark"],
      "%s > %s" % (b["new"]["benchmark"], b["used"]["benchmark"]))
row = next(x for x in r["rows"] if x["token"] == "CHEAP")
check("آگهی کارکرده با مبنای کارکرده سنجیده شد",
      row["benchmark"] == b["used"]["benchmark"], row["benchmark"])
check("همان آگهی زیر مبنای نو سنجیده نشد",
      row["benchmark"] != b["new"]["benchmark"])

print("\n\u25a0 ریاضیات سود")
# مبنای ۵۰M، خرید ۴۰M، ریسک ۸٪ → ۴M، سود = ۵۰ − ۴ − ۴۰ = ۶M → ۱۵٪
one = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                 [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                 opts={"threshold_pct": 10, "risk_pct": 8})
row = next(x for x in one["rows"] if x["token"] == "A")
check("قیمت فروش = میانهٔ معتبر بازار", row["sell"] == 50_000_000, row["sell"])
check("بافر ریسک ۸٪ = ۴٬۰۰۰٬۰۰۰", row["risk"] == 4_000_000, row["risk"])
check("سود خالص = ۶٬۰۰۰٬۰۰۰", row["profit"] == 6_000_000, row["profit"])
check("حاشیه ۱۵٪", row["margin_pct"] == 15.0, row["margin_pct"])
check("حکم: ارزش دارد", row["verdict"] == "ارزش دارد", row["verdict"])

# همان خرید ولی بالای بازار → ضرر
over = pf.analyze([ad(60_000_000, "کارکرده", token="A")] +
                  [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                  opts={"threshold_pct": 10, "risk_pct": 8})
row = next(x for x in over["rows"] if x["token"] == "A")
check("خرید بالای بازار → سود منفی", row["profit"] < 0, row["profit"])
check("حکم: ارزش ندارد", row["verdict"] == "ارزش ندارد", row["verdict"])
check("دلیل ذکر شد", "بالاتر" in row["why"], row["why"])

# زیر آستانه ولی سود مثبت
thin = pf.analyze([ad(46_000_000, "کارکرده", token="A")] +
                  [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                  opts={"threshold_pct": 10, "risk_pct": 0})
row = next(x for x in thin["rows"] if x["token"] == "A")
check("سود مثبت ولی زیر آستانه → رد",
      row["profit"] > 0 and row["verdict"] == "ارزش ندارد",
      "سود=%s حکم=%s" % (row["profit"], row["verdict"]))

print("\n\u25a0 آستانه اثر دارد")
for th, want in ((5, "ارزش دارد"), (30, "ارزش ندارد")):
    rr = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                    [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                    opts={"threshold_pct": th, "risk_pct": 8})
    got = next(x for x in rr["rows"] if x["token"] == "A")["verdict"]
    check("آستانه %d٪ → %s" % (th, want), got == want, got)

print("\n\u25a0 نمونهٔ ناکافی نباید حکم بدهد")
few = pf.analyze([ad(40_000_000, "کارکرده", token="A"),
                  ad(50_000_000, "کارکرده", token="B")],
                 opts={"min_group": 3})
check("حکم نامشخص است", all(x["verdict"] == "نامشخص" for x in few["rows"]),
      [x["verdict"] for x in few["rows"]])
check("دلیل توضیح داده شد", "کافی" in few["rows"][0]["why"], few["rows"][0]["why"])
check("مبنای None است", few["benchmarks"]["used"]["benchmark"] is None)
check("شمارش درست", few["summary"]["n_judged"] == 0 and few["summary"]["n"] == 2,
      few["summary"])

print("\n\u25a0 مرجع ترب: فقط «چقدر زیر قیمت فروشگاهی»، نه سود")
# مرجع باید با مبنای دیوار سازگار باشد، وگرنه قانون تطبیق دو منبع حکم را
# متوقف می‌کند (تست جداگانه‌اش پایین‌تر است).
refs = {"stock": {"has_price": True, "name": "آیفون ۱۳ استوک", "min": 48_000_000,
                  "median": 50_000_000, "max": 55_000_000,
                  "url": "https://torob.com/p/x", "stock_label": "کارکرده",
                  "n_priced": 7}}
r2 = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                refs=refs, opts={"threshold_pct": 10, "risk_pct": 8})
row = next(x for x in r2["rows"] if x["token"] == "A")
check("قیمت فروش از دیوار آمد نه ترب", row["sell"] == 50_000_000, row["sell"])
check("مرجع فروشگاهی جداگانه ثبت شد", row["shop_ref_min"] == 48_000_000,
      row["shop_ref_min"])
check("اختلاف با فروشگاه محاسبه شد", row["vs_shop_pct"] == 16.7, row["vs_shop_pct"])
check("مرجع سازگار هشدار نمی‌دهد", r2["bench_warnings"] == [],
      r2["bench_warnings"])

print("\n\u25a0 تطبیق دو منبع: اختلاف فاحش ⇒ حکم متوقف می‌شود")
# اندازه‌گیری واقعی: مبنای گروه «نو» در هدف «آیفون ۱۳ — تهران» ۵۰ میلیون درآمد
# در حالی که ترب برای همان مدل نو ۱۸۵ میلیون می‌گفت (۳٫۷ برابر). علت: آگهی‌های
# اقساطی و جعلی. اگر حکم بدهیم، «بهترین گزینه» یک آگهی ۲۶ میلیونی می‌شود.
bad = {"new": {"has_price": True, "name": "آیفون ۱۳ نو", "min": 160_000_000,
               "median": 185_000_000, "max": 210_000_000, "url": "u",
               "stock_label": "نو", "n_priced": 2}}
r7 = pf.analyze([ad(26_000_000, "نو", token="A")] +
                [ad(50_000_000, "نو", token="b%d" % i) for i in range(4)],
                refs=bad, opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in r7["rows"] if x["token"] == "A")
check("حکم داده نشد", row["verdict"] == "نامشخص", row["verdict"])
check("دلیل: اختلاف دو منبع", "اختلاف" in row["why"], row["why"][:60])
check("مبنا نامعتبر علامت خورد", row["basis"] == "نامعتبر", row["basis"])
check("هشدار منتشر شد", len(r7["bench_warnings"]) == 1, r7["bench_warnings"])
check("هیچ خرید تأییدشده‌ای نیست", r7["summary"]["n_buy"] == 0,
      r7["summary"]["n_buy"])

# و اگر مرجع نباشد، حکم بر مبنای دیوار داده می‌شود (بدون هشدار)
r8 = pf.analyze([ad(26_000_000, "نو", token="A")] +
                [ad(50_000_000, "نو", token="b%d" % i) for i in range(4)],
                opts={"risk_pct": 8, "threshold_pct": 10})
check("بدون مرجع، حکم داده می‌شود",
      next(x for x in r8["rows"] if x["token"] == "A")["verdict"] != "نامشخص",
      next(x for x in r8["rows"] if x["token"] == "A")["verdict"])
check("بدون مرجع هشدار نیست", r8["bench_warnings"] == [])

print("\n\u25a0 آگهی اقساطی: قیمت پیش‌پرداخت است، نه قیمت کالا")
# اندازه‌گیری واقعی: «۱۳ نرمال قسطی» با ۲۵ میلیون در بازار ۱۲۶ میلیونی، سود
# ۳۴۰٪ می‌گرفت و صدر فهرست می‌نشست.
inst = pf.analyze([ad(25_000_000, "کارکرده", title="۱۳ نرمال قسطی", token="INST"),
                   ad(35_000_000, "کارکرده",
                      title="آیفون ۱۳نرمال اقساط بدون چک و ضامن", token="INST2")] +
                  [ad(120_000_000 + i * 1_000_000, "کارکرده",
                      title="آیفون ۱۳ نرمال 128 گیگ", token="i%d" % i)
                   for i in range(6)],
                  opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in inst["rows"] if x["token"] == "INST")
check("اقساطی حکم نمی‌گیرد", row["verdict"] == "مشکوک", row["verdict"])
check("دلیل: پیش‌پرداخت", "پیش‌پرداخت" in row["why"], row["why"][:60])
check("اقساطی در بهترین گزینه‌ها نیست",
      (inst["summary"]["best"] or {}).get("token") not in ("INST", "INST2"),
      (inst["summary"]["best"] or {}).get("token"))
check("تشخیص اقساطی درست است",
      pf.is_installment("پراید دوگانه کارخانه نقد و اقساط")
      and pf.is_installment("iPhone 13 قسطی") and not pf.is_installment("آیفون ۱۳ نرمال"))

print("\n\u25a0 آگهی اقساطی مبنای فروش را آلوده نمی‌کند")
# باگ واقعی که اسکن دسته‌ای لو داد: در اسکن «آیفون ۱۳»، گروهی با میانهٔ
# ۲۵ میلیون ساخته شد در حالی که گوشی واقعی همان مدل حدود ۱۲۰ میلیون بود —
# سه آگهی اقساطی میانهٔ گروه را پایین کشیده بودند. قبلاً اقساطی‌ها از
# *حکم‌دادن* کنار گذاشته می‌شدند ولی در محاسبهٔ میانه می‌ماندند.
mix = ([ad(25_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 قسطی", token="I1"),
        ad(28_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 اقساط", token="I2"),
        ad(30_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 پیش‌پرداخت", token="I3")] +
       [ad(120_000_000 + i * 1_000_000, "کارکرده",
           title="آیفون ۱۳ نرمال 128 گیگ", token="ok%d" % i) for i in range(4)])
res = pf.analyze(mix, opts={"min_group": 3, "threshold_pct": 10})
bm = res["benchmarks"]["used"]
check("اقساطی‌ها شمرده و کنار گذاشته شدند", bm["n_installment"] == 3, bm["n_installment"])
check("مبنا از آگهی‌های واقعی آمد", bm["benchmark"] and bm["benchmark"] >= 120_000_000,
      bm["benchmark"])
check("میانه آلوده نشد", bm["median"] >= 120_000_000, bm["median"])
# یک آگهی واقعی نباید در سایهٔ اقساطی‌ها سود کاذب بگیرد
r_ok = next(x for x in res["rows"] if x["token"] == "ok0")
check("آگهی واقعی سود کاذب نگرفت",
      r_ok["verdict"] in ("ارزش دارد", "ارزش ندارد") and r_ok["basis"] == "همتا",
      "%s / %s" % (r_ok["verdict"], r_ok["basis"]))
check("سود آگهی واقعی معقول است",
      r_ok.get("margin_pct") is not None and abs(r_ok["margin_pct"]) < 30,
      r_ok.get("margin_pct"))

print("\n\u25a0 تطبیق وضعیت با بایند ترب")
# بایند «نو» نباید روی آگهی کارکرده اعمال شود
refs2 = {"new": {"has_price": True, "name": "نو", "min": 160_000_000,
                 "median": 185_000_000, "max": 210_000_000,
                 "url": "u", "stock_label": "نو", "n_priced": 2}}
r3 = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                refs=refs2, opts={"risk_pct": 8})
row = next(x for x in r3["rows"] if x["token"] == "A")
check("بایند نو روی آگهی کارکرده اعمال نشد", row["shop_ref_min"] is None,
      row["shop_ref_min"])
check("حکم سود همچنان درست است", row["verdict"] == "ارزش دارد", row["verdict"])

print("\n\u25a0 مرجع بدون قیمت نباید کرش کند")
r4 = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                refs={"stock": {"has_price": False, "min": None, "median": None}},
                opts={"risk_pct": 8})
row = next(x for x in r4["rows"] if x["token"] == "A")
check("مرجع بی‌قیمت نادیده گرفته شد", row["shop_ref_min"] is None)
check("سود با مبنای دیوار محاسبه شد", row["profit"] == 6_000_000, row["profit"])

print("\n\u25a0 آگهی بدون قیمت نادیده گرفته می‌شود")
r5 = pf.analyze([ad(None, "کارکرده", token="N"), ad(0, "کارکرده", token="Z")] +
                [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                opts={"risk_pct": 0})
check("آگهی بدون قیمت در ردیف‌ها نیست",
      all(x["token"] not in ("N", "Z") for x in r5["rows"]),
      [x["token"] for x in r5["rows"]])

print("\n\u25a0 خروجی کامل و قابل حسابرسی")
r6 = pf.analyze([ad(40_000_000, "کارکرده", token="A")] +
                [ad(50_000_000, "کارکرده", token="b%d" % i) for i in range(4)],
                refs=refs, opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in r6["rows"] if x["token"] == "A")
need = ("sell", "buy", "risk", "fees", "fixed", "costs", "profit", "margin_pct",
        "benchmark", "bench_n", "condition", "verdict", "why", "confidence")
missing = [k for k in need if k not in row]
check("همهٔ ورودی‌های حکم در خروجی هستند", not missing, missing)
check("پیش‌فرض‌ها برگردانده شدند", r6["opts"]["threshold_pct"] == 10,
      r6["opts"]["threshold_pct"])
check("جمع هزینه‌ها درست", row["costs"] == row["fees"] + row["risk"] + row["fixed"],
      row["costs"])
check("سود = فروش − هزینه − خرید",
      row["profit"] == row["sell"] - row["costs"] - row["buy"], row["profit"])
check("بهترین گزینه در خلاصه", r6["summary"]["best"] is not None)
check("خلاصه شمارش درست",
      r6["summary"]["n"] == len(r6["rows"]) and
      (r6["summary"]["n_judged"] + r6["summary"]["n_unknown"]
       + r6["summary"]["n_suspicious"]) == r6["summary"]["n"],
      r6["summary"])

print("\n\u25a0 گیت واقع‌گرایی: آگهی طعمه نباید «بهترین گزینه» شود")
# باگ واقعی: «آیفون ۱۳» ۱۰٬۰۰۰ تومانی سود ۱٬۱۵۹٬۱۰۰٪ می‌گرفت و صدر فهرست
# می‌نشست، چون قیمت خودِ آگهی در برابر کران معتبر بررسی نمی‌شد.
bait = pf.analyze([ad(10_000, "کارکرده", title="آیفون۱۳", token="BAIT")] +
                  [ad(50_000_000, "کارکرده", title="آیفون ۱۳ نرمال ۱۲۸",
                      token="b%d" % i) for i in range(6)],
                  opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in bait["rows"] if x["token"] == "BAIT")
check("آگهی طعمه حکم نمی‌گیرد", row["verdict"] == "مشکوک", row["verdict"])
check("دلیل: قیمت غیرواقعی", "غیرواقعی" in row["why"], row["why"][:70])
check("برچسب بررسی دستی", "بررسی دستی" in (row["caveat"] or ""), row["caveat"])
check("در بهترین گزینه‌ها نیست",
      (bait["summary"]["best"] or {}).get("token") != "BAIT",
      (bait["summary"]["best"] or {}).get("token"))
check("حاشیهٔ نامعقول تولید نشد",
      all((r.get("margin_pct") or 0) < 1000 for r in bait["rows"]),
      [r.get("margin_pct") for r in bait["rows"] if r.get("margin_pct")])

print("\n\u25a0 مبنای همتا: مدل گران‌تر نباید با میانهٔ مدل ارزان سنجیده شود")
# باگ واقعی: «آیفون ۱۳ پرومکس ۲۵۶» با میانهٔ «آیفون ۱۳ نرمال ۱۲۸» سود کاذب
# ~۱۳۱٪ می‌گرفت. مبنا باید از آگهی‌های هم‌مدل بیاید.
peers = ([ad(50_000_000 + i * 1_000_000, "کارکرده",
             title="آیفون ۱۳ نرمال ۱۲۸ گیگ", token="p%d" % i) for i in range(8)] +
         [ad(120_000_000 + i * 2_000_000, "کارکرده",
             title="آیفون ۱۳ پرومکس ۲۵۶ گیگ", token="m%d" % i) for i in range(8)])
peers.append(ad(105_000_000, "کارکرده",
                title="آیفون ۱۳ پرومکس ۲۵۶ گیگ", token="TARGET"))
pm = pf.analyze(peers, opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in pm["rows"] if x["token"] == "TARGET")
check("مبنا از آگهی‌های هم‌مدل آمد", row["basis"] == "همتا", row["basis"])
check("مبنا نزدیک پرومکس است نه نرمال", row["benchmark"] > 110_000_000,
      f"{row['benchmark']:,}")
check("سود کاذب ۱۳۰٪ تولید نشد", (row.get("margin_pct") or 0) < 60,
      f"{row.get('margin_pct')}%")
check("خلاصه شمارش مبنا را دارد",
      pm["summary"]["n_peer_basis"] > 0 and "n_group_basis" in pm["summary"],
      pm["summary"])

print("\n\u25a0 تفکیک ظرفیت: ۱۲۸ و ۲۵۶ نباید همتا باشند")
cap = ([ad(50_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 گیگ", token="c128")]
       + [ad(50_500_000, "کارکرده", title="آیفون ۱۳ نرمال 128 گیگ", token="d%d" % i)
          for i in range(5)]
       + [ad(90_000_000, "کارکرده", title="آیفون ۱۳ نرمال 256 گیگ", token="e%d" % i)
          for i in range(5)])
cm = pf.analyze(cap, opts={"risk_pct": 0, "threshold_pct": 10})
r128 = next(x for x in cm["rows"] if x["token"] == "c128")
check("۱۲۸ با مبنای ۱۲۸ سنجیده شد", r128["benchmark"] < 60_000_000,
      f"{r128['benchmark']:,}")
check("مبنای ۲۵۶ قاطی نشد", r128["basis"] == "همتا", r128["basis"])

print("\n\u25a0 fallback گروه وقتی همتا کافی نیست")
# فقط دو آگهی هم‌مدل → مبنا از گروه می‌آید و باید هشدار داشته باشد
fb = pf.analyze([ad(40_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128", token="A"),
                 ad(45_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128", token="B"),
                 ad(60_000_000, "کارکرده", title="آیفون ۱۳ نرمال 256", token="C"),
                 ad(62_000_000, "کارکرده", title="آیفون ۱۳ نرمال 256", token="D"),
                 ad(64_000_000, "کارکرده", title="آیفون ۱۳ نرمال 256", token="E")],
                opts={"risk_pct": 0, "threshold_pct": 10, "min_group": 3})
row = next(x for x in fb["rows"] if x["token"] == "A")
check("مبنا از گروه آمد", row["basis"] == "گروه", row["basis"])
check("هشدار عدم هم‌مدلی ثبت شد", "هم‌مدل" in (row["caveat"] or ""), row["caveat"][:60])
check("اطمینان پایین است", row["confidence"] == "پایین", row["confidence"])

print("\n\u25a0 سود «بیش از حد خوب» برچسب می‌گیرد، نه تأیید")
# آگهی ۲۲ میلیونی در بازار ۱۲۰ میلیونی: سود ۴۰۲٪. عدد درست است ولی باورش سخت.
# حکم «ارزش دارد» نمی‌گیرد چون اگر طعمه باشد، کاربر بر اساسش پول خرج می‌کند.
hot = pf.analyze([ad(22_000_000, "کارکرده",
                     title="آیفون ۱۳ نرمال 128 گیگ", token="HOT")] +
                 [ad(120_000_000 + i * 1_000_000, "کارکرده",
                     title="آیفون ۱۳ نرمال 128 گیگ", token="h%d" % i)
                  for i in range(6)],
                 opts={"risk_pct": 8, "threshold_pct": 10})
row = next(x for x in hot["rows"] if x["token"] == "HOT")
check("سود بالا «ارزش دارد» نمی‌گیرد", row["verdict"] == "مشکوک", row["verdict"])
check("عدد سود محاسبه شده", (row.get("margin_pct") or 0) > 100, row.get("margin_pct"))
check("دلیل سود غیرعادی", "غیرعادی" in row["why"], row["why"][:60])
check("از بهترین گزینه‌ها کنار گذاشته شد",
      (hot["summary"]["best"] or {}).get("token") != "HOT",
      (hot["summary"]["best"] or {}).get("token"))
check("در فهرست مشکوک‌ها هست", len(hot["suspicious"]) == 1, len(hot["suspicious"]))
check("شمارش مشکوک", hot["summary"]["n_suspicious"] == 1,
      hot["summary"]["n_suspicious"])

# با آستانهٔ بالاتر، همان آگهی تأیید می‌شود — یعنی آستانه واقعاً اثر دارد
loose = pf.analyze([ad(22_000_000, "کارکرده",
                       title="آیفون ۱۳ نرمال 128 گیگ", token="HOT")] +
                   [ad(120_000_000 + i * 1_000_000, "کارکرده",
                       title="آیفون ۱۳ نرمال 128 گیگ", token="h%d" % i)
                    for i in range(6)],
                   opts={"risk_pct": 8, "threshold_pct": 10, "too_good_pct": 900})
row = next(x for x in loose["rows"] if x["token"] == "HOT")
check("با too_good بالاتر تأیید می‌شود", row["verdict"] == "ارزش دارد", row["verdict"])


print("\n\u25a0 مقایسه با قیمت فروشگاهی فقط برای همان مدل مرجع")
# اندازه‌گیری واقعی: در هدف «آیفون ۱۳ — تهران» مرجع ترب برای «آیفون ۱۳ حافظهٔ
# ۱۲۸» بایند شده بود. آگهی «ایفون ۱۳پرومکس» با ۱۲۰ میلیون «۴۸٪ زیر کمینهٔ
# قیمت ترب» علامت خورد، در حالی که آن ۸۱ میلیون قیمت مدل ارزان‌تر بود. عدد
# غلط از عدد نبودن بدتر است، پس مقایسه باید متوقف شود.
refs_m = {"stock": {"has_price": True,
                    "name": "گوشی اپل (استوک) iPhone 13 | حافظه 128 گیگابایت",
                    "min": 81_000_000, "median": 108_999_000, "max": 140_000_000,
                    "n_priced": 20, "stock_label": "کارکرده", "url": "u"}}
mixed = ([ad(120_000_000, "کارکرده", title="ایفون ۱۳پرومکس", token="PM")] +
         [ad(130_000_000 + i * 1_000_000, "کارکرده", title="ایفون ۱۳پرومکس",
             token="p%d" % i) for i in range(4)] +
         [ad(105_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 گیگ", token="N")] +
         [ad(106_000_000 + i * 1_000_000, "کارکرده", title="آیفون ۱۳ نرمال 128 گیگ",
             token="n%d" % i) for i in range(4)])
rm = pf.analyze(mixed, refs_m, opts={"risk_pct": 0, "threshold_pct": 10})
pm = next(x for x in rm["rows"] if x["token"] == "PM")
nm = next(x for x in rm["rows"] if x["token"] == "N")
check("پرومکس با مرجع مدل ارزان‌تر سنجیده نشد", pm["vs_shop_pct"] is None,
      pm["vs_shop_pct"])
check("shop_comparable = False", pm["shop_comparable"] is False, pm["shop_comparable"])
check("دلیل عدم مقایسه ثبت شد", "مدل دیگری" in (pm.get("shop_note") or ""),
      (pm.get("shop_note") or "")[:52])
check("آگهی هم‌مدل و هم‌ظرفیت مقایسه شد", nm["shop_comparable"] is True,
      nm["shop_comparable"])
check("عدد مقایسه درست است",
      nm["vs_shop_pct"] == round((81_000_000 - 105_000_000) / 81_000_000 * 100, 1),
      nm["vs_shop_pct"])
check("مبنای حکم از هم‌مدل‌های خودش آمد", pm["basis"] == "همتا", pm["basis"])

print("\n" + "=" * 62)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
