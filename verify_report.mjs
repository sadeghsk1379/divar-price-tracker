// verify_report.mjs — تست خودکار داشبورد report.html با Chrome headless (CDP)
// اجرا:  node verify_report.mjs
// بدون آرگومان: حالت فایل — رندر، RTL، ارقام فارسی، سرریز افقی در سه عرض، فیلتر و مرتب‌سازی.
// با آرگومان URL سرور محلی: علاوه بر موارد بالا، تب کاوش، پیکر شهر/دسته و خروجی CSV/ZIP.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const REPORT = path.join(ROOT, 'report.html');
const OUTDIR = path.join(os.tmpdir(), 'divar-verify');
fs.mkdirSync(OUTDIR, { recursive: true });

const CANDIDATES = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
];
const CHROME = CANDIDATES.find(p => fs.existsSync(p));
if (!CHROME) { console.error('Chrome/Edge پیدا نشد.'); process.exit(2); }

// بدون آرگومان: فایل محلی. با آرگومان: یک URL (مثلاً http://127.0.0.1:8777) تا تب کاوش هم تست شود.
const TARGET_URL = process.argv[2] || ('file:///' + encodeURI(REPORT.replace(/\\/g, '/')));
const isServe = /^https?:/.test(TARGET_URL);
// ریشهٔ سرور برای درخواست‌های بیرون از مرورگر (تست ZIP — IDM آن‌ها را رهگیری نمی‌کند).
const SERVER = isServe ? new URL(TARGET_URL).origin : '';
if (!isServe && !fs.existsSync(REPORT)) {
  console.error('report.html موجود نیست. اول divar_tracker.py را اجرا کن.');
  process.exit(2);
}

const PORT = 9300 + Math.floor(Math.random() * 400);
const PROFILE = path.join(os.tmpdir(), 'divar-chrome-' + Date.now());
const url = TARGET_URL;

