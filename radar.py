#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全球关键位置雷达 v3.6 —— 本地运行脚本（技术结构监测，不预测、不推荐）
用法:
  python radar.py                 # 真实数据，按 Adelaide 当前时间
  python radar.py --demo          # 模拟数据自测（输出标注 DEMO，非真实行情）
  python radar.py --now "2026-12-11 08:30"   # 指定运行时刻（回放）
数据源（均免费免注册）: yfinance(外汇/指数/商品/美债10Y)、Binance公开API(BTC/ETH)、
  FRED公开CSV(US2Y,仅收盘→C级)、AKShare(A股ETF)。
"""
import os, sys, json, glob, math, time, argparse, datetime as dt, html as _html
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

VERSION = "v3.6-script1"
ADL = ZoneInfo("Australia/Adelaide")
ARCHIVE = os.environ.get("RADAR_ARCHIVE", os.path.expanduser("~/radar/reports/archive"))
DISCLAIMER = "本报告为技术结构监测记录，不构成任何投资建议。"
PA_FOOT = "以下为价格行为框架的条件化推演，不构成交易建议。"

# ───────────────────────── 品种池 ─────────────────────────
G = []
def add(code, name, market, src, sym, **kw):
    d = dict(code=code, name=name, market=market, src=src, sym=sym, kind="24h", fam=None, scale=1.0)
    d.update(kw); G.append(d)

add("DXY", "美元指数", "指数", "yf", "DX-Y.NYB", fam="USD")
add("US2Y", "美国2年期国债收益率", "利率", "fred", "DGS2", scale=100, unit="bp")
add("US10Y", "美国10年期国债收益率", "利率", "yf", "^TNX", scale=100, unit="bp")
for a, b in [("EUR","USD"),("GBP","USD"),("AUD","USD"),("NZD","USD"),("USD","JPY"),("USD","CHF"),("USD","CAD")]:
    add(f"{a}/{b}", f"{a}/{b}", "外汇", "yf", f"{a}{b}=X", fam="USD")
add("XAU/USD", "黄金", "商品", "yf", "GC=F", note="COMEX黄金连续合约(非现货)")
add("XAG/USD", "白银", "商品", "yf", "SI=F", note="COMEX白银连续合约(非现货)")
add("LME-CU", "伦铜(LME)", "商品", "none", None, note="无免费LME官方源，按规则标无法确认，不以COMEX铜顶替")
add("WTI", "WTI原油", "商品", "yf", "CL=F", note="连续合约(近月)")
add("BTC/USDT", "BTC/USDT", "加密", "binance", "BTCUSDT", note="Binance现货")
add("ETH/USDT", "ETH/USDT", "加密", "binance", "ETHUSDT", note="Binance现货")
for p in ["EUR/GBP","EUR/JPY","EUR/CHF","GBP/JPY","AUD/JPY","NZD/JPY","CAD/JPY","CHF/JPY","AUD/NZD","EUR/AUD",
          "EUR/NZD","GBP/AUD","GBP/NZD","EUR/CAD","GBP/CAD","GBP/CHF","CAD/CHF","AUD/CAD","NZD/CAD","AUD/CHF","NZD/CHF"]:
    a, b = p.split("/")
    add(p, p, "外汇交叉", "yf", f"{a}{b}=X", fam=("JPY" if b == "JPY" else None))
assert len(G) == 37, len(G)

ETF = [  # code, name, 池类别, 板块(17.14)
 ("510300","沪深300ETF","宽基","宽基"),("510500","中证500ETF","宽基","宽基"),("510050","上证50ETF","宽基","宽基"),
 ("159915","创业板ETF","宽基","宽基"),("588000","科创50ETF","宽基","宽基"),("512100","中证1000ETF","宽基","宽基"),
 ("510880","红利ETF","风格","红利/风格"),("512890","红利低波ETF","风格","红利/风格"),("159949","创业板50ETF","风格","红利/风格"),
 ("512480","半导体ETF","行业","科技"),("512720","计算机ETF","行业","科技"),("512690","酒ETF","行业","消费"),
 ("512010","医药ETF","行业","医药"),("512170","医疗ETF","行业","医药"),("515030","新能源车ETF","行业","新能源"),
 ("515790","光伏ETF","行业","新能源"),("512660","军工ETF","行业","军工"),("512800","银行ETF","金融周期","金融"),
 ("512200","房地产ETF","金融周期","地产与周期"),("515220","煤炭ETF","金融周期","地产与周期"),
 ("513100","纳指ETF","跨境","跨境"),("513500","标普500ETF","跨境","跨境"),("513520","日经ETF","跨境","跨境"),("513030","德国ETF","跨境","跨境")]
assert len(ETF) == 24
SECTORS = ["宽基","红利/风格","科技","消费","医药","新能源","军工","金融","地产与周期","跨境"]
assert sum(1 for e in ETF) == 24

# ───────────────────────── 数据加载 ─────────────────────────
def _clean(df, scale=1.0):
    df = df.copy()
    df.index = pd.to_datetime(df.index)
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    df.index = df.index.normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    for c in ["open", "high", "low", "close"]:
        if c in df: df[c] = df[c].astype(float) * scale
    return df

def load_yf(sym, scale=1.0):
    import yfinance as yf
    err = None
    for _ in range(3):
        try:
            df = yf.Ticker(sym).history(period="15y", interval="1d", auto_adjust=False)
            if df is not None and len(df) > 100:
                df = df.rename(columns=str.lower)[["open","high","low","close","volume"]]
                df = df.dropna(subset=["open","high","low","close"])
                return _clean(df, scale), None
        except Exception as e:
            err = str(e)[:80]
        time.sleep(1.5)
    return None, err or "空数据"

def load_binance(sym):
    import requests
    for base in ("https://api.binance.com", "https://data-api.binance.vision"):
        try:
            rows, end = [], None
            for _ in range(4):
                p = {"symbol": sym, "interval": "1d", "limit": 1000}
                if end: p["endTime"] = end
                r = requests.get(base + "/api/v3/klines", params=p, timeout=20)
                r.raise_for_status()
                k = r.json()
                if not k: break
                rows = k + rows
                end = k[0][0] - 1
            df = pd.DataFrame(rows).iloc[:, :6]
            df.columns = ["t","open","high","low","close","volume"]
            df.index = pd.to_datetime(df.t, unit="ms")
            return _clean(df[["open","high","low","close","volume"]]), None
        except Exception as e:
            err = str(e)[:80]
    return None, err

def load_fred(series, scale=1.0):
    import requests, io
    try:
        r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series}, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = ["date", "close"]
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        df = df.dropna().set_index("date")
        return _clean(df, scale), None
    except Exception as e:
        return None, str(e)[:80]


DATA_DIR = os.environ.get("RADAR_DATA", "data")
for _it in G:   # Stooq 备用代码(尽力而为，失败不影响主流程)
    if _it["market"] in ("外汇", "外汇交叉"): _it["stooq"] = _it["code"].replace("/", "").lower()
    elif _it["code"] in ("XAU/USD", "XAG/USD"): _it["stooq"] = _it["code"].replace("/", "").lower()
    elif _it["code"] == "WTI": _it["stooq"] = "cl.f"

def load_stooq(sym):
    import requests, io
    try:
        r = requests.get("https://stooq.com/q/d/l/", params={"s": sym, "i": "d"}, headers=UA, timeout=25)
        t = r.text.strip()
        if not t.lower().startswith("date"): return None, t[:40] or "空响应"
        df = pd.read_csv(io.StringIO(t))
        df.columns = [c.lower() for c in df.columns]
        df = df.set_index("date")
        keep = [c for c in ("open", "high", "low", "close", "volume") if c in df.columns]
        df = _clean(df[keep].dropna(subset=["open", "high", "low", "close"]))
        return (df, None) if len(df) > 100 else (None, "样本过少")
    except Exception as e:
        return None, str(e)[:60]

def fetch_fresh(it):
    try:
        return _fetch_fresh(it)
    except Exception as e:
        return None, "", "取数异常:" + str(e)[:60]

def _fetch_fresh(it):
    """按源链取最新历史: 返回 (df, 源名, 错误)"""
    s = it["src"]
    if s == "yf":
        df, err = load_yf(it["sym"], it["scale"])
        if df is not None: return df, "Yahoo", None
        if it.get("stooq"):
            d2, e2 = load_stooq(it["stooq"])
            if d2 is not None: return d2, "Stooq", None
            err = f"{err}；Stooq:{e2}"
        return None, "", err
    if s == "binance":
        df, err = load_binance(it["sym"])
        if df is not None: return df, "Binance", None
        d2, e2 = load_yf(it["sym"].replace("USDT", "-USD"))
        if d2 is not None: return d2, "Yahoo(" + it["sym"].replace("USDT", "-USD") + ")", None
        return None, "", f"{err}；Yahoo:{e2}"
    if s == "fred":
        df, err = load_fred(it["sym"], it["scale"])
        return df, "FRED", err
    return None, "", "无免费官方源"

def _cname(code): return code.replace("/", "_").replace(" ", "")

def cache_load(code):
    p = os.path.join(DATA_DIR, "daily", _cname(code) + ".csv")
    try:
        if os.path.exists(p):
            df = pd.read_csv(p, index_col=0, parse_dates=True)
            df.index = pd.to_datetime(df.index).normalize()
            return df if len(df) else None
    except Exception:
        pass
    return None

def cache_save(code, df):
    """保存日线，并另存由日线重采样的周线、月线(供以后调用；最后一根可能未完成)"""
    try:
        os.makedirs(os.path.join(DATA_DIR, "daily"), exist_ok=True)
        df.tail(4500).to_csv(os.path.join(DATA_DIR, "daily", _cname(code) + ".csv"), float_format="%.6g")
        if "open" in df.columns:
            for sub, rule in (("weekly", "W-FRI"), ("monthly", "ME")):
                os.makedirs(os.path.join(DATA_DIR, sub), exist_ok=True)
                resample(df, rule).to_csv(os.path.join(DATA_DIR, sub, _cname(code) + ".csv"), float_format="%.6g")
    except Exception as e:
        print("[radar] 缓存写入失败", code, str(e)[:60])

def combine(cached, fresh):
    """新数据覆盖缓存中的重叠日期，保留更早的缓存历史。口径明显不一致时避免拼接"""
    if fresh is None and cached is None: return None, None, "无数据且无缓存"
    if fresh is None: return cached, "cache", None
    if cached is None: return fresh, "fresh", None
    ov = fresh.index.intersection(cached.index)[-30:]
    if len(ov) >= 5 and "close" in cached.columns and "close" in fresh.columns:
        ratio = float(np.median(fresh.loc[ov, "close"].values / cached.loc[ov, "close"].values))
        if abs(ratio - 1) > 0.02:
            if len(fresh) >= 0.8 * len(cached): return fresh, "fresh", "口径变化，缓存已重建"
            return cached, "cache", "新数据口径与缓存不一致，沿用缓存"
    both = pd.concat([cached, fresh])
    both = both[~both.index.duplicated(keep="last")].sort_index()
    return both, "fresh", None

EM_FAIL = {"n": 0}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

def load_etf(code, now):
    """A股ETF取数链: 东方财富(前复权,重试+退避) -> 新浪(不复权) -> Yahoo(.SS/.SZ,不复权)。返回 (df, err, 源名)"""
    import akshare as ak
    errs = []
    if EM_FAIL["n"] < 2:   # 连续2只全部失败则判定被限流，本次不再浪费时间
        for k in range(3):
            try:
                s0 = (now - dt.timedelta(days=365 * 12)).strftime("%Y%m%d")
                d = ak.fund_etf_hist_em(symbol=code, period="daily", start_date=s0, end_date=now.strftime("%Y%m%d"), adjust="qfq")
                d = d.rename(columns={"日期":"date","开盘":"open","收盘":"close","最高":"high","最低":"low","成交量":"volume","成交额":"amount"}).set_index("date")
                EM_FAIL["n"] = 0
                return _clean(d), None, "东方财富(前复权)"
            except Exception as ex:
                errs.append("东财:" + str(ex)[:40]); time.sleep(3 * (k + 1))
        EM_FAIL["n"] += 1
    pre = "sh" if code.startswith(("5", "6")) else "sz"
    try:
        d = ak.fund_etf_hist_sina(symbol=pre + code)
        d = d.rename(columns={"date":"date","open":"open","high":"high","low":"low","close":"close","volume":"volume"}).set_index("date")
        d = _clean(d[["open","high","low","close","volume"]])
        if len(d) > 100: return d, None, "新浪(不复权)"
    except Exception as ex:
        errs.append("新浪:" + str(ex)[:40])
    df, err = load_yf(code + (".SS" if pre == "sh" else ".SZ"))
    if df is not None: return df, None, "Yahoo(不复权)"
    errs.append("Yahoo:" + str(err)[:40])
    return None, "；".join(errs), None

def etf_premium(code, df):
    """溢价率=(场内收盘-单位净值)/单位净值，取净值日同日收盘。先天天基金，再AKShare，均失败返回None"""
    import requests, re
    try:
        r = requests.get(f"https://fundgz.1234567.com.cn/js{code}.js", timeout=15, headers=UA)
        j = json.loads(re.search(r"jsonpgz\((.*)\);", r.text).group(1))
        nd = pd.Timestamp(j["jzrq"]); nav = float(j["dwjz"])
        if nd in df.index: return (float(df.close.loc[nd]) - nav) / nav, str(nd.date())
    except Exception:
        pass
    try:
        import akshare as ak
        base = df.index[-1]
        nav = ak.fund_etf_fund_info_em(fund=code, start_date=(base - dt.timedelta(days=20)).strftime("%Y%m%d"), end_date=base.strftime("%Y%m%d"))
        nav = nav.dropna(subset=["单位净值"])
        nd = pd.to_datetime(nav["净值日期"].iloc[-1]).normalize()
        if nd in df.index: return (float(df.close.loc[nd]) - float(nav["单位净值"].iloc[-1])) / float(nav["单位净值"].iloc[-1]), str(nd.date())
    except Exception:
        pass
    return None

def synth(seed, n=3800, end=None, base=100.0, vol=0.012):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=end, periods=n)
    r = rng.normal(0, vol, n) + 0.15 * np.sin(np.arange(n) / 90) * vol
    c = base * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, vol / 4, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": rng.integers(1e6, 1e7, n) * 1.0}, index=idx)

# ───────────────────────── 基础计算 ─────────────────────────
def trim_completed(df, kind, now):
    """只保留已完成的日K。fx: 日期D的K线在 D+24h(UTC) 后完整；fut: 期货/指数/利率在 D 22:00 UTC(≈纽约收盘) 后完整；
    cn: 丢弃日期>=Adelaide当日(17:45后保留当日)"""
    nu = pd.Timestamp(now.astimezone(dt.timezone.utc).replace(tzinfo=None))
    if kind in ("fx", "fut"): df = df[df.index.weekday < 5]
    if kind == "fx":
        return df[df.index + pd.Timedelta(days=1) <= nu]
    if kind == "fut":
        return df[df.index + pd.Timedelta(hours=22) <= nu]
    adl_today = pd.Timestamp(now.date())
    keep_today = now.hour * 60 + now.minute >= 17 * 60 + 45
    return df[df.index <= adl_today] if keep_today else df[df.index < adl_today]

def resample(df, rule):
    r = rule
    try:
        g = df.resample(r)
    except Exception:
        g = df.resample("M")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last()})
    if "volume" in df: out["volume"] = g["volume"].sum()
    return out.dropna(subset=["open", "close"])

def split_completed(daily, last_d):
    """返回 (周线已完成, 周线未完成bar或None, 月线已完成, 月线未完成bar或None)"""
    w = resample(daily, "W-FRI")
    try: m = resample(daily, "ME")
    except Exception: m = resample(daily, "M")
    wf = None
    if len(w) and last_d < w.index[-1]:
        wf = w.iloc[-1]; w = w.iloc[:-1]
    mf = None
    if len(m):
        e = m.index[-1]
        lb = e
        while lb.weekday() > 4: lb -= pd.Timedelta(days=1)
        if last_d < lb:
            mf = m.iloc[-1]; m = m.iloc[:-1]
    return w, wf, m, mf

def atr_last(df, n=14):
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    tr.iloc[0] = (df.high - df.low).iloc[0]
    k = min(n, len(df))
    return float(tr.iloc[-k:].mean()), k < n

def swings(df, n):
    H, L = df.high.values, df.low.values
    out = []
    for i in range(n, len(df) - n):
        if all(H[i] > H[i - j] for j in range(1, n + 1)) and all(H[i] > H[i + j] for j in range(1, n + 1)):
            out.append(dict(i=i, typ="H", p=float(H[i])))
        if all(L[i] < L[i - j] for j in range(1, n + 1)) and all(L[i] < L[i + j] for j in range(1, n + 1)):
            out.append(dict(i=i, typ="L", p=float(L[i])))
    out.sort(key=lambda s: (s["i"], s["typ"]))
    merged = []
    for s in out:   # 同类型相距<3根合并，保留更极端者
        if merged and merged[-1]["typ"] == s["typ"] and s["i"] - merged[-1]["i"] < 3:
            if (s["typ"] == "H" and s["p"] > merged[-1]["p"]) or (s["typ"] == "L" and s["p"] < merged[-1]["p"]):
                merged[-1] = s
        else:
            merged.append(s)
    return merged

def env_of(sw):
    H = [s["p"] for s in sw if s["typ"] == "H"][-2:]
    L = [s["p"] for s in sw if s["typ"] == "L"][-2:]
    if len(H) < 2 or len(L) < 2: return "无法确认"
    if H[1] > H[0] and L[1] > L[0]: return "上升"
    if H[1] < H[0] and L[1] < L[0]: return "下降"
    return "震荡"

def round_levels_in(lo, hi):
    m = 10 ** math.floor(math.log10(max(abs(hi), 1e-9)))
    step = m / 2
    k = math.ceil(lo / step - 1e-9)
    return k * step <= hi + 1e-12

def score_T(z, n_bars):
    t = {1: 40, 2: 70, 3: 90}.get(z["tests"], 100)
    dur = (z["last_date"] - z["first_date"]).days / 30.4
    d = 40 if dur < 3 else 60 if dur < 6 else 80 if dur < 12 else 100
    r = z["react"]
    a = 30 if r < 0.5 else 60 if r < 1 else 80 if r < 1.5 else 100
    b = z["bars_since"]
    f = 100 if b <= 5 else 80 if b <= 10 else 60 if b <= 20 else 40
    m = len(z["methods"])
    mm = 40 if m <= 1 else 70 if m == 2 else 100
    return 0.2 * (t + d + a + f + mm)

def build_zones(df, tf, atr, sw, minn, win):
    n = len(df)
    lo_i = max(0, n - win)
    pts = sorted([s for s in sw if s["i"] >= lo_i], key=lambda s: s["p"])
    zones, cur = [], []
    def flush():
        if len(cur) < minn: return
        ps = [s["p"] for s in cur]
        zl, zh = min(ps), max(ps)
        if zh - zl < 0.2 * atr:
            pad = (0.2 * atr - (zh - zl)) / 2; zl -= pad; zh += pad
        reacts, recent = [], []
        for s in cur:
            i = s["i"]; seg = df.iloc[i + 1:i + 6]
            if len(seg) == 0: continue
            rv = (s["p"] - seg.low.min()) / atr if s["typ"] == "H" else (seg.high.max() - s["p"]) / atr
            reacts.append(rv)
            if (df.index[-1] - df.index[i]).days <= 365: recent.append(rv)
        last_i = max(s["i"] for s in cur)
        methods = {"前高前低"}
        if len(cur) >= 2: methods.add("水平位")
        if round_levels_in(zl, zh): methods.add("整数关口")
        w = df.close.iloc[lo_i:]
        if ((w >= zl) & (w <= zh)).mean() >= 0.12: methods.add("成交密集区")
        zones.append(dict(tf=tf, lo=zl, hi=zh, tests=len(cur), last_i=last_i, first_date=df.index[min(s["i"] for s in cur)],
                          last_date=df.index[last_i], bars_since=n - 1 - last_i, react=float(np.mean(reacts)) if reacts else 0.0,
                          react_recent=max(recent) if recent else 0.0, methods=methods, atr=atr, stars=3.0, res=0))
    for p in pts:
        if cur and p["p"] - cur[0]["p"] > 0.5 * atr:
            flush(); cur = []
        cur.append(p)
    flush()
    return zones

def assign_stars(Z):
    for z in Z["MN"]: z["stars"] = 4 if z["tests"] >= 2 else 3.5
    for z in Z["W1"]: z["stars"] = 4 if z["tests"] >= 3 else 3.5
    for z in Z["D1"]: z["stars"] = 3.0
    def ov(a, b):
        o = min(a["hi"], b["hi"]) - max(a["lo"], b["lo"])
        return max(0, o) / max(1e-12, min(a["hi"] - a["lo"], b["hi"] - b["lo"]))
    for m in Z["MN"]:
        for w in Z["W1"]:
            gap = max(m["lo"], w["lo"]) - min(m["hi"], w["hi"])
            if ov(m, w) >= 0.5:
                st = 4
                if m["tests"] + w["tests"] >= 3 and max(m["react_recent"], w["react_recent"]) >= 1.5: st = 5
                for z in (m, w): z["stars"] = max(z["stars"], st); z["res"] = max(z["res"], 2)
                for d in Z["D1"]:
                    if ov(d, m) > 0 or ov(d, w) > 0:
                        d["res"] = 3; m["res"] = 3; w["res"] = 3
            elif gap <= w["atr"]:
                for z in (m, w): z["stars"] = max(z["stars"], 4)

def dist(z, p):
    if z["lo"] <= p <= z["hi"]:
        role = "支撑" if p - z["lo"] <= z["hi"] - p else "压力"
        return dict(d=0.0, role=role, inside=True, edge=z["lo"] if role == "支撑" else z["hi"], d_lo=p - z["lo"], d_up=z["hi"] - p)
    if p > z["hi"]:
        return dict(d=p - z["hi"], role="支撑", inside=False, edge=z["hi"])
    return dict(d=z["lo"] - p, role="压力", inside=False, edge=z["lo"])

def regress_k(closes, atr):
    y = np.asarray(closes[-20:], dtype=float)
    if len(y) < 5: return 0.0, 0
    s = np.polyfit(np.arange(len(y)), y, 1)[0]
    k = abs(s) * 20 / atr
    return k, (1 if s > 0 else -1)

def score_R(df, sw, atr, env):
    Hs = [s["p"] for s in sw if s["typ"] == "H"][-3:]
    Ls = [s["p"] for s in sw if s["typ"] == "L"][-3:]
    up = dn = 0
    for a in (Hs, Ls):
        for i in range(1, len(a)):
            up += a[i] > a[i - 1]; dn += a[i] < a[i - 1]
    seq = max(up, dn) / 4 * 100
    seq_dir = 1 if up >= 3 else -1 if dn >= 3 else 0
    k, sl = regress_k(df.close.values, atr)
    ks = 100 if k >= 2 else 85 if k >= 1.5 else 70 if k >= 1 else 50 if k >= 0.5 else 30 if k >= 0.25 else 15
    depth = None
    if env in ("上升", "下降") and len(Hs) and len(Ls):
        if env == "上升":
            ih = [s for s in sw if s["typ"] == "H"][-1]; il = [s for s in sw if s["typ"] == "L" and s["i"] < ih["i"]]
            if il:
                L0 = il[-1]["p"]; depth = (ih["p"] - df.low.iloc[ih["i"]:].min()) / max(1e-12, ih["p"] - L0)
        else:
            il = [s for s in sw if s["typ"] == "L"][-1]; ih = [s for s in sw if s["typ"] == "H" and s["i"] < il["i"]]
            if ih:
                H0 = ih[-1]["p"]; depth = (df.high.iloc[il["i"]:].max() - il["p"]) / max(1e-12, H0 - il["p"])
    ds = 50 if depth is None else 100 if depth <= .382 else 80 if depth <= .5 else 60 if depth <= .618 else 30 if depth <= .786 else 0
    R = 0.4 * seq + 0.3 * ks + 0.3 * ds
    clear = seq_dir != 0 and seq_dir == sl
    return R, ("明确上行" if clear and sl > 0 else "明确下行" if clear else "无明确方向")

def C_of(zv):
    return 100 if zv <= .5 else 85 if zv <= 1 else 70 if zv <= 2 else 55 if zv <= 3 else 35 if zv <= 5 else 15

# ───────────────────────── 突破 / 假突破（只认收盘） ─────────────────────────
def breakout_events(TF, Z):
    ev = []
    for tf in ("MN", "W1"):
        df, atr = TF[tf]["df"], TF[tf]["atr"]
        if len(df) < 3: continue
        c, c1 = df.close.iloc[-1], df.close.iloc[-2]
        for z in Z[tf]:
            if z["stars"] < 3.5: continue
            up, dn = c - z["hi"], z["lo"] - c
            kind = None
            if up >= .5 * atr: kind = "确认突破↑"
            elif up >= .3 * atr: kind = "疑似突破↑"
            elif dn >= .5 * atr: kind = "确认跌破↓"
            elif dn >= .3 * atr: kind = "疑似跌破↓"
            elif z["lo"] <= c <= z["hi"] and (c1 - z["hi"] >= .3 * atr or z["lo"] - c1 >= .3 * atr):
                kind = "假突破(收回区内)"
            if kind and len(df) >= 5:   # 只保留近3根内才发生的越界，排除早已远离的旧区
                c4 = df.close.iloc[-4]
                if ("↑" in kind and c4 > z["hi"] + .3 * atr) or ("↓" in kind and c4 < z["lo"] - .3 * atr): kind = None
            if kind: ev.append(dict(zone=z, kind=kind, tf=tf, level=tf))
    return ev

# ───────────────────────── 裸K信号 ─────────────────────────
def detect_pattern(df, i, zone, direction, atr):
    o, h, l, c = (float(df[x].iloc[i]) for x in ("open", "high", "low", "close"))
    po, ph, pl, pc = (float(df[x].iloc[i - 1]) for x in ("open", "high", "low", "close"))
    rng = max(h - l, 1e-12); body = max(abs(c - o), rng * 0.02)
    long = direction == "long"
    wick = (min(o, c) - l) if long else (h - max(o, c))
    near = (l <= zone["hi"] + .5 * atr and l >= zone["lo"] - 1.0 * atr) if long else (h >= zone["lo"] - .5 * atr and h <= zone["hi"] + 1.0 * atr)
    tip = (l <= zone["hi"] + .1 * atr) if long else (h >= zone["lo"] - .1 * atr)
    closepos = ((c - l) / rng >= 2 / 3) if long else ((h - c) / rng >= 2 / 3)
    left = (min(o, c) >= pl and max(o, c) <= ph and rng > (ph - pl))
    pats = []
    if near and wick >= 2 * body and wick / rng >= .5 and closepos:
        q = "标准" if wick / rng >= 2 / 3 else "勉强"
        pats.append(dict(name=f"Pinbar({q})", src="书", left=left, tip=tip, clear=True))
    bull = c > o and pc < po and o <= pc and c >= po
    bear = c < o and pc > po and o >= pc and c <= po
    if near and ((long and bull) or (not long and bear)):
        pats.append(dict(name="吞没", src="书", left=True, tip=tip, clear=True))
    pierce = (l < zone["lo"] and c >= zone["lo"]) if long else (h > zone["hi"] and c <= zone["hi"])
    if near and pierce and wick >= 2 * body:
        pats.append(dict(name="刺破线", src="书(量化阈值=本系统口径)", left=left, tip=tip, clear=True))
    return pats[0] if pats else None

def cond_B(df, i, direction):
    if i < 4: return False
    cl = df.close.values
    if direction == "long":
        return df.low.iloc[i] <= df.low.iloc[max(0, i - 5):i + 1].min() and cl[i - 4] > cl[i - 3] > cl[i - 2] > cl[i - 1]
    return df.high.iloc[i] >= df.high.iloc[max(0, i - 5):i + 1].max() and cl[i - 4] < cl[i - 3] < cl[i - 2] < cl[i - 1]

def next_zone(allz, entry, direction, exclude):
    c = [z for z in allz if z["stars"] >= 3.5 and z is not exclude
         and ((z["lo"] > entry and z["lo"] > exclude["hi"]) if direction == "long" else (z["hi"] < entry and z["hi"] < exclude["lo"]))]
    if not c: return None
    return min(c, key=lambda z: z["lo"]) if direction == "long" else max(c, key=lambda z: z["hi"])

def signal_scan(TF, near_zone, direction, allz, env_dirs):
    """对候选在 W1 / D1 最近3根已完成K线中找信号。返回 dict"""
    best = None
    for tf in ("W1", "D1"):
        df, atr = TF[tf]["df"], TF[tf]["atr"]
        for back in range(0, 3):
            i = len(df) - 1 - back
            if i < 5: continue
            p = detect_pattern(df, i, near_zone, direction, atr)
            if not p: continue
            cand = dict(tf=tf, i=i, back=back, pat=p, df=df, atr=atr)
            if best is None or (tf == "W1" and best["tf"] == "D1"): best = cand
            break
        if best and best["tf"] == "W1": break
    if not best:
        return dict(state="无信号", pattern=None)
    df, atr, i = best["df"], best["atr"], best["i"]
    h, l, c = float(df.high.iloc[i]), float(df.low.iloc[i]), float(df.close.iloc[i])
    long = direction == "long"; rng = h - l
    buf = .1 * atr
    stop = l - buf if long else h + buf
    meths = []
    def add_m(name, entry, stp, note=""):
        tgt = next_zone(allz, entry, direction, near_zone)
        if tgt is None:
            meths.append(dict(name=name, entry=entry, stop=stp, target=None, rr=None, note=note + "无目标位")); return
        tp = tgt["lo"] if long else tgt["hi"]
        risk = abs(entry - stp)
        rr = abs(tp - entry) / risk if risk > 0 else None
        meths.append(dict(name=name, entry=entry, stop=stp, target=tp, rr=rr, note=note, tz=tgt))
    add_m("①收线入场", c, stop)
    add_m("②突破入场(止损a:反向破信号极值)", (h + buf) if long else (l - buf), stop)
    if rng >= .3 * atr:
        for nm, fr in (("③回撤A(33.3–38.2%区中值)", .3575), ("④回撤B(50%)", .5), ("⑤回撤C(61.8–66.7%区中值)", .6425)):
            add_m(nm, (h - fr * rng) if long else (l + fr * rng), stop)
    else:
        for nm in ("③回撤A", "④回撤B", "⑤回撤C"): meths.append(dict(name=nm, entry=None, stop=None, target=None, rr=None, note="该方式无法确认(信号幅度过小)"))
    rrs = [m["rr"] for m in meths if m["rr"] is not None]
    bestm = max([m for m in meths if m["rr"] is not None], key=lambda m: m["rr"], default=None)
    p = best["pat"]
    # 条件 A/B
    A = True
    B = cond_B(df, i, direction)
    # 六项
    items = {}
    items["a"] = "通过" if (p["left"] and p["tip"] and p["clear"]) else "半通过"
    after = len(df) - 1 - i
    brk = None
    zl, zh = near_zone["lo"], near_zone["hi"]
    window = range(max(0, i - 2), i + 1)
    if long: brk = any(df.close.iloc[j] <= zl - .3 * atr for j in window)
    else: brk = any(df.close.iloc[j] >= zh + .3 * atr for j in window)
    pierced = (df.low.iloc[i] < zl) if long else (df.high.iloc[i] > zh)
    items["b"] = "通过" if (brk and ((c >= zl) if long else (c <= zh))) else "半通过" if pierced else "不通过"
    items["c"] = "半通过" if best["tf"] == "D1" else "通过"
    ed = env_dirs
    want = "上升" if long else "下降"
    items["d"] = "通过" if (ed["MN"] == want and ed["W1"] == want) or (ed["W1"] == want and ed["MN"] in ("震荡", "无法确认")) \
        else "不通过" if ed["W1"] not in (want, "震荡", "无法确认") or ed["MN"] not in (want, "震荡", "无法确认") else "半通过"
    conf = 0
    for j in range(i + 1, len(df)):
        if (df.close.iloc[j] > c) if long else (df.close.iloc[j] < c): conf += 1
    items["e"] = "通过" if conf >= 2 else "半通过" if conf == 1 else "不通过"
    bestrr = bestm["rr"] if bestm else None
    items["f"] = "通过" if (bestrr or 0) >= 2 else "半通过" if (bestrr or 0) >= 1.5 else "不通过"
    npass = sum(v == "通过" for v in items.values())
    adverse = items["d"] == "不通过"
    # 失效
    invalid = (df.close.iloc[-1] < l) if long else (df.close.iloc[-1] > h)
    if invalid and after >= 1: state = "已失效"
    elif A and B and npass >= 3 and items["e"] == "通过" and (bestrr or 0) >= 2 and not adverse and best["tf"] != "D1": state = "成立"
    elif A and B and npass >= 3 and items["e"] == "通过" and (bestrr or 0) >= 2 and not adverse: state = "成立"
    else: state = "待确认"
    if adverse and state == "成立": state = "待确认"
    # PA质量分
    pos = 100 if near_zone["stars"] >= 4 else 50
    kq = 100 if (p["left"] and p["tip"] and p["clear"]) else 50
    cf = 100 if conf >= 2 else 50 if conf == 1 else 0
    en = 100 if items["d"] == "通过" else 50 if items["d"] == "半通过" else 0
    sp = 100 if (bestrr or 0) >= 2 else 50 if (bestrr or 0) >= 1.5 else 0
    pa = .25 * pos + .2 * kq + .2 * cf + .15 * en + .2 * sp
    sdir = "顺向" if items["d"] == "通过" else "逆向" if items["d"] == "不通过" else "方向不明确"
    return dict(state=state, pattern=p["name"], src=p["src"], tf=best["tf"], date=str(df.index[i].date()), bar=dict(o=float(df.open.iloc[i]), h=h, l=l, c=c),
                A=A, B=B, items=items, npass=npass, methods=meths, best=bestm, pa=pa, pa_parts=dict(pos=pos, kq=kq, cf=cf, en=en, sp=sp),
                direction=sdir, trade_dir=direction, conf=conf)

# ───────────────────────── 单品种分析 ─────────────────────────
MINS = {"MN": 24, "W1": 52, "D1": 60}

def analyze(item, daily, now, grade, premium=None, avg_amt=None, wm=None):
    r = dict(code=item["code"], name=item["name"], market=item["market"], grade=grade, item=item)
    last_d = daily.index[-1]
    r["base_date"] = str(last_d.date())
    if wm is not None:   # 原生周/月线（已剔除未完成K线）
        w, m = wm; wf = mf = None
    else:
        w, wf, m, mf = split_completed(daily, last_d)
    TF = {"MN": dict(df=m), "W1": dict(df=w), "D1": dict(df=daily)}
    for k, v in TF.items():
        if len(v["df"]) < MINS[k]:
            r["excl"] = f"样本不足({k}仅{len(v['df'])}根)"; return r
        v["atr"], v["atr_short"] = atr_last(v["df"])
    r["forming"] = dict(MN=None if mf is None else float(mf.close), W1=None if wf is None else float(wf.close))
    price = float(daily.close.iloc[-1]); r["price"] = price
    r["bar_basis"] = dict(MN=str(m.index[-1].strftime("%Y-%m")), W1=str(w.index[-1].date()), D1=str(last_d.date()))
    sw = {"MN": swings(m, 1), "W1": swings(w, 2), "D1": swings(daily, 2)}
    Z = {"MN": build_zones(m, "MN", TF["MN"]["atr"], sw["MN"], 1, 60),
         "W1": build_zones(w, "W1", TF["W1"]["atr"], sw["W1"], 2, 156),
         "D1": build_zones(daily, "D1", TF["D1"]["atr"], sw["D1"], 2, 120)}
    assign_stars(Z)
    allz = Z["MN"] + Z["W1"] + Z["D1"]
    r["zones"] = Z; r["allz"] = allz; r["TF"] = TF
    env = {k: env_of(sw[k]) for k in sw}
    main = env["W1"] if env["W1"] != "无法确认" else env["MN"]
    r["env"] = dict(env, main=main)
    r["mw_rel"] = "一致" if env["MN"] == env["W1"] else ("分歧" if {env["MN"], env["W1"]} == {"上升", "下降"} else "部分一致/无法确认")
    # 距离
    for z in allz:
        z["dist"] = dist(z, price)
        z["z"] = z["dist"]["d"] / z["atr"]
        z["pct"] = z["dist"]["d"] / price * 100
    # 各周期分
    S, Tt, Rr, Rdir = {}, {}, {}, {}
    for k, mn in (("MN", 3.5), ("W1", 3.5), ("D1", 3.0)):
        cand = [z for z in Z[k] if z["stars"] >= mn]
        R, rd = score_R(TF[k]["df"], sw[k], TF[k]["atr"], env[k]); Rr[k] = R; Rdir[k] = rd
        if not cand: S[k] = 0.0; Tt[k] = None; continue
        nz = min(cand, key=lambda z: z["z"])
        T = score_T(nz, len(TF[k]["df"])); Tt[k] = T
        S[k] = .4 * C_of(nz["z"]) + .3 * T + .3 * R
    bonus = 0
    nearz = [z for z in allz if z["stars"] >= 3.5 and z["pct"] <= 5]
    if any(z["res"] == 3 for z in nearz): bonus = 8
    elif any(z["res"] >= 2 for z in nearz): bonus = 5
    attn = min(100, .4 * S["MN"] + .35 * S["W1"] + .25 * S["D1"] + bonus)
    diverg = {env["MN"], env["W1"]} == {"上升", "下降"}
    if diverg: attn = min(attn, 64)
    r.update(S=S, T=Tt, R=Rr, Rdir=Rdir, bonus=bonus, attn=attn, diverg=diverg)
    r["level"] = "即时关注" if attn >= 80 else "二级提醒" if attn >= 65 else "观察提示" if attn >= 50 else "不入榜"
    # 异常
    an = []
    d = daily.iloc[-1]; a1 = TF["D1"]["atr"]
    if d.high - d.low > 3 * a1: an.append("单日振幅>3ATR")
    if len(daily) > 1 and abs(d.open - daily.close.iloc[-2]) > 2 * a1: an.append("跳空>2ATR")
    cc = np.sign(np.diff(daily.close.values[-6:]))
    if len(cc) == 5 and abs(cc.sum()) == 5: an.append("连续5根同向")
    r["anom"] = an
    r["events"] = breakout_events(TF, Z)
    # 门槛 & 参考RR
    r["premium"] = premium; r["avg_amt"] = avg_amt
    q = [z for z in allz if z["stars"] >= 3.5]
    if not q: r["excl"] = "关键位弱(无★★★☆及以上关键区)"; return r
    nz = min(q, key=lambda z: z["pct"])
    r["near"] = nz
    if nz["pct"] > 5: r["excl"] = "关键位距离超限(最近★★★☆区距离>5%)"; return r
    direction = "long" if nz["dist"]["role"] == "支撑" else "short"
    r["direction"] = direction
    a_w = TF["W1"]["atr"]
    entry = nz["dist"]["edge"] if not nz["dist"]["inside"] else price
    stop = entry - a_w if direction == "long" else entry + a_w
    tz = next_zone(allz, entry, direction, nz)
    ref = dict(entry=entry, stop=stop, target=None, rr=None)
    if tz is not None:
        ref["target"] = tz["lo"] if direction == "long" else tz["hi"]; ref["tz"] = tz
        ref["rr"] = abs(ref["target"] - entry) / a_w
    r["ref"] = ref
    # 第二阶段
    r["sig"] = None
    if ref["rr"] is not None and ref["rr"] >= 1.5 and grade in ("A", "B"):
        r["sig"] = signal_scan(TF, nz, direction, allz, env)
    elif grade in ("A", "B"):
        r["sig"] = signal_scan(TF, nz, direction, allz, env)  # 仍扫描，RR由信号方式决定
    sig = r["sig"]
    rr_used, rr_tag = None, ""
    if sig and sig["state"] != "无信号" and sig.get("best"):
        rr_used = sig["best"]["rr"]; rr_tag = "信号"
    elif ref["rr"] is not None:
        rr_used = ref["rr"]; rr_tag = "参考（无信号）"
    r["rr_used"], r["rr_tag"] = rr_used, rr_tag
    if rr_used is None or rr_used < 1.5:
        r["excl"] = "盈亏比不足" if rr_used is not None else "盈亏比不足(无可复算目标位)"; return r
    sstate = sig["state"] if sig else "无信号"
    sscore = {"无信号": 0, "待确认": 50, "成立": 100, "已失效": 0}[sstate]
    r["action"] = .45 * attn + .30 * sscore + .25 * min(rr_used, 3) / 3 * 100
    # ETF 规则
    if item["market"] == "A股ETF":
        if premium is not None:
            p0 = premium[0]
            if p0 >= .15: r["excl"] = "溢价过高(≥15%禁入)"; return r
            if p0 >= .10: r["excl"] = "溢价过高(≥10%可信度降级，不进榜)"; return r
        elif item.get("cat") == "跨境":
            r["excl"] = "数据缺口(跨境ETF溢价无法确认)"; return r
    r["ok"] = True
    return r

# ───────────────────────── 排序 / 榜单 ─────────────────────────
def key_rank(r):
    s = r["sig"]["pa"] if r.get("sig") and r["sig"].get("pa") is not None else 0
    return (round(r["action"]), r["near"]["stars"], r["near"]["res"], 1 if r["grade"] == "A" else 0, round(s))

def build_board(results, famcaps):
    ok = [r for r in results if r.get("ok")]
    rest = []
    ranked = []
    exc = []
    for r in ok:
        if r["attn"] < 50:
            if r.get("sig") and r["sig"]["state"] == "成立" and not any(x.get("lowhigh") for x in ranked):
                r["lowhigh"] = True; ranked.append(r)
            else:
                exc.append((r, "评分<50"))
        else:
            ranked.append(r)
    ranked.sort(key=key_rank, reverse=True)
    out, cnt = [], {}
    for r in ranked:
        fam = r["item"].get("fam")
        if fam and cnt.get(fam, 0) >= famcaps.get(fam, 99):
            exc.append((r, "同族去重")); continue
        if len(out) >= 10:
            exc.append((r, "名额已满(未进前10)")); continue
        cnt[fam] = cnt.get(fam, 0) + 1
        out.append(r)
    rk, prev, last = 0, None, None
    for n, r in enumerate(out, 1):
        k = key_rank(r)
        if k != prev: rk = n
        r["rank"] = rk; prev = k
    return out, exc

# ───────────────────────── 格式化 ─────────────────────────
def fmt(r, v):
    if v is None: return "无法确认"
    it = r["item"]
    if it["market"] in ("外汇", "外汇交叉"): return f"{v:.4f}"
    if it["market"] == "A股ETF": return f"{v:.3f}"
    return f"{v:,.2f}"
def stars(s):
    return {5: "★★★★★", 4: "★★★★", 3.5: "★★★☆", 3: "★★★", 2: "★★", 1: "★"}.get(s, f"{s}")
def esc(x): return _html.escape(str(x))
def table(heads, rows, cls=""):
    h = "".join(f"<th>{esc(x)}</th>" for x in heads)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<div class="sc"><table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'

def zline(r, z):
    return f"{fmt(r, z['lo'])}–{fmt(r, z['hi'])}（{z['tf']} {stars(z['stars'])}）"

def scenario(r):
    """16.5 三行情景；目标一律取自已评级(★★★☆+)关键区表"""
    p = r["price"]; Q = [z for z in r["allz"] if z["stars"] >= 3.5 and z["pct"] <= 5 or z["stars"] >= 3.5]
    nz = r["near"]; d = r["direction"]
    ups = sorted([z for z in Q if z["lo"] > p or (z is nz and z["dist"]["inside"])], key=lambda z: z["hi"])
    ups = [z for z in ups if z["hi"] > p]
    dns = sorted([z for z in Q if z["hi"] < p or (z is nz and z["dist"]["inside"])], key=lambda z: -z["lo"])
    dns = [z for z in dns if z["lo"] < p]
    def within(z): return abs(z["dist"]["edge"] - p) / p * 100 <= 5 if not z["dist"]["inside"] else True
    ups = [z for z in ups if within(z)] or []
    dns = [z for z in dns if within(z)] or []
    atr_n = nz["atr"]
    if d == "long":
        fail = f"收盘跌破 {fmt(r, nz['lo'])}（幅度 ≥0.5 ATR[{nz['tf']}]={fmt(r, .5 * atr_n)}），连续3根未收回 → 本次判断作废"
    else:
        fail = f"收盘站上 {fmt(r, nz['hi'])}（幅度 ≥0.5 ATR[{nz['tf']}]={fmt(r, .5 * atr_n)}），连续3根未收回 → 本次判断作废"
    def chain(lst, up):
        out_, prev_ = [], None
        for x in lst:   # 后续观察区必须在前一区之外，不得与之重叠
            if prev_ is None or ((x["lo"] > prev_["hi"]) if up else (x["hi"] < prev_["lo"])):
                out_.append(x); prev_ = x
        lst = out_
        if not lst: return "该方向无已评级关键区，仅记录位置与距离，不设观察位"
        x = lst[0]
        edge = x["hi"] if up else x["lo"]
        s = f"若收盘{'突破' if up else '跌破'} {fmt(r, edge)}{'↑' if up else '↓'}（确认级别：{x['tf']}收盘）"
        if len(lst) > 1:
            y = lst[1]
            s += f" → 下一观察 {zline(r, y)}"
            if len(lst) > 2:
                zz = lst[2]; s += f"；若亦被同级别收盘{'突破' if up else '跌破'} → 再观察 {zline(r, zz)}"
        else:
            s += " → 其外侧±5%内无更高评级关键区，延伸到此为止"
        return s
    return fail, chain(ups, True), chain(dns, False)

def compact_scn(r):
    fail, up, dn = scenario(r)
    def y(lst_txt):
        return lst_txt
    p = r["price"]
    ups = [z for z in r["allz"] if z["stars"] >= 3.5 and z["lo"] > p and (z["lo"] - p) / p <= .05]
    dns = [z for z in r["allz"] if z["stars"] >= 3.5 and z["hi"] < p and (p - z["hi"]) / p <= .05]
    u = f"向上→{fmt(r, min(ups, key=lambda z: z['lo'])['lo'])}↑（{min(ups, key=lambda z: z['lo'])['tf']}）" if ups else "向上→无已评级区"
    d = f"向下→{fmt(r, max(dns, key=lambda z: z['hi'])['hi'])}↓（{max(dns, key=lambda z: z['hi'])['tf']}）" if dns else "向下→无已评级区"
    if not ups and not dns: return "上下真空"
    return f"{u} / {d}"

def entry_text(r):
    s = r.get("sig")
    if s and s["state"] != "无信号" and s.get("methods"):
        ms = [m for m in s["methods"] if m["entry"] is not None][:2]
        return " ｜ ".join(f"{m['name'].split('(')[0]} {fmt(r, m['entry'])}" for m in ms) + "（②止损a）"
    return f"参考（无信号）：{fmt(r, r['ref']['entry'])}"

def pick_levels(r):
    s = r.get("sig")
    if s and s["state"] != "无信号" and s.get("best"):
        b = s["best"]; return b["stop"], b["target"], b["rr"]
    return r["ref"]["stop"], r["ref"]["target"], r["ref"]["rr"]

def sig_status(r):
    s = r.get("sig")
    return s["state"] if s else "无信号"

def top_row(r):
    nz = r["near"]; dd = nz["dist"]
    sgn = "+" if r["price"] >= nz["dist"]["edge"] else "−"
    near = f"{zline(r, nz)}；d {fmt(r, dd['d'])}（{dd['d'] / r['price'] * 100:.2f}%，{nz['z']:.2f} ATR[{nz['tf']}]，{dd['role']}）"
    stp, tgt, rr = pick_levels(r)
    st = sig_status(r)
    ent = entry_text(r) if st != "无信号" else f"无信号，参考入场与 RR 仅供结构评估：{fmt(r, r['ref']['entry'])}"
    sdir = r["sig"]["direction"] if r.get("sig") and st != "无信号" else "—"
    return [r["rank"], (esc(r['name']) + ("" if r['name'] == r['code'] else f"<br><small>{esc(r['code'])}</small>")), esc(r["market"]), f"{r['base_date']}收盘<br><small>{esc(r['kou'])}</small>",
            fmt(r, r["price"]), near, st, sdir, ent, fmt(r, stp), fmt(r, tgt), f"{rr:.2f}:1" + ("" if st != "无信号" else "（参考）"),
            f"{round(r['attn'])}", r["level"] + ("（低分高操作性）" if r.get("lowhigh") else "")]

TOP_HEADS = ["排名","品种","市场","基准日与口径","现价","最近关键位及距离","信号状态","方向","入场方式与价位","止损","目标","盈亏比","关注评分","等级"]

def deep(r):
    nz = r["near"]; dd = nz["dist"]; s = r.get("sig"); st = sig_status(r)
    L = []
    L.append(f"<b>1 关键位</b>：{zline(r, nz)}；依据：{'、'.join(sorted(nz['methods']))}；测试 {nz['tests']} 次；最近测试 {nz['last_date'].date()}；"
             f"d={fmt(r, dd['d'])}（{nz['pct']:.2f}%）；z={nz['z']:.2f}（{nz['tf']} ATR={fmt(r, nz['atr'])}）。")
    if s and st != "无信号":
        L.append(f"<b>2 两个基本条件</b>：A {'满足' if s['A'] else '不满足'}（{stars(nz['stars'])}，z={nz['z']:.2f}）；B {'满足' if s['B'] else '不满足'}（信号K线{'为' if s['B'] else '非'}该段极值，前置3根单向推进{'成立' if s['B'] else '不成立'}）。")
        it = s["items"]
        L.append("<b>3 六个细节项</b>：" + "；".join(f"{k} {v}" for k, v in it.items()) + f"；完整通过 {s['npass']} 项（需≥3，半通过不计）。")
        pp = s["pa_parts"]
        L.append(f"<b>4 信号状态</b>：{st}；形态 {s['pattern']}【{s['src']}】，信号K线 {s['tf']} {s['date']}；PA质量分 {round(s['pa'])}"
                 f"（位置{pp['pos']}×25%+K线{pp['kq']}×20%+确认{pp['cf']}×20%+环境{pp['en']}×15%+空间{pp['sp']}×20%）；方向 {s['direction']}。PA质量分不代表胜率。")
        L.append("<b>5 入场与止损</b>：" + "；".join(f"{m['name']} 入场 {fmt(r, m['entry'])} 止损 {fmt(r, m['stop'])}" if m["entry"] is not None else f"{m['name']} {m['note']}" for m in s["methods"]))
        rrl = "；".join(f"{m['name'].split('(')[0]} RR {m['rr']:.2f}" if m["rr"] is not None else f"{m['name'].split('(')[0]} {m['note'] or '无法计算'}" for m in s["methods"])
        b = s.get("best")
        tag = ("可操作（条件式）" if (b and b["rr"] >= 2 and st == "成立") else "边缘观察，不标可操作" if b and b["rr"] >= 1.5 else "空间不足，不做")
        L.append(f"<b>6 盈亏比</b>：{rrl}；最干净方案：{b['name'].split('(')[0] if b else '无'}；结论：{tag}。")
    else:
        L.append(f"<b>2 两个基本条件</b>：A 满足（{stars(nz['stars'])}，z={nz['z']:.2f}）；B 不适用（无信号K线）。")
        L.append("<b>3 六个细节项</b>：无信号，不逐项判定。")
        L.append(f"<b>4 信号状态</b>：无信号，等待；PA质量分不适用。")
        L.append(f"<b>5 入场与止损</b>：无信号，参考入场与 RR 仅供结构评估：参考入场 {fmt(r, r['ref']['entry'])}，参考止损 {fmt(r, r['ref']['stop'])}（1 ATR[W1]）。")
        L.append(f"<b>6 盈亏比</b>：参考（无信号）{r['ref']['rr']:.2f}:1，目标 {fmt(r, r['ref']['target'])}；不得写成可执行方案。")
    f, u, d = scenario(r)
    L.append(f"<b>7 失效条件与双向情景</b>：<br>失效：{f}<br>向上：{u}<br>向下：{d}")
    return "<br>".join(L)

def compact7(r):
    nz = r["near"]; s = r.get("sig"); st = sig_status(r)
    stp, tgt, rr = pick_levels(r)
    inv = scenario(r)[0].split(" → ")[0]
    ent = entry_text(r) if st != "无信号" else f"参考入场 {fmt(r, r['ref']['entry'])}"
    return (f"<li><b>{r['rank']}. {esc(r['name'])}</b>｜关键区 {zline(r, nz)}｜A✓B{'✓' if (s and s.get('B')) else '—'}｜{st}｜"
            f"{(s['direction'] if s and st != '无信号' else '—')}｜{ent}｜止损 {fmt(r, stp)}｜目标 {fmt(r, tgt)}｜RR {rr:.2f}｜失效：{inv}｜{compact_scn(r)}</li>")

def svg_chart(r):
    p = r["price"]; lo, hi = p * .92, p * 1.08
    Zs = [z for z in r["allz"] if z["stars"] >= 3.5 and z["hi"] >= lo and z["lo"] <= hi]
    W, H = 420, 120
    def y(v): return H - 10 - (v - lo) / (hi - lo) * (H - 20)
    s = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img">']
    for z in Zs:
        y1, y2 = y(min(z["hi"], hi)), y(max(z["lo"], lo))
        col = "#c0392b" if z["lo"] > p else "#2e8b57" if z["hi"] < p else "#b8860b"
        s.append(f'<rect x="60" y="{y1:.1f}" width="340" height="{max(2, y2 - y1):.1f}" fill="{col}" opacity=".25"/>')
        s.append(f'<text x="64" y="{y1 + 10:.1f}" font-size="10">{z["tf"]} {stars(z["stars"])}{" 共振" if z["res"] else ""}</text>')
    s.append(f'<line x1="50" x2="410" y1="{y(p):.1f}" y2="{y(p):.1f}" stroke="currentColor" stroke-dasharray="4 2"/>')
    s.append(f'<text x="4" y="{y(p) - 3:.1f}" font-size="10">{fmt(r, p)}</text></svg>')
    return "".join(s)

# ───────────────────────── 历史 ─────────────────────────
def load_history(today):
    fs = sorted(glob.glob(os.path.join(ARCHIVE, "radar_state_*.json")))
    out = []
    for f in fs:
        try:
            j = json.load(open(f, encoding="utf-8"))
            if j.get("report_date") != today: out.append(j)
        except Exception: pass
    return out[-3:]

def compare_history(cur_syms, hist):
    if not hist: return None, []
    prev = {s["code"]: s for s in hist[-1]["symbols"]}
    rows = []
    for s in cur_syms:
        p = prev.get(s["code"])
        if not p: continue
        ch = []
        kz, pz = s["key_zone"], p["key_zone"]
        if kz and pz and (abs(kz["low"] - pz["low"]) > 1e-9 or abs(kz["high"] - pz["high"]) > 1e-9 or kz["stars"] != pz["stars"]):
            ch.append(f"关键区 {pz['low']:.4g}–{pz['high']:.4g}({pz['stars']}★) → {kz['low']:.4g}–{kz['high']:.4g}({kz['stars']}★)")
        if p.get("z") is not None and s.get("z") is not None:
            if p["z"] > 1 >= s["z"]: ch.append(f"新进入关键区附近（z {p['z']:.2f}→{s['z']:.2f}）")
            elif abs(p["z"] - s["z"]) >= .5: ch.append(f"z {p['z']:.2f}→{s['z']:.2f}")
        a, b = p["signal"]["state"], s["signal"]["state"]
        if a != b: ch.append(f"信号状态 {a}→{b}")
        for fl in s.get("flags", []):
            if fl not in p.get("flags", []): ch.append(f"新增标记：{fl}")
        if ch: rows.append((s["code"], "；".join(ch)))
    return hist[-1]["report_date"], rows

def consolidation_flags(code, cur, hist):
    """连续3期(含本期)同一区域 z<=1，且无确认突破 -> 长期盘整"""
    if len(hist) < 2: return False
    seq = []
    for h in hist[-2:]:
        s = next((x for x in h["symbols"] if x["code"] == code), None)
        if not s or not s.get("key_zone") or s.get("z") is None: return False
        seq.append(s)
    kz = cur["key_zone"]
    if not kz: return False
    for s in seq:
        k2 = s["key_zone"]
        if abs(k2["low"] - kz["low"]) > 1e-6 * max(1, abs(kz["low"])) or abs(k2["high"] - kz["high"]) > 1e-6 * max(1, abs(kz["high"])): return False
        if s["z"] > 1: return False
        if "确认突破" in " ".join(s.get("flags", [])) or "确认跌破" in " ".join(s.get("flags", [])): return False
    return cur["z"] <= 1


def fx_triangle(results):
    """外汇三角一致性：由 A/USD、USD/B 推算交叉盘隐含价，与交叉盘自身收盘比较。
    某币种相关交叉盘多数偏差>0.3% -> 判定该币种的直盘数据可疑"""
    px = {r["code"]: r["price"] for r in results if r.get("price") and r["item"]["market"] in ("外汇", "外汇交叉")}
    def v(c):
        if c == "USD": return 1.0
        if f"{c}/USD" in px: return px[f"{c}/USD"]
        if f"USD/{c}" in px: return 1 / px[f"USD/{c}"]
        return None
    rows = []
    for code, p in px.items():
        a, b = code.split("/")
        if "USD" in (a, b): continue
        va, vb = v(a), v(b)
        if va is None or vb is None: continue
        imp = va / vb
        rows.append((code, p, imp, (p / imp - 1) * 100))
    legs = {}
    for code, p, imp, dev in rows:
        for c in code.split("/"): legs.setdefault(c, []).append(abs(dev) > 0.3)
    flagged = [c for c, l in legs.items() if len(l) >= 3 and sum(l) >= 0.6 * len(l)]
    return rows, flagged

# ───────────────────────── 主流程 ─────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--now", default=None, help="YYYY-MM-DD HH:MM (Adelaide)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    global ARCHIVE
    now = dt.datetime.now(ADL) if not a.now else dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M").replace(tzinfo=ADL)
    if a.demo: ARCHIVE = a.out or os.path.join(os.getcwd(), "demo_out")
    elif a.out: ARCHIVE = a.out
    os.makedirs(ARCHIVE, exist_ok=True)
    today = now.date().isoformat()
    print(f"[radar] {VERSION} 运行时刻 {now:%Y-%m-%d %H:%M} Adelaide  demo={a.demo}  输出目录 {ARCHIVE}")
    results, status, gaps = [], [], []
    seed = 0
    # —— 全球池
    health = []
    for it in G:
        seed += 1
        grade, kou, mode, err = "B", "", "fresh", None
        note = it.get("note", "")
        lbl = "DEMO"
        if a.demo:
            end = pd.Timestamp(now.date()) - pd.Timedelta(days=1)
            base = {"外汇": 1.1, "外汇交叉": 1.3}.get(it["market"], 100.0)
            df = synth(seed, end=end, base=base); kou = "DEMO模拟"
            if it["code"] in ("LME-CU", "US2Y"): df, err = None, "demo: 无源"
        else:
            fresh, lbl, err = fetch_fresh(it)
            cached = cache_load(it["code"])
            df, mode, err2 = combine(cached, fresh)
            if df is not None and mode == "fresh": cache_save(it["code"], df)
            if lbl.startswith("Binance"): grade = "A"
            if it["src"] == "fred": grade = "C"
            kou = f"{lbl or '缓存'}日线重采样" + ("(非纽约17:00口径)" if it["market"].startswith("外汇") and lbl == "Yahoo" else "") \
                  + (f"；{note}" if note else "") + ("；本期取数失败，沿用缓存" if mode == "cache" else "")
            err = (err or "") if mode == "fresh" and df is not None else (err or err2 or "")
        status.append((it["code"], "失败" if df is None else ("缓存" if mode == "cache" else "成功"), err or ""))
        if df is not None and mode == "cache":
            gaps.append((it["code"], "日线", f"本期取数失败，沿用缓存至 {df.index[-1].date()}", "缓存历史", "轻微", "否"))
        if df is None:
            gaps.append((it["code"], "MN/W1/D1", err or "无数据", "无", "是", "是"))
            results.append(dict(code=it["code"], name=it["name"], market=it["market"], item=it, grade="D", excl="数据缺口：" + (err or "无数据")))
            continue
        if grade == "C" or "open" not in df.columns:
            gaps.append((it["code"], "MN/W1/D1", "仅收盘价，无法计算ATR", "FRED收盘(仅披露)", "是", "是"))
            results.append(dict(code=it["code"], name=it["name"], market=it["market"], item=it, grade="C", excl="可信度不足（仅收盘价，无法计算 ATR）"))
            continue
        df = trim_completed(df, "fut" if it["market"] in ("商品", "指数", "利率") else "fx", now)
        if len(df) == 0 or df.index[-1] < pd.Timestamp(now.date()) - pd.Timedelta(days=6):
            gaps.append((it["code"], "日线", "数据过期(最后K线 %s)" % (df.index[-1].date() if len(df) else "无"), "无", "是", "是"))
            results.append(dict(code=it["code"], name=it["name"], market=it["market"], item=it, grade="D", excl="数据过期，不予使用")); continue
        health.append((it["code"], mode, lbl or "缓存", str(df.index[-1].date())))
        try:
            r = analyze(it, df, now, grade)
        except Exception as ex:
            r = dict(code=it["code"], name=it["name"], market=it["market"], item=it, grade=grade, excl="计算异常：" + str(ex)[:60], base_date=str(df.index[-1].date()))
        r["kou"] = kou
        results.append(r)
        if not a.demo: time.sleep(.2)
    # —— A股池
    for code, name, cat, sec in ETF:
        item = dict(code=code, name=name, market="A股ETF", cat=cat, sector=sec, fam=None, kind="cn")
        df, err, prem, esrc = None, None, None, "DEMO"
        if a.demo:
            df = synth(int(code), end=pd.Timestamp(now.date()) - pd.Timedelta(days=1), base=2.0, vol=.014)
            df["amount"] = 8e7; prem = (0.01, today) if cat != "跨境" else (0.12 if code == "513100" else 0.02, today)
        else:
            try: fresh, err, esrc = load_etf(code, now)
            except Exception as e: fresh, err, esrc = None, "取数异常:" + str(e)[:60], None
            cached = cache_load(code)
            df, mode, err2 = combine(cached, fresh)
            if df is not None and mode == "fresh": cache_save(code, df)
            if mode == "cache":
                esrc = "缓存(本期取数失败)"; gaps.append((code, "日线", "本期取数失败，沿用缓存", "缓存历史", "轻微", "否"))
            err = err or err2
            if df is not None:
                df = trim_completed(df, "cn", now)
                if len(df) == 0 or df.index[-1] < pd.Timestamp(now.date()) - pd.Timedelta(days=6):
                    df, err = None, "数据过期，不予使用"
            if df is not None:
                health.append((code, mode or "fresh", esrc or "", str(df.index[-1].date())))
                prem = etf_premium(code, df)
            time.sleep(.5)
        status.append((code, "失败" if df is None else "成功", err or ""))
        if df is None:
            gaps.append((code, "MN/W1/D1", err or "无数据", "无", "是", "是"))
            results.append(dict(code=code, name=name, market="A股ETF", item=item, grade="D", excl="数据缺口：" + (err or "无数据"))); continue
        avg = float(df["amount"].tail(20).mean()) if "amount" in df else None
        try:
            r = analyze(item, df, now, "B", premium=prem, avg_amt=avg)
        except Exception as ex:
            r = dict(code=code, name=name, market="A股ETF", item=item, grade="B", excl="计算异常：" + str(ex)[:60], base_date=str(df.index[-1].date()))
        r["kou"] = (f"{esrc}场内日线重采样" if not a.demo else "DEMO模拟")
        results.append(r)
        if prem is None: gaps.append((code, "溢价", "净值/溢价无法确认", "无", "跨境类将被排除" if cat == "跨境" else "否", "否"))
    GL = [r for r in results if r["item"]["market"] != "A股ETF"]
    tri_rows, tri_flag = ([], []) if a.demo else fx_triangle(GL)
    for r in GL:
        if tri_flag and r["item"]["market"] == "外汇" and any(c in r["code"].split("/") for c in tri_flag):
            r["ok"] = False; r["excl"] = "数据不一致(三角校验：%s 相关交叉盘隐含价偏差>0.3%%)" % "/".join(tri_flag)
    AL = [r for r in results if r["item"]["market"] == "A股ETF"]
    gtop, gexc = build_board(GL, {"USD": 3, "JPY": 2})
    atop, aexc = build_board(AL, {})
    # 未入选说明
    excl_lines = []
    for pool, top, exc in (("全球", gtop, gexc), ("A股", atop, aexc)):
        ids = {id(x) for x in top}
        done = set()
        for r, why in exc:
            excl_lines.append((pool, r["name"], why)); done.add(id(r))
        for r in (GL if pool == "全球" else AL):
            if id(r) not in ids and id(r) not in done and not r.get("ok"):
                excl_lines.append((pool, r["name"], r.get("excl", "未知")))
    # —— 状态快照
    syms = []
    for r in results:
        if r.get("zones") is None:
            syms.append(dict(code=r["code"], grade=r.get("grade", "D"), key_zone=None, price=r.get("price", 0), d=0, pct=0, z=None, atr_period="-",
                             env={}, signal={"state": "无信号", "pattern": None, "source": None, "direction": None, "rr": 0},
                             score={"S_MN": 0, "S_W1": 0, "S_D1": 0, "bonus": 0, "total": 0, "pa": 0, "action": 0, "rank": 0}, flags=["无法确认"])); continue
        nz = r.get("near")
        s = r.get("sig")
        fl = []
        for e in r["events"]: fl.append(e["kind"])
        if r.get("premium") and r["premium"][0] > .05: fl.append("溢价偏高")
        if r.get("avg_amt") is not None and r["avg_amt"] < 5e7: fl.append("流动性偏弱")
        sy = dict(code=r["code"], grade=r["grade"],
                  key_zone=None if not nz else dict(low=nz["lo"], high=nz["hi"], stars=nz["stars"], tests=nz["tests"], last_test=str(nz["last_date"].date()), polarity="无"),
                  price=r["price"], d=0 if not nz else nz["dist"]["d"], pct=0 if not nz else nz["pct"], z=None if not nz else nz["z"], atr_period="-" if not nz else nz["tf"],
                  env=r["env"], signal=dict(state=sig_status(r), pattern=s.get("pattern") if s else None, source=s.get("src") if s else None,
                                            direction=s.get("direction") if s else None, rr=(r.get("rr_used") or 0)),
                  score=dict(S_MN=r["S"]["MN"], S_W1=r["S"]["W1"], S_D1=r["S"]["D1"], bonus=r["bonus"], total=r["attn"],
                             pa=(s["pa"] if s and s.get("pa") is not None else 0), action=r.get("action", 0), rank=r.get("rank", 0)), flags=fl)
        syms.append(sy)
    hist = load_history(today)
    for sy in syms:
        if consolidation_flags(sy["code"], sy, hist): sy["flags"].append("长期盘整")
    prev_date, hrows = compare_history(syms, hist)
    # —— 报警
    alerts = []
    prev_alerts = set()
    for h in hist:
        if (now.date() - dt.date.fromisoformat(h["report_date"])).days <= 7:
            for al in h.get("alerts", []): prev_alerts.add((al["code"], al["level"]))
    for r in results:
        if not r.get("zones") or not r.get("near"): continue
        nz = r["near"]; lv = None; why = ""
        if r["attn"] >= 80: lv, why = "即时", f"关注评分 {round(r['attn'])}"
        elif any(e["kind"].startswith("确认") and e["zone"]["stars"] >= 4 for e in r["events"]): lv, why = "即时", "收盘确认突破/跌破★★★★及以上关键区"
        elif sig_status(r) == "已失效": lv, why = "即时", "已成立信号被反向收盘击穿"
        elif r["attn"] >= 65 or nz["z"] <= .5: lv, why = "二级", f"评分 {round(r['attn'])} / z={nz['z']:.2f}"
        elif r["attn"] >= 50 or nz["z"] <= 1: lv, why = "观察", f"评分 {round(r['attn'])} / z={nz['z']:.2f}"
        if lv and (r["code"], lv) not in prev_alerts:
            alerts.append(dict(code=r["code"], level=lv, reason=f"{why}；区 {zline(r, nz)}"))
    # —— 基准日汇总
    def bd(rs): return sorted({r["base_date"] for r in rs if r.get("base_date")})
    base_g = bd([r for r in GL if r["item"]["market"] in ("外汇", "外汇交叉")])
    base_fut = bd([r for r in GL if r["item"]["market"] in ("商品", "指数", "利率")])
    base_cr = bd([r for r in GL if r["item"]["market"] == "加密"])
    base_cn = bd(AL)
    anyr = next((r for r in results if r.get("bar_basis")), None)
    bb = anyr["bar_basis"] if anyr else {"MN": "无法确认", "W1": "无法确认", "D1": "无法确认"}
    # ───── HTML ─────
    demo_banner = '<div class="warn">⚠ DEMO 模拟数据，仅用于测试脚本流程，不是真实行情。</div>' if a.demo else ""
    css = ("body{font:14px/1.55 -apple-system,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;margin:16px;color:#1d1d1f;background:#fff}"
           "h1{font-size:20px}h2{font-size:16px;border-bottom:2px solid #444;padding-bottom:3px;margin-top:28px}h3{font-size:14px}"
           ".sc{overflow-x:auto;margin:6px 0}table{border-collapse:collapse;font-size:12px;min-width:100%}"
           "th,td{border:1px solid #bbb;padding:3px 6px;vertical-align:top;white-space:nowrap}th{position:sticky;top:0;background:#eee}"
           "td small{color:#666}.warn{background:#fff3cd;border:1px solid #e0b100;padding:6px;margin:8px 0}.note{color:#555;font-size:12px}"
           ".deep{border:1px solid #ccc;padding:8px;margin:8px 0;line-height:1.7}.map li{margin:2px 0;font-size:13px}ul{padding-left:20px}"
           "@media(prefers-color-scheme:dark){body{background:#161618;color:#e6e6e6}th{background:#2a2a2d}th,td{border-color:#555}}")
    H = [f"<!doctype html><html lang='zh'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>全球关键位置雷达 {today}</title><style>{css}</style></head><body>"]
    H.append(demo_banner)
    # 模块1
    H.append(f"<h1>全球关键位置雷达 {VERSION} · {today}</h1>")
    H.append(f"<p>运行时刻：{now:%H:%M} Australia/Adelaide（默认 08:30）。</p>")
    H.append("<p><b>结构基准K线</b>：<br>月线基准：{} 月（已完成，重采样）<br>周线基准：{} 当周（已完成，重采样）<br>日线基准：{}（已完成）</p>".format(bb["MN"], bb["W1"], bb["D1"]))
    adl_today = now.date()
    def late(ds):
        return "；顺延幅度>3个自然日，长假后首个交易日，结构参数可能失真" if ds and (adl_today - dt.date.fromisoformat(ds[-1])).days > 3 else ""
    H.append("<p><b>本期各市场基准日不同</b>（已应用自动顺延规则，逐市场列出）：<br>"
             f"外汇（Yahoo日线，保守取最近已完整UTC日；非纽约17:00口径）：{', '.join(base_g) or '无法确认'}{late(base_g)}<br>"
             f"加密（Binance，UTC日线）：{', '.join(base_cr) or '无法确认'}{late(base_cr)}<br>"
             f"指数/利率/商品（Yahoo日线）：{', '.join(base_fut) or '无法确认'}{late(base_fut)}<br>"
             f"A股ETF（东方财富场内）：{', '.join(base_cn) or '无法确认'}{late(base_cn)}<br>"
             "港股、欧洲、美股个股本期不在监测池内，不适用。<br>延迟一日（2.4）：本期未启用。</p>")
    gn, an_ = len(gtop), len(atop)
    gok = sum(1 for r in GL if r.get("ok")); aok = sum(1 for r in AL if r.get("ok"))
    H.append(f"<p><b>一句话结论（只描述结构状态，不预测）</b>：全球池 37 个中 {gok} 个通过入榜硬门槛、入榜 {gn} 个；A股池 24 只中 {aok} 只通过硬门槛、入榜 {an_} 个；"
             f"全球榜等级分布：即时关注 {sum(1 for r in gtop if r['level']=='即时关注')} / 二级提醒 {sum(1 for r in gtop if r['level']=='二级提醒')} / 观察提示 {sum(1 for r in gtop if r['level']=='观察提示')}。</p>")
    H.append(f"<p class='note'>{DISCLAIMER}</p>")
    # 模块2 缺口
    H.append("<h2>2 本期数据缺口与数据源状态</h2>")
    ng = [s for s in status if s[1] == "失败"]
    H.append(table(["品种", "周期", "原因", "替代口径", "影响评分", "影响裸K"], [[esc(x) for x in g] for g in gaps] or [["无", "", "", "", "", ""]]))
    cb = [r for r in AL if r["item"]["cat"] == "跨境"]
    nprem = sum(1 for r in cb if r.get("premium") and r["premium"][0] >= .10)
    nban = sum(1 for r in cb if r.get("premium") and r["premium"][0] >= .15)
    H.append(f"<p class='note'>跨境类本期 {len(cb)} 只中 {nprem} 只因溢价 ≥10% 降级 / {nban} 只因 ≥15% 禁入；净值 T+1；溢价无法确认者计为数据缺口并不入榜。LME 铜无免费官方源，标「无法确认」。美债2Y仅有FRED收盘价（C级，不入榜）。</p>")
    if tri_rows:
        rs = sorted(tri_rows, key=lambda x: -abs(x[3]))[:12]
        H.append("<h3>外汇三角一致性检查（用直盘推算交叉盘，偏差>0.3% 视为可疑）</h3>" + table(["交叉盘", "自身收盘", "直盘隐含价", "偏差%"], [[c, f"{p:.4f}", f"{i:.4f}", f"{d:+.2f}"] for c, p, i, d in rs]) +
                 (f"<p><b>可疑币种：{'、'.join(tri_flag)}</b>——相关直盘本期不入榜，需核对数据源。</p>" if tri_flag else "<p>未发现可疑币种。</p>"))
    nf = sum(1 for h in health if h[1] == "fresh"); nc = sum(1 for h in health if h[1] == "cache")
    H.append(f"<p><b>数据健康</b>：最新数据取到 {nf} 个；本期取数失败、沿用缓存历史 {nc} 个；无可用数据 {len(ng)} 个。历史日/周/月线已保存在仓库 data/ 目录，源失败时用缓存兜底，数据过期超过 6 天的品种不使用。</p>")
    H.append(f"<p class='note'>数据源调用：成功 {len(status) - len(ng)} / 失败 {len(ng)}。周/月线一律由日线重采样（自然周W-FRI、自然月，以最后交易日收盘为收盘价），全池口径一致。是否延迟一日：否。</p>")
    # 模块3-6
    for pool, top, label in (("全球", gtop, "全球"), ("A股", atop, "A股")):
        H.append(f"<h2>{'3' if pool == '全球' else '5'} {label} TOP10</h2>")
        if not top: H.append("<p>合格仅 0 个，其余名额空缺，不用不合格品种补足。</p>")
        else:
            rows = [top_row(r) for r in top]
            if len(top) < 10: rows.append(["—", "（空缺）"] + ["—"] * 11 + [f"合格仅 {len(top)} 个"])
            H.append(table(TOP_HEADS, rows))
            if len(top) < 10: H.append(f"<p>合格仅 {len(top)} 个，其余名额空缺，不用不合格品种补足。</p>")
        H.append(f"<h2>{'4' if pool == '全球' else '6'} {label} TOP3 裸K深度</h2>")
        for r in top[:3]:
            H.append(f"<div class='deep'><h3>#{r['rank']} {esc(r['name'])}（{esc(r['code'])}）</h3>{deep(r)}</div>")
        if top[3:]:
            H.append("<h3>TOP4–10 精简七元组</h3><ul>" + "".join(compact7(r) for r in top[3:]) + "</ul>")
        H.append(f"<p class='note'>{PA_FOOT}</p>")
    # 模块7
    H.append("<h2>7 关键结构图（入榜品种）</h2>")
    for pool, top in (("全球", gtop), ("A股", atop)):
        for r in top:
            H.append(f"<div style='display:inline-block;margin:4px'><small>{esc(pool)}·{esc(r['name'])} 基准日{r['base_date']} 现价{fmt(r, r['price'])}</small><br>{svg_chart(r)}</div>")
    # 模块8
    H.append("<h2>8 月线与周线定性（逐入榜品种）</h2>")
    rows = []
    for r in gtop + atop:
        e = r["env"]
        rows.append([esc(r["name"]), e["MN"], e["W1"], e["D1"], e["main"], "完整（未做失败摆动检测，见局限）", r["mw_rel"], f"MN {fmt(r, r['TF']['MN']['atr'])} / W1 {fmt(r, r['TF']['W1']['atr'])} / D1 {fmt(r, r['TF']['D1']['atr'])}",
                     r["Rdir"]["W1"], f"当期未完成参考 MN {fmt(r, r['forming']['MN']) if r['forming']['MN'] else '—'} / W1 {fmt(r, r['forming']['W1']) if r['forming']['W1'] else '—'}"])
    H.append(table(["品种", "月线环境【扩展】", "周线环境", "日线环境", "主要环境", "结构完整性", "月周关系", "ATR14", "周线趋势方向(R)", "[当期未完成]参考收盘"], rows or [["无"] + [""] * 9]))
    # 模块9
    H.append("<h2>9 多周期共振与跨市场对照</h2>")
    rs = [r for r in gtop + atop if r["near"]["res"] >= 2]
    H.append(table(["品种", "共振等级", "关键区", "星级"], [[esc(r["name"]), "三级重叠" if r["near"]["res"] == 3 else "月周重叠", zline(r, r["near"]), stars(r["near"]["stars"])] for r in rs] or [["本期入榜品种无月周重叠", "", "", ""]]))
    def dist_env(L):
        d = {}
        for r in L:
            if r.get("env"): d[r["env"]["main"]] = d.get(r["env"]["main"], 0) + 1
        return d
    H.append(f"<p>跨市场对照（只做对照，不合并排名、不推导因果）：全球池主要环境分布 {dist_env(GL)}；A股池主要环境分布 {dist_env(AL)}。全球池无股指品种，跨境ETF无同标的可逐一对照。</p>")
    # 模块10
    H.append("<h2>10 历史变化追踪</h2>")
    if not hist:
        H.append("<p>历史对比数据不可用，本期仅作独立快照（本期为第 1 期记录）。</p>")
    else:
        H.append(f"<p>对比窗口：前 {len(hist)} 期（最近一期 {prev_date}）。</p>")
        H.append(table(["品种", "与上期相比的变化"], [[esc(c), esc(t)] for c, t in hrows] or [["无变化", ""]]))
        H.append("<p class='note'>信号发力跟踪（价格位移/目标达成率/浮盈亏占比）与近20期命中率：当前无已成立信号历史，样本不足，不作统计。</p>")
    if alerts:
        H.append("<h3>本期报警</h3>" + table(["品种", "级别", "原因"], [[esc(x["code"]), x["level"], esc(x["reason"])] for x in alerts]))
    # 模块11 专项雷达
    H.append("<h2>11 专项雷达（不占TOP10名额、不参与可操作度、不改变任何评分）</h2>")
    def radar(L, role):
        rows = []
        for r in L:
            if not r.get("zones") or r["grade"] not in ("A", "B"): continue
            if r["item"]["market"] == "A股ETF" and r.get("premium") and r["premium"][0] >= .15: continue
            if r["item"]["market"] == "A股ETF" and r.get("premium") is None and r["item"]["cat"] == "跨境": continue
            cand = [z for z in r["allz"] if z["stars"] >= 3.5 and z["pct"] <= 5 and z["dist"]["role"] == role]
            if not cand: continue
            z = min(cand, key=lambda z: (z["z"], -z["stars"], z["pct"]))
            rows.append((z["z"], -z["stars"], z["pct"], 0 if r["grade"] == "A" else 1, r, z))
        rows.sort(key=lambda x: x[:4])
        return rows[:5]
    for pool, L, top in (("全球", GL, gtop), ("A股", AL, atop)):
        for role in ("支撑", "压力"):
            rr = radar(L, role)
            H.append(f"<h3>{pool}·最接近{role} TOP5</h3>")
            if rr:
                rws = []
                for i, (_, _, _, _, r, z) in enumerate(rr, 1):
                    rws.append([i, esc(r["name"]), fmt(r, r["price"]), role, zline(r, z), stars(z["stars"]), fmt(r, z["dist"]["d"]), f"{z['pct']:.2f}%", f"{z['z']:.2f}",
                                f"{(r['T'][z['tf']] or 0):.0f}", f"{r['R'][z['tf']]:.0f}", "未绘制（本版不自动绘制趋势线）", r["grade"], "是" if r in top else "否"])
                H.append(table(["名次","品种","现价","方向","关键区区间","星级","d","d%","z","结构强度T","趋势强度R","该方向有效趋势线","可信度","已在TOP10"], rws))
                if len(rr) < 5: H.append(f"<p>仅 {len(rr)} 条，不用 ★★★ 及以下关键区补满。</p>")
            else:
                H.append("<p>仅 0 条。</p>")
    # 模块12 板块表
    H.append("<h2>12 A股板块结构表（只做统计披露，不做板块判断）</h2>")
    rows, tot = [], 0
    for sec in SECTORS:
        mem = [r for r in AL if r["item"]["sector"] == sec]
        tot += len(mem)
        calc = [r for r in mem if r.get("zones") and r["grade"] in ("A", "B") and not str(r.get("excl", "")).startswith("溢价过高")]
        calc = [r for r in calc if r.get("attn") is not None]
        avg = "—" if len(mem) < 2 or not calc else f"{np.mean([r['attn'] for r in calc]):.0f}"
        single = len(mem) < 2
        ev = lambda k: sum(1 for r in calc if any(e["kind"] == k for e in r["events"]))
        notes = []
        if single: notes.append("单只，不构成板块判断")
        if len(mem) - len(calc): notes.append(f"含 {len(mem) - len(calc)} 只不可算")
        rows.append([sec, len(mem), len(calc), avg if not single else f"个体值 {np.mean([r['attn'] for r in calc]):.0f}" if calc else "—",
                     sum(1 for r in calc if r.get("near") and r["near"]["stars"] >= 3.5), sum(1 for r in calc if r.get("near") and r["near"]["res"] >= 2),
                     sum(1 for r in calc if r.get("near") and r["near"]["z"] <= .5), ev("疑似突破↑"), ev("确认突破↑"), ev("疑似跌破↓"), ev("确认跌破↓"),
                     sum(1 for r in calc if sig_status(r) == "成立"), stars(max([r["near"]["stars"] for r in calc if r.get("near")], default=0)) if any(r.get("near") for r in calc) else "—", "；".join(notes)])
    H.append(table(["板块","成员数","可算成员数","平均关注评分","★≥★★★☆个数","共振数","临界数(z≤0.5)","疑似突破数","确认突破数","疑似跌破数","确认跌破数","信号成立数","最高星级","备注"], rows))
    H.append(f"<p>合计 {tot}，{'核对通过' if tot == 24 else '核对未通过!'}。板块均值不跨期直接比较，不据此推导轮动/强弱/资金流向。</p>")
    # 模块13 一屏地图
    H.append("<h2>13 一屏关键位置地图（索引，不是结论）</h2>")
    def mline(r, z, tag, state):
        dd = z["dist"]
        arrow = "↑压力" if dd["role"] == "压力" else "↓支撑"
        sgn = "+" if dd["role"] == "压力" else "−"
        return (f"<li>{esc(r['name'])} ｜ {fmt(r, z['lo'])}–{fmt(r, z['hi'])} ｜ {stars(z['stars'])} ｜ {arrow} ｜ d {sgn}{z['pct']:.2f}% / z {z['z']:.2f} ｜ 确认级别：{z['tf']} ｜ {state}</li>")
    for pool, L in (("全球", GL), ("A股", AL)):
        H.append(f"<h3>{pool}一屏</h3><ul class='map'>")
        ev_all = []
        pairs = [(r, z) for r in L if r.get("zones") and r["grade"] in ("A", "B") and not (r["item"]["market"] == "A股ETF" and r.get("premium") and r["premium"][0] >= .15) for z in r["allz"] if z["stars"] >= 3.5 and z["pct"] <= 5]
        def sec(title, items, fmt_fn):
            H.append(f"<li><b>{title}</b><ul>")
            if not items: H.append("<li>不足，仅 0 条</li>")
            for x in items[:3]: H.append(fmt_fn(x))
            if 0 < len(items) < 3: H.append(f"<li>不足，仅 {len(items)} 条</li>")
            H.append("</ul></li>")
        res_sorted = lambda role: sorted([p for p in pairs if p[1]["dist"]["role"] == role], key=lambda p: (-p[1]["stars"], p[1]["z"]))
        sec("1 最重要压力", res_sorted("压力"), lambda p: mline(p[0], p[1], "", sig_status(p[0])))
        sec("2 最重要支撑", res_sorted("支撑"), lambda p: mline(p[0], p[1], "", sig_status(p[0])))
        sec("3 最强共振区", sorted([p for p in pairs if p[1]["res"] >= 2 and p[1]["stars"] >= 4], key=lambda p: (-p[1]["stars"], p[1]["z"])), lambda p: mline(p[0], p[1], "", "月周重叠" if p[1]["res"] == 2 else "三级重叠"))
        evs = [(r, e) for r in L if r.get("events") for e in r["events"] if r["grade"] in ("A", "B")]
        up = sorted([x for x in evs if "↑" in x[1]["kind"] and "假" not in x[1]["kind"]], key=lambda x: x[1]["zone"]["z"])
        dn = sorted([x for x in evs if "↓" in x[1]["kind"]], key=lambda x: x[1]["zone"]["z"])
        sec("4 最接近突破观察位", up, lambda x: mline(x[0], x[1]["zone"], "", x[1]["kind"]))
        sec("5 最接近跌破观察位", dn, lambda x: mline(x[0], x[1]["zone"], "", x[1]["kind"]))
        pers = [(sy) for sy in syms if "长期盘整" in sy["flags"] and sy["code"] in {r["code"] for r in L}]
        H.append("<li><b>6 持续关注</b><ul>")
        if not hist: H.append("<li>本期无历史基线，暂不列出</li>")
        elif not pers: H.append("<li>不足，仅 0 条</li>")
        else:
            for sy in pers[:3]: H.append(f"<li>{esc(sy['code'])} ｜ 长期盘整（连续≥3期在同一关键区 ±1 ATR 内且无确认）</li>")
        H.append("</ul></li></ul>")
    # 模块14
    H.append("<h2>14 位置一览（附录）</h2>")
    rows = []
    for pool, top in (("全球", gtop), ("A股", atop)):
        for r in top:
            z = r["near"]
            rows.append([pool, esc(r["name"]), zline(r, z), stars(z["stars"]), fmt(r, r["price"]), fmt(r, z["dist"]["d"]), f"{z['z']:.2f}", sig_status(r), round(r["attn"]), r["level"]])
    H.append(table(["池", "品种", "区间", "星级", "现价", "d", "z", "信号状态", "关注评分", "等级"], rows or [["无"] + [""] * 9]))
    # 未入选
    H.append("<h2>未入选说明</h2><ul>")
    for pool, nm, why in excl_lines: H.append(f"<li>[{pool}] {esc(nm)} — {esc(why)}</li>")
    H.append("</ul>")
    # 自检/局限
    lim = ["趋势线与通道：本版不自动绘制（规则允许「无有效趋势线，不绘制」），故R/专项雷达中趋势线列写未绘制",
           "跳空缺口、斐波那契位、极性转化降档、结构失效(12.4)、Inside Bar、失败摆动、突破回抽、趋势回撤分类：本版未自动识别，仅实现假突破/疑似·确认突破、Pinbar、吞没、刺破线",
           "星级阈值消歧：MN测试≥2→★★★★、MN测试1→★★★☆；W1测试≥3→★★★★、W1测试2→★★★☆；D1最高★★★（规范 6.4 两条存在重叠，本脚本口径）",
           "参考盈亏比的止损取 W1 ATR；信号 RR 的止损取信号K线极值外 0.1 ATR(D1/W1)",
           "外汇用 Yahoo 日线、保守取最近已完整 UTC 日（不是纽约17:00口径）；黄金/白银/WTI 为期货连续合约；LME铜无源",
           "XD除息、ETF溢价偏高以外的复权/净值细节、延迟一日出口：未实现或未启用",
           "分批进场⑥未实现；方式③④⑤为信号K线回撤区，信号幅度<0.3 ATR 时写「无法确认」"]
    H.append("<h2>自检与本版局限</h2><p><b>部分项目未通过自检（见下列未实现项）</b>，本报告不声称完全合格。</p><ul>" + "".join(f"<li>{esc(x)}</li>" for x in lim) + "</ul>")
    # 文末
    H.append("<h2>文末声明</h2><p class='note'>评分公式：T=0.2×(触碰+时长+反应+新鲜度+方法重合)；R=0.4×高低点序列+0.3×均线斜率档(k=|s|×20/ATR20)+0.3×回撤深度；"
             "C 按 z=d/ATR 取档；S_p=0.40C+0.30T+0.30R；关注评分=0.40S_MN+0.35S_W1+0.25S_D1+共振加分(月周+5/三级+8，上限100；月周方向相反上限64)；"
             "PA=25位置+20K线+20确认+15环境+20空间；可操作度=0.45关注评分+0.30信号分+0.25盈亏比分(盈亏比分=min(RR,3)/3×100)。"
             "所有评分只表示排序价值（序数性质），展示到整数位；可操作度因距离被计两次权，仅用于同池同期相对排序。PA质量分不代表胜率。"
             f"<br>版本 {VERSION}｜生成时间 {now:%Y-%m-%d %H:%M} Adelaide｜参数改动记录：归档路径改为 {esc(ARCHIVE)}（原 /reports/archive/，macOS 根目录不可写）。"
             f"<br>再次声明：本报告不预测、不推荐。{DISCLAIMER}</p></body></html>")
    ymd = now.strftime("%Y%m%d")
    hp = os.path.join(ARCHIVE, f"radar_report_{ymd}.html")
    open(hp, "w", encoding="utf-8").write("".join(H))
    state = dict(report_date=today, run_time=f"{now:%H:%M} Australia/Adelaide", delay_mode=False,
                 structure_basis={"MN": bb["MN"], "W1": bb["W1"], "D1": bb["D1"]},
                 markets_base_date={"A股": ",".join(base_cn), "港股": "不适用", "欧洲": "不适用", "美股": "不适用", "外汇": ",".join(base_g), "加密": ",".join(base_cr)},
                 symbols=syms, alerts=alerts)
    sp = os.path.join(ARCHIVE, f"radar_state_{ymd}.json")
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    print(f"[radar] 全球入榜 {len(gtop)} / A股入榜 {len(atop)}；缺口 {len(gaps)}；报警 {len(alerts)}")
    print(f"[radar] 报告: {hp}\n[radar] 状态: {sp}")
    return hp

if __name__ == "__main__":
    main()
