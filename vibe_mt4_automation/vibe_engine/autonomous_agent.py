"""
Openclaw Autonomous Trading Engine (Pro Scalping Edition)
=========================================================
Hỗ trợ M1 (HF Grinding) và M5 (Strategic High Profit).
Tận dụng tối đa sức mạnh đa Agent với xác nhận đa khung thời gian.
"""

import asyncio
import time
import json
from datetime import datetime
from core.logger import setup_logger
from mt4_integration.mt4_executor import MT4Executor
from vibe_engine.multi_agent import run_debate
from vibe_engine.analyzer import VibeEngineAnalyzer
from market_data.price_fetcher import build_market_json
from core.config import config

logger = setup_logger("Openclaw")

class OpenclawAgent:
    def __init__(self, bot, bot_settings):
        self.bot = bot
        self.bot_settings = bot_settings
        self.executor = MT4Executor()
        self.analyzer = VibeEngineAnalyzer()
        
        self.daily_pnl = 0.0
        self.last_pnl_reset = datetime.now().date()
        
        self._running = False
        self._task = None

    def start(self):
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("Openclaw Pro Engine started.")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
        logger.info("Openclaw Pro Engine stopped.")

    def _reset_daily_stats_if_needed(self):
        today = datetime.now().date()
        if today > self.last_pnl_reset:
            self.daily_pnl = 0.0
            self.last_pnl_reset = today

    async def _run_loop(self):
        await asyncio.sleep(5)
        
        while self._running:
            if self.bot_settings.get("auto_autonomous"):
                self._reset_daily_stats_if_needed()
                
                sl_limit = self.bot_settings.get("auto_daily_sl", 50)
                tp_limit = self.bot_settings.get("auto_daily_tp", 100)
                
                if self.daily_pnl <= -sl_limit:
                    await self._notify(f"⚠️ <b>DỪNG:</b> Đã chạm StopLoss ngày (-{self.daily_pnl}$).")
                    await asyncio.sleep(1800) 
                    continue
                
                if self.daily_pnl >= tp_limit:
                    await self._notify(f"🎉 <b>MỤC TIÊU XONG:</b> Đã đạt TP ngày (+{self.daily_pnl}$).")
                    await asyncio.sleep(1800)
                    continue

                tf = self.bot_settings.get("auto_timeframe", "ScalpingM5")
                # Interval logic
                if "M1" in tf: interval = 60
                elif "M5" in tf: interval = 300
                else: interval = 900
                
                symbols = self.bot_settings.get("auto_symbols", "BTCUSD").split(",")
                for s in symbols:
                    symbol = s.strip()
                    if not symbol or not self._running or not self.bot_settings.get("auto_autonomous"):
                        break
                    
                    try:
                        await self._process_symbol(symbol, tf)
                    except Exception as e:
                        logger.error(f"Execution Error {symbol}: {e}")
                    
                    await asyncio.sleep(2)
                
                logger.info(f"Cycle finished ({tf}). Next in {interval}s")
                await asyncio.sleep(interval)
            else:
                await asyncio.sleep(30)

    async def _process_symbol(self, symbol, timeframe):
        logger.info(f"Scan Focus: {symbol} on {timeframe}")
        
        # 1. Fetch data for current TF
        api_interval = "5m" if "M5" in timeframe else ("1m" if "M1" in timeframe else "1h")
        market_json = build_market_json(symbol, dwx_client=self.executor.dwx, interval=api_interval)
        
        if not market_json or not market_json.get("price"):
            return

        # 2. Add MTF Context (Multi-Timeframe Confirmation)
        # Fetch H1 to see major trend
        h1_data = build_market_json(symbol, dwx_client=self.executor.dwx, interval="1h")
        mtf_context = f"Xu hướng H1: {h1_data['indicators'].get('trend_ma', 'N/A')} | RSI H1: {h1_data['indicators'].get('rsi', 'N/A')}"

        # 3. Learning & Strategy Inject
        history = self.executor.get_trade_history()
        recent = sorted(history, key=lambda x: x.get('close_time', 0), reverse=True)[:10]
        win_rate = (len([t for t in recent if t['pnl'] > 0]) / len(recent) * 100) if recent else 0
        
        learning = f"Lịch sử thắng: {win_rate}%.\n[STRATEGY]: {timeframe}\n[MTF]: {mtf_context}"
        
        if "M5" in timeframe:
            learning += "\n[REQUIREMENT]: Cần sự đồng thuận giữa M5 và H1. Chỉ vào lệnh khi xu hướng M5 trùng H1."
        elif "M1" in timeframe:
            learning += "\n[REQUIREMENT]: AGGRESSIVE. Chấp nhận rủi ro cao hơn để bào tiền liên tục."

        market_json["learning_context"] = learning

        await self._notify(f"🛡 <b>Openclaw Analysis: {symbol} ({timeframe})</b>\n📊 {mtf_context}\n<i>Đang vận hành toàn bộ công suất Agent...</i>")

        async def on_step(text):
            if any(x in text for x in ["✅ PHÁN QUYẾT", "🛡 Risk", "📋 ROUND"]):
                try: await self.bot.send_message(config.ADMIN_ID, text, parse_mode="HTML")
                except: pass

        # 4. SWARM DEBATE
        result = await run_debate(
            client=self.analyzer.get_client(),
            model=self.analyzer.model,
            market_json=market_json,
            symbol=symbol,
            on_step=on_step,
            default_lot=self.bot_settings.get("default_lot", 0.01)
        )

        signal = result.get("json_signal", {})
        decision = signal.get("decision", "WAIT")

        if decision in ["BUY", "SELL"]:
            price = market_json["price"]
            sl = signal.get("sl", 0)
            tp = signal.get("tp", 0)
            lots = self.bot_settings.get("default_lot", 0.01)
            
            # Execute
            res = self.executor.place_order(symbol, decision, lots, sl, tp, price=price)
            
            if res["status"] == "success":
                await asyncio.sleep(5)
                orders = self.executor.get_open_orders()
                verified = any(o['symbol'] == symbol for o in orders)
                
                if verified:
                    report = (
                        f"🚀 <b>STRATEGIC TRADE EXECUTED</b>\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"📈 <b>{decision} {symbol}</b> @ {price}\n"
                        f"🎯 Lot: {lots} | TF: {timeframe}\n"
                        f"🛡 SL: {sl} | ✅ TP: {tp}\n"
                        f"✨ Trạng thái: <b>Đã khớp MT4</b>\n"
                        f"━━━━━━━━━━━━━━━━━━━━"
                    )
                else:
                    report = f"⚠️ Lệnh {decision} {symbol} bị từ chối bởi Broker (có thể do SL quá gần hoặc thiếu ký quỹ)."
                await self._notify(report)
            else:
                await self._notify(f"❌ Lỗi vào lệnh: {res.get('message')}")
        else:
            logger.info(f"Openclaw {symbol}: WAIT (No confluence)")

    async def _notify(self, text):
        try:
            await self.bot.send_message(config.ADMIN_ID, text, parse_mode="HTML")
        except: pass
