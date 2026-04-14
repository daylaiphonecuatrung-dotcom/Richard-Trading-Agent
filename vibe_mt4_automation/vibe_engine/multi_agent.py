"""
Multi-Agent Debate Engine (Vibe-Trading Swarm)
================================================
5 Agent chuyên biệt, mỗi Agent có góc nhìn riêng.
Quy trình:
  Round 1: Mỗi Agent phân tích độc lập → ra ý kiến
  Round 2: Mỗi Agent đọc ý kiến của nhau → phản biện / đồng ý
  Final:   Lead Controller tổng hợp → kế hoạch giao dịch cuối
"""

import asyncio
import json
from openai import AsyncOpenAI
from core.logger import setup_logger

logger = setup_logger("MultiAgent")

AGENTS = [
    {
        "id": "technical",
        "name": "Technical Analyst",
        "emoji": "🕵️",
        "role": (
            "You are a strict Technical Analyst. Focus ONLY on chart patterns, "
            "candlestick formations, RSI divergences, MA crossovers, and Bollinger Band squeezes. "
            "Be specific about exact price levels."
        ),
    },
    {
        "id": "macro",
        "name": "Macro Advisor",
        "emoji": "🌍",
        "role": (
            "You are a Macro/Sentiment Advisor. Focus on market sentiment, funding rates, "
            "news catalysts, and broad market trends. Challenge the technical analyst if macro contradicts technicals."
        ),
    },
    {
        "id": "risk",
        "name": "Risk Manager",
        "emoji": "🛡",
        "role": (
            "You are a strict Risk Manager. Your priority is capital protection. "
            "Always calculate position sizing, R:R ratio, max drawdown. "
            "Push back hard if others suggest trades with R:R below 1.5."
        ),
    },
    {
        "id": "contrarian",
        "name": "Contrarian Trader",
        "emoji": "⚡",
        "role": (
            "You are a Contrarian Trader. Your job is to challenge the consensus. "
            "If everyone says BUY, argue for SELL or WAIT. Find the bear case. "
            "Look for hidden risks others missed."
        ),
    },
    {
        "id": "lead",
        "name": "Lead Controller",
        "emoji": "👨‍✈️",
        "role": (
            "You are the Lead Controller. You synthesize ALL agent views and make the FINAL call. "
            "You MUST output a concrete trading plan with: decision (BUY/SELL/WAIT), "
            "specific entry price, SL, TP (for scalping, day trade, AND swing). "
            "Always include pending order if conditions are not met."
        ),
    },
]


async def _call_agent(client: AsyncOpenAI, model: str, agent: dict, market_data: str, context: str = "") -> str:
    """Gọi 1 Agent và nhận phản hồi."""
    system = (
        f"{agent['role']}\n\n"
        "Always respond in Vietnamese. Be concise (max 3-4 sentences). "
        "Use specific numbers from the data provided."
    )
    user_msg = f"[DU_LIEU_THI_TRUONG]:\n{market_data}"
    if context:
        user_msg += f"\n\n[Y_KIEN_CAC_AGENT_KHAC]:\n{context}"

    response = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.6,
        max_tokens=600,  # Tăng lên cho Lead Controller có đủ chỗ viết kế hoạch
        timeout=45.0,
    )
    return response.choices[0].message.content.strip()


