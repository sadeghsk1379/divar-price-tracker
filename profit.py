# -*- coding: utf-8 -*-
"""
موتور مقایسه و محاسبهٔ سود.

اصل طراحی — مهم‌ترین تصمیم این ماژول:

    «قیمت فروش» از بازار *دیوار* می‌آید، نه از ترب.

چرا: ترب قیمت فروشگاه‌های ثبت‌شده را جمع می‌کند — با گارانتی، فاکتور و رجیستر.
یک فرد نمی‌تواند به قیمت فروشگاهی بفروشد. اگر سود را «قیمت ترب منهای قیمت
دیوار» حساب کنیم، عددی می‌دهد که هرگز به دست نمی‌آید و ممکن است کاربر بر
اساسش پول خرج کند. پس:

    مرجع فروش   = میانهٔ معتبر بازار دیوار (هم‌وضعیت)   → مبنای سود
    سقف فروشگاهی = قیمت ترب                              → فقط «چقدر زیر قیمت است»

و تطبیق وضعیت اجباری است. اندازه‌گیری واقعی روی آیفون ۱۳ حافظهٔ ۱۲۸:

    ترب کارکرده:  کمینه ۸۱٬۰۰۰٬۰۰۰    میانه ۱۰۸٬۹۹۹٬۰۰۰
    ترب نو:        کمینه ۱۶۰٬۰۰۰٬۰۰۰   میانه ۱۸۵٬۰۰۰٬۰۰۰

قیمت نو حدود دو برابر کارکرده است. مقایسهٔ آگهی کارکرده با قیمت نو، سود را
حدود دو برابر واقعیت نشان می‌دهد.

فقط کتابخانهٔ استاندارد.
"""
import re

import textmatch as tm
from pricestats import compute_stats, quantile

__all__ = ["DEFAULT_OPTS", "condition_of", "analyze", "CONDITION_LABELS"]

CONDITION_LABELS = {"new": "نو", "used": "کارکرده", "unknown": "نامشخص"}

# حداقل شباهت عنوان برای اینکه دو آگهی «همتا» شمرده شوند.
PEER_SIM = 0.55

# آگهی‌های اقساطی قیمت *پیش‌پرداخت* یا *قسط ماهانه* را نشان می‌دهند، نه قیمت
# کامل کالا. در هدف «آیفون ۱۳» آگهی «۱۳ نرمال قسطی» با ۲۵ میلیون آمد در حالی
# که قیمت بازار ۱۲۶ میلیون است — و بدون این تشخیص، صدر فهرست سود را می‌گرفت.
INSTALLMENT_MARKERS = ("اقساط", "قسطی", "قسط ", "پیش پرداخت", "پیش‌پرداخت",
                       "پیشپرداخت", "بدون چک", "بدون ضامن", "چک و ضامن")


def is_installment(title):
    """آیا قیمت این آگهی اقساطی/پیش‌پرداخت است؟"""
    t = (title or "").replace("\u200c", "").replace(" ", "")
    return any(m.replace(" ", "") in t for m in INSTALLMENT_MARKERS)

