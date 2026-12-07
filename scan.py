# -*- coding: utf-8 -*-
"""
اسکن دسته‌ای: «دسته را بده، بقیه را خودش انجام بده.»

این ماژول همان چیزی است که ابزار را از «یک هدف دستی = یک محصول» جدا می‌کند.
جریان کار:

    فیلتر (شهر + دسته + کوئری + بازهٔ قیمت)
        ↓  دریافت آگهی‌ها از دیوار
    تفکیک به گروه‌های محصول            (autoref.group_ads)
        ↓  برای هر گروه، خودش مرجع می‌پرسد
    کشف قیمت واقعی از سایت مرجع         (autoref.ReferenceResolver)
        ↓  تحلیل سود با مبنای بازار دیوار
    فهرست رتبه‌بندی‌شدهٔ فرصت‌ها         (profit.analyze)

اصل تغییرناپذیر: مبنای سود میانهٔ بازار دیوار است. مرجع بیرونی «سقف
فروشگاهی» و «تأیید متقابل» است. اگر تطبیق خودکار شکست بخورد، اسکن متوقف
نمی‌شود — آن گروه با علامت «مرجع تأییدنشده» ادامه می‌دهد. عدد جعلی تولید
نمی‌شود تا فهرست پر به نظر برسد.

چرا ماژول جدا و نه داخل `divar_tracker.py`: آن فایل هم‌اکنون ۱۵۰+ کیلوبایت
است و سرور و رندر را با هم دارد. منطق اسکن مستقل و قابل تست است، پس جدا
می‌ماند. `divar_tracker` را داخل توابع import می‌کنم تا import حلقوی نشود.

فقط کتابخانهٔ استاندارد.
"""
import time
from datetime import datetime

import autoref as ar
import profit

__all__ = ["DEFAULT_SPEC", "normalize_spec", "run_scan", "spec_label",
           "rank_opportunities", "flat_opportunities"]

# ---------------------------------------------------------------------------
# فیلتر پیش‌فرض
# ---------------------------------------------------------------------------
DEFAULT_SPEC = {
    # --- فیلتر دیوار ---
    "city": "tehran",       # اسلاگ یا شناسهٔ شهر
    "city_ids": None,       # جایگزین صریح برای city
    "category": None,       # اسلاگ دسته (مثلاً mobile-phones)
    "query": None,          # جست‌وجوی آزاد
    "price_min": None,
    "price_max": None,
    "has_photo": None,
    "filters": None,        # فیلدهای خام form_data برای فیلترهای خاص دیوار
    "pages": 2,             # حداکثر صفحه برای هر اسکن
    # --- تفکیک و تحلیل ---
    "min_n": 3,             # حداقل آگهی قیمت‌دار در یک گروه
    "min_margin": 10.0,     # آستانهٔ سود برای «ارزش دارد» (هم‌راستا با profit)
    "max_groups": 40,       # سقف گروه‌های تحلیل‌شده (هر گروه = یک تحلیل)
    "top": 20,              # تعداد فرصت‌های برگشتی
    # --- مرجع بیرونی ---
    "use_ref": True,        # اگر False، تحلیل فقط با بازار دیوار
    "max_refs": 60,         # سقف پرس‌وجو از سایت مرجع در یک اسکن
    "provider": "torob",
    "ref_ttl_hours": 24,
    "ref_delay": 0.9,       # فاصلهٔ بین درخواست‌ها به سایت مرجع
}

# ترتیب اهمیت: خرید تأییدشده > مشکوک > بی‌فرصت
_RANK_BUY, _RANK_SUSP, _RANK_FLAT = 0, 1, 2


def normalize_spec(spec):
    """فیلتر ورودی را با پیش‌فرض‌ها ترکیب کن و نوع‌ها را تمیز کن."""
    s = dict(DEFAULT_SPEC)
    for k, v in (spec or {}).items():
        if v is not None:
            s[k] = v
    for k in ("pages", "min_n", "max_groups", "top", "max_refs"):
        try:
            s[k] = max(0, int(s[k]))
        except (TypeError, ValueError):
            s[k] = DEFAULT_SPEC[k]
    for k in ("min_margin", "ref_delay", "ref_ttl_hours"):
        try:
            s[k] = float(s[k])
        except (TypeError, ValueError):
            s[k] = DEFAULT_SPEC[k]
    s["pages"] = max(1, s["pages"])
    s["min_n"] = max(2, s["min_n"])
    s["max_groups"] = max(1, s["max_groups"])
    s["top"] = max(1, s["top"])
    s["use_ref"] = bool(s["use_ref"])
    return s


