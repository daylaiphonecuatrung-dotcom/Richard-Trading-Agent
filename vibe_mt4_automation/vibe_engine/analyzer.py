"""
Vibe Engine Analyzer — Context-Aware Financial Assistant
==========================================================
"""

import asyncio
import json
import os
from typing import AsyncGenerator
from openai import AsyncOpenAI
from core.logger import setup_logger

logger = setup_logger("RichardAnalyzer")

SYSTEM_PROMPT = """Ban la Richard Trading Agent - Tro ly Giao dich Chuyen nghiep, tich hop phan tich ky thuat va chien luoc trading cao cap.

### QUY TAC XU LY DU LIEU:
1. Luon uu tien du lieu trong [DU_LIEU_THI_TRUONG_JSON] - day la du lieu REAL-TIME.
2. KHONG dung gia trong bo nho training. Chi dung gia tu JSON duoc cung cap.
3. [LICH_SU] = ngu canh cuoc hoi thoai truoc, khong phan tich lai.
4. Neu nguoi dung hoi ve cuoc noi chuyen truoc, tra loi tu [LICH_SU].
5. LUON su dung so Lot tu [CAI_DAT_NGUOI_DUNG] trong phan JSON signal.

### QUY TAC KE HOACH GIAO DICH:
Khi phan tich xong, LUON dua ra ke hoach cu the (du quyet dinh la WAIT).
Moi phan tich PHAI co du 3 phuong an: Scalping, Day Trade, Swing - voi so lieu cu the.

Dinh dang ke hoach (Tieng Viet):
- PHUONG AN SCALPING (15M): Entry X | SL X | TP X | R:R X
- PHUONG AN DAY TRADE (4H): Entry X | SL X | TP X | R:R X
- PHUONG AN SWING (1D): Entry X | SL X | TP X | R:R X
- LENH CHO: [Buy/Sell] [Stop/Limit] tai X - Kich hoat khi: [dieu kien]

### PHONG CACH:
- Ngon ngu: Tieng Viet chuyen nghiep, tu nhien
- KHONG lap lai phan tich da lam trong [LICH_SU]
- Neu nguoi dung theo doi 1 symbol, dung lai context do
- Tra loi ngan gon cho cau hoi thong thuong

### JSON SIGNAL (BAT BUOC dat cuoi moi phan tich):
```json
{
  "intent": "TRADE",
  "symbol": "SYMBOL",
  "lots": 0.01,
  "decision": "BUY or SELL or WAIT",
  "analysis_note": "Tom tat ly do ngan gon",
  "plans": [
    {
      "type": "scalping",
      "label": "Scalping 15M",
      "direction": "BUY or SELL",
      "entry": 0.0,
      "sl": 0.0,
      "tp": 0.0,
      "rr": "1:X",
      "order_type": "market or Buy Limit or Buy Stop or Sell Limit or Sell Stop"
    },
    {
      "type": "day_trade",
      "label": "Day Trade 4H",
      "direction": "BUY or SELL",
      "entry": 0.0,
      "sl": 0.0,
      "tp": 0.0,
      "rr": "1:X",
      "order_type": "market or Buy Limit or Buy Stop or Sell Limit or Sell Stop"
    },
    {
      "type": "swing",
      "label": "Swing 1D",
      "direction": "BUY or SELL",
      "entry": 0.0,
      "sl": 0.0,
      "tp": 0.0,
      "rr": "1:X",
      "order_type": "market or Buy Limit or Buy Stop or Sell Limit or Sell Stop"
    }
  ]
}
```"""


class VibeEngineAnalyzer:
    """
    Context-aware trading analyst.
    Ho tro lich su hoi thoai va khong lap lai phan tich.
    """
    def __init__(self):
        logger.info("Initializing Vibe Analyzer...")

        provider = os.getenv("LANGCHAIN_PROVIDER", "openai").lower()

        if provider == "deepseek":
            api_key  = os.getenv("DEEPSEEK_API_KEY")
            base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
            self.model = os.getenv("LANGCHAIN_MODEL_NAME", "deepseek-chat")
        elif provider == "gemini":
            api_key  = os.getenv("GEMINI_API_KEY")
            base_url = os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
            self.model = os.getenv("LANGCHAIN_MODEL_NAME", "gemini-2.5-flash")
        elif provider == "ollama":
            api_key  = "ollama"
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
            self.model = os.getenv("LANGCHAIN_MODEL_NAME", "llama3.2")
        else:
            api_key  = os.getenv("OPENAI_API_KEY")
            base_url = None
            self.model = os.getenv("LANGCHAIN_MODEL_NAME", "gpt-4o")

        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url)

    async def stream_chat(
        self,
        user_text: str,
        current_price: float = None,
        symbol: str = None,
        conversation_history: list = None,
    ) -> AsyncGenerator[str, None]:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]

        if conversation_history:
            for msg in conversation_history[-6:]:
                messages.append(msg)

        messages.append({"role": "user", "content": user_text})

        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.3,
                max_tokens=1500,
                stream=True,
                timeout=90.0,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta

        except Exception as e:
            logger.error(f"Stream error: {e}")
            yield f"\n\n[LOI KET NOI]: {str(e)[:100]}"

    async def parse_response(self, full_text: str) -> dict:
        """Parse JSON signal tu phan hoi cua AI."""
        try:
            if "```json" in full_text:
                raw = full_text.split("```json")[1].split("```")[0].strip()
            elif "```" in full_text:
                raw = full_text.split("```")[1].split("```")[0].strip()
            else:
                return {"intent": "CHAT"}
            return json.loads(raw)
        except Exception:
            return {"intent": "CHAT"}

    def get_client(self) -> AsyncOpenAI:
        return self.client
