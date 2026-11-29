"""Real portfolio, correlation and market-regime analytics.

Everything here is computed from actual price history — there are no hardcoded
correlation matrices or invented scores. Model explanations use XGBoost's own
TreeSHAP contributions, so every number shown as an attribution is the model's
real feature contribution.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

import numpy as np

from app.services.history import bars_for_period, daily_history
from app.services.indicators import compute_features, sma
from app.services.universe import INSTRUMENTS, lookup, normalize_symbol


# ──────────────────────────────────────────────────────────────────────────
# Correlation
# ──────────────────────────────────────────────────────────────────────────
def _log_returns(candles: list[dict]) -> np.ndarray:
    close = np.asarray([float(c["close"]) for c in candles], dtype=float)
    if close.size < 3:
        return np.zeros(0, dtype=float)
    safe = np.where(close[:-1] != 0, close[:-1], np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        rets = close[1:] / safe - 1.0
    return np.nan_to_num(rets, nan=0.0, posinf=0.0, neginf=0.0)


def return_series(symbol: str, period: str = "Last 1 year") -> np.ndarray:
    candles = daily_history(symbol, period=period)
    return _log_returns(candles)


def correlation_matrix(symbols: list[str], period: str = "Last 1 year") -> dict[str, Any]:
    """Pearson correlation of daily returns, aligned on trading-day position."""
    resolved = [normalize_symbol(s) for s in symbols if str(s).strip()]
    resolved = list(dict.fromkeys(resolved))
    if len(resolved) < 2:
        return {"error": "Pick at least two instruments to compare.", "assets": resolved, "matrix": []}

    series: dict[str, np.ndarray] = {}
    for symbol in resolved:
        values = return_series(symbol, period)
        if values.size >= 20:
            series[symbol] = values
    if len(series) < 2:
        return {"error": "Not enough price history to correlate these instruments.", "assets": list(series), "matrix": []}

    length = min(len(v) for v in series.values())
    ordered = list(series.keys())
    matrix = np.zeros((len(ordered), len(ordered)), dtype=float)
    for i, a in enumerate(ordered):
        for j, b in enumerate(ordered):
            if i == j:
                matrix[i][j] = 1.0
                continue
            x, y = series[a][-length:], series[b][-length:]
            sx, sy = float(np.std(x)), float(np.std(y))
            if sx == 0 or sy == 0:
                matrix[i][j] = 0.0
                continue
            matrix[i][j] = float(np.clip(np.mean((x - x.mean()) * (y - y.mean())) / (sx * sy), -1.0, 1.0))

    labels = []
    for symbol in ordered:
        meta = lookup(symbol)
        labels.append({"symbol": symbol, "name": meta["name"], "sector": meta["sector"]})

    pairs: list[dict[str, Any]] = []
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            pairs.append({
                "a": ordered[i], "b": ordered[j],
                "value": round(matrix[i][j], 3),
                "strength": _correlation_strength(matrix[i][j]),
            })
    pairs.sort(key=lambda row: abs(row["value"]), reverse=True)

    return {
        "assets": labels,
        "matrix": [[round(float(v), 3) for v in row] for row in matrix],
        "pairs": pairs[:12],
        "observations": int(length),
        "period": period,
        "average_pairwise": round(float(np.mean([p["value"] for p in pairs])) if pairs else 0.0, 3),
    }


def _correlation_strength(value: float) -> str:
    v = abs(value)
    if v >= 0.8:
        return "Very strong"
    if v >= 0.6:
        return "Strong"
    if v >= 0.35:
        return "Moderate"
    if v >= 0.15:
        return "Weak"
    return "Negligible"


# ──────────────────────────────────────────────────────────────────────────
# Portfolio analytics
# ──────────────────────────────────────────────────────────────────────────
def _annualised_vol(rets: np.ndarray) -> float:
    if rets.size < 5:
        return 0.0
    return float(np.std(rets, ddof=1) * math.sqrt(252) * 100.0)


def portfolio_analysis(holdings: list[str], period: str = "Last 1 year") -> dict[str, Any]:
    """Equal-weighted diagnostics over the supplied symbols.

    Without position sizes there is nothing to weight by, so weights are equal
    and the response says so explicitly instead of implying a real mandate.
    """
    symbols = [normalize_symbol(s) for s in holdings if str(s).strip()]
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        return {"error": "Add at least one symbol to analyse a portfolio."}

    series: dict[str, np.ndarray] = {}
    for symbol in symbols:
        values = return_series(symbol, period)
        if values.size >= 20:
            series[symbol] = values
    if not series:
        return {"error": "Not enough price history for these symbols."}

    ordered = list(series.keys())
    length = min(len(v) for v in series.values())
    weight = round(100.0 / len(ordered), 2)

    positions = []
    total_return = 0.0
    weighted_vol = 0.0
    for symbol in ordered:
        values = series[symbol][-length:]
        ret = float((np.prod(1.0 + values) - 1.0) * 100.0)
        vol = _annualised_vol(values)
        meta = lookup(symbol)
        total_return += ret * weight / 100.0
        weighted_vol += vol * weight / 100.0
        positions.append({
            "symbol": symbol, "name": meta["name"], "sector": meta["sector"],
            "weight_pct": weight, "return_pct": round(ret, 2),
            "volatility_pct": round(vol, 2), "universes": meta["universes"],
        })

    positions.sort(key=lambda row: row["return_pct"], reverse=True)
    sectors: dict[str, float] = {}
    for row in positions:
        sectors[row["sector"]] = round(sectors.get(row["sector"], 0.0) + row["weight_pct"], 2)
    sector_rows = sorted(
        [{"sector": k, "weight_pct": v, "share_of_book": round(v / 100.0 * 100.0, 1)} for k, v in sectors.items()],
        key=lambda row: row["weight_pct"], reverse=True,
    )

    corr = correlation_matrix(ordered[:8], period=period)
    pairwise = corr.get("pairs", []) if isinstance(corr, dict) else []
    worst = min(pairwise, key=lambda row: row["value"], default=None)
    best = max(pairwise, key=lambda row: row["value"], default=None)
    overlap = [row for row in pairwise if abs(row["value"]) >= 0.6]

    concentration = max((row["weight_pct"] for row in positions), default=0.0)
    hhi = sum((row["weight_pct"] / 100.0) ** 2 for row in positions)
    effective_n = (1.0 / hhi) if hhi else len(positions)
    top_sector = sector_rows[0]["share_of_book"] if sector_rows else 0.0

    risks: list[str] = []
    strengths: list[str] = []
    if top_sector > 40:
        risks.append(f"{sector_rows[0]['sector']} is {top_sector:.0f}% of the book, above a 40% single-sector guideline.")
    if overlap:
        pair = overlap[0]
        risks.append(f"{pair['a']} and {pair['b']} move together at {pair['value']:+.2f}, so both positions can fall as one.")
    if concentration > 100.0 / max(len(positions), 2) * 1.2:
        risks.append("Position sizes are uneven; a single name dominates day-to-day P&L.")
    if len(positions) >= 5:
        strengths.append(f"{len(positions)} positions spread across {len(sectors)} sectors gives genuine breadth.")
    if best and best["value"] < 0.7:
        strengths.append(f"{best['a']} and {best['b']} are only {best['value']:+.2f} correlated, which diversifies the mix.")
    if not strengths:
        strengths.append("Equal weighting keeps single-name risk predictable while you build the position detail.")
    if not risks:
        risks.append("No concentration or correlation thresholds breached in this equal-weighted view.")

    health = _score(
        penalties={
            "top_sector": max(0.0, (top_sector - 35.0) / 3.0),
            "overlap": min(28.0, len(overlap) * 9.0),
            "count": max(0.0, (4 - len(positions)) * 7.0),
            "volatility": max(0.0, (weighted_vol - 26.0) / 1.6),
        },
    )

    return {
        "positions": positions,
        "sectors": sector_rows,
        "period": period,
        "observations": int(length),
        "weighted_return_pct": round(total_return, 2),
        "weighted_volatility_pct": round(weighted_vol, 2),
        "effective_positions": round(effective_n, 2),
        "diversification_score": health,
        # A high diversification score means low risk, so the labels run strong → weak.
        "risk_level": _band(health, ("Low", "Moderate", "Elevated", "High"), reverse=True),
        "correlation": corr,
        "highest_correlation": best,
        "lowest_correlation": worst,
        "overlapping_pairs": overlap[:6],
        "risks": risks,
        "strengths": strengths,
        "weighting_note": "No position sizes were supplied, so every holding is weighted equally.",
        "disclaimer": "Research diagnostics only. Not investment advice.",
    }


def _score(penalties: dict[str, float]) -> int:
    base = 100.0
    for value in penalties.values():
        base -= float(value)
    return int(max(28, min(96, round(base))))


def _band(score: int, labels: tuple[str, ...], reverse: bool = False) -> str:
    """Map a 0–100 score onto ordered labels.

    ``reverse`` treats a high score as the first (strongest) label, which is what
    a health score needs; the default treats a high score as the last label.
    """
    step = max(1, 100 // len(labels))
    index = min(len(labels) - 1, max(0, score // step))
    if reverse:
        index = len(labels) - 1 - index
    return labels[index]


# ──────────────────────────────────────────────────────────────────────────
# Market regime (Market Doctor)
# ──────────────────────────────────────────────────────────────────────────
REGIME_PILLARS = ("Trend", "Momentum", "Volatility", "Liquidity", "Breadth", "Sector strength", "Fear (VIX)")

# Bars needed before every pillar has a real reading: EMA50 / ADX settle and the
# 60-day realised-volatility window fills.
_HEALTH_WARMUP = 60
# Trailing window for ranking today's INDIA VIX against its own recent past.
_VIX_LOOKBACK = 252
_VIX_MIN_HISTORY = 60
_BACKTEST_HORIZONS = (5, 20)
_STRONG, _WEAK = 55, 35


def _band_arr(values: np.ndarray, low: float, high: float) -> np.ndarray:
    """Vectorised :func:`_band_score` — same 2..98 clamp, same rounding."""
    ratio = (np.asarray(values, dtype=float) - low) / (high - low)
    return np.clip(np.round(ratio * 100.0), 2, 98).astype(int)


def _fill(values: np.ndarray, fallback: np.ndarray | float) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return np.where(np.isfinite(arr), arr, fallback)


def _daily_constituent_moves(times: np.ndarray, index: str) -> tuple[np.ndarray, np.ndarray, list[dict[str, np.ndarray]]]:
    """Per-day advances, declines and sector % moves of tracked Nifty 50 members.

    Each member's daily change is aligned to the index's own dates, so day ``t``
    only ever uses closes from day ``t`` and the member's previous session.
    """
    n = len(times)
    position = {int(t): i for i, t in enumerate(times)}
    advances = np.zeros(n, dtype=int)
    declines = np.zeros(n, dtype=int)
    sector_sum: dict[str, np.ndarray] = {}
    sector_cnt: dict[str, np.ndarray] = {}
    members = [s for s, m in INSTRUMENTS.items() if "Nifty 50" in m["universes"] and s != index][:25]
    for member in members:
        member_candles = daily_history(member, bars=1500)
        if len(member_candles) < 30:
            continue
        sector = lookup(member)["sector"]
        sums = sector_sum.setdefault(sector, np.zeros(n))
        counts = sector_cnt.setdefault(sector, np.zeros(n, dtype=int))
        for prev, cur in zip(member_candles, member_candles[1:]):
            i = position.get(int(cur["time"]))
            if i is None or not prev["close"]:
                continue
            change = (cur["close"] / prev["close"] - 1.0) * 100.0
            if change > 0:
                advances[i] += 1
            else:
                declines[i] += 1
            sums[i] += change
            counts[i] += 1
    sector_daily = []
    for i in range(n):
        sector_daily.append({k: sector_sum[k][i] / sector_cnt[k][i] for k in sector_sum if sector_cnt[k][i]})
    return advances, declines, sector_daily


def _vix_percentile(times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """INDIA VIX close on each index date and its percentile rank (0–100) over
    the trailing year. NaN where VIX has no bar or too little history."""
    n = len(times)
    level = np.full(n, np.nan)
    rank = np.full(n, np.nan)
    vix = daily_history("INDIA VIX", bars=1500)
    if len(vix) < _VIX_MIN_HISTORY:
        return level, rank
    vix_times = [int(c["time"]) for c in vix]
    vix_close = np.asarray([float(c["close"]) for c in vix], dtype=float)
    where = {t: i for i, t in enumerate(vix_times)}
    for i, t in enumerate(times):
        j = where.get(int(t))
        if j is None or j + 1 < _VIX_MIN_HISTORY or vix_close[j] <= 0:
            continue
        window = vix_close[max(0, j + 1 - _VIX_LOOKBACK): j + 1]
        window = window[window > 0]
        level[i] = vix_close[j]
        rank[i] = float(np.mean(window <= vix_close[j]) * 100.0)
    return level, rank


def _health_series(index: str, candles: list[dict]) -> dict[str, Any]:
    """Score every pillar on every trading day, using only data up to that day."""
    feat = compute_features(candles)
    close = np.asarray(feat["close"], dtype=float)
    times = np.asarray([int(c["time"]) for c in candles], dtype=np.int64)
    n = close.size

    ema20 = _fill(feat["ema20"], close)
    ema50 = _fill(feat["ema50"], close)
    rsi = _fill(feat["rsi"], 50.0)
    adx = _fill(feat["adx"], 20.0)
    macd_hist = _fill(feat["macd_hist"], 0.0)
    hi20, lo20 = _fill(feat["high20"], close), _fill(feat["low20"], close)
    span = hi20 - lo20
    channel = np.where(span > 0, (close - lo20) / np.where(span > 0, span, 1.0) * 100.0, 50.0)

    # 60-day annualised realised volatility ending at each day (returns up to t).
    rets = _log_returns(candles)
    realised = np.zeros(n)
    for t in range(_HEALTH_WARMUP, n):
        realised[t] = float(np.std(rets[t - _HEALTH_WARMUP:t], ddof=1) * math.sqrt(252) * 100.0)

    volume = np.asarray(feat["volume"], dtype=float)
    csum = np.concatenate(([0.0], np.cumsum(volume)))
    volume_ma = np.array([(csum[t + 1] - csum[max(0, t - 19)]) / (t + 1 - max(0, t - 19)) for t in range(n)])

    advances, declines, sector_daily = _daily_constituent_moves(times, index)
    tracked = advances + declines
    breadth_ratio = np.where(tracked > 0, advances / np.maximum(tracked, 1) * 100.0, 50.0)
    dispersion = np.array([(max(d.values()) - min(d.values())) if d else 0.0 for d in sector_daily])

    vix_level, vix_rank = _vix_percentile(times)

    # Ranges are set so a genuinely healthy market lands near 70–85 rather than
    # pegging at 98, which keeps the pillars distinguishable.
    scores = {
        "Trend": _band_arr((close > ema20) * 24 + (close > ema50) * 24 + (rsi - 50) * 0.7 + (adx - 20) * 0.5, 8, 82),
        "Momentum": _band_arr((rsi - 50) * 1.2 + np.where(close > 0, macd_hist / close * 100.0, 0.0) * 7.0 + (channel - 50) * 0.45, -18, 52),
        "Volatility": _band_arr(36.0 - realised * 1.15, -14, 40),
        "Liquidity": _band_arr(volume_ma / 1e6 * 9.0, 4, 86),
        "Breadth": _band_arr(breadth_ratio - 50.0, -32, 32),
        # A wide dispersion means leadership is rotating hard — informative but
        # not automatically healthy, so it is scored in the middle of the range.
        "Sector strength": _band_arr(72.0 - dispersion * 9.0, 20, 80),
        # Low VIX relative to its own past year = calm = healthy. With no VIX
        # reading the pillar is neutral (50) rather than invented.
        "Fear (VIX)": np.where(np.isfinite(vix_rank), _band_arr(100.0 - _fill(vix_rank, 50.0), 0, 100), 50),
    }
    health = np.rint(np.mean(np.vstack(list(scores.values())), axis=0)).astype(int)
    valid = np.arange(n) >= _HEALTH_WARMUP
    return {
        "times": times, "close": close, "health": health, "valid": valid, "scores": scores,
        "ema20": ema20, "ema50": ema50, "rsi": rsi, "adx": adx, "macd_hist": macd_hist,
        "channel": channel, "realised": realised, "volume_ma": volume_ma,
        "advances": advances, "declines": declines, "breadth_ratio": breadth_ratio,
        "dispersion": dispersion, "sector_daily": sector_daily,
        "vix_level": vix_level, "vix_rank": vix_rank,
    }


def _health_backtest(series: dict[str, Any], name: str) -> dict[str, Any]:
    """Average forward index return after strong / neutral / weak health days."""
    close, health, valid = series["close"], series["health"], series["valid"]
    n = close.size
    buckets = (
        ("Strong (55+)", lambda h: h >= _STRONG),
        ("Neutral (35–54)", lambda h: (h >= _WEAK) & (h < _STRONG)),
        ("Weak (<35)", lambda h: h < _WEAK),
        ("All days (baseline)", lambda h: np.ones_like(h, dtype=bool)),
    )
    horizons = []
    for h in _BACKTEST_HORIZONS:
        usable = valid.copy()
        usable[max(0, n - h):] = False
        idx = np.flatnonzero(usable)
        if idx.size == 0:
            continue
        fwd = (close[idx + h] / close[idx] - 1.0) * 100.0
        rows = []
        for label, rule in buckets:
            mask = rule(health[idx])
            count = int(mask.sum())
            rows.append({
                "bucket": label,
                "days": count,
                "avg_return_pct": round(float(np.mean(fwd[mask])), 2) if count else None,
                "hit_rate_pct": round(float(np.mean(fwd[mask] > 0) * 100.0), 1) if count else None,
            })
        horizons.append({"horizon_days": h, "rows": rows})

    first = int(np.argmax(valid)) if valid.any() else 0
    summary = "Not enough history to test the score."
    if horizons:
        rows = {r["bucket"]: r for r in horizons[-1]["rows"]}
        strong, weak, base = rows["Strong (55+)"], rows["Weak (<35)"], rows["All days (baseline)"]
        h = horizons[-1]["horizon_days"]
        if strong["days"] and weak["days"]:
            edge = strong["avg_return_pct"] - weak["avg_return_pct"]
            summary = (
                f"Over the next {h} days, {name} returned {strong['avg_return_pct']:+.2f}% on average after strong-health days "
                f"versus {weak['avg_return_pct']:+.2f}% after weak-health days (baseline {base['avg_return_pct']:+.2f}%). "
                + ("In this history a high score lined up with better forward returns." if edge > 0
                   else "In this history weak-health days were followed by stronger rebounds (mean reversion), "
                        "so a low score marked dips that recovered rather than the start of deeper falls.")
            )
        elif base["days"]:
            summary = f"Health never reached both the strong and weak bands in this history, so the score cannot be compared yet (baseline {base['avg_return_pct']:+.2f}% over {h} days)."
    return {
        "from_time": int(series["times"][first]) if n else None,
        "to_time": int(series["times"][-1]) if n else None,
        "tested_days": int(valid.sum()),
        "horizons": horizons,
        "summary": summary,
        "note": "Each day's score uses only data up to that day. Forward windows overlap, so day counts overstate independent samples. Past behaviour does not guarantee future results.",
    }


def market_condition(symbol: str = "NIFTY 50", period: str = "Last 1 year") -> dict[str, Any]:
    """Score seven pillars of market health from real index, constituent and VIX history."""
    index = normalize_symbol(symbol)
    meta = lookup(index)
    window = bars_for_period(period)
    full = daily_history(index, bars=1500)
    if len(full) < _HEALTH_WARMUP + 30:
        return {"error": "Not enough index history to score market conditions."}

    series = _health_series(index, full)
    last = float(series["close"][-1])
    ema20, ema50 = float(series["ema20"][-1]), float(series["ema50"][-1])
    rsi, adx = float(series["rsi"][-1]), float(series["adx"][-1])
    macd_hist = float(series["macd_hist"][-1])
    channel_position = float(series["channel"][-1])
    realised = float(series["realised"][-1])
    advances, declines = int(series["advances"][-1]), int(series["declines"][-1])
    breadth_ratio = float(series["breadth_ratio"][-1])
    sector_dispersion = float(series["dispersion"][-1])
    sector_avg = series["sector_daily"][-1]
    vix_level, vix_rank = float(series["vix_level"][-1]), float(series["vix_rank"][-1])
    score_now = {k: int(v[-1]) for k, v in series["scores"].items()}
    breadth_score = score_now["Breadth"]

    vix_detail = (
        f"INDIA VIX {vix_level:.2f}, higher than {vix_rank:.0f}% of the last year's readings."
        if math.isfinite(vix_rank) else "No INDIA VIX reading for this date, so the pillar is held neutral at 50."
    )
    pillars = [
        {"pillar": "Trend", "score": score_now["Trend"], "detail": f"Close {last:,.0f} vs EMA20 {ema20:,.0f} / EMA50 {ema50:,.0f}, ADX {adx:.0f}."},
        {"pillar": "Momentum", "score": score_now["Momentum"], "detail": f"RSI {rsi:.0f}, MACD histogram {'positive' if macd_hist >= 0 else 'negative'}, {channel_position:.0f}% of the 20-bar channel."},
        {"pillar": "Volatility", "score": score_now["Volatility"], "detail": f"60-day realised volatility {realised:.1f}% annualised."},
        {"pillar": "Liquidity", "score": score_now["Liquidity"], "detail": f"Average traded volume {series['volume_ma'][-1]:,.0f} over the last 20 sessions."},
        {"pillar": "Breadth", "score": breadth_score, "detail": f"{advances} of {advances + declines} tracked constituents advanced in the latest session."},
        {"pillar": "Sector strength", "score": score_now["Sector strength"], "detail": f"Leadership spread of {sector_dispersion:.2f}% between the strongest and weakest tracked sector."},
        {"pillar": "Fear (VIX)", "score": score_now["Fear (VIX)"], "detail": vix_detail},
    ]
    health = int(series["health"][-1])

    start = max(int(np.argmax(series["valid"])), series["close"].size - window)
    health_history = [
        {"time": int(series["times"][i]), "health": int(series["health"][i]), "close": round(float(series["close"][i]), 2)}
        for i in range(start, series["close"].size)
    ]
    candles = series["close"].size - start

    leaders = sorted(sector_avg.items(), key=lambda kv: kv[1], reverse=True)
    observations: list[str] = []
    if last > ema20 and last > ema50:
        observations.append(f"{meta['name']} is holding above both its 20- and 50-period averages, which is the basic condition for an uptrend.")
    else:
        observations.append(f"{meta['name']} is trading below at least one of its 20/50-period averages, so the trend is not confirmed.")
    if rsi >= 70:
        observations.append(f"RSI at {rsi:.0f} is in overbought territory; momentum is extended rather than fresh.")
    elif rsi <= 30:
        observations.append(f"RSI at {rsi:.0f} is oversold, which can signal capitulation or an unfinished decline.")
    else:
        observations.append(f"RSI at {rsi:.0f} sits mid-range, so there is no momentum extreme to trade against.")
    if breadth_ratio >= 60:
        observations.append(f"Breadth is broad at {breadth_ratio:.0f}% of tracked constituents advancing, which usually makes a move more durable.")
    elif breadth_ratio <= 40:
        observations.append(f"Only {breadth_ratio:.0f}% of tracked constituents advanced, so participation is narrow behind the index.")
    else:
        observations.append(f"Breadth is mixed at {breadth_ratio:.0f}% advancing, which argues for patience rather than a directional bet.")
    if leaders:
        observations.append(f"{leaders[0][0]} leads the tracked sectors at {leaders[0][1]:+.2f}% for the session, with {leaders[-1][0]} weakest at {leaders[-1][1]:+.2f}%.")

    risks: list[str] = []
    if realised > 22:
        risks.append(f"Realised volatility of {realised:.1f}% is high; position sizes should be reduced and stops widened to fit the range.")
    if channel_position > 90:
        risks.append("Price is at the very top of its 20-bar channel, where new entries have poor room to run.")
    if breadth_score < 40:
        risks.append("Narrow breadth means the index can be carried by very few large constituents.")
    if adx < 18:
        risks.append(f"ADX at {adx:.0f} points to a range-bound tape where trend-following rules repeatedly get whipsawed.")
    if math.isfinite(vix_rank) and vix_rank >= 80:
        risks.append(f"INDIA VIX at {vix_level:.2f} is in the top {100 - vix_rank:.0f}% of its past year, so option markets are pricing elevated fear.")
    if not risks:
        risks.append("No volatility, breadth or positioning threshold is currently flashing a risk flag.")

    return {
        "symbol": index,
        "name": meta["name"],
        "period": period,
        "candles": candles,
        "health_score": health,
        "verdict": _band(health, ("Risk-off", "Cautious", "Balanced", "Constructive")),
        "pillars": pillars,
        "observations": observations,
        "risks": risks,
        "monitor": [
            f"Watch whether the index holds {ema20:,.0f} (20-period average) on a daily close.",
            f"Momentum warning: RSI crossing back below 50 from {rsi:.0f} would weaken the current read.",
            "Re-check breadth after the next index rebalance or a large F&O expiry.",
        ],
        "historical_context": (
            f"Scored on {candles} daily candles over {period} ({meta['name']}). "
            "The health score blends seven equally weighted pillars, so a single strong pillar cannot dominate the verdict."
        ),
        "sector_leaders": [{"sector": k, "change_pct": round(float(v), 2)} for k, v in leaders[:6]],
        "health_history": health_history,
        "backtest": _health_backtest(series, meta["name"]),
        "disclaimer": "Research diagnostics only. Not investment advice.",
    }


def _band_score(value: float, low: float, high: float) -> int:
    if high <= low:
        return 50
    ratio = (float(value) - low) / (high - low)
    return int(max(2, min(98, round(ratio * 100.0))))


# ──────────────────────────────────────────────────────────────────────────
# Model explanation (TreeSHAP)
# ──────────────────────────────────────────────────────────────────────────
FEATURE_LABELS = {
    "rsi": "RSI (14)", "macd": "MACD line", "macd_signal": "MACD signal", "macd_hist": "MACD histogram",
    "momentum10": "10-bar momentum", "momentum3": "3-bar momentum", "volatility10": "Realised volatility",
    "atr_pct": "ATR as % of price", "ema_spread_pct": "EMA 12/26 spread", "bb_position": "Bollinger position",
    "bb_width": "Bollinger width", "adx": "ADX (14)", "plus_di": "+DI", "minus_di": "−DI",
    "vwap_dev_pct": "VWAP deviation", "volume_z": "Volume z-score", "breakout_dist_pct": "Distance to 20-bar high",
    "ret_1": "1-bar return", "ret_5": "5-bar return",
}


def explain_prediction(symbol: str, period: str = "Last 2 years") -> dict[str, Any]:
    """Fit the direction model, then attribute the latest call with TreeSHAP."""
    from app.services.forecast import FEATURE_COLUMNS, MIN_SAMPLES, build_dataset

    resolved = normalize_symbol(symbol)
    candles = daily_history(resolved, period=period)
    if len(candles) < MIN_SAMPLES + 30:
        return {"error": "Not enough history to explain a model call for this symbol."}

    X, y, _, _ = build_dataset(candles)
    if X.shape[0] < MIN_SAMPLES:
        return {"error": "Not enough labelled samples to explain a model call."}

    feature_rows = X[:-1]
    feature_labels = y[:-1]
    latest = X[-1:]

    contributions = _treeshap_contributions(feature_rows, feature_labels, latest)
    if contributions is None:
        return {"error": "The explainability engine is unavailable for this model right now."}

    values, base_value = contributions
    probability = 1.0 / (1.0 + math.exp(-float(np.sum(values) + base_value)))
    probability = min(0.93, max(0.07, probability))

    rows = []
    for name, value in zip(FEATURE_COLUMNS, values):
        rows.append({
            "feature": name,
            "label": FEATURE_LABELS.get(name, name),
            "contribution": round(float(value), 4),
            "direction": "bullish" if value > 0 else "bearish" if value < 0 else "neutral",
        })
    rows.sort(key=lambda row: abs(row["contribution"]), reverse=True)

    drivers = [r for r in rows if r["contribution"] > 0][:5]
    headwinds = [r for r in rows if r["contribution"] < 0][:5]

    return {
        "symbol": resolved,
        "name": lookup(resolved)["name"],
        "period": period,
        "model": "XGBoost classifier (TreeSHAP)",
        "base_value": round(float(base_value), 4),
        "probability_up": round(probability * 100.0, 1),
        "direction": "UP" if probability >= 0.5 else "DOWN",
        "contributions": rows[:14],
        "drivers": drivers,
        "headwinds": headwinds,
        "samples": int(len(feature_rows)),
        "method": "Exact TreeSHAP values from the fitted booster (pred_contribs).",
        "disclaimer": "Model-generated research signal. Not a guarantee of future returns.",
    }


def _treeshap_contributions(X: np.ndarray, y: np.ndarray, sample: np.ndarray):
    """Exact SHAP values via the booster. Returns None when no booster is available."""
    try:
        import xgboost as xgb
    except Exception:
        return None
    try:
        model = xgb.XGBClassifier(
            n_estimators=120, max_depth=3, learning_rate=0.1, subsample=0.9,
            colsample_bytree=0.8, objective="binary:logistic", eval_metric="logloss",
            tree_method="hist", random_state=7,
        )
        model.fit(X, y)
        booster = model.get_booster()
        names = [str(i) for i in range(X.shape[1])]
        # Exact TreeSHAP values: one contribution per feature plus the bias term.
        shap = booster.predict(xgb.DMatrix(sample, feature_names=names), pred_contribs=True)
        row = np.asarray(shap, dtype=float)[0]
        return row[:-1], float(row[-1])
    except Exception:
        return None


# ──────────────────────────────────────────────────────────────────────────
# Research summary
# ──────────────────────────────────────────────────────────────────────────
def technical_summary(symbol: str, period: str = "Last 1 year") -> dict[str, Any]:
    resolved = normalize_symbol(symbol)
    candles = daily_history(resolved, period=period)
    if len(candles) < 60:
        return {"error": "Not enough history for a technical summary."}
    feat = compute_features(candles)
    close = float(feat["close"][-1])

    def safe(key: str, digits: int = 2) -> float | None:
        value = float(feat[key][-1])
        return round(value, digits) if math.isfinite(value) else None

    def safe_sma(period: int) -> float | None:
        value = float(sma(feat["close"], period)[-1])
        return round(value, 2) if math.isfinite(value) else None

    rets = _log_returns(candles)
    return {
        "symbol": resolved,
        "name": lookup(resolved)["name"],
        "close": round(close, 2),
        "sma20": safe_sma(20), "sma50": safe_sma(50), "sma200": safe_sma(200),
        "ema20": safe("ema20"), "ema50": safe("ema50"),
        "rsi": safe("rsi", 1), "macd": safe("macd", 3), "macd_signal": safe("macd_signal", 3), "macd_hist": safe("macd_hist", 3),
        "adx": safe("adx", 1), "atr": safe("atr"), "atr_pct": round(float(feat["atr"][-1]) / close * 100.0, 2) if close else None,
        "bb_upper": safe("bb_upper"), "bb_mid": safe("bb_mid"), "bb_lower": safe("bb_lower"),
        "support_20": safe("low20"), "resistance_20": safe("high20"),
        "vwap": safe("vwap"),
        "realised_vol_pct": round(float(np.std(rets, ddof=1) * math.sqrt(252) * 100.0), 2) if rets.size > 5 else None,
        "period": period,
        "candles": len(candles),
    }


def universe_sectors() -> list[dict[str, Any]]:
    sectors: dict[str, list[str]] = {}
    for symbol, meta in INSTRUMENTS.items():
        sectors.setdefault(meta["sector"], []).append(symbol)
    return sorted(
        [{"sector": name, "count": len(members), "symbols": sorted(members)[:12]} for name, members in sectors.items()],
        key=lambda row: row["count"], reverse=True,
    )


def clamp_symbols(symbols: Iterable[str], limit: int) -> list[str]:
    seen: list[str] = []
    for raw in symbols:
        resolved = normalize_symbol(str(raw))
        if resolved not in seen:
            seen.append(resolved)
        if len(seen) >= limit:
            break
    return seen