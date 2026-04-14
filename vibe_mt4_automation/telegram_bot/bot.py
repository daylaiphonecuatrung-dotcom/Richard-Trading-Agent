"""
Vibe MT4 Bot — Richard Trading Agent
===================================
Tích hợp:
- Context-aware conversation (lịch sử chat)
- BackgroundCollector (lấy giá ngầm)
- Multi-Agent Debate (Hội đồng chuyên gia)
- Analysis History (lưu báo cáo)
"""

import os
import socket
import time
import asyncio
import json as json_lib
import re
import aiohttp

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.client.session.aiohttp import AiohttpSession

from core.config import config
from core.logger import setup_logger
from mt4_integration.mt4_executor import MT4Executor
from vibe_engine.analyzer import VibeEngineAnalyzer
from vibe_engine.multi_agent import run_debate
from vibe_engine.autonomous_agent import OpenclawAgent
from market_data.price_fetcher import build_market_json, get_realtime_price
from market_data.background_collector import BackgroundCollector, market_memory
from data.history_manager import save_analysis, load_recent, format_history_summary

logger = setup_logger("RichardBot")


# ── FSM States ─────────────────────────────────────────────────────────────────
class BotStates(StatesGroup):
    WAITING_FOR_SYMBOL = State()
    WAITING_FOR_LOT = State()
    WAITING_FOR_AUTO_SYMBOLS = State()
    WAITING_FOR_AUTO_DAILY_SL = State()
    WAITING_FOR_AUTO_DAILY_TP = State()
    WAITING_FOR_AUTO_TIMEFRAME = State()
    WAITING_FOR_SETTING_VALUE = State()


class IPv4Session(AiohttpSession):
    async def create_session(self) -> aiohttp.ClientSession:
        connector = aiohttp.TCPConnector(
            resolver=aiohttp.ThreadedResolver(), family=socket.AF_INET
        )
        return aiohttp.ClientSession(connector=connector)


dp = Dispatcher()
mt4 = MT4Executor()
analyzer = VibeEngineAnalyzer() # Core engine rebranded as Richard Agent internally

# Background collector (sẽ start khi bot chạy)
dwx_client = mt4.dwx if mt4.connected and hasattr(mt4, 'dwx') else None
bg_collector = BackgroundCollector(
    symbols=["BTCUSD", "XAUUSD", "ETHUSD", "EURUSD", "GBPUSD"],
    dwx_client=dwx_client
)

# bot_settings bi thay the boi ham load_settings() o tren


# ── Keyboards ──────────────────────────────────────────────────────────────────
def main_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(types.KeyboardButton(text="🚀 Agent Trading"))
    builder.add(types.KeyboardButton(text="💳 Tài khoản"))
    builder.add(types.KeyboardButton(text="⚙️ Cài đặt"))
    builder.adjust(1, 2)
    return builder.as_markup(resize_keyboard=True)


def trading_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(types.KeyboardButton(text="⚡ Agent Open"))
    builder.add(types.KeyboardButton(text="🤝 Multi Agent"))
    builder.add(types.KeyboardButton(text="🔙 Quay lại"))
    builder.adjust(2, 1)
    return builder.as_markup(resize_keyboard=True)


# ── Helper Functions ───────────────────────────────────────────────────────────
# Caching cho plans de tranh mat state khi restart hoac hoi message cu
CACHE_FILE = os.path.join(config.DATA_DIR, "bot_cache.json")

def load_cache():
    if not os.path.exists(CACHE_FILE): return {}
    try:
        with open(CACHE_FILE, "r") as f: return json_lib.load(f)
    except: return {}

def save_cache(cache_data):
    try:
        # Giu cache trong khoang 100 tin nhan gan nhat
        keys = sorted(cache_data.keys(), reverse=True)[:100]
        pruned = {k: cache_data[k] for k in keys}
        with open(CACHE_FILE, "w") as f: json_lib.dump(pruned, f)
    except: pass

def get_from_cache(msg_id, key):
    cache = load_cache()
    return cache.get(str(msg_id), {}).get(key)

def update_cache(msg_id, **kwargs):
    cache = load_cache()
    m_id = str(msg_id)
    if m_id not in cache: cache[m_id] = {}
    cache[m_id].update(kwargs)
    save_cache(cache)

def escape_html(text: str) -> str:
    if not text:
        return ""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

SETTINGS_FILE = os.path.join(config.DATA_DIR, "settings.json")

def load_settings():
    if not os.path.exists(SETTINGS_FILE): return {
        "default_lot": 0.01, "default_tp_pips": 200, "default_sl_pips": 100, 
        "trade_mode": "Manual", "auto_autonomous": False,
        "auto_symbols": "BTCUSD,XAUUSD", "auto_daily_sl": 50, "auto_daily_tp": 100,
        "auto_timeframe": "Scalping", "scan_interval": 300
    }
    try:
        with open(SETTINGS_FILE, "r") as f: 
            s = json_lib.load(f)
            # Fill defaults if missing
            defaults = {
                "auto_symbols": "BTCUSD,XAUUSD", "auto_daily_sl": 50, "auto_daily_tp": 100,
                "auto_timeframe": "Scalping", "scan_interval": 300
            }
            for k, v in defaults.items():
                if k not in s: s[k] = v
            return s
    except: return {
        "default_lot": 0.01, "default_tp_pips": 200, "default_sl_pips": 100, 
        "trade_mode": "Manual", "auto_autonomous": False,
        "auto_symbols": "BTCUSD,XAUUSD", "auto_daily_sl": 50, "auto_daily_tp": 100,
        "auto_timeframe": "Scalping", "scan_interval": 300
    }