# پیش‌فرض‌ها — همه در config قابل تغییرند و در خروجی نمایش داده می‌شوند تا
# کاربر بتواند عدد را حسابرسی کند. هیچ عدد جادویی پنهانی وجود ندارد.
DEFAULT_OPTS = {
    # آستانهٔ «ارزش دارد» — زیر این درصد سود، خرید رد می‌شود.
    "threshold_pct": 10.0,
    # کارمزد فروش. دیوار برای فرد کارمزد نمی‌گیرد، ولی اگر از درگاه یا
    # پلتفرم دیگری بفروشی اینجا اعمالش کن.
    "sell_fee_pct": 0.0,
    # بافر ریسک: خرابی کالا، افت قیمت بین خرید و فروش، وقت مذاکره و رفت‌وآمد.
    # این بزرگ‌ترین هزینهٔ واقعیِ فروش دوبارهٔ دست‌دوم است و اغلب نادیده گرفته می‌شود.
    "risk_pct": 8.0,
    # هزینه‌های ثابت (تومان)
    "shipping": 0,
    "promo": 0,
    # حداقل تعداد آگهی هم‌وضعیت برای اینکه میانه مبنای قابل اتکا باشد.
    "min_group": 3,
    # آستانهٔ «قیمت غیرواقعی». اگر قیمت خرید بیش از این ضریب زیر مبنای فروش
    # باشد، آگهی طعمه/اشتباه شمرده می‌شود و حکم نمی‌گیرد.
    #
    # عمداً سخاوتمندانه است (۱۰ برابر، یعنی ۹۰٪ زیر بازار). گیتِ تنگ‌تر غلط
    # است: کران معتبر لگاریتمی وقتی توزیع تنگ باشد (IQR صفر) روی خودِ میانه
    # می‌افتد و آن‌وقت یک تخفیف کاملاً عادی ۲۰٪ «غیرواقعی» علامت می‌خورد.
    # این گیت فقط باید آگهی ۱۰٬۰۰۰ تومانی در بازار ۱۲۶ میلیونی را بگیرد.
    "implausible_factor": 10,
    # سود «بیش از حد خوب». بالای این درصد، حکم «ارزش دارد» داده نمی‌شود بلکه
    # «مشکوک» می‌شود.
    #
    # چرا به‌جای حذف، برچسب: آگهی طعمه و معاملهٔ واقعی از نظر *قیمت* قابل
    # تفکیک نیستند — تفاوتشان در اعتبار فروشنده، عکس و توضیحات است. هر تلاشی
    # برای تشخیص خودکار یا معاملهٔ واقعی را حذف می‌کند یا طعمه را تأیید.
    # پس عدد را نشان می‌دهیم و تصمیم را به کاربر می‌سپاریم.
    "too_good_pct": 100.0,
}

_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate(_FA_DIGITS)}
_DIGIT_MAP.update({ord(c): str(i) for i, c in enumerate(_AR_DIGITS)})


def condition_of(ad):
    """
    تشخیص وضعیت کالا از `top_text` دیوار.

    این فیلد *مخلوط* است: برای کالا وضعیت است («نو»، «کارکرده»، «در حد نو»)
    ولی برای خودرو **کارکرد** («۳۰۰,۰۰۰ کیلومتر»). و در ۵۳۵ از ۷۲۳ رکورد
    دیتابیس خالی است. پس هر سه حالت باید مدیریت شود.

    ترتیب بررسی مهم است: «در حد نو» هم «نو» را دارد و هم «حد» — اگر اول
    «نو» را بچکانی، کالای کارکرده «نو» شمرده می‌شود و سود دو برابر می‌شود.
    """
    t = (ad.get("top_text") or "").strip().translate(_DIGIT_MAP)
    if not t:
        return "unknown"

    if "کیلومتر" in t:
        # خودرو: عدد کارکرد تعیین‌کننده است. «۰ کیلومتر» یعنی صفرکیلومتر = نو.
        m = re.match(r"\s*([\d,]+)", t)
        km = int(m.group(1).replace(",", "")) if m else None
        return "new" if km == 0 else "used"

    if "حد نو" in t or "حدنو" in t:
        return "used"                      # «در حد نو» همچنان کارکرده است
    if "کارکرده" in t or "کار کرده" in t:
        return "used"
    if "نو" in t or "صفر" in t:
        return "new"
    return "unknown"