def spec_label(spec, cities=None):
    """برچسب خوانای فیلتر — برای تیتر گزارش و لاگ."""
    parts = []
    if cities:
        cid = (spec.get("city_ids") or [None])[0]
        parts.append(cities.get("id2name", {}).get(str(cid)) or str(spec.get("city") or ""))
    elif spec.get("city"):
        parts.append(str(spec["city"]))
    if spec.get("category"):
        parts.append(str(spec["category"]))
    if spec.get("query"):
        parts.append("«%s»" % spec["query"])
    rng = []
    if spec.get("price_min"):
        rng.append("از %s" % f"{int(spec['price_min']):,}")
    if spec.get("price_max"):
        rng.append("تا %s" % f"{int(spec['price_max']):,}")
    if rng:
        parts.append(" ".join(rng))
    return " · ".join(p for p in parts if p) or "همهٔ آگهی‌ها"


# ---------------------------------------------------------------------------
# ساخت فیلتر دیوار
# ---------------------------------------------------------------------------
def _city_ids(spec, cities):
    if spec.get("city_ids"):
        return [str(x) for x in spec["city_ids"]]
    c = spec.get("city")
    if c:
        cid = (cities.get("slug2id", {}).get(str(c))
               or cities.get("name2id", {}).get(str(c))
               or (str(c) if str(c).isdigit() else None))
        if cid:
            return [str(cid)]
    return [cities.get("slug2id", {}).get("tehran", "1")]


# ---------------------------------------------------------------------------
# اسکن
# ---------------------------------------------------------------------------
def run_scan(fetcher, cities, spec, analysis_opts, provider=None, cache=None,
             progress=None):
    """
    یک اسکن کامل. هیچ‌وقت استثنا پرت نمی‌کند — خطای هر مرحله در خروجی ثبت
    می‌شود، چون یک اسکن نیمه‌کارهٔ مفید از یک اسکن صفر بهتر است.

    `progress` یک تابع اختیاری است: `progress(event, payload)`.
    """
    import divar_tracker as dt          # import تنبل — جلوگیری از حلقه

    s = normalize_spec(spec)
    t0 = time.time()

    def emit(event, **payload):
        if progress:
            try:
                progress(event, payload)
            except Exception:
                pass

    out = {
        "ok": False,
        "spec": s,
        "label": spec_label(s),
        "fetched": 0,
        "n_priced": 0,
        "groups": 0,
        "groups_dropped": 0,
        "group_stats": {},
        "resolved": {"ok": 0, "unverified": 0, "none": 0, "off": 0},
        "refs": {"lookups": 0, "cache_hits": 0},
        "provider": None,
        "opportunities": [],
        "skipped": [],
        "error": None,
        "analyzed_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_s": 0.0,
    }

    # ---- ۱) دریافت آگهی‌ها -------------------------------------------------
    try:
        city_ids = _city_ids(s, cities)
        res = dt.explorer_search(
            fetcher, cities, city_ids[0] if city_ids else None,
            category=s.get("category"), query=s.get("query"),
            pages=s["pages"], price_min=s.get("price_min"),
            price_max=s.get("price_max"), has_photo=s.get("has_photo"),
            extra=s.get("filters"))
    except Exception as e:
        out["error"] = f"دریافت آگهی‌ها ناموفق: {e}"
        out["elapsed_s"] = round(time.time() - t0, 1)
        emit("error", message=out["error"])
        return out

    ads = res.get("ads") or []
    out["fetched"] = len(ads)
    out["pages_fetched"] = res.get("pages")
    out["n_priced"] = sum(1 for a in ads
                          if isinstance(a.get("price"), (int, float))
                          and a["price"] > 0)
    out["form_data"] = res.get("form_data")
    out["city_ids"] = res.get("city_ids")
    emit("fetched", ads=len(ads), pages=res.get("pages"))

    # ---- ۲) تفکیک به گروه‌های محصول ---------------------------------------
    gstats = {}
    groups = ar.group_ads(ads, profit.condition_of, min_n=s["min_n"],
                          stats=gstats)
    out["groups"] = len(groups)
    out["group_stats"] = gstats
    out["groups_dropped"] = len(groups) - min(len(groups), s["max_groups"])
    emit("grouped", groups=len(groups), stats=gstats)

    if not groups:
        out["ok"] = True
        out["elapsed_s"] = round(time.time() - t0, 1)
        emit("done", opportunities=0)
        return out

    # گروه‌های بزرگ‌تر اول — بیشترین نمونه یعنی قابل‌اتکاترین مبنا.
    groups = groups[:s["max_groups"]]

    # ---- ۳) مرجع قیمت برای هر گروه ----------------------------------------
    resolver = None
    if s["use_ref"] and provider is not None:
        resolver = ar.ReferenceResolver(
            provider, cache, ttl_hours=s["ref_ttl_hours"],
            delay=s["ref_delay"], max_lookups=s["max_refs"],
            verbose=False)
        out["provider"] = {"name": provider.name, "label": provider.label}

    opps = []
    for i, g in enumerate(groups, 1):
        ref_res = {"status": "off", "ref": None, "stock": None}
        if resolver is not None:
            try:
                ref_res = resolver.resolve(g)
            except Exception as e:
                ref_res = {"status": "none", "ref": None,
                           "stock": g.get("condition"),
                           "reason": f"خطای غیرمنتظره: {e}"}
        out["resolved"][ref_res.get("status", "none")] = \
            out["resolved"].get(ref_res.get("status", "none"), 0) + 1
        emit("resolved", i=i, total=len(groups), label=g["label"],
             status=ref_res.get("status"))

        refs = {}
        if ref_res.get("status") == "ok" and ref_res.get("ref"):
            key = ref_res.get("stock") or "stock"
            refs[key] = ref_res["ref"]

        opts = dict(analysis_opts or {})
        opts["threshold_pct"] = s["min_margin"]
        try:
            analysis = profit.analyze(g["ads"], refs, opts)
        except Exception as e:
            out["skipped"].append({"label": g["label"],
                                   "reason": f"تحلیل ناموفق: {e}"})
            continue

        summ = analysis["summary"]
        opp = {
            "label": g["label"],
            "key_str": g["key_str"],
            "kind": g["kind"],
            "n": g["n"],
            "n_priced": g["n_priced"],
            "median": g["median"],
            "min_valid": g["min_valid"],
            "max_valid": g["max_valid"],
            "condition": g["condition"],
            "condition_label": profit.CONDITION_LABELS.get(g["condition"], ""),
            "query": g["query"],
            "ref": {
                "status": ref_res.get("status"),
                "reason": ref_res.get("reason"),
                "name": (ref_res.get("ref") or {}).get("name"),
                "median": (ref_res.get("ref") or {}).get("median"),
                "min": (ref_res.get("ref") or {}).get("min"),
                "url": (ref_res.get("ref") or {}).get("url"),
                "stock_label": (ref_res.get("ref") or {}).get("stock_label"),
                "n_priced": (ref_res.get("ref") or {}).get("n_priced"),
                "query": ref_res.get("query") or g["query"],
            },
            "summary": summ,
            "best": summ.get("best"),
            "buys": [r for r in analysis["rows"] if r["verdict"] == "ارزش دارد"],
            "suspicious": analysis["suspicious"],
            "bench_warnings": analysis.get("bench_warnings") or [],
            "benchmarks": analysis["benchmarks"],
            "ads": g["ads"],
        }
        opp["n_buy"] = len(opp["buys"])
        opp["n_suspicious"] = summ.get("n_suspicious", 0)
        opp["best_margin"] = (opp["best"] or {}).get("margin_pct")
        opps.append(opp)

    if resolver is not None:
        out["refs"] = resolver.stats()

    out["opportunities"] = rank_opportunities(opps)
    out["ok"] = True
    out["elapsed_s"] = round(time.time() - t0, 1)
    emit("done", opportunities=len(out["opportunities"]))
    return out


