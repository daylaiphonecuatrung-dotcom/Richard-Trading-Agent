"""
Vibe-Trading Pro — Market Data Engine
======================================
Luồng dữ liệu:
  1. Giá real-time: MT4 (ưu tiên) → OKX → YFinance
  2. OHLCV 300 nến: OKX API (crypto) / YFinance (forex/gold)
  3. Tính chỉ báo kỹ thuật: RSI, MA20, MA50, Bollinger Bands
  4. Đóng gói thành JSON chuẩn để gửi cho Agent tranh luận
"""

import json
import requests
import numpy as np
import pandas as pd
import yfinance as yf
from core.logger import setup_logger

logger = setup_logger("MarketEngine")

OKX_BASE = "https://www.okx.com/api/v5"

# ── Mapping sang OKX ───────────────────────────────────────────────────────────
OKX_INST_MAP = {
    "BTCUSD": "BTC-USDT", "ETHUSD": "ETH-USDT", "SOLUSD": "SOL-USDT",
    "BNBUSD": "BNB-USDT", "XRPUSD": "XRP-USDT", "LTCUSD": "LTC-USDT",
    "DOGEUSD": "DOGE-USDT", "ADAUSD": "ADA-USDT",
}

# ── Mapping sang YFinance ──────────────────────────────────────────────────────
YF_MAP = {
    "XAUUSD": "GC=F", "XAGUSD": "SI=F", "XTIUSD": "CL=F",
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "USDJPY": "USDJPY=X",
    "USDCHF": "USDCHF=X", "AUDUSD": "AUDUSD=X", "NZDUSD": "NZDUSD=X",
    "USDCAD": "USDCAD=X", "EURGBP": "EURGBP=X", "EURJPY": "EURJPY=X",
    "US30": "^DJI", "NAS100": "^IXIC", "SPX500": "^GSPC",
    "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD",
}


# ══════════════════════════════════════════════════════════════════════════════
# PHẦN 1: LẤY GIÁ REAL-TIME
# ══════════════════════════════════════════════════════════════════════════════

def _price_from_mt4(symbol: str, dwx) -> float | None:
    """Lấy giá Bid trực tiếp từ MT4."""
    if dwx is None:
        return None
    try:
        data = dwx.market_data.get(symbol, {})
        bid = data.get("bid") or data.get("Bid")
        if bid:
            return float(bid)
        # Tìm kiếm mở rộng
        for k, v in dwx.market_data.items():
            if symbol.upper() in k.upper():
                b = v.get("bid") or v.get("Bid")
                if b:
                    return float(b)
    except Exception as e:
        logger.warning(f"MT4 price error: {e}")
    return None


def _price_from_okx(symbol: str) -> float | None:
    """Lấy giá real-time từ OKX Public API."""
    inst_id = OKX_INST_MAP.get(symbol)
    if not inst_id:
        return None
    try:
        r = requests.get(f"{OKX_BASE}/market/ticker",
                         params={"instId": inst_id}, timeout=6)
        d = r.json()
        if d.get("code") == "0" and d.get("data"):
            return float(d["data"][0]["last"])
    except Exception as e:
        logger.warning(f"OKX price error: {e}")
    return None


def _price_from_yf(symbol: str) -> float | None:
    """Lấy giá từ Yahoo Finance (dự phòng)."""
    sym = YF_MAP.get(symbol, f"{symbol}=X")
    try:
        t = yf.Ticker(sym)
        hist = t.history(period="1d", interval="1m")
        if not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception as e:
        logger.warning(f"YF price error: {e}")
    return None


def get_realtime_price(symbol: str, dwx_client=None) -> dict:
    """
    Lấy giá real-time theo ưu tiên: MT4 → OKX → YFinance.
    Returns: {"price": float|None, "symbol": str}
    """
    symbol = symbol.upper().strip()

    price = _price_from_mt4(symbol, dwx_client)
    if price:
        return {"price": price, "symbol": symbol}

    price = _price_from_okx(symbol)
    if price:
        return {"price": price, "symbol": symbol}

    price = _price_from_yf(symbol)
    if price:
        return {"price": price, "symbol": symbol}

    logger.error(f"Không lấy được giá cho {symbol}")
    return {"price": None, "symbol": symbol}


# ══════════════════════════════════════════════════════════════════════════════
# PHẦN 2: LẤY 300 NẾN OHLCV
# ══════════════════════════════════════════════════════════════════════════════