def _num(x, d=0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _ref_matches(title, ref_name):
    """
    آیا این آگهی با همان مدلِ مرجع ترب قابل مقایسه است؟

    چرا لازم است: یک هدف دیوار چند مدل را در خود دارد. مرجع ترب فقط برای *یک*
    محصول بایند می‌شود. اندازه‌گیری واقعی: در هدف «آیفون ۱۳ — تهران» مرجع ترب
    برای «آیفون ۱۳ حافظهٔ ۱۲۸» بایند شده بود؛ آگهی «ایفون ۱۳پرومکس» با قیمت
    ۱۲۰ میلیون، «۴۸٪ زیر کمینهٔ قیمت ترب» علامت خورد در حالی که واقعیت برعکس
    بود — آن ۸۱ میلیون قیمت پرومکس نبود، قیمت مدل ارزان‌تر بود.

    عدد غلط از عدد نبودن بدتر است. پس وقتی مدل یا ظرفیت نمی‌خواند، مقایسه
    انجام نمی‌شود.
    """
    if not ref_name:
        return False
    # `variant` برای مدل پایه دو حالت برمی‌گرداند: «normal» اگر واژهٔ «نرمال»
    # در متن باشد و None اگر نباشد. نام محصول در ترب معمولاً «نرمال» ندارد،
    # پس این دو یک کلاس‌اند و نباید ناسازگار شمرده شوند.
    if (tm.variant(title) or "normal") != (tm.variant(ref_name) or "normal"):
        return False
    a_cap, b_cap = tm.storage(title), tm.storage(ref_name)
    if a_cap and b_cap and a_cap != b_cap:
        return False
    return True


def _benchmarks(ads, min_group):
    """
    میانهٔ معتبر بازار دیوار، جدا برای هر وضعیت.

    چرا جدا: میانگین‌گرفتن از نو و کارکرده با هم دقیقاً همان خطایی است که
    سود را دو برابر نشان می‌دهد.

    چرا آگهی‌های اقساطی از *مبنا* حذف می‌شوند: عدد آن‌ها پیش‌پرداخت است، نه
    قیمت کالا. قبلاً فقط از حکم‌دادن کنار گذاشته می‌شدند ولی در محاسبهٔ میانه
    می‌ماندند، پس یک آگهی «۱۳ نرمال قسطی» با ۲۵ میلیون می‌توانست مبنای فروش
    کل گروه را پایین بکشد. اندازه‌گیری واقعی در اسکن دستهٔ «آیفون ۱۳»: گروهی
    با میانهٔ ۲۵ میلیون در حالی که گوشی واقعی همان مدل حدود ۱۲۰ میلیون بود.
    """
    groups = {"new": [], "used": [], "unknown": []}
    installments = {"new": 0, "used": 0, "unknown": 0}
    for a in ads:
        cond = condition_of(a)
        if is_installment(a.get("title")):
            installments[cond] += 1
            continue
        groups[cond].append(a)

    out = {}
    for cond, rows in groups.items():
        st = compute_stats(rows)
        enough = st["n_priced"] >= min_group
        out[cond] = {
            "n": st["n"],
            "n_priced": st["n_priced"],
            "n_installment": installments[cond],
            "median": st["median"],
            "fair": st["fair"],           # میانهٔ پس از حذف پرت‌ها
            "min_valid": st["min_valid"],
            "max_valid": st["max_valid"],
            "p25": st["p25"],
            "p75": st["p75"],
            "enough": enough,
            # مبنای سود: میانهٔ معتبر همان وضعیت
            "benchmark": st["fair"] if enough else None,
            "stats": st,
        }
    return out, groups


def _shop_ref_for(cond, refs):
    """
    مرجع فروشگاهی ترب برای یک وضعیت.

    بایندها با کلید وضعیت ذخیره می‌شوند (`new` / `stock`). اگر بایند دقیق
    همان وضعیت نباشد، به آن استناد نمی‌کنیم — مقایسهٔ نو با کارکرده بی‌معناست.
    """
    if not refs:
        return None
    want = "stock" if cond == "used" else ("new" if cond == "new" else None)
    if not want:
        return None
    r = refs.get(want)
    if not r or not r.get("has_price"):
        return None
    return r


def _peer_benchmark(ad, group, min_sim=PEER_SIM):
    """
    مبنای فروش از آگهی‌های **همتا** — نه کل گروه.

    چرا لازم است: داخل یک هدف، آگهی‌ها هم‌مدل نیستند. در هدف «آیفون ۱۳ — تهران»
    هم «۱۳ نرمال ۱۲۸» هست و هم «۱۳ پرومکس ۲۵۶». اگر همه را با یک میانه بسنجیم،
    پرومکس با مبنای مدل ارزان‌تر سود کاذب ~۱۳۰٪ نشان می‌دهد. همین اتفاق برای
    آپارتمان می‌افتد: قیمت با متراژ مقیاس می‌گیرد و میانهٔ ۴۶ متری با ۱۲۰ متری
    بی‌معناست.

    سه شرط همتا بودن — هیچ‌کدام به‌تنهایی کافی نیست:

      ۱) **مدل فرعی سازگار**: نرمال / پرومکس / مینی / پلاس. «آیفون ۱۳ نرمال» و
         «آیفون ۱۳ پرومکس» بیشتر واژه‌هایشان مشترک است (F1 = ۰٫۶۷) ولی قیمتشان
         تا دو برابر فرق دارد؛ فقط این شرط جدا می‌کند.
      ۲) **ظرفیت برابر** اگر هر دو عنوان ظرفیت دارند. ۱۲۸ و ۲۵۶ دو برابر فرق
         قیمت می‌سازند. برای املاک، متراژ با تلورانس ۱۵٪.
      ۳) **شباهت واژه‌ای** بالای آستانه.
      ۴) **اقساطی نبودن** — عدد آگهی اقساطی پیش‌پرداخت است، نه قیمت کالا، و
         اگر در مبنای همتا بماند کل مبنای فروش را پایین می‌کشد.

    عمداً از «برابری همهٔ اعداد» استفاده نمی‌کنم: عنوان‌های واقعی عددهای
    نامربوط دارند («بدون بازشدگی باطری ۸۱») و آن قاعده آگهی‌های هم‌مدل را هم
    حذف می‌کند.
    """
    a_txt = ad.get("title") or ""
    a_tok = tm.tokens(a_txt)
    a_var = tm.variant(a_txt)
    a_cap = tm.storage(a_txt)
    a_area = tm.area(a_txt)
    peers = []
    for x in group:
        if x is ad:
            continue                       # خودِ آگهی نباید در مبنای خودش باشد
        p = x.get("price")
        if not isinstance(p, (int, float)) or p <= 0:
            continue
        x_txt = x.get("title") or ""
        if is_installment(x_txt):
            continue                       # پیش‌پرداخت، نه قیمت کالا
        x_var = tm.variant(x_txt)
        if a_var and x_var and a_var != x_var:
            continue                       # مدل فرعی متفاوت
        x_cap = tm.storage(x_txt)
        if a_cap and x_cap and a_cap != x_cap:
            continue                       # ظرفیت متفاوت
        x_area = tm.area(x_txt)
        if a_area and x_area:
            # متراژ با تلورانس ۱۵٪ — «۷۲ متر» و «۷۴ متر» یک بازارند.
            if abs(a_area - x_area) > max(5, a_area * 0.15):
                continue
        if tm.similarity(a_tok, tm.tokens(x_txt)) < min_sim:
            continue
        peers.append(x)
    return compute_stats(peers), peers


def analyze(ads, refs=None, opts=None):
    """
    تحلیل سود برای مجموعه‌ای از آگهی‌ها.

    `ads`   : لیست آگهی‌های دیوار (هر کدام `price` و `top_text` و `title`)
    `refs`  : بایندهای ترب، کلید `new` / `stock` (خروجی torob_ref.reference)
    `opts`  : بازنویسی پیش‌فرض‌ها

    خروجی کامل و قابل حسابرسی است: هر عددی که در حکم اثر دارد، در خروجی هست.
    """
    o = dict(DEFAULT_OPTS)
    for k, v in (opts or {}).items():
        if v is not None and k in o:
            o[k] = v
    min_group = int(o["min_group"])

    bench, groups = _benchmarks(ads, min_group)

    # ---- تطبیق مبنای دیوار با مرجع ترب --------------------------------------
    # اگر مبنای بازار دیوار با قیمت فروشگاهی ترب خیلی فاصله داشته باشد، یعنی
    # یا هدف ما آگهی‌های غیرواقعی دارد، یا مدل‌ها یکی نیستند، یا دسته در ترب
    # پوشش درستی ندارد.
    #
    # اندازه‌گیری واقعی: مبنای گروه «نو» در هدف «آیفون ۱۳ — تهران» ۵۰ میلیون
    # درآمد، در حالی که ترب برای همان مدلِ نو ۱۸۵ میلیون می‌گفت (۳٫۷ برابر).
    # علت: آگهی‌های اقساطی و جعلی آن گروه را آلوده کرده بودند و «بهترین گزینه»
    # یک آگهی ۲۶ میلیونی با سود ۷۷٪ شد.
    #
    # وقتی دو منبع مستقل این‌قدر اختلاف دارند، هیچ‌کدام نباید مبنای خرید شود.
    ref_ratio = {}
    for bkey, rkey in (("new", "new"), ("used", "stock")):
        bm = (bench.get(bkey) or {}).get("benchmark")
        rf = (refs or {}).get(rkey) or {}
        rm = rf.get("median") if rf.get("has_price") else None
        if not bm or not rm:
            continue
        ratio = bm / float(rm)
        if ratio > 2.0 or ratio < 0.5:
            ref_ratio[bkey] = ratio

    rows = []

    for a in ads:
        price = a.get("price")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        cond = condition_of(a)
        b = bench[cond]
        gstats = b["stats"]
        shop = _shop_ref_for(cond, refs)

        row = {
            "token": a.get("token"),
            "title": (a.get("title") or "").strip(),
            "url": a.get("url") or "",
            "district": a.get("district") or "",
            "city": a.get("city") or "",
            "condition": cond,
            "condition_label": CONDITION_LABELS[cond],
            "buy": int(price),
            "benchmark": None,
            "bench_n": 0,
            "basis": None,
            "shop_ref": (shop or {}).get("median") if shop else None,
            "shop_ref_min": (shop or {}).get("min") if shop else None,
            "shop_name": (shop or {}).get("name") if shop else None,
            "verdict": "نامشخص",
            "confidence": "پایین",
            "why": "",
            "caveat": "",
            "vs_shop_pct": None,
            "shop_comparable": False,
        }

        # «چقدر زیر قیمت فروشگاهی» — فقط اگر مرجع ترب *همان مدل* باشد.
        if shop and row["shop_ref_min"]:
            if _ref_matches(row["title"], shop.get("name")):
                row["shop_comparable"] = True
                row["vs_shop_pct"] = round(
                    (row["shop_ref_min"] - price) / row["shop_ref_min"] * 100.0, 1)
            else:
                row["shop_note"] = ("مرجع ترب برای مدل دیگری بایند شده "
                                    "(«%s») — مقایسه با قیمت فروشگاهی ممکن نیست."
                                    % (shop.get("name") or "")[:40])

        # ---- مبنای مورد اعتماد نیست؟ ----------------------------------------
        # اگر مبنای این وضعیت با مرجع ترب بایند‌شده اختلاف فاحش داشته باشد،
        # حکم نمی‌دهیم. عدد را نشان می‌دهیم ولی تصمیم را به کاربر می‌سپاریم.
        if cond in ref_ratio:
            row["benchmark"] = b["benchmark"]
            row["bench_n"] = b["n_priced"]
            row["basis"] = "نامعتبر"
            row["verdict"] = "نامشخص"
            row["why"] = ("مبنای دیوار [%s] با مرجع ترب %.1f برابر اختلاف دارد — "
                          "قابل اعتماد نیست. احتمالاً آگهی غیرواقعی در هدف یا "
                          "مدل متفاوت. اول مرجع ترب را درست بایند کن یا هدف را "
                          "دقیق‌تر کن."
                          % (CONDITION_LABELS[cond], ref_ratio[cond]))
            row["caveat"] = "مبنا تأییدنشده"
            rows.append(row)
            continue

        # ---- مبنای فروش: اول همتا، بعد گروه ---------------------------------
        pstats, peers = _peer_benchmark(a, groups[cond])
        if pstats["n_priced"] >= min_group:
            benchmark, basis_n, basis = pstats["fair"], pstats["n_priced"], "همتا"
        elif b["benchmark"]:
            benchmark, basis_n, basis = b["benchmark"], b["n_priced"], "گروه"
            row["caveat"] = ("مبنا از کل گروه هم‌وضعیت آمد، نه آگهی‌های هم‌مدل — "
                             "ممکن است مدل یا متراژ متفاوت باشد.")
        else:
            benchmark = None
            basis_n, basis = b["n_priced"], None

        if benchmark is None:
            row["why"] = ("آگهی هم‌وضعیت کافی برای مبنای فروش نیست "
                          "(%d قیمت‌دار، حداقل %d لازم است)" % (b["n_priced"], min_group))
            rows.append(row)
            continue

        # ---- گیت واقع‌گرایی --------------------------------------------------
        # آگهی یک مرتبهٔ بزرگی زیر بازار، «معاملهٔ خوب» نیست؛ طعمه یا اشتباه است.
        # بدون این گیت یک «آیفون ۱۳» ۱۰٬۰۰۰ تومانی سود ۱٬۱۵۹٬۱۰۰٪ می‌گیرد و
        # صدر فهرست پیشنهادها می‌نشیند.
        factor = max(1.0, _num(o["implausible_factor"], 10))
        floor = benchmark / factor
        if price < floor:
            row["benchmark"] = int(benchmark)
            row["bench_n"] = basis_n
            row["basis"] = basis
            row["verdict"] = "مشکوک"
            row["why"] = ("قیمت غیرواقعی — بیش از %.0f برابر زیر مبنای هم‌مدل "
                          "(کف منطقی %s تومان). احتمالاً طعمه یا اشتباه."
                          % (factor, f"{int(floor):,}"))
            row["caveat"] = "بررسی دستی لازم"
            rows.append(row)
            continue

        # آگهی اقساطی: عددی که نشان می‌دهد پیش‌پرداخت است، نه قیمت کالا.
        if is_installment(row["title"]):
            row["benchmark"] = int(benchmark)
            row["bench_n"] = basis_n
            row["basis"] = basis
            row["verdict"] = "مشکوک"
            row["why"] = ("قیمت اقساطی/پیش‌پرداخت — با قیمت کامل کالا قابل "
                          "مقایسه نیست. اگر پیش‌پرداخت است، سود واقعی متفاوت است.")
            row["caveat"] = "بررسی دستی لازم"
            rows.append(row)
            continue

        row.update({"benchmark": int(benchmark), "bench_n": basis_n, "basis": basis})

        sell = float(benchmark)
        fees = sell * _num(o["sell_fee_pct"]) / 100.0
        risk = sell * _num(o["risk_pct"]) / 100.0
        fixed = _num(o["shipping"]) + _num(o["promo"])
        costs = fees + risk + fixed
        profit = sell - costs - price
        margin = profit / price * 100.0

        row.update({
            "sell": int(sell),
            "fees": int(round(fees)),
            "risk": int(round(risk)),
            "fixed": int(round(fixed)),
            "costs": int(round(costs)),
            "profit": int(round(profit)),
            "margin_pct": round(margin, 1),
        })

        # اطمینان: حجم نمونه + نوع مبنا
        if basis == "همتا" and basis_n >= 10:
            row["confidence"] = "بالا"
        elif basis == "همتا" and basis_n >= 5:
            row["confidence"] = "متوسط"
        else:
            row["confidence"] = "پایین"
            if basis == "گروه" and not row["caveat"]:
                row["caveat"] = "نمونهٔ هم‌مدل کم بود؛ مبنا از کل گروه آمد."

        if margin >= _num(o["threshold_pct"]) and margin > _num(o["too_good_pct"]):
            # سود درست است ولی باورش سخت. حکم «ارزش دارد» نمی‌دهیم چون اگر
            # آگهی طعمه یا معیوب باشد، این عدد توهم است.
            row["verdict"] = "مشکوک"
            row["why"] = ("سود غیرعادی %s٪ (بالای %.0f٪) — احتمالاً آگهی طعمه، "
                          "کالای معیوب، یا قیمت اشتباه. خودت بررسی کن."
                          % (round(margin), _num(o["too_good_pct"])))
            row["caveat"] = "بررسی دستی لازم"
        elif margin >= _num(o["threshold_pct"]):
            row["verdict"] = "ارزش دارد"
            row["why"] = ("%s٪ سود خالص پس از %.0f٪ بافر ریسک"
                          % (round(margin), _num(o["risk_pct"])))
        elif profit > 0:
            row["verdict"] = "ارزش ندارد"
            row["why"] = ("فقط %s٪ سود — زیر آستانهٔ %.0f٪"
                          % (round(margin), _num(o["threshold_pct"])))
        else:
            row["verdict"] = "ارزش ندارد"
            row["why"] = "بالاتر از قیمت فروش بازار"
        rows.append(row)

    judged = [r for r in rows if r["verdict"] in ("ارزش دارد", "ارزش ندارد")]
    buys = [r for r in judged if r["verdict"] == "ارزش دارد"]
    susp = [r for r in rows if r["verdict"] == "مشکوک"]
    buys.sort(key=lambda r: -(r.get("margin_pct") or 0))
    susp.sort(key=lambda r: -(r.get("margin_pct") or 0))
    judged.sort(key=lambda r: -(r.get("margin_pct") or -1e9))

    # پیام‌های هشدار از همان تشخیصی ساخته می‌شوند که حکم را متوقف کرد.
    warns = []
    for bkey, ratio in ref_ratio.items():
        rkey = "new" if bkey == "new" else "stock"
        rf = (refs or {}).get(rkey) or {}
        warns.append(
            "مبنای دیوار [%s] با مرجع ترب [%s] نمی‌خواند: %s در برابر %s "
            "(%.1f برابر). حکم سود برای این وضعیت داده نشد."
            % (CONDITION_LABELS[bkey], rf.get("stock_label") or rkey,
               f"{int((bench.get(bkey) or {}).get('benchmark') or 0):,}",
               f"{int(rf.get('median') or 0):,}", ratio))

    return {
        "ok": True,
        "opts": o,
        "bench_warnings": warns,
        "benchmarks": {k: {kk: v[kk] for kk in
                           ("n", "n_priced", "n_installment", "median", "fair",
                            "min_valid", "max_valid", "enough", "benchmark")}
                       for k, v in bench.items()},
        "refs": {k: {"name": (v or {}).get("name"),
                     "median": (v or {}).get("median"),
                     "min": (v or {}).get("min"),
                     "max": (v or {}).get("max"),
                     "has_price": (v or {}).get("has_price"),
                     "url": (v or {}).get("url"),
                     "stock_label": (v or {}).get("stock_label"),
                     "n_priced": (v or {}).get("n_priced")}
                 for k, v in (refs or {}).items()},
        "rows": rows,
        "top": judged[:20],
        "suspicious": susp[:20],
        "summary": {
            "n": len(rows),
            "n_judged": len(judged),
            "n_unknown": len(rows) - len(judged) - len(susp),
            "n_buy": len(buys),
            "n_pass": len(judged) - len(buys),
            "n_suspicious": len(susp),
            "n_peer_basis": sum(1 for r in judged if r["basis"] == "همتا"),
            "n_group_basis": sum(1 for r in judged if r["basis"] == "گروه"),
            "best": buys[0] if buys else None,
        },
    }