def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w") as f: json_lib.dump(s, f)
    except: pass

bot_settings = load_settings()


def extract_symbol(text: str) -> str | None:
    upper = text.upper().strip()
    keyword_map = {
        "BITCOIN": "BTCUSD", "VÀNG": "XAUUSD", "GOLD": "XAUUSD",
        "ETHER": "ETHUSD", "DẦU": "XTIUSD", "OIL": "XTIUSD",
    }
    for kw, sym in keyword_map.items():
        if kw in upper:
            return sym
    found = re.findall(r'\b[A-Z]{3,6}\b', upper)
    valid = {
        "BTCUSD": "BTCUSD", "XAUUSD": "XAUUSD", "ETHUSD": "ETHUSD",
        "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY",
        "BTC": "BTCUSD", "ETH": "ETHUSD", "XAU": "XAUUSD",
        "EUR": "EURUSD", "GBP": "GBPUSD",
    }
    for s in found:
        if s in valid:
            return valid[s]
    return None


ANALYSIS_KEYWORDS = [
    "thi trường", "tín hiệu", "sóng", "breakout", "pullback",
]

SUB_PLAN_KEYWORDS = [
    "scalping", "phương án", "swing", "day trade", "lệnh chờ", "buy limit",
    "sell limit", "buy stop", "sell stop", "pending", "chi tiết", "giải thích",
    "cụ thể", "nói thêm", "mở rộng",
]

RE_ANALYSIS_KEYWORDS = [
    "phân tích lại", "thế nào rồi", "có kịch bản chưa", "cập nhật", "update", "co gi moi",
    "xem gium", "soi lai", "check lai", "re-analyze"
]

def is_analysis_request(text: str) -> bool:
    """Kiểm tra xem tin nhắn có phải yêu cầu phân tích mới/lại không."""
    lower = text.lower()
    return any(kw in lower for kw in RE_ANALYSIS_KEYWORDS)

def is_sub_plan_request(text: str) -> bool:
    """Nhận biết câu hỏi về kế hoạch con (scalping/swing/...) dựa trên phân tích cũ."""
    lower = text.lower()
    return any(kw in lower for kw in SUB_PLAN_KEYWORDS)


# ── Handlers ───────────────────────────────────────────────────────────────────
@dp.message(Command("start"))
async def start_handler(message: types.Message, state: FSMContext):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        await message.answer(f"Blocked! ID: {message.from_user.id}")
        return
    await state.clear()
    await state.update_data(conversation_history=[], last_symbol=None)
    await message.answer(
        "🤖 <b>Richard Trading Agent</b> sẵn sàng!\n\n"
        "Tôi là trợ lý giao dịch chuyên nghiệp của bạn.\n"
        "Hỏi tôi bất cứ điều gì về thị trường!",
        reply_markup=main_keyboard(),
        parse_mode="HTML"
    )


@dp.message(F.text == "💳 Tài khoản")
async def report_handler(message: types.Message):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        return
    acc = mt4.get_account_info()
    if acc.get("status") == "success":
        report = (
            "🏦 <b>TÀI KHOẢN MT4</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 Broker: <code>{acc['broker']}</code>\n"
            f"💰 Balance: <code>{acc['balance']}$</code>\n"
            f"📈 Equity: <code>{acc['equity']}$</code>\n"
            f"💵 Profit: <code>{acc['profit']}$</code>\n"
            f"🟢 Free Margin: <code>{acc['margin_free']}$</code>\n"
            f"📦 Lệnh mở: <code>{acc['open_trades']}</code>\n"
            "━━━━━━━━━━━━━━━━━━━━"
        )
        ikm = InlineKeyboardBuilder()
        ikm.add(types.InlineKeyboardButton(text="📜 Danh sách lệnh", callback_data="acc_list_orders"))
        ikm.add(types.InlineKeyboardButton(text="❌ Đóng tất cả", callback_data="acc_close_all"))
        ikm.adjust(1)
        await message.answer(report, parse_mode="HTML", reply_markup=ikm.as_markup())
    else:
        await message.answer(f"⚠️ MT4 chưa kết nối: {acc['message']}")


@dp.message(F.text == "⚙️ Cài đặt")
async def settings_handler(message: types.Message):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        return
    text = (
        "⚙️ <b>CÀI ĐẶT HỆ THỐNG</b>\n\n"
        f"📦 Lot mặc định: <code>{bot_settings['default_lot']}</code>\n"
        f"🔄 Chế độ nhấn: <b>{bot_settings['trade_mode']}</b>\n"
        f"🤖 Tự động (Openclaw): <b>{'BẬT ✅' if bot_settings.get('auto_autonomous') else 'TẮT ❌'}</b>\n"
        f"🛑 SL mặc định: <code>{bot_settings['default_sl_pips']} pips</code>\n"
        f"✅ TP mặc định: <code>{bot_settings['default_tp_pips']} pips</code>"
    )
    ikm = InlineKeyboardBuilder()
    ikm.add(types.InlineKeyboardButton(text="📦 Chỉnh số Lot", callback_data="set_lot"))
    ikm.add(types.InlineKeyboardButton(text="⚡ BẬT/TẮT Openclaw ⚡", callback_data="toggle_autonomous"))
    ikm.add(types.InlineKeyboardButton(text="🔄 Đổi chế độ Nhấn", callback_data="set_mode"))
    ikm.adjust(1)
    await message.answer(text, reply_markup=ikm.as_markup(), parse_mode="HTML")

