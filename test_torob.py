# -*- coding: utf-8 -*-
"""
تست مرجع ترب — آفلاین روی fixtureهای واقعی.

fixtureها پاسخ‌های *واقعی* ترب هستند که یک بار گرفته و ذخیره شده‌اند
(`tests/fixtures/`). پس این تست بدون شبکه اجرا می‌شود و قطعی است.

اجرا:  python test_torob.py
"""
import io
import json
import os
import sys

import torob_ref as tr

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures")
FAILS = []


def check(name, ok, info=""):
    print(("  \u2713 " if ok else "  \u2717 ") + name + (("  \u2192 " + str(info)) if info else ""))
    if not ok:
        FAILS.append(name)


def load(fn):
    with io.open(os.path.join(FIX, fn), encoding="utf-8") as f:
        return json.load(f)


DET = load("torob_details.json")
SRCH = load("torob_search.json")


print("\n\u25a0 استخراج prk از شکل‌های مختلف ورودی")
PRK = "158600cc-5178-4bcc-87f0-1688ce3e5847"
check("UUID خام", tr.parse_prk(PRK) == PRK)
check("URL صفحهٔ ترب",
      tr.parse_prk("https://torob.com/p/" + PRK + "/%DA%AF%D9%88%D8%B4%DB%8C/") == PRK)
check("URL API با prk=",
      tr.parse_prk("https://api.torob.com/v4/base-product/details/?source=next_desktop&prk="
                   + PRK + "&x=1") == PRK)
check("ورودی خالی", tr.parse_prk("") is None)
check("ورودی بی‌ربط", tr.parse_prk("سلام") is None)

print("\n\u25a0 تلهٔ price = 0")
raw = DET["products_info"]["result"]
good, n_zero, n_bad = tr.clean_offers(raw)
check("همهٔ پیشنهادها شمرده شدند", len(good) + n_zero + n_bad == len(raw),
      "%d + %d + %d = %d" % (len(good), n_zero, n_bad, len(raw)))
check("پیشنهادهای بی‌قیمت حذف شدند", n_zero > 0, "حذف‌شده=%d از %d" % (n_zero, len(raw)))
check("هیچ قیمت صفر یا منفی نمانده", all(o["price"] > 0 for o in good),
      "کمینه=%s" % (min(o["price"] for o in good) if good else "-"))
check("نسبت حذف واقعی است (>۵۰٪)", n_zero > len(raw) * 0.5,
      "%.0f%%" % (100.0 * n_zero / len(raw)))

print("\n\u25a0 مرجع ساخته‌شده از جزئیات واقعی")
ref = tr.reference_from_details(DET, stock="stock")
check("ok", ref["ok"] is True)
check("prk خوانده شد", ref["prk"] == DET["random_key"], ref["prk"])
check("نام محصول موجود است", bool(ref["name"]), ref["name"][:60])
check("تعداد قیمت‌دار = طول لیست پاک‌شده", ref["n_priced"] == len(good),
      "%s vs %s" % (ref["n_priced"], len(good)))
check("کمینه ≤ میانه ≤ بیشینه",
      ref["min"] <= ref["median"] <= ref["max"],
      "%s ≤ %s ≤ %s" % (ref["min"], ref["median"], ref["max"]))
check("کمینهٔ ما = کمینهٔ خود ترب", ref["min"] == ref["api_min_price"],
      "%s vs %s" % (ref["min"], ref["api_min_price"]))
check("بیشینهٔ ما ≤ بیشینهٔ ترب", ref["max"] <= ref["api_max_price"],
      "%s vs %s" % (ref["max"], ref["api_max_price"]))
check("برچسب وضعیت", ref["stock_label"] == "کارکرده", ref["stock_label"])
check("ارزان‌ترین‌ها مرتب‌اند",
      all(ref["cheapest"][i]["price"] <= ref["cheapest"][i + 1]["price"]
          for i in range(len(ref["cheapest"]) - 1)),
      [c["price"] for c in ref["cheapest"]])
check("URL محصول ساخته شد", ref["url"].startswith("https://torob.com/p/"), ref["url"][:60])
check("آمارهٔ داخلی هم پر است", ref["stats"]["n_priced"] == ref["n_priced"])

