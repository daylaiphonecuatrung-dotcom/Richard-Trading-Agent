"""
Background Market Data Collector
=================================
Chạy ngầm, tự động thu thập 300 nến gần nhất mỗi 5 phút.
Lưu vào MemoryStore (RAM) để AI truy xuất tức thì.
"""

import asyncio
import time
from collections import defaultdict
from market_data.price_fetcher import build_market_json
from core.logger import setup_logger

logger = setup_logger("BGCollector")

# ── In-Memory Store ────────────────────────────────────────────────────────────
class MarketMemory:
    """
    Bộ nhớ thị trường tập trung.
    Lưu dữ liệu JSON của từng symbol, tự động cập nhật qua BackgroundCollector.
    """
    def __init__(self):
        self._data: dict = {}          # symbol → market_json
        self._timestamps: dict = {}    # symbol → last_updated
        self._lock = asyncio.Lock()

    async def update(self, symbol: str, data: dict):
        async with self._lock:
            self._data[symbol] = data
            self._timestamps[symbol] = time.time()
            logger.info(f"[Memory] Updated {symbol}: price={data.get('price')} candles={data.get('candles_count')}")

    def get(self, symbol: str) -> dict | None:
        return self._data.get(symbol.upper())

    def get_age_seconds(self, symbol: str) -> float:
        """Bao lâu rồi kể từ lần cập nhật cuối."""
        ts = self._timestamps.get(symbol.upper(), 0)
        return time.time() - ts

    def all_symbols(self) -> list[str]:
        return list(self._data.keys())


# Singleton: toàn bộ hệ thống dùng chung 1 instance
market_memory = MarketMemory()


# ── Background Collector ────────────────────────────────────────────────────────
class BackgroundCollector:
    """
    Task asyncio chạy nền, cập nhật dữ liệu thị trường mỗi INTERVAL giây.
    """
    INTERVAL = 300  # 5 phút

    def __init__(self, symbols: list[str] = None, dwx_client=None):
        self.symbols = [s.upper() for s in (symbols or ["BTCUSD", "XAUUSD", "ETHUSD", "EURUSD"])]
        self.dwx_client = dwx_client
        self._running = False
        self._task: asyncio.Task | None = None

    def start(self):
        """Khởi động collector trong background."""
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info(f"[BGCollector] Started — Theo doi: {self.symbols}")
        return self._task

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
        logger.info("[BGCollector] Stopped.")

    def add_symbol(self, symbol: str):
        symbol = symbol.upper()
        if symbol not in self.symbols:
            self.symbols.append(symbol)
            logger.info(f"[BGCollector] Added symbol: {symbol}")

    async def _collect_one(self, symbol: str):
        """Thu thập dữ liệu cho 1 symbol."""
        try:
            data = build_market_json(symbol, dwx_client=self.dwx_client)
            await market_memory.update(symbol, data)
        except Exception as e:
            logger.error(f"[BGCollector] Error {symbol}: {e}")

    async def _run_loop(self):
        """Vòng lặp chính: thu thập tất cả symbols rồi ngủ."""
        logger.info("[BGCollector] First collection starting...")
        # Thu thập ngay lần đầu
        for sym in self.symbols:
            await self._collect_one(sym)
            await asyncio.sleep(1)  # Không spam API

        while self._running:
            logger.info(f"[BGCollector] Sleeping {self.INTERVAL}s...")
            await asyncio.sleep(self.INTERVAL)
            for sym in self.symbols:
                if not self._running:
                    break
                await self._collect_one(sym)
                await asyncio.sleep(1)