@dp.callback_query(F.data == "toggle_autonomous")
async def toggle_autonomous(callback: types.CallbackQuery, state: FSMContext):
    if bot_settings.get("auto_autonomous"):
        # Turn OFF
        bot_settings["auto_autonomous"] = False
        save_settings(bot_settings)
        await callback.answer("Đã TẮT Openclaw Autonomous Mode!")
        await settings_handler(callback.message)
        await callback.message.delete()
    else:
        # Start Config Wizard for Turning ON
        await callback.message.answer(
            "🛡 <b>BẮT ĐẦU THIẾT LẬP OPENCLAW</b>\n\n"
            "Bước 1: Nhập danh sách cặp tiền muốn auto (cách nhau bởi dấu phẩy).\n"
            "Ví dụ: <code>BTCUSD, XAUUSD, EURUSD</code>",
            parse_mode="HTML"
        )
        await state.set_state(BotStates.WAITING_FOR_AUTO_SYMBOLS)
        await callback.answer()

@dp.message(BotStates.WAITING_FOR_AUTO_SYMBOLS)
async def auto_step_symbols(message: types.Message, state: FSMContext):
    bot_settings["auto_symbols"] = message.text.upper().replace(" ", "")
    await message.answer("✅ Đã nhận danh sách. \n\nBước 2: Mức <b>Chốt lỗ ngày ($)</b> là bao nhiêu? (Ví dụ: 50)")
    await state.set_state(BotStates.WAITING_FOR_AUTO_DAILY_SL)

@dp.message(BotStates.WAITING_FOR_AUTO_DAILY_SL)
async def auto_step_sl(message: types.Message, state: FSMContext):
    try:
        bot_settings["auto_daily_sl"] = float(message.text)
        await message.answer("✅ Đã nhận SL ngày. \n\nBước 3: Mục tiêu <b>Lợi nhuận ngày ($)</b> là bao nhiêu? (Ví dụ: 100)")
        await state.set_state(BotStates.WAITING_FOR_AUTO_DAILY_TP)
    except: await message.answer("Vui lòng nhập một số.")

@dp.message(BotStates.WAITING_FOR_AUTO_DAILY_TP)
async def auto_step_tp(message: types.Message, state: FSMContext):
    try:
        bot_settings["auto_daily_tp"] = float(message.text)
        ikm = InlineKeyboardBuilder()
        ikm.add(types.InlineKeyboardButton(text="Scalping M1 (HF Grinding)", callback_data="auto_tf:ScalpingM1"))
        ikm.add(types.InlineKeyboardButton(text="Scalping M5 (High Profit)", callback_data="auto_tf:ScalpingM5"))
        ikm.add(types.InlineKeyboardButton(text="Day Trade (4H)", callback_data="auto_tf:DayTrade"))
        ikm.add(types.InlineKeyboardButton(text="Swing (1D)", callback_data="auto_tf:Swing"))
        ikm.adjust(1)
        await message.answer("✅ Đã nhận TP ngày. \n\nBước cuối: Chọn <b>Khung thời gian chiến lược</b> ưu tiên:", reply_markup=ikm.as_markup())
        await state.set_state(BotStates.WAITING_FOR_AUTO_TIMEFRAME)
    except: await message.answer("Vui lòng nhập một số.")

@dp.callback_query(F.data.startswith("auto_tf:"))
async def auto_step_final(callback: types.CallbackQuery, state: FSMContext):
    tf = callback.data.split(":")[1]
    bot_settings["auto_timeframe"] = tf
    bot_settings["auto_autonomous"] = True
    bot_settings["scan_interval"] = 300 # 5 phút
    save_settings(bot_settings)
    
    summary = (
        "🚀 <b>OPENCLAW ĐÃ KÍCH HOẠT THÀNH CÔNG!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Symbols: <code>{bot_settings['auto_symbols']}</code>\n"
        f"🛡 Daily SL: <code>{bot_settings['auto_daily_sl']}$</code>\n"
        f"🎯 Daily TP: <code>{bot_settings['auto_daily_tp']}$</code>\n"
        f"⏱ Timeframe: <b>{tf}</b>\n"
        f"⚡ Tần suất quét: <b>5 phút / lần</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<i>Openclaw đã bắt đầu làm việc ngầm...</i>"
    )
    await state.set_state(None)
    await callback.message.answer(summary, parse_mode="HTML", reply_markup=main_keyboard())
    await callback.answer()