print("\n\u25a0 پاسخ خالی / ناقص نباید کرش کند")
check("بدون products_info",
      tr.reference_from_details({"random_key": "x"})["n_priced"] == 0)
check("result خالی",
      tr.reference_from_details({"products_info": {"result": []}})["min"] is None)
check("price رشته‌ای رد می‌شود",
      tr.clean_offers([{"price": "۱۲۳"}])[0] == [] or
      len(tr.clean_offers([{"price": "۱۲۳"}])[0]) == 0)
check("availability=False حذف می‌شود",
      len(tr.clean_offers([{"price": 5000, "availability": False}])[0]) == 0)
check("is_price_unreliable حذف می‌شود",
      len(tr.clean_offers([{"price": 5000, "is_price_unreliable": True}])[0]) == 0)
check("قیمت معتبر می‌ماند",
      len(tr.clean_offers([{"price": 5000}])[0]) == 1)
check("URL اسلاگ را دوبار کد نمی‌کند",
      "%25" not in tr.web_url("abc", "%DA%AF%D9%88"), tr.web_url("abc", "%DA%AF%D9%88"))

print("\n\u25a0 رتبه‌بندی پیشنهادهای جست‌وجو")
prods, count = [{
    "prk": r.get("random_key"),
    "name": r.get("name1") or "",
    "name2": r.get("name2") or "",
    "price": r.get("price"),
    "is_adv": bool(r.get("is_adv")),
} for r in SRCH["results"]], SRCH["count"]
check("۱۲ نتیجه در صفحه", len(prods) == 12, len(prods))
ranked = tr.rank_candidates("آیفون 13 حافظه 128", prods)
check("همه امتیاز دارند", all("score" in p for p in ranked))
check("مرتب‌شده نزولی",
      all(ranked[i]["score"] >= ranked[i + 1]["score"] for i in range(len(ranked) - 1)),
      [p["score"] for p in ranked[:4]])
check("امتیاز در بازهٔ [۰،۱]", all(0.0 <= p["score"] <= 1.0 for p in ranked))

# نرمال‌سازی ارقام: کوئری با ارقام فارسی باید همان نتیجهٔ ارقام لاتین را بدهد
a = [p["name"] for p in tr.rank_candidates("آیفون ۱۳ حافظه ۱۲۸", prods)]
b = [p["name"] for p in tr.rank_candidates("آیفون 13 حافظه 128", prods)]
check("ارقام فارسی = ارقام لاتین", a == b, a[0][:40] if a else "-")

# هم‌معنی برند: «آیفون» باید با «iPhone» تطبیق بخورد
check("هم‌معنی آیفون/iPhone",
      tr.rank_candidates("آیفون", prods)[0]["score"] > 0.4,
      tr.rank_candidates("آیفون", prods)[0]["score"])

# F1 باید مدل دقیق را بالاتر ببرد: 13 نباید با 13 Pro Max مساوی بگیرد
r = tr.rank_candidates("آیفون 13 حافظه 128", prods)
plain = next((p for p in r if "Pro Max" not in p["name"] and "13" in p["name"]), None)
promax = next((p for p in r if "Pro Max" in p["name"]), None)
if plain and promax:
    check("مدل ساده بالاتر از Pro Max", plain["score"] > promax["score"],
          "%.3f > %.3f" % (plain["score"], promax["score"]))
else:
    check("مدل ساده و Pro Max هر دو در نتایج", False, "پیدا نشدند")

print("\n\u25a0 مرجع بدون قیمت (همهٔ پیشنهادها «تماس بگیرید»)")
empty = tr.reference_from_details({"random_key": "x", "name1": "کالای ناموجود",
                                   "products_info": {"result": [
                                       {"price": 0}, {"price": 0}, {"price": 0}]}})
check("has_price = False", empty["has_price"] is False)
check("min و median هر دو None", empty["min"] is None and empty["median"] is None,
      "%s / %s" % (empty["min"], empty["median"]))
check("پیشنهادها شمرده شدند", empty["n_offers"] == 3 and empty["n_zero"] == 3,
      "%s / %s" % (empty["n_offers"], empty["n_zero"]))
check("مرجع سالم has_price = True", ref["has_price"] is True)

print("\n" + "=" * 62)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