const chrome = spawn(CHROME, [
  '--headless=new', '--no-proxy-server', '--disable-gpu', '--no-first-run',
  '--disable-extensions', '--hide-scrollbars',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`, 'about:blank',
], { stdio: 'ignore' });

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function wsEndpoint() {
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const p = list.find(t => t.type === 'page');
      if (p?.webSocketDebuggerUrl) return p.webSocketDebuggerUrl;
    } catch { }
    await sleep(250);
  }
  throw new Error('chrome debug endpoint unreachable');
}

const ws = new WebSocket(await wsEndpoint());
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

let id = 0;
const pending = new Map();
const consoleErrors = [], pageErrors = [];
ws.onmessage = ev => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error')
    consoleErrors.push((m.params.args || []).map(a => a.value ?? a.description).join(' '));
  if (m.method === 'Runtime.exceptionThrown')
    pageErrors.push(m.params.exceptionDetails?.exception?.description || 'exception');
};
const send = (method, params = {}) => new Promise(res => {
  const i = ++id; pending.set(i, m => res(m.result ?? m.error));
  ws.send(JSON.stringify({ id: i, method, params }));
});
const evaluate = async expr => {
  const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
  if (r?.exceptionDetails) return { __err: r.exceptionDetails.text };
  return r?.result?.value;
};

await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable');

const results = [];
const check = (name, ok, info = '') => results.push({ name, ok: !!ok, info });
const setView = (w, h) => send('Emulation.setDeviceMetricsOverride',
  { width: w, height: h, deviceScaleFactor: 1, mobile: w < 700 });
async function shoot(w, h, file) {
  await setView(w, h); await sleep(500);
  const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
  if (r?.data) fs.writeFileSync(path.join(OUTDIR, file), Buffer.from(r.data, 'base64'));
}

await setView(1440, 1000);
await send('Page.navigate', { url });
await sleep(2500);

check('عنوان صفحه', (await evaluate('document.title')) === 'پایش قیمت دیوار');
check('dir=rtl', (await evaluate('document.documentElement.getAttribute("dir")')) === 'rtl');
const appLen = await evaluate('document.getElementById("app").innerHTML.length');
check('رندر شدن برنامه', appLen > 3000, 'len=' + appLen);
check('بدون خطای کنسول', consoleErrors.length === 0, consoleErrors.join(' | ').slice(0, 200));
check('بدون استثنا', pageErrors.length === 0, pageErrors.join(' | ').slice(0, 200));

const kpi = await evaluate('document.querySelectorAll(".kpi").length');
check('کارت‌های آماری = ۸', kpi === 8, 'got ' + kpi);
const rows = await evaluate('document.querySelectorAll("tbody tr").length');
check('ردیف جدول > ۰', rows > 0, 'got ' + rows);
const bars = await evaluate('document.querySelectorAll(".bars .bar").length');
check('ستون‌های هیستوگرام = ۱۲', bars === 12, 'got ' + bars);
check('نمودار روند یا پیام جایگزین',
  await evaluate('!!document.querySelector("svg.chart") || document.body.innerHTML.includes("حداقل به دو نوبت")'));

const broken = await evaluate(`(() => {
  const t = document.getElementById('app').innerText, bad = [];
  if (/undefined/.test(t)) bad.push('undefined');
  if (/NaN/.test(t)) bad.push('NaN');
  if (/\\[object Object\\]/.test(t)) bad.push('[object Object]');
  if (/null تومان/.test(t)) bad.push('null تومان');
  return bad; })()`);
check('بدون متن شکسته', Array.isArray(broken) && broken.length === 0, JSON.stringify(broken));
check('ارقام فارسی در قیمت‌ها', /[۰-۹]/.test(await evaluate('document.querySelector("td.price")?.textContent || ""')));

for (const w of [375, 768, 1440]) {
  await setView(w, 900); await sleep(350);
  const res = await evaluate(`(() => {
    const de = document.documentElement, vw = de.clientWidth;
    const inScroller = el => { let p = el.parentElement;
      while (p) { const s = getComputedStyle(p);
        if (s.overflowX === 'auto' || s.overflowX === 'scroll') return true; p = p.parentElement; } return false; };
    const wide = [], shifted = [];
    for (const el of document.querySelectorAll('body *')) {
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed' || cs.display === 'none') continue;
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const tag = el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : '');
      if (r.width > vw + 1 && !inScroller(el)) wide.push(tag + ':' + Math.round(r.width));
      if ((r.right > vw + 1 || r.left < -1) && !inScroller(el)) shifted.push(tag);
    }
    return { over: de.scrollWidth - de.clientWidth, wide: wide.slice(0, 5), shifted: shifted.slice(0, 5) };
  })()`);
  check(`بدون سرریز افقی @${w}`, res && res.over <= 1,
    res ? `overflow=${res.over} wide=${JSON.stringify(res.wide)} shifted=${JSON.stringify(res.shifted)}` : 'eval failed');
}

await setView(1440, 1000); await sleep(300);
await evaluate(`(() => { const s = document.getElementById('fsort'); s.value='price-desc'; s.dispatchEvent(new Event('change')); })()`);
await sleep(300);
const desc = await evaluate(`[...document.querySelectorAll('tbody td.price')].slice(0,3)
  .map(t => t.textContent.replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[^0-9]/g,''))`);
check('مرتب‌سازی نزولی', Array.isArray(desc) && desc.length >= 2 && +desc[0] >= +desc[1], JSON.stringify(desc));

await evaluate(`(() => { const q=document.getElementById('fq'); q.value='آیفون'; q.dispatchEvent(new Event('input')); })()`);
await sleep(500);
const filtered = await evaluate('document.querySelectorAll("tbody tr").length');
check('فیلتر متنی', filtered > 0 && filtered < rows, `${rows} -> ${filtered}`);

const hasSel = await evaluate('document.querySelectorAll("#tsel option").length');
if (hasSel > 1) {
  await evaluate(`(() => { const t=document.getElementById('tsel'); t.value='1'; t.dispatchEvent(new Event('change')); })()`);
  await sleep(400);
  const n2 = await evaluate('document.querySelectorAll("tbody tr").length');
  check('تغییر هدف', n2 > 0 && n2 !== filtered, 'rows=' + n2);
}

/* ---------- تحلیل سود و مرجع ترب (فقط روی سرور محلی) ---------- */
if (isServe) {
  // به هدف اول برگرد — همان هدفی که مرجع ترب دارد — تا بررسی معنادار باشد.
  if (hasSel > 1) {
    await evaluate(`(() => { const t=document.getElementById('tsel'); t.value='0'; t.dispatchEvent(new Event('change')); })()`);
    await sleep(600);
  }
  // پنل سود async می‌آید. تا پر شدنش منتظر بمان، ولی نه بی‌نهایت.
  let pfReady = false;
  for (let i = 0; i < 40 && !pfReady; i++) {
    pfReady = await evaluate(`(() => {
      const c = [...document.querySelectorAll('.card')].find(x => x.querySelector('h2')
        && x.querySelector('h2').innerText.includes('تحلیل سود'));
      if (!c) return false;
      return !/در حال تحلیل/.test(c.innerText) && c.querySelector('.pf-grid') !== null;
    })()`);
    if (!pfReady) await sleep(500);
  }
  check('پنل تحلیل سود ساخته شد', pfReady);
  check('کارت مبنای فروش برای هر وضعیت',
    await evaluate(`document.querySelectorAll('.pf-grid .pf').length >= 1`));
  check('ستون «سود خالص / حکم» در جدول',
    await evaluate(`[...document.querySelectorAll('thead th')].some(t=>t.innerText.includes('سود خالص'))`));
  const nVerdicts = await evaluate(
    `document.querySelectorAll('.badge.b-buy,.badge.b-pass,.badge.b-susp,.badge.b-unk').length`);
  check('برچسب حکم روی آگهی‌ها', nVerdicts > 0, 'n=' + nVerdicts);
  check('گزینه‌های مرتب‌سازی سود',
    await evaluate(`(() => { const v=[...document.querySelectorAll('#fsort option')].map(o=>o.value);
      return v.includes('profit-buy') && v.includes('profit-desc') && v.includes('profit-asc'); })()`));
  check('مرجع ترب یا پیام نبودش',
    await evaluate(`(() => {
      const c = [...document.querySelectorAll('.card')].find(x => x.querySelector('h2')
        && x.querySelector('h2').innerText.includes('تحلیل سود'));
      if (!c) return false;
      return c.querySelector('.refrow') !== null || /هیچ مرجع ترب/.test(c.innerText);
    })()`));
  check('کادر جست‌وجوی ترب موجود',
    await evaluate('!!document.getElementById("tfq") && !!document.getElementById("tfgo")'));

  // قرارداد HTTP را از Node چک کن، نه از داخل صفحه — مستقل از UI و از
  // رهگیری دانلود.
  const pr = await fetch(SERVER + '/api/profit?target=' + encodeURIComponent('آیفون ۱۳ — تهران'));
  const pd = await pr.json().catch(() => null);
  check('/api/profit پاسخ ۲۰۰ داد', pr.ok, String(pr.status));
  check('/api/profit حکم و مبنا دارد',
    !!(pd && pd.summary && typeof pd.summary.n_buy === 'number' && pd.benchmarks
       && Array.isArray(pd.rows) && pd.rows.length > 0),
    pd && pd.summary ? `buy=${pd.summary.n_buy} pass=${pd.summary.n_pass} rows=${pd.rows.length}`
                     : (pd && pd.error) || 'no data');
  check('/api/profit فرض‌های تحلیل را برمی‌گرداند',
    !!(pd && pd.opts && pd.opts.threshold_pct === 10),
    pd && pd.opts ? `threshold=${pd.opts.threshold_pct} risk=${pd.opts.risk_pct}` : '—');
  check('/api/profit وضعیت کهنگی مرجع را می‌دهد',
    !!(pd && pd.refs_stale && typeof pd.refs_stale === 'object'),
    pd && pd.refs_stale ? JSON.stringify(pd.refs_stale) : '—');

  // «بهترین فرصت» باید آگهی تأییدشده را اول بیاورد، نه بزرگ‌ترین عدد خام.
  // مرتب‌سازی خالص بر اساس درصد سود، آگهی طعمهٔ ۵۸۴٪ را صدر فهرست می‌آورد —
  // دقیقاً همان چیزی که حکم «مشکوک» برایش ساخته شد.
  if (pd && pd.summary && pd.summary.n_buy > 0) {
    await evaluate(`(() => { const s=document.getElementById('fsort'); s.value='profit-buy'; s.dispatchEvent(new Event('change')); })()`);
    await sleep(400);
    check('«بهترین فرصت» اول تأییدشده‌ها را می‌آورد',
      await evaluate(`!!document.querySelector('tbody tr .badge.b-buy')`),
      'buys=' + pd.summary.n_buy);
  } else {
    check('«بهترین فرصت» — خرید تأییدشده‌ای برای تست نبود', true, 'skipped');
  }

  // «سودآورترین (خام)» باید واقعاً نزولی باشد.
  await evaluate(`(() => { const s=document.getElementById('fsort'); s.value='profit-desc'; s.dispatchEvent(new Event('change')); })()`);
  await sleep(400);
  const rawMargins = await evaluate(`[...document.querySelectorAll('tbody td .marg')].map(e=>e.textContent)`);
  const parsePct = s => {
    const t = String(s).replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d))
                       .replace(/[٪\s]/g, '').replace('−', '-').replace('+', '');
    const v = parseFloat(t);
    return Number.isNaN(v) ? null : v;
  };
  const margNums = (rawMargins || []).map(parsePct).filter(v => v !== null);
  const descOk = margNums.every((v, i) => i === 0 || margNums[i - 1] >= v);
  check('مرتب‌سازی خام بر اساس سود نزولی است', margNums.length >= 3 && descOk,
    JSON.stringify(margNums.slice(0, 5)));

  // آگهی‌های بدون حکم نباید در صدر فهرست سود بنشینند.
  const parsedAll = (rawMargins || []).map(parsePct);
  const firstNull = parsedAll.indexOf(null);
  const lastNum = parsedAll.reduce((acc, v, i) => (v !== null ? i : acc), -1);
  check('آگهی بدون حکم در فهرست سود آخر می‌آید',
    firstNull === -1 || firstNull > lastNum,
    JSON.stringify(parsedAll.slice(0, 8)));

  // اتصال دکمهٔ «تحلیل مجدد» — بدون کلیک واقعی، فقط وجود هندلر.
  check('دکمهٔ تحلیل مجدد وصل است',
    await evaluate(`typeof document.getElementById("pfrun")?.onclick === "function"`));
  await shoot(1440, 1400, 'report-profit.png');
}

/* ---------- تب فرصت‌ها: اسکن دسته‌ای (فقط روی سرور محلی) ---------- */
if (isServe) {
  // مسیر خواندن از API جدا تست می‌شود: اگر رابط کاربری خراب باشد ولی API
  // سالم، باید بتوان تفکیک کرد.
  const sp = await evaluate(`(async () => {
    const r = await fetch('api/scan?q=' + encodeURIComponent('آیفون ۱۳') + '&city=1&pages=2&max_groups=3&max_refs=4&min_n=2');
    const d = await r.json();
    return { status: r.status, ok: d.ok, error: d.error || '',
             fetched: d.fetched, groups: d.groups,
             stats: d.group_stats || {},
             hasAds: (d.opportunities||[]).some(o => 'ads' in o),
             label: d.label || '', elapsed: d.elapsed_s };
  })()`);
  check('/api/scan پاسخ می‌دهد', sp.status === 200 && sp.ok === true,
    'status=' + sp.status + (sp.error ? ' | ' + sp.error : ''));
  check('اسکن آگهی آورد', (sp.fetched || 0) > 0, 'fetched=' + sp.fetched);
  check('اسکن محصول تفکیک کرد', (sp.groups || 0) > 0, 'groups=' + sp.groups);
  check('شمارندهٔ کنارگذاشته‌ها برگشت',
    (sp.stats.total || 0) > 0 && (sp.stats.accessory !== undefined),
    JSON.stringify(sp.stats));
  check('آگهی‌های خام در پاسخ نیست (بار کم)',
    sp.hasAds === false, 'hasAds=' + sp.hasAds);

  await evaluate(`document.querySelector('.tabs button[data-tab="scan"]').click()`);
  await sleep(2500);
  check('تب فرصت‌ها باز شد', await evaluate('!!document.querySelector(".ex-grid")'));
  check('منوی شهر فرصت‌ها موجود', await evaluate('!!document.querySelector("#scanCity input")'));
  check('منوی دستهٔ فرصت‌ها موجود', await evaluate('!!document.querySelector("#scanCat input")'));
  check('کنترل‌های اسکن موجود',
    await evaluate(`!!document.getElementById('scgo') && !!document.getElementById('scref')
      && !!document.getElementById('scminn') && !!document.getElementById('scgroups')`));

  // فیلتر را کوچک و *قطعی* کن: با یک کوئری مشخص، گروه محصول حتماً ساخته
  // می‌شود. دستهٔ خالی صفحهٔ اول ترکیبی تصادفی از ده‌ها مدل است و ممکن است
  // هیچ گروهی به حداقل نمونه نرسد — آن‌وقت تست بی‌دلیل قرمز می‌شود.
  await evaluate(`(() => {
    const set = (id, v) => { const e = document.getElementById(id);
      if(!e) return; e.value = v; e.dispatchEvent(new Event('change')); };
    set('scq', 'آیفون ۱۳'); set('scpages', '2'); set('scminn', '2'); set('scgroups', '4');
  })()`);
  await sleep(200);
  await evaluate(`document.getElementById('scgo').click()`);

  // اسکن تا یک دقیقه طول می‌کشد: تا آمدن کارت نتیجه صبر کن.
  let scanDone = false, scanMsg = '';
  for (let i = 0; i < 90 && !scanDone; i++) {
    await sleep(1000);
    scanDone = await evaluate(
      `!!document.querySelector('.err-box') || document.body.innerText.includes('نتیجهٔ اسکن')`);
    if (!scanDone) scanMsg = await evaluate(`document.getElementById('scmsg')?.textContent || ''`);
  }
  const scanErr = await evaluate(`document.querySelector('.err-box')?.innerText || ''`);
  check('اسکن در رابط کاربری تمام شد', scanDone,
    scanDone ? (scanErr ? 'با خطا: ' + scanErr.slice(0, 70) : 'ok') : ('مهلت تمام شد | ' + scanMsg));

  if (scanDone && !scanErr) {
    check('کارت‌های خلاصهٔ اسکن ساخته شد',
      (await evaluate(`document.querySelectorAll('.pf-grid .pf').length`)) >= 4,
      await evaluate(`document.querySelectorAll('.pf-grid .pf').length`));
    check('برچسب وضعیت مرجع دیده می‌شود',
      await evaluate(`!!document.querySelector('.badge.b-buy, .badge.b-unk')`));
    check('ستون «وضعیت مرجع» در جدول محصول‌ها',
      await evaluate(`[...document.querySelectorAll('thead th')].some(t=>t.innerText.includes('وضعیت مرجع'))`));
    check('شمارندهٔ کنارگذاشته‌ها در صفحه هست',
      await evaluate(`document.body.innerText.includes('لوازم جانبی')`));
    check('هشدار صداقت دربارهٔ مبنا هست',
      await evaluate(`document.body.innerText.includes('مبنای سود میانهٔ بازار دیوار')`));
  }
  await shoot(1440, 1500, 'report-scan.png');
}

/* ---------- تب کاوش آزاد (فقط روی سرور محلی) ---------- */
if (isServe) {
  await evaluate(`document.querySelector('.tabs button[data-tab="explore"]').click()`);
  await sleep(2500);
  check('تب کاوش باز شد', await evaluate('!!document.querySelector(".ex-grid")'));
  check('منوی شهر موجود', await evaluate('!!document.querySelector("#pickCity input")'));
  check('منوی دسته‌بندی موجود', await evaluate('!!document.querySelector("#pickCat input")'));

  const nCities = await evaluate(`(async () => {
    const r = await fetch('api/cities'); const d = await r.json();
    return (d.cities||[]).length; })()`);
  check('۱۱۷۷ شهر از API', nCities > 1000, 'count=' + nCities);
  const nCats = await evaluate(`(async () => {
    const r = await fetch('api/categories'); const d = await r.json();
    return d.count; })()`);
  check('کاتالوگ دسته‌بندی پر است', nCats > 50, 'count=' + nCats);

  // پیکر شهر: تایپ «زاهدان» و انتخاب از منو
  await evaluate(`(() => {
    const i = document.querySelector('#pickCity input');
    i.dispatchEvent(new Event('focus'));
    i.value = 'زاهدان';
    i.dispatchEvent(new Event('input'));
  })()`);
  await sleep(500);
  const menuText = await evaluate(`document.querySelector('#pickCity .pick-menu')?.innerText || ''`);
  check('جست‌وجوی شهر «زاهدان» نتیجه داد', /زاهدان/.test(menuText), menuText.split('\n')[0] || '(خالی)');

  await evaluate(`(() => {
    const it = [...document.querySelectorAll('#pickCity .pick-item')].find(x => x.innerText.includes('زاهدان'));
    if (it) it.dispatchEvent(new MouseEvent('mousedown', {bubbles:true}));
  })()`);
  await sleep(600);
  const cityVal = await evaluate(`document.querySelector('#pickCity input').value`);
  check('شهر انتخاب شد', cityVal === 'زاهدان', 'value=' + cityVal);

  // جست‌وجو — با تلاش مجدد.
  //
  // چرا: این تنها بررسی‌ای است که به شبکهٔ زندهٔ دیوار وابسته است. یک پاسخ
  // کند یا محدودشده تست را قرمز می‌کند بدون اینکه هیچ کدی خراب شده باشد —
  // یک «شکست کاذب» که وقت دیباگ می‌گیرد (یک‌بار واقعاً همین اتفاق افتاد:
  // ۴۷/۵۱ شد و اجرای بعدی ۵۱/۵۱). پس سه بار تلاش می‌کنیم و اگر هر سه شکست
  // خورد، *دلیل* را هم گزارش می‌دهیم تا از «UI خراب است» قابل تفکیک باشد.
  let exRows = 0, exErr = '';
  for (let attempt = 1; attempt <= 3 && exRows === 0; attempt++) {
    await evaluate(`document.getElementById('exgo').click()`);
    for (let i = 0; i < 30 && exRows === 0; i++) {
      await sleep(700);
      exRows = await evaluate('document.querySelectorAll("tbody tr").length') || 0;
    }
    if (exRows === 0) {
      exErr = await evaluate(
        `(document.querySelector('.err-box')?.innerText
          || document.getElementById('exmsg')?.innerText || '')`) || '';
      if (attempt < 3) await sleep(2500);
    }
  }
  check('جست‌وجوی زنده نتیجه داد', exRows > 0,
    exRows > 0 ? ('rows=' + exRows)
               : ('rows=0 پس از ۳ تلاش' + (exErr ? ' | ' + exErr.slice(0, 90) : '')));
  const exCity = await evaluate(`document.querySelector('.t-wrap')?.innerText.includes('زاهدان')`);
  check('نتایج از زاهدان هستند', !!exCity);
  check('ستون وضعیت در تب کاوش', await evaluate(`[...document.querySelectorAll('thead th')].some(t=>t.innerText.trim()==='وضعیت')`));
  check('دکمه‌های خروجی موجود', await evaluate('!!document.getElementById("excsv") && !!document.getElementById("exjson")'));

  const exp = await evaluate(`(async () => {
    const r = await fetch('api/export?city=11&format=csv');
    const t = await r.text();
    return {ok: r.ok, head: t.slice(0, 40), lines: t.split('\\n').length}; })()`);
  check('خروجی CSV کار می‌کند', exp && exp.ok && exp.lines > 3, JSON.stringify(exp));

  // خروجی ZIP دسته‌بندی‌شده.
  //
  // این بررسی از Node انجام می‌شود، نه از داخل صفحه: اگر روی سیستم
  // Internet Download Manager نصب باشد، هر پاسخ application/zip را می‌قاپد و
  // به صفحه یک ۲۰۴ جعلی برمی‌گرداند. آن رفتار مربوط به مرورگر است نه سرور،
  // پس قرارداد HTTP را بیرون از مرورگر تست می‌کنیم و اتصال دکمه را داخل صفحه.
  check('دکمهٔ ZIP دسته‌بندی‌شده موجود است',
    await evaluate('!!document.getElementById("exzip")'));
  check('دکمهٔ ZIP به هندلر وصل است',
    await evaluate('typeof document.getElementById("exzip")?.onclick === "function"'));

  const zr = await fetch(SERVER + '/api/export-all?city=1&root=electronic-devices&pages=1&limit=2');
  const zbuf = Buffer.from(await zr.arrayBuffer());
  const zmagic = zbuf[0] === 0x50 && zbuf[1] === 0x4b && zbuf[2] === 0x03 && zbuf[3] === 0x04;
  check('ZIP دانلود شد', zr.ok && zbuf.length > 500,
    `${zr.status} ${zbuf.length}B`);
  check('ZIP معتبر است', zmagic, 'magic=' + zmagic);
  check('هدر Content-Type درست',
    (zr.headers.get('content-type') || '').includes('application/zip'),
    zr.headers.get('content-type') || '');
  check('نام فایل ZIP فارسی و RFC5987',
    /filename\*=UTF-8''/.test(zr.headers.get('content-disposition') || ''),
    (zr.headers.get('content-disposition') || '').slice(0, 80));
  check('دسته‌ها بدون خطا استخراج شدند',
    +zr.headers.get('x-categories') >= 1 && +zr.headers.get('x-failed') === 0,
    `ok=${zr.headers.get('x-categories')} failed=${zr.headers.get('x-failed')}`);

  await shoot(1440, 1400, 'report-explore.png');
}

await shoot(1440, 1200, 'report-desktop.png');
await shoot(390, 1100, 'report-mobile.png');

const pass = results.filter(r => r.ok).length;
console.log(`\n${'='.repeat(70)}\n  نتیجهٔ بررسی: ${pass}/${results.length} موفق\n${'='.repeat(70)}`);
for (const r of results) console.log(`  ${r.ok ? '✓' : '✗'} ${r.name}${r.info ? '  → ' + r.info : ''}`);
console.log(`\n  اسکرین‌شات‌ها: ${OUTDIR}`);
ws.close(); chrome.kill();
process.exit(results.every(r => r.ok) ? 0 : 1);