@dp.callback_query(F.data == "set_lot")
async def ask_for_lot(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("⌨️ Nhập số Lot mặc định mới (ví dụ: 0.02):")
    await state.set_state(BotStates.WAITING_FOR_LOT)
    await callback.answer()

@dp.message(BotStates.WAITING_FOR_LOT)
async def set_lot_handler(message: types.Message, state: FSMContext):
    try:
        val = float(message.text.strip())
        if val <= 0: raise ValueError
        bot_settings["default_lot"] = val
        save_settings(bot_settings)
        await state.set_state(None)
        await message.answer(f"✅ Đã cập nhật Lot mặc định thành: <b>{val}</b>", parse_mode="HTML", reply_markup=main_keyboard())
    except:
        await message.answer("❌ Lỗi: Vui lòng nhập một số hợp lệ lớn hơn 0 (ví dụ: 0.1).")


@dp.callback_query(F.data == "set_mode")
async def toggle_mode(callback: types.CallbackQuery):
    bot_settings["trade_mode"] = "Auto" if bot_settings["trade_mode"] == "Manual" else "Manual"
    save_settings(bot_settings)
    await callback.answer(f"Đã chuyển sang {bot_settings['trade_mode']}")
    await settings_handler(callback.message)
    await callback.message.delete()


@dp.message(F.text == "🚀 Agent Trading")
async def trading_menu_handler(message: types.Message):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        return
    await message.answer(
        "🛠 <b>CHỌN CHẾ ĐỘ TRADING</b>\n\n"
        "⚡ <b>Agent Open</b> — Phân tích nhanh, thực thi tức thì\n"
        "🤝 <b>Multi Agent</b> — 5 Agent tranh luận, kế hoạch tối ưu",
        reply_markup=trading_keyboard(),
        parse_mode="HTML"
    )


@dp.message(F.text == "🔙 Quay lại")
async def back_handler(message: types.Message):
    await message.answer("Menu chính:", reply_markup=main_keyboard())


@dp.message(F.text.in_(["⚡ Agent Open", "🤝 Multi Agent"]))
async def ask_for_symbol(message: types.Message, state: FSMContext):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        return
    mode = "Multi" if "Multi" in message.text else "Open"
    await state.update_data(trading_mode=mode)
    await message.answer(
        f"🔍 Nhập mã giao dịch <i>(BTCUSD, XAUUSD, EURUSD...)</i>:",
        reply_markup=types.ReplyKeyboardRemove(),
        parse_mode="HTML"
    )
    await state.set_state(BotStates.WAITING_FOR_SYMBOL)


@dp.message(BotStates.WAITING_FOR_SYMBOL)
async def symbol_input_handler(message: types.Message, state: FSMContext):
    raw = message.text.strip()
    symbol = extract_symbol(raw) or raw.upper()
    data = await state.get_data()
    mode = data.get("trading_mode", "Open")
    await state.update_data(last_symbol=symbol, last_mode=mode)
    await state.set_state(None)
    await process_ai_chat(message, state, f"Phân tích {symbol}", symbol=symbol, mode=mode)


# Status-check phrases (khi user hoi xem bot xong chua)
STATUS_CHECK = ["xong chua", "co chua", "xong roi chua", "done", "ket qua", "the nao", "kq",
                "phan tich xong", "dang xu ly", "sao chua xong", "lau vay", "co gi chua"]

def is_status_check(text: str) -> bool:
    lower = text.lower().replace("xửong", "xong").replace("ư", "u").replace("đ", "d")
    # Simple diacritics strip for matching
    normalized = ""
    for ch in lower:
        if ord(ch) > 127:
            normalized += "_"
        else:
            normalized += ch
    return any(kw in lower or kw in normalized for kw in STATUS_CHECK)


@dp.message()
async def general_chat_handler(message: types.Message, state: FSMContext):
    if message.from_user.id != config.ADMIN_ID and config.ADMIN_ID != 0:
        return
    text = (message.text or "").strip()
    if not text:
        return

    data = await state.get_data()

    # GUARD: Neu dang chay Multi-Agent debate -> chan re-entry
    if data.get("is_analyzing"):
        await message.answer(
            "⏳ <b>Hội đồng Richard đang họp, vui lòng chờ...</b>\n"
            "<i>Lead Controller đang tổng hợp kế hoạch, sẽ xong sau vài giây.</i>",
            parse_mode="HTML"
        )
        return

    # Status-check: user hỏi xem xong chưa (không phân tích lại)
    if is_status_check(text):
        last_sym = data.get("last_symbol", "")
        await message.answer(
            f"✅ <b>Sẵn sàng!</b> Hãy hỏi tôi bất cứ điều gì về {last_sym or 'thị trường'}.",
            parse_mode="HTML", reply_markup=main_keyboard()
        )
        return

    found_symbol = extract_symbol(text)
    last_symbol = data.get("last_symbol")
    last_analysis_time = data.get("last_analysis_time", 0)
    time_since_last = time.time() - last_analysis_time

    # Nếu có symbol trong tin nhắn → Ưu tiên phân tích (New Analysis)
    if found_symbol:
        if found_symbol != last_symbol:
            await state.update_data(last_symbol=found_symbol, last_analysis_time=time.time())
            await process_ai_chat(message, state, text, symbol=found_symbol)
        else:
            # Nếu trùng symbol cũ, chỉ phân tích lại nếu là yêu cầu rõ ràng hoặc đã lâu (3 phút)
            if is_analysis_request(text) or time_since_last > 180:
                await state.update_data(last_analysis_time=time.time())
                await process_ai_chat(message, state, text, symbol=found_symbol)
            else:
                # Nếu chỉ là hỏi han về symbol đó -> Chat context
                await process_ai_chat(message, state, text, symbol=None)
        return

    # Nếu KHÔNG có symbol trong tin nhắn
    if is_analysis_request(text) and last_symbol and time_since_last > 60:
        # User yêu cầu "phân tích lại đi" (không nói rõ symbol nào) -> Dùng last_symbol
        await state.update_data(last_analysis_time=time.time())
        await process_ai_chat(message, state, text, symbol=last_symbol)
        return

    # Mặc định: Phản hồi như trợ lý thông minh (Follow-up / Chat)
    await process_ai_chat(message, state, text, symbol=None)


# ── Account Management Callbacks ──────────────────────────────────────────────
@dp.callback_query(F.data == "acc_list_orders")
async def acc_list_orders(callback: types.CallbackQuery):
    orders = mt4.get_open_orders()
    if not orders:
        await callback.message.answer("📭 Hiện không có lệnh nào đang mở."); return
    
    text = "📜 <b>DANH SÁCH LỆNH ĐANG MỞ:</b>\n\n"
    ikm = InlineKeyboardBuilder()
    for o in orders:
        text += f"🔹 {o['symbol']} | {o['type']} | {o['lots']} lot | PnL: <b>{o['pnl']}$</b>\n"
        ikm.add(types.InlineKeyboardButton(text=f"❌ Đóng {o['symbol']} ({o['ticket']})", callback_data=f"close_tkt:{o['ticket']}"))
    
    ikm.adjust(1)
    await callback.message.answer(text, parse_mode="HTML", reply_markup=ikm.as_markup())

@dp.callback_query(F.data == "acc_close_all")
async def acc_close_all(callback: types.CallbackQuery):
    mt4.close_all_orders()
    await callback.message.answer("⚡ <b>Đã gửi lệnh ĐÓNG TẤT CẢ sang MT4!</b>", parse_mode="HTML")

@dp.callback_query(F.data.startswith("close_tkt:"))
async def acc_close_specific(callback: types.CallbackQuery):
    ticket = callback.data.split(":")[1]
    mt4.close_order(ticket)
    await callback.message.answer(f"✅ Đã gửi lệnh đóng ticket <code>{ticket}</code>", parse_mode="HTML")

# ── Core: process_ai_chat ──────────────────────────────────────────────────────
async def process_ai_chat(
    message: types.Message,
    state: FSMContext,
    user_text: str,
    symbol: str = None,
    mode: str = "Open"
):
    data = await state.get_data()
    conv_history = data.get("conversation_history", [])
    market_json = {}
    current_price = None

    # ── 1. Lấy dữ liệu thị trường ────────────────────────────────────────────
    if symbol:
        # Kiểm tra cache từ BackgroundCollector trước
        cached = market_memory.get(symbol)
        age = market_memory.get_age_seconds(symbol)

        if cached and age < 180:  # Dùng cache nếu mới hơn 3 phút
            market_json = cached
            status_src = "cache"
        else:
            loading_msg = await message.answer(
                "📡 <i>Đang tải dữ liệu thị trường...</i>", parse_mode="HTML"
            )
            try:
                market_json = build_market_json(symbol, dwx_client=dwx_client)
                # Cập nhật vào memory
                await market_memory.update(symbol, market_json)
                status_src = "live"
            except Exception as e:
                logger.error(f"Data load error: {e}")
                market_json = {}
            try:
                await loading_msg.delete()
            except:
                pass

        current_price = market_json.get("price")
        ind = market_json.get("indicators", {})
        candles = market_json.get("candles_count", 0)

        if current_price:
            status = (
                f"📊 <b>{symbol}</b> — <code>{current_price:,.4f}</code>\n"
                f"<i>{candles} nến | RSI: {ind.get('rsi', 'N/A')} | "
                f"Xu hướng: {ind.get('trend_ma', 'N/A')}</i>"
            )
            status_msg = await message.answer(status, parse_mode="HTML")

    # ── 2. Tải lịch sử phân tích gần đây để tránh lặp ───────────────────────
    history_ctx = ""
    if symbol:
        recent = load_recent(symbol, n=3)
        history_ctx = format_history_summary(recent)

    # ── 3. Xây dựng enriched prompt ─────────────────────────────────────────────
    enriched = user_text
    # Cung cap thiet lap hien tai de AI dung cho JSON
    enriched += f"\n\n[CAI_DAT_NGUOI_DUNG]:\n- Lot mặc định: {bot_settings['default_lot']}"
    
    if market_json:
        enriched += f"\n\n[DU_LIEU_THI_TRUONG_JSON]:\n{json_lib.dumps(market_json, ensure_ascii=False)}"
    if history_ctx:
        enriched += f"\n\n[LICH_SU]:\n{history_ctx}"

    # Nếu là câu hỏi về kế hoạch con, ép AI dựa vào kế hoạch đã có trong lịch sử
    if is_sub_plan_request(user_text) and conv_history:
        enriched = (
            f"[NHIEM_VU]: Người dùng hỏi: '{user_text}'.\n"
            f"Hãy DUA TREN ke hoach phan tich TRUOC DO trong [LICH_SU] để trả lời. "
            f"KHONG tạo phân tích mới hoặc đảo chiều. Chi tiết hóa phương án được yêu cầu.\n"
            f"\n{enriched}"
        )

    # ── 4. MULTI-AGENT DEBATE ──────────────────────────────────────────────────
    if mode == "Multi" and symbol and market_json:
        bg_collector.add_symbol(symbol)
        await state.update_data(is_analyzing=True)  # Chặn re-entry

        await message.answer(
            "🤝 <b>HỘI ĐỒNG PHÂN TÍCH — SWARM MODE</b>\n━━━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML"
        )
        messages_sent = []

        async def on_step(text: str):
            try:
                msg = await message.answer(text, parse_mode="HTML")
                messages_sent.append(msg)
            except Exception as e:
                logger.warning(f"on_step send error: {e}")

        final_plan = ""
        signal = {}
        try:
            result = await asyncio.wait_for(
                run_debate(
                    client=analyzer.get_client(),
                    model=analyzer.model,
                    market_json=market_json,
                    symbol=symbol,
                    on_step=on_step,
                    default_lot=bot_settings["default_lot"]
                ),
                timeout=180.0
            )
            final_plan = result["final_plan"]
            signal = result.get("json_signal", {})
        except asyncio.TimeoutError:
            await message.answer(
                "⚠️ <b>Hội đồng hết thời gian (3 phút)!</b>\n"
                "Lead Controller không kịp tổng hợp. Vui lòng thử lại bằng <b>Agent Open</b>.",
                parse_mode="HTML", reply_markup=main_keyboard()
            )
            return
        except Exception as e:
            logger.error(f"Debate error: {e}")
            await message.answer(
                f"❌ <b>Lỗi debate:</b> {escape_html(str(e)[:100])}",
                parse_mode="HTML", reply_markup=main_keyboard()
            )
            return
        finally:
            await state.update_data(is_analyzing=False)

        # Lưu lịch sử
        if final_plan:
            save_analysis(symbol, "Multi", user_text, final_plan, market_json)

        # Cập nhật hội thoại
        conv_history.append({"role": "user", "content": user_text})
        conv_history.append({"role": "assistant", "content": final_plan[:800]})
        await state.update_data(conversation_history=conv_history[-10:])

        # Hiển thị kết quả + nút chọn phương án
        plans = signal.get("plans", [])
        if signal.get("intent") == "TRADE" and plans:
            await _show_plans_buttons(message, state, signal)
        elif signal.get("intent") == "TRADE" and signal.get("decision") in ["BUY", "SELL"]:
            await _show_trade_confirm(message, state, signal)
        else:
            await message.answer("✨ Hội đồng hoàn thành! Hỏi thêm nếu cần.", reply_markup=main_keyboard())
        return

    # ── 5. AGENT OPEN: Stream AI ──────────────────────────────────────────────
    bg_collector.add_symbol(symbol or "")
    thinking_msg = await message.answer("🧠 <b>Đang phân tích...</b>", parse_mode="HTML")

    full_text = ""
    last_update = 0

    try:
        async for chunk in analyzer.stream_chat(
            enriched,
            current_price=current_price,
            symbol=symbol,
            conversation_history=conv_history,
        ):
            full_text += chunk
            now = time.time()
            if now - last_update >= 1.5:
                try:
                    await thinking_msg.edit_text(
                        full_text[-3000:] + "\n\n⏳ Đang tính toán...",
                        parse_mode=None
                    )
                    last_update = now
                except:
                    pass

        # Ẩn JSON, hiển thị phần phân tích
        display = full_text
        if "```json" in display:
            display = display.split("```json")[0].strip()
        elif "```" in display:
            display = display.split("```")[0].strip()

        # Format HTML an toàn
        safe = escape_html(display)
        safe = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', safe)
        safe = safe or "✅ Hoàn tất."

        await thinking_msg.edit_text(safe, parse_mode="HTML")

    except Exception as e:
        logger.error(f"Stream error: {e}")
        try:
            await thinking_msg.edit_text(f"Lỗi: {escape_html(str(e))[:100]}", parse_mode="HTML")
        except:
            pass
        return

    # Lưu lịch sử
    if symbol:
        save_analysis(symbol, "Open", user_text, full_text, market_json)

    # Cập nhật conversation history
    conv_history.append({"role": "user", "content": user_text[:500]})
    conv_history.append({"role": "assistant", "content": full_text[:800]})
    await state.update_data(conversation_history=conv_history[-10:])

    # Parse va xu ly tin hieu giao dich
    signal = await analyzer.parse_response(full_text)
    plans = signal.get("plans", [])

    if signal.get("intent") == "TRADE" and plans:
        # Co mang 3 plans -> Hien nut chon phuong an
        await _show_plans_buttons(message, state, signal)
    elif signal.get("intent") == "TRADE" and signal.get("decision") in ["BUY", "SELL"]:
        # Fallback: signal cu voi 1 lenh
        await _show_trade_confirm(message, state, signal)
    else:
        await message.answer("✨ Hỏi thêm nếu cần!", reply_markup=main_keyboard())


# ── Plans Button Panel ──────────────────────────────────────────────────────────
PLAN_LABELS = {
    "scalping":  "📈 Scalping (15M)",
    "day_trade": "📊 Day Trade (4H)",
    "swing":     "🌊 Swing (1D)",
}

async def _show_plans_buttons(message, state, signal):
    plans = signal.get("plans", [])
    sym   = signal.get("symbol", "")
    note  = escape_html(signal.get("analysis_note", "")[:180])
    bar = "━" * 20
    summary = f"{bar}\n🎯 <b>CHỌ’N PHƯƠNG ÁN — {sym}</b>\n📝 <i>{note}</i>\n{bar}\n"
    for p in plans:
        t = p.get("type", ""); lbl = PLAN_LABELS.get(t, p.get("label", t.upper()))
        dirn = p.get("direction", ""); otyp = p.get("order_type", "market")
        arrow = "🟢" if dirn == "BUY" else "🔴"
        summary += f"{arrow} <b>{lbl}</b>: {otyp} {dirn} @ {p.get('entry')} | SL {p.get('sl')} | TP {p.get('tp')} | R:R {p.get('rr')}\n"
    summary += "\n<b>Nhấn nút để chọn phương án:</b>"
    await state.update_data(trade_info=signal, trade_plans=plans)
    
    ikm = InlineKeyboardBuilder()
    for i, p in enumerate(plans):
        t = p.get("type", f"plan_{i}"); lbl = PLAN_LABELS.get(t, p.get("label", t.upper()))
        dirn = p.get("direction", ""); arrow = "🟢" if dirn == "BUY" else "🔴"
        ikm.add(types.InlineKeyboardButton(text=f"{arrow} {lbl}", callback_data=f"plan_select:{i}"))
    ikm.add(types.InlineKeyboardButton(text="🤔 Suy nghĩ thêm", callback_data="trade_think"))
    ikm.adjust(1)
    
    sent_msg = await message.answer(summary, parse_mode="HTML", reply_markup=ikm.as_markup())
    
    # Save to persistent cache keyed by message_id
    update_cache(sent_msg.message_id, plans=plans, signal=signal)


@dp.callback_query(F.data.startswith("plan_select:"))
async def plan_selected(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.edit_reply_markup(reply_markup=None)
    msg_id = callback.message.message_id
    idx = int(callback.data.split(":")[1])
    
    data = await state.get_data()
    # Uu tien lay tu persistent cache
    plans = get_from_cache(msg_id, "plans") or data.get("trade_plans", [])
    signal = get_from_cache(msg_id, "signal") or data.get("trade_info", {})
    
    if not plans or idx >= len(plans):
        logger.warning(f"Plan selection failed: msg_id={msg_id}, idx={idx}, plans_count={len(plans)}")
        await callback.message.answer("⚠️ Lỗi: Không tìm thấy dữ liệu kế hoạch. Vui lòng phân tích lại.", reply_markup=main_keyboard())
        return
        
    plan = plans[idx]; sym = signal.get("symbol", ""); lots = signal.get("lots", bot_settings["default_lot"])
    dirn = plan.get("direction", "BUY"); entry = plan.get("entry", 0)
    sl = plan.get("sl", 0); tp = plan.get("tp", 0); rr = plan.get("rr", "?")
    otyp = plan.get("order_type", "market"); t = plan.get("type", "")
    lbl = PLAN_LABELS.get(t, plan.get("label", t.upper()))
    arrow = "🟢" if dirn == "BUY" else "🔴"; is_market = "market" in otyp.lower()
    bar = "━" * 20
    detail = (
        f"{bar}\n{arrow} <b>{lbl} — {dirn} {sym}</b>\n"
        + (f"<b>@ Market</b>" if is_market else f"<b>{otyp}</b> tại <code>{entry}</code>") + "\n"
        + f"🎯 Lot: <code>{lots}</code>\n🛑 SL: <code>{sl}</code> | ✅ TP: <code>{tp}</code> | R:R {rr}\n" + bar
    )
    plan_signal = {"symbol": sym, "decision": dirn, "lots": lots, "sl": sl, "tp": tp,
        "entry_type": "market" if is_market else "pending",
        "pending_order": otyp if not is_market else "", "pending_price": entry if not is_market else 0,
        "analysis_note": f"{lbl}: {dirn} {sym}"}
    await state.update_data(trade_info=plan_signal)
    
    if bot_settings["trade_mode"] == "Auto":
        await callback.message.answer(detail + f"\n\n⚡ <b>AUTO: Đang đặt {'lệnh ngay' if is_market else otyp}...</b>", parse_mode="HTML")
        mt4.place_order(
            sym, 
            dirn if is_market else otyp, 
            lots, sl, tp, 
            price=0 if is_market else entry
        )
        await callback.message.answer("✅ Đã đẩy lệnh sang MT4!", reply_markup=main_keyboard())
        return

    ikm2 = InlineKeyboardBuilder()
    btn_txt = f"{arrow} Xác nhận {dirn} ngay" if is_market else f"⏳ Đặt {otyp} tại {entry}"
    btn_cb  = "trade_market" if is_market else "trade_pending"
    ikm2.add(types.InlineKeyboardButton(text=btn_txt, callback_data=btn_cb))
    ikm2.add(types.InlineKeyboardButton(text="❌ Huỷ", callback_data="trade_think"))
    ikm2.adjust(1)
    sent_msg = await callback.message.answer(detail, parse_mode="HTML", reply_markup=ikm2.as_markup())
    update_cache(sent_msg.message_id, signal=plan_signal)


# ── Trade Confirmation — Smart Button Panel ──────────────────────────────
async def _show_trade_confirm(message: types.Message, state: FSMContext, signal: dict):
    decision  = signal.get("decision", "BUY")
    sym       = signal.get("symbol", "")
    lots      = signal.get("lots", bot_settings["default_lot"])
    sl        = signal.get("sl", 0)
    tp        = signal.get("tp", 0)
    note      = escape_html(signal.get("analysis_note", "")[:200])
    pending   = signal.get("pending_order", "")
    p_price   = signal.get("pending_price", 0)

    action_emoji  = "🟢" if decision == "BUY" else "🔴"
    pending_emoji = "⏳🟢" if decision == "BUY" else "⏳🔴"
    pending_label = f"Lệnh chờ {'Buy' if decision == 'BUY' else 'Sell'}"
    if pending:
        pending_label += f" ({pending} @ {p_price})"

    summary = (
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{action_emoji} <b>TÍN HIỆU: {decision} {sym}</b>\n"
        f"💰 Lot: <code>{lots}</code>\n"
        f"🛑 SL: <code>{sl}</code> | ✅ TP: <code>{tp}</code>\n"
        f"📝 <i>{note}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<b>Chọn hành động của bạn:</b>"
    )

    ikm = InlineKeyboardBuilder()
    ikm.add(types.InlineKeyboardButton(
        text=f"{action_emoji} Vào lệnh ngay ({decision})",
        callback_data="trade_market"
    ))
    ikm.add(types.InlineKeyboardButton(
        text=f"{pending_emoji} {pending_label}",
        callback_data="trade_pending"
    ))
    ikm.add(types.InlineKeyboardButton(
        text="🤔 Suy nghĩ thêm",
        callback_data="trade_think"
    ))
    ikm.adjust(1)

    await state.update_data(trade_info=signal)

    if bot_settings["trade_mode"] == "Auto":
        is_market = signal.get("entry_type", "market") == "market"
        order_type = decision if is_market else signal.get("pending_order", decision)
        price = 0 if is_market else signal.get("pending_price", 0)

        await message.answer(
            summary + f"\n\n⚡ <b>AUTO MODE: Đang đặt {order_type} {sym}...</b>",
            parse_mode="HTML"
        )
        mt4.place_order(sym, order_type, lots, sl, tp, price=price)
        await message.answer("✅ Đã đẩy lệnh sang MT4!", reply_markup=main_keyboard())
    else:
        sent_msg = await message.answer(summary, parse_mode="HTML", reply_markup=ikm.as_markup())
        TRADE_INFO_CACHE[sent_msg.message_id] = signal


@dp.callback_query(F.data == "trade_market")
async def exec_market_order(callback: types.CallbackQuery, state: FSMContext):
    """Vào lệnh ngay theo giá thị trường."""
    await callback.message.edit_reply_markup(reply_markup=None)
    msg_id = callback.message.message_id
    data = await state.get_data()
    t = get_from_cache(msg_id, "signal") or data.get("trade_info", {})
    
    if not t:
        await callback.message.answer("⚠️ Lỗi: Không tìm thấy tín hiệu. Vui lòng phân tích lại.", reply_markup=main_keyboard())
        return
    res = mt4.place_order(
        str(t.get("symbol", "")), 
        str(t.get("decision", "BUY")),
        float(t.get("lots", 0.01)), 
        float(t.get("sl", 0)), 
        float(t.get("tp", 0))
    )
    if res["status"] == "success":
        await callback.message.answer("✅ <b>KHỚP LỆNH THÀNH CÔNG!</b>", parse_mode="HTML", reply_markup=main_keyboard())
    else:
        await callback.message.answer(f"❌ Lỗi: {escape_html(res['message'])}", parse_mode="HTML", reply_markup=main_keyboard())
    await state.update_data(trade_info=None)


@dp.callback_query(F.data == "trade_pending")
async def exec_pending_order(callback: types.CallbackQuery, state: FSMContext):
    """Đặt lệnh chờ (Pending Order)."""
    await callback.message.edit_reply_markup(reply_markup=None)
    msg_id = callback.message.message_id
    data = await state.get_data()
    t = get_from_cache(msg_id, "signal") or data.get("trade_info", {})
    
    if not t:
        await callback.message.answer("⚠️ Lỗi: Không tìm thấy tín hiệu. Vui lòng phân tích lại.", reply_markup=main_keyboard())
        return
    decision = t.get("decision", "BUY")
    sym      = t.get("symbol", "")
    p_price  = t.get("pending_price", 0) or t.get("entry", 0) or t.get("entry_scalp", 0)
    pending  = t.get("pending_order", f"{'Buy' if decision=='BUY' else 'Sell'} Limit")

    if not p_price:
        await callback.message.answer(
            "⚠️ Không có giá đặt lệnh chờ. Vui lòng nhập thủ công vào MT4.",
            reply_markup=main_keyboard()
        )
        return

    # Thực thi lệnh qua MT4
    try:
        f_price = float(p_price)
        f_sl = float(t.get('sl', 0))
        f_tp = float(t.get('tp', 0))
        f_lots = float(t.get('lots', 0.01))
    except (ValueError, TypeError):
        await callback.message.answer("❌ Lỗi dữ liệu giá/lot không hợp lệ.", reply_markup=main_keyboard())
        return

    res = mt4.place_order(
        sym, pending, f_lots, f_sl, f_tp, price=f_price
    )

    if res["status"] == "success":
        result_text = (
            f"✅ <b>ĐÃ ĐẶT LỆNH CHỜ THÀNH CÔNG</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 Loại: <code>{pending}</code>\n"
            f"💱 Symbol: <code>{sym}</code>\n"
            f"💰 Giá đặt: <code>{p_price}</code>\n"
            f"🛑 SL: <code>{t.get('sl', 0)}</code> | ✅ TP: <code>{t.get('tp', 0)}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"<i>Lệnh đã được gửi sang terminal MT4.</i>"
        )
    else:
        result_text = f"❌ <b>LỖI KHI ĐẶT LỆNH:</b>\n{res['message']}"

    await callback.message.answer(result_text, parse_mode="HTML", reply_markup=main_keyboard())


@dp.callback_query(F.data == "trade_think")
async def trade_think_more(callback: types.CallbackQuery):
    """Huỷ, quay lại suy nghĩ."""
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "🤔 <b>Đã huỷ.</b> Hỏi tôi thêm hoặc đợi tín hiệu tốt hơn nhé!",
        parse_mode="HTML",
        reply_markup=main_keyboard()
    )


# ── Bot Startup ────────────────────────────────────────────────────────────────
async def start_bot():
    session = IPv4Session()
    bot = Bot(token=config.BOT_TOKEN, session=session)

    # Khởi động BackgroundCollector
    bg_task = bg_collector.start()
    logger.info("BackgroundCollector started.")

    # Khởi động Openclaw Autonomous Agent
    openclaw = OpenclawAgent(bot, bot_settings)
    openclaw.start()
    logger.info("Openclaw Autonomous Engine integrated.")

    try:
        await dp.start_polling(bot)
    finally:
        openclaw.stop()
        bg_collector.stop()
        await bot.session.close()