# ---------------------------------------------------------------------------
# رتبه‌بندی
# ---------------------------------------------------------------------------
def _rank_key(o):
    """
    ترتیب نمایش.

    چرا «بیشترین سود» تنها معیار نیست: اندازه‌گیری واقعی نشان داد مرتب‌سازی
    خالص بر اساس سود، آگهی طعمه را اول می‌آورد (یک آگهی ۱۰٬۰۰۰ تومانی سود
    ۱٬۱۵۹٬۱۰۰٪ گرفت). پس اول آن‌هایی که خرید *تأییدشده* دارند، بعد مشکوک‌ها،
    بعد بقیه — و در هر دسته بر اساس سود.
    """
    if o["n_buy"] > 0:
        bucket = _RANK_BUY
    elif o["n_suspicious"] > 0:
        bucket = _RANK_SUSP
    else:
        bucket = _RANK_FLAT
    return (bucket, -(o.get("best_margin") or -1e9), -o["n_buy"], -o["n"])


def rank_opportunities(opps):
    return sorted(opps, key=_rank_key)


def flat_opportunities(opps, top=20, only_confirmed=True):
    """
    فهرست تخت آگهی‌های خریدنی از همهٔ گروه‌ها، مرتب بر اساس سود.

    گروه‌محور بودن برای تحلیل خوب است ولی برای اقدام نه: کاربر می‌خواهد
    بداند «کدام آگهی را بخرم». این تابع همان جواب است.
    """
    rows = []
    for o in opps:
        pool = o["buys"] if only_confirmed else (o["buys"] + o["suspicious"])
        for r in pool:
            rows.append({
                **r,
                "group_label": o["label"],
                "group_key": o["key_str"],
                "ref_status": o["ref"]["status"],
                "confirmed": r["verdict"] == "ارزش دارد",
            })
    rows.sort(key=lambda r: (0 if r["confirmed"] else 1,
                             -(r.get("margin_pct") or -1e9)))
    return rows[:max(1, int(top))]
