# -*- coding: utf-8 -*-
"""
تست رندر داشبورد — تمرکز روی تزریق از طریق عنوان آگهی.

عنوان آگهی متنی است که یک غریبه نوشته. اگر روزی کسی عنوانی بنویسد که
`</script>` داشته باشد و ما آن را خام داخل صفحه بگذاریم، مرورگر اسکریپت را
همان‌جا تمام می‌کند و بقیهٔ رشته به‌صورت HTML اجرا می‌شود. این تست محافظ
همان حالت است.

اجرا:  python test_render.py
"""
import json
import sys

import divar_tracker as dt

FAILS = []


def check(name, ok, info=""):
    if ok:
        print("  ok   %s" % name)
    else:
        FAILS.append(name)
        print("  FAIL %s   %r" % (name, info))


# ---------------------------------------------------------------------------
# ۱. رشته‌ای که سعی می‌کند از تگ script بیرون بزند
# ---------------------------------------------------------------------------
HOSTILE = '</script><img src=x onerror="alert(1)"><script>'
payload = {"ads": [{"title": HOSTILE, "price": 1}]}

html = dt.render_html(payload)

check("خروجی اصلاً img تولید نکرد", "<img" not in html, html[html.find("<img") - 40:][:80] if "<img" in html else "")
check("تعداد تگ script همان یک دانهٔ خودمان است", html.count("<script>") == 1,
      html.count("<script>"))
check("تعداد بستهٔ script همان یک دانهٔ خودمان است", html.count("</script>") == 1,
      html.count("</script>"))

# هیچ < خامی نباید از payload به صفحه برسد — حتی به‌صورت متن بی‌خطر
_p_start = html.find("const DATA = ") + len("const DATA = ")
_p_end = html.find(";\n", _p_start)
check("هیچ < خامی در payload نیست", "<" not in html[_p_start:_p_end],
      html[_p_start:_p_end][:60])

# ---------------------------------------------------------------------------
# ۲. مقدار باید بعد از پارس‌شدن دست‌نخورده برگردد
# ---------------------------------------------------------------------------
start = html.find("const DATA = ") + len("const DATA = ")
end = html.find(";\n", start)
raw = html[start:end]

try:
    restored = json.loads(raw)
    parsed = True
except Exception as exc:  # noqa: BLE001
    restored = None
    parsed = False
    check("payload دوباره JSON معتبر است", False, exc)

check("payload دوباره JSON معتبر است", parsed)
if parsed:
    check("عنوان اصلی بدون تغییر برگشت",
          restored["ads"][0]["title"] == HOSTILE,
          restored["ads"][0]["title"])

# ---------------------------------------------------------------------------
# ۳. متن عادی فارسی نباید دست بخورد
# ---------------------------------------------------------------------------
fa = {"ads": [{"title": "آیفون ۱۳ پرو مکس ۲۵۶ گیگ — در حد نو", "price": 98_500_000}]}
html_fa = dt.render_html(fa)
start = html_fa.find("const DATA = ") + len("const DATA = ")
end = html_fa.find(";\n", start)
back = json.loads(html_fa[start:end])
check("متن فارسی سالم ماند", back["ads"][0]["title"] == fa["ads"][0]["title"],
      back["ads"][0]["title"])
check("قیمت سالم ماند", back["ads"][0]["price"] == 98_500_000, back["ads"][0]["price"])

# ---------------------------------------------------------------------------
# ۴. کاراکترهای جداکنندهٔ خط نباید JS را بشکنند
# ---------------------------------------------------------------------------
sep = {"ads": [{"title": "a\u2028b\u2029c", "price": 0}]}
html_sep = dt.render_html(sep)
check("U+2028 خام در خروجی نیست", "\u2028" not in html_sep)
check("U+2029 خام در خروجی نیست", "\u2029" not in html_sep)

print("\n" + "=" * 62)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
