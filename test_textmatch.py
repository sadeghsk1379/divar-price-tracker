# -*- coding: utf-8 -*-
"""
تست تطبیق متنی فارسی — آفلاین و قطعی.

`textmatch` مشترک بین مرجع ترب و موتور سود است. هر باگ اینجا *دو* جا اثر
می‌گذارد: هم رتبه‌بندی محصولات ترب، هم انتخاب هم‌مدل برای مبنای سود. پس
محافظ رگرسیون لازم دارد، نه فقط تست نمایشی.

تمرکز روی چیزهایی است که «ظاهراً درست» ولی غلط‌اند:

  - «اپل استوک» که بعد از حذف فاصله «اپلاستوک» می‌شود و «پلاس» را در خود
    دارد ⇒ مدل پایه اشتباهی «پلاس» شمرده می‌شد.
  - «۱۳» فارسی که با «13» لاتین برابر نمی‌شد.
  - «آیفون» که با «iPhone» یکی شمرده نمی‌شد.
  - «در حد نو» که «نو» شمرده می‌شد (این در profit تست شده).

اجرا:  python test_textmatch.py
"""
import sys

import textmatch as tm

FAILS = []


def check(name, ok, info=""):
    print(("  \u2713 " if ok else "  \u2717 ") + name
          + (("  \u2192 " + str(info)) if info else ""))
    if not ok:
        FAILS.append(name)


print("\n\u25a0 ارقام فارسی و عربی")
check("ارقام فارسی", tm.norm_digits("۱۳۹۹") == "1399", tm.norm_digits("۱۳۹۹"))
check("ارقام عربی", tm.norm_digits("١٢٣") == "123", tm.norm_digits("١٢٣"))
check("مخلوط", tm.norm_digits("۱۲8 گیگ") == "128 گیگ", tm.norm_digits("۱۲8 گیگ"))

print("\n\u25a0 مدل فرعی — جست‌وجو واژه‌به‌واژه، نه روی متن به‌هم‌چسبیده")
# باگ واقعی: «اپل استوک» → «اپلاستوک» که «پلاس» دارد ⇒ مدل پایه «پلاس»
# شمرده می‌شد و از هم‌مدل‌های خودش جدا می‌افتاد.
variant_cases = [
    ("آیفون ۱۳ نرمال 128 گیگ", "normal"),
    ("ایفون ۱۳پرومکس", "promax"),
    ("آیفون ۱۳ پرو مکس ۲۵۶", "promax"),
    ("iPhone 13 Pro Max", "promax"),
    ("13promax 256", "promax"),
    ("آیفون ۱۳ مینی", "mini"),
    ("آیفون ۱۳ پلاس", "plus"),
    ("آیفون ۱۳ پرو", "pro"),
    ("آیفون ۱۳ مکس", "max"),
    ("گلکسی S21 اولترا", "ultra"),
    ("مک‌بوک ایر", "air"),
    ("آیفون ۱۳", None),
    # این‌ها نباید هیچ مدل فرعی بگیرند
    ("گوشی اپل (استوک) iPhone 13 | حافظه 128 گیگابایت", None),
    ("گوشی اپل استوک", None),
    ("لپ تاپ ریپیر شده", None),
    ("مک بوک پرومکس خراب", "promax"),
]
for txt, exp in variant_cases:
    got = tm.variant(txt)
    check("%-42s → %s" % (txt[:42], exp), got == exp, got)

print("\n\u25a0 ظرفیت حافظه")
for txt, exp in [("آیفون ۱۳ نرمال 128 گیگ", 128),
                 ("آیفون ۱۳ ۲۵۶ گیگابایت", 256),
                 ("iPhone 13 512GB", 512),
                 ("آیفون ۱۳ پرو یک ترابایت", 1024),
                 ("آیفون ۱۳ پرو 1TB", 1024),
                 ("آیفون ۱۳ نرمال", None),
                 ("آیفون ۱۳", None)]:
    got = tm.storage(txt)
    check("%-34s → %s" % (txt[:34], exp), got == exp, got)

print("\n\u25a0 متراژ ملک")
for txt, exp in [("آپارتمان ۱۰۰ متری", 100),
                 ("آپارتمان 100 متر", 100),
                 ("خانه ۸۵ متری", 85),
                 ("آپارتمان لوکس", None)]:
    got = tm.area(txt)
    check("%-24s → %s" % (txt[:24], exp), got == exp, got)

print("\n\u25a0 هم‌معنی برند و واژه‌های بی‌اثر")
check("آیفون ≡ iphone", tm.tokens("آیفون ۱۳") == tm.tokens("iPhone 13"),
      "%s vs %s" % (tm.tokens("آیفون ۱۳"), tm.tokens("iPhone 13")))
check("«گوشی» و «ظرفیت» حذف می‌شوند",
      "گوشی" not in tm.tokens("گوشی آیفون ۱۳") and
      "ظرفیت" not in tm.tokens("ظرفیت ۱۲۸"), tm.tokens("گوشی آیفون ۱۳"))
check("اپل ≡ apple", tm.tokens("اپل") == tm.tokens("Apple"), tm.tokens("اپل"))

print("\n\u25a0 شباهت F1: واژهٔ اضافی جریمه می‌شود")
# با هم‌پوشانی ساده این دو امتیاز یکسان می‌گرفتند (۰٫۸۶۳) و «۱۳» با
# «۱۳ پرومکس» اشتباه می‌شد.
s13 = tm.similarity(tm.tokens("آیفون ۱۳"), tm.tokens("آیفون ۱۳"))
s_pm = tm.similarity(tm.tokens("آیفون ۱۳"), tm.tokens("آیفون ۱۳ پرومکس"))
check("تطبیق کامل = ۱", abs(s13 - 1.0) < 1e-9, s13)
check("پرومکس امتیاز کمتری می‌گیرد", s_pm < 0.9, round(s_pm, 3))

print("\n\u25a0 امضای عددی: مدل و ظرفیت")
check("۱۳ در امضا هست", "13" in tm.numeric_signature("آیفون ۱۳ نرمال 128"),
      tm.numeric_signature("آیفون ۱۳ نرمال 128"))
check("۱۳ فارسی = ۱۳ لاتین",
      tm.numeric_signature("آیفون ۱۳") == tm.numeric_signature("iPhone 13"),
      tm.numeric_signature("آیفون ۱۳"))

print("\n" + "=" * 62)
if FAILS:
    print("  %d تست شکست خورد: %s" % (len(FAILS), "، ".join(FAILS)))
    sys.exit(1)
print("  همهٔ تست‌ها موفق")