async def run_debate(
    client: AsyncOpenAI,
    model: str,
    market_json: dict,
    symbol: str,
    on_step=None,  # callback(step_text) để cập nhật Telegram ngay
    default_lot: float = 0.01,
) -> dict:
    """
    Chạy toàn bộ quá trình tranh luận 5 Agent.
    Returns: {
        "debate_log": str (full transcript),
        "final_plan": str (trading plan from Lead),
        "json_signal": dict (trade JSON nếu có)
    }
    """
    market_str = json.dumps(market_json, ensure_ascii=False)
    debate_log = []
    agent_views = {}  # agent_id → opinion text

    # ── ROUND 1: Mỗi Agent phân tích độc lập ────────────────────────────────
    if on_step:
        await on_step(f"📋 <b>ROUND 1: Phân tích độc lập</b>\n{'─'*20}")

    for agent in AGENTS[:4]:  # 4 agent đầu (Lead Controller ở Round 2)
        opinion = await _call_agent(client, model, agent, market_str)
        agent_views[agent["id"]] = opinion
        debate_log.append(f"{agent['emoji']} <b>{agent['name']}:</b>\n{opinion}")
        if on_step:
            await on_step(f"{agent['emoji']} <b>{agent['name']}:</b>\n<i>{opinion}</i>")
        await asyncio.sleep(0.5)

    # ── ROUND 2: Agent đọc ý kiến nhau và phản biện ──────────────────────────
    if on_step:
        await on_step(f"\n🔥 <b>ROUND 2: Tranh luận & Phản biện</b>\n{'─'*20}")

    # Contrarian phản biện Technical
    cross_context = (
        f"Technical Analyst nói: {agent_views.get('technical', '')}\n"
        f"Macro Advisor nói: {agent_views.get('macro', '')}"
    )
    rebut_contrarian = await _call_agent(client, model, AGENTS[3], market_str, context=cross_context)
    agent_views["contrarian_rebut"] = rebut_contrarian
    debate_log.append(f"⚡ <b>Contrarian phản biện:</b>\n{rebut_contrarian}")
    if on_step:
        await on_step(f"⚡ <b>Contrarian phản biện:</b>\n<i>{rebut_contrarian}</i>")

    # Risk Manager phản biện tất cả
    all_views = "\n".join([f"- {k}: {v}" for k, v in agent_views.items()])
    rebut_risk = await _call_agent(client, model, AGENTS[2], market_str, context=all_views)
    agent_views["risk_rebut"] = rebut_risk
    debate_log.append(f"🛡 <b>Risk Manager chốt rủi ro:</b>\n{rebut_risk}")
    if on_step:
        await on_step(f"🛡 <b>Risk Manager chốt rủi ro:</b>\n<i>{rebut_risk}</i>")

    # ── FINAL: Lead Controller tổng hợp ─────────────────────────────────────────────
    if on_step:
        await on_step(
            "🧠 <b>Lead Controller đang tổng hợp toàn bộ và soạn kế hoạch...</b>\n"
            "<i>(Bước này có thể mất 15-30 giây)</i>"
        )
    final_context = all_views + f"\nContrarian: {rebut_contrarian}\nRisk: {rebut_risk}"
    lead_agent = AGENTS[4]

    final_prompt = (
        f"{lead_agent['role']}\n\n"
        "Output format: Vietnamese. After your analysis, output a JSON block:\n"
        "```json\n"
        '{"intent":"TRADE","decision":"BUY|SELL|WAIT",'
        f'"symbol":"SYMBOL","lots":{default_lot},"sl":0.0,"tp":0.0,'
        '"entry_scalp":0.0,"entry_swing":0.0,"pending_order":"",'
        '"analysis_note":"..."}\n'
        "```"
    )
    lead_agent_custom = {**lead_agent, "role": final_prompt}
    final_opinion = await _call_agent(client, model, lead_agent_custom, market_str, context=final_context)
    debate_log.append(f"👨‍✈️ <b>Lead Controller — Kế hoạch cuối:</b>\n{final_opinion}")

    if on_step:
        # Xóa JSON khỏi phần hiển thị — chỉ show text phân tích
        display_final = final_opinion
        if "```json" in display_final:
            display_final = display_final.split("```json")[0].strip()
        elif "```" in display_final:
            display_final = display_final.split("```")[0].strip()
        if len(display_final) > 3000:
            display_final = display_final[:3000] + "..."
        await on_step(f"\n✅ <b>PHÁN QUYẾT CUỐI CÙNG</b>\n{'━'*20}\n{display_final}")

    # Parse JSON từ Lead
    signal = {}
    try:
        if "```json" in final_opinion:
            raw = final_opinion.split("```json")[1].split("```")[0].strip()
        elif "```" in final_opinion:
            raw = final_opinion.split("```")[1].split("```")[0].strip()
        else:
            raw = None
        if raw:
            signal = json.loads(raw)
    except Exception as e:
        logger.warning(f"JSON parse error from Lead: {e}")

    return {
        "debate_log": "\n\n".join(debate_log),
        "final_plan": final_opinion,
        "json_signal": signal,
    }