def _candles_from_okx(symbol: str, bar: str = "1H", limit: int = 300) -> pd.DataFrame | None:
    """Lấy nến từ OKX (crypto). Luôn trả về cột chuẩn: open/high/low/close/volume."""
    inst_id = OKX_INST_MAP.get(symbol)
    if not inst_id:
        return None
    try:
        r = requests.get(f"{OKX_BASE}/market/candles",
                         params={"instId": inst_id, "bar": bar, "limit": str(limit)},
                         timeout=10)
        data = r.json()
        if data.get("code") != "0" or not data.get("data"):
            return None
        cols = ["ts", "open", "high", "low", "close", "vol", "volCcy", "volCcyQuote", "confirm"]
        df = pd.DataFrame(list(reversed(data["data"])), columns=cols)
        df["ts"] = pd.to_datetime(df["ts"].astype("int64"), unit="ms")
        df = df.set_index("ts")
        for c in ["open", "high", "low", "close", "vol"]:
            df[c] = df[c].astype(float)
        df = df.rename(columns={"vol": "volume"})
        logger.info(f"OKX candles OK: {symbol} — {len(df)} nến")
        return df[["open", "high", "low", "close", "volume"]]
    except Exception as e:
        logger.warning(f"OKX candle error: {e}")
    return None


def _candles_from_yf(symbol: str, period: str = "30d", interval: str = "1h") -> pd.DataFrame | None:
    """Lấy nến từ YFinance (forex, vàng, index). Chuẩn hóa cột."""
    sym = YF_MAP.get(symbol, f"{symbol}=X")
    try:
        t = yf.Ticker(sym)
        df = t.history(period=period, interval=interval)
        if df.empty:
            return None
        # history() trả về flat columns, không phải MultiIndex
        df = df.rename(columns={
            "Open": "open", "High": "high", "Low": "low",
            "Close": "close", "Volume": "volume"
        })
        logger.info(f"YF candles OK: {symbol} ({sym}) — {len(df)} nến")
        return df[["open", "high", "low", "close", "volume"]]
    except Exception as e:
        logger.warning(f"YF candle error: {e}")
    return None


def get_ohlcv(symbol: str, limit: int = 300, interval: str = "1h") -> pd.DataFrame | None:
    """Lấy OHLCV: OKX trước (crypto), YFinance sau (forex/gold). hỗ trợ interval: 1m, 5m, 15m, 1h"""
    symbol = symbol.upper()
    
    # Chuẩn hóa interval cho OKX và YFinance
    okx_bar = "1H"
    yf_interval = "1h"
    yf_period = "30d"
    
    if interval == "1m":
        okx_bar = "1m"; yf_interval = "1m"; yf_period = "1d"
    elif interval == "5m":
        okx_bar = "5m"; yf_interval = "5m"; yf_period = "2d"
    elif interval == "15m":
        okx_bar = "15m"; yf_interval = "15m"; yf_period = "7d"

    # Thử OKX trước (chỉ crypto)
    df = _candles_from_okx(symbol, bar=okx_bar, limit=limit)
    if df is not None and len(df) >= 30:
        return df

    # Fallback: YFinance
    df = _candles_from_yf(symbol, period=yf_period, interval=yf_interval)
    return df


# ══════════════════════════════════════════════════════════════════════════════
# PHẦN 3: TÍNH CHỈ BÁO KỸ THUẬT
# ══════════════════════════════════════════════════════════════════════════════

