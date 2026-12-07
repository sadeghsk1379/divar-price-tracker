# -*- coding: utf-8 -*-
"""
آماره‌های قیمت — مشترک بین موتور دیوار و مرجع ترب.

چرا ماژول جدا: هر دو طرف مقایسه (بازار دیوار و قیمت فروشگاهی ترب) باید با
*یک* تعریف از «فاصلهٔ معتبر» سنجیده شوند. اگر هر کدام قاعدهٔ خودش را داشته
باشد، مقایسه بی‌معنا می‌شود — یک طرف آگهی طعمه را می‌شمارد و طرف دیگر نه.

فقط کتابخانهٔ استاندارد.
"""
import math

__all__ = ["quantile", "compute_stats", "valid_range"]


def quantile(sorted_vals, q):
    """میان‌یابی خطی روی لیست مرتب‌شده."""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def valid_range(prices):
    """
    کران‌های «معتبر» برای یک لیست قیمت — تلاقی دو قاعده.

    ۱) فاصلهٔ چارکی در مقیاس لگاریتمی.
       قاعدهٔ استاندارد توكی (p25 - 1.5*IQR) برای دادهٔ متقارن درست است، ولی
       توزیع قیمت چولهٔ راست و لگ‌نرمال است. روی دادهٔ واقعی دیوار IQR به‌قدری
       بزرگ می‌شود که کران پایین *منفی* در می‌آید (مثلاً -19,237,500) و آن‌وقت
       هیچ آگهی‌ای از پایین حذف نمی‌شود. در فضای لگاریتمی کران‌ها همیشه مثبت‌اند
       و با ضرب/تقسیم کار می‌کنند، که با ماهیت قیمت سازگار است.

    ۲) نوار نسبی [میانه/۱۰۰ ، میانه×۱۰۰].
       قاعدهٔ ۱ در دسته‌های ارزان کافی نیست: در «لوازم جانبی موبایل» و «کنسول
       بازی» خودِ چارک اول روی ۱٬۰۰۰ تومان می‌نشیند، پس کران پایین زیر آن در
       می‌آید و آگهی‌های طعمه (قیمت ۱٬۰۰۰ تومان به‌جای «توافقی») باقی می‌مانند.
       دو مرتبهٔ بزرگی فاصله از میانه عملاً هیچ قیمت واقعی بازار را حذف نمی‌کند.

    ورودی باید فقط قیمت‌های مثبت و مرتب‌شده باشد.
    """
    med = int(quantile(prices, 0.5))
    lps = [math.log10(p) for p in prices]
    lq1, lq3 = quantile(lps, 0.25), quantile(lps, 0.75)
    l_iqr = lq3 - lq1
    lo = max(10 ** (lq1 - 1.5 * l_iqr), med / 100.0)
    hi = min(10 ** (lq3 + 1.5 * l_iqr), med * 100.0)
    return lo, hi, med


def compute_stats(rows, key="price"):
    """
    آمارهٔ قیمت روی لیستی از dict.

    `rows` هر شیئی که قیمتش زیر کلید `key` باشد (آگهی دیوار یا پیشنهاد ترب).
    قیمت‌های None و صفر نادیده گرفته می‌شوند — در هر دو منبع صفر یعنی
    «قیمت اعلام نشده»، نه «رایگان».
    """
    prices = sorted(r[key] for r in rows
                    if isinstance(r.get(key), (int, float)) and r[key] > 0)
    n_priced = len(prices)
    out = {"n": len(rows), "n_priced": n_priced, "min": None, "max": None,
           "min_raw": None, "max_raw": None, "min_valid": None, "max_valid": None,
           "avg": None, "median": None, "p25": None, "p75": None,
           "fair": None, "trimmed_avg": None, "outliers": 0, "bins": [],
           "fence_lo": None, "fence_hi": None,
           "suspect_low": 0, "suspect_high": 0, "log_scale": False}
    if not prices:
        return out
    out["min"] = prices[0]
    out["max"] = prices[-1]
    out["min_raw"] = prices[0]
    out["max_raw"] = prices[-1]
    out["avg"] = round(sum(prices) / n_priced)
    out["median"] = int(quantile(prices, 0.5))
    out["p25"] = int(quantile(prices, 0.25))
    out["p75"] = int(quantile(prices, 0.75))

    lo, hi, med = valid_range(prices)
    inner = [p for p in prices if lo <= p <= hi]
    if not inner:                      # نباید پیش بیاید: میانه همیشه داخل است
        inner = [p for p in prices if p == med] or prices
    out["outliers"] = n_priced - len(inner)
    out["fence_lo"] = int(lo)
    out["fence_hi"] = int(hi)
    out["fair"] = int(quantile(inner, 0.5)) if inner else med
    out["trimmed_avg"] = round(sum(inner) / len(inner)) if inner else out["avg"]
    # کمترین/بیشترین «معتبر» — آگهی‌های پرت (مثلاً قیمت جایگزین یا لوازم جانبی) حذف می‌شوند
    out["min_valid"] = inner[0] if inner else prices[0]
    out["max_valid"] = inner[-1] if inner else prices[-1]
    # آگهی‌های مشکوک: زیر ۱٪ میانه یا بالای ۲۰ برابر میانه
    out["suspect_low"] = sum(1 for p in prices if p < med * 0.01)
    out["suspect_high"] = sum(1 for p in prices if p > med * 20)

    # هیستوگرام — مقیاس لگاریتمی بین صدک ۵ و ۹۵.
    # مقیاس خطی برای قیمت بی‌فایده است: توزیع قیمت تقریباً همیشه چوله است و
    # همهٔ آگهی‌ها در یک ستون جمع می‌شوند و بقیه خالی می‌ماند.
    nb = 12
    lo_b = max(1.0, quantile(prices, 0.05))
    hi_b = max(lo_b * 1.000001, quantile(prices, 0.95))
    llo, lhi = math.log10(lo_b), math.log10(hi_b)
    step = (lhi - llo) / nb if lhi > llo else 1.0
    bins = [0] * nb
    for p in prices:
        if p <= lo_b:
            idx = 0
        elif p >= hi_b:
            idx = nb - 1
        else:
            idx = min(nb - 1, int((math.log10(p) - llo) / step))
        bins[idx] += 1
    out["bins"] = [{"from": int(round(10 ** (llo + i * step))),
                    "to": int(round(10 ** (llo + (i + 1) * step))),
                    "count": bins[i]} for i in range(nb)]
    out["log_scale"] = True
    return out