def compute_indicators(df: pd.DataFrame) -> dict:
    """Tính RSI, MA, Bollinger Bands từ DataFrame OHLCV."""
    if df is None or len(df) < 30:
        return {}

    close = df["close"]
    high  = df["high"]
    low   = df["low"]

    # RSI
    delta = close.diff()
    gain  = delta.clip(lower=0).rolling(14).mean()
    loss  = (-delta.clip(upper=0)).rolling(14).mean()
    rs    = gain / loss.replace(0, np.nan)
    rsi   = (100 - 100 / (1 + rs)).iloc[-1]

    # MA
    ma20 = close.rolling(20).mean().iloc[-1]
    ma50 = close.rolling(50).mean().iloc[-1] if len(df) >= 50 else None

    # Bollinger Bands
    bb_mid = close.rolling(20).mean()
    bb_std = close.rolling(20).std()
    bb_up  = (bb_mid + 2 * bb_std).iloc[-1]
    bb_low = (bb_mid - 2 * bb_std).iloc[-1]

    # ATR (Average True Range)
    hl  = high - low
    hc  = (high - close.shift()).abs()
    lc  = (low  - close.shift()).abs()
    tr  = pd.concat([hl, hc, lc], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().iloc[-1]

    # Mức hỗ trợ / kháng cự đơn giản (10 nến gần nhất)
    recent = df.tail(50)
    support    = float(recent["low"].min())
    resistance = float(recent["high"].max())

    last_close  = float(close.iloc[-1])
    prev_close  = float(close.iloc[-2])
    price_chg   = (last_close - prev_close) / prev_close * 100

    trend = "TĂNG" if (ma20 > (ma50 or ma20)) else "GIẢM"

    return {
        "rsi":        round(float(rsi), 2)  if not np.isnan(rsi)  else None,
        "ma20":       round(float(ma20), 4) if not np.isnan(ma20) else None,
        "ma50":       round(float(ma50), 4) if ma50 and not np.isnan(ma50) else None,
        "bb_upper":   round(float(bb_up),  4),
        "bb_lower":   round(float(bb_low), 4),
        "atr":        round(float(atr),    4) if not np.isnan(atr) else None,
        "support":    round(support,       4),
        "resistance": round(resistance,    4),
        "trend_ma":   trend,
        "price_change_pct": round(price_chg, 3),
    }


# ══════════════════════════════════════════════════════════════════════════════
# PHẦN 4: ĐÓNG GÓI JSON CHO AGENT
# ══════════════════════════════════════════════════════════════════════════════

def build_market_json(symbol: str, dwx_client=None, interval: str = "1h") -> dict:
    """
    Tính năng cốt lõi: Kết hợp giá RT và OHLCV để tạo JSON cho AI.
    """
    symbol = symbol.upper()
    
    # 1. Giá RT
    rt = get_realtime_price(symbol, dwx_client)
    price = rt["price"]
    
    # 2. OHLCV & Indicators
    df = get_ohlcv(symbol, limit=300, interval=interval)
    indicators = {}
    recent_candles = []

    if df is not None and not df.empty:
        # Nếu giá RT lấy được nhưng YF chậm, dùng giá OKX cho nến cuối
        indicators = compute_indicators(df)
        for idx, row in df.tail(20).iterrows():
            ts = idx.strftime("%m-%d %H:%M") if hasattr(idx, "strftime") else str(idx)
            recent_candles.append({
                "time":   ts,
                "open":   round(float(row["open"]),  4),
                "high":   round(float(row["high"]),  4),
                "low":    round(float(row["low"]),   4),
                "close":  round(float(row["close"]), 4),
                "volume": int(row["volume"]),
            })

    payload = {
        "symbol":        symbol,
        "price":         round(price, 4) if price else None,
        "candles_count": len(df) if df is not None else 0,
        "indicators":    indicators,
        "recent_candles": recent_candles,
    }
    logger.info(f"JSON payload: {symbol} | price={price} | candles={payload['candles_count']} | RSI={indicators.get('rsi')}")
    return payload


def get_market_context(symbol: str, dwx_client=None) -> str:
    """Trả về chuỗi context dạng text từ JSON payload (dùng cho Agent Open)."""
    data = build_market_json(symbol, dwx_client)
    if not data["price"]:
        return f"Không lấy được dữ liệu thị trường cho {symbol}."

    ind = data["indicators"]
    lines = [
        f"GIA_REALTIME: {data['price']}",
        f"SO_NEN_PHAN_TICH: {data['candles_count']}",
    ]
    if ind:
        lines += [
            f"RSI_14: {ind.get('rsi')}",
            f"MA20: {ind.get('ma20')} | MA50: {ind.get('ma50')}",
            f"BB_UPPER: {ind.get('bb_upper')} | BB_LOWER: {ind.get('bb_lower')}",
            f"ATR: {ind.get('atr')}",
            f"HO_TRO: {ind.get('support')} | KHANG_CU: {ind.get('resistance')}",
            f"XU_HUONG_MA: {ind.get('trend_ma')}",
            f"BIEN_DONG_GIA: {ind.get('price_change_pct')}%",
        ]
    if data["recent_candles"]:
        lines.append("\nNEN_GAN_NHAT (20 cay):")
        for c in data["recent_candles"][-10:]:
            lines.append(f"  {c['time']} | O:{c['open']} H:{c['high']} L:{c['low']} C:{c['close']}")

    return "\n".join(lines)
