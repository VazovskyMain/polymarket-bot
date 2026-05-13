"""
Polymarket Portfolio Bot v3.1
Таблица позиций + подробные новые ставки
"""

import asyncio
import aiohttp
import json
from datetime import datetime
from anthropic import Anthropic
from portfolio_fetcher import fetch_portfolio

# ═══════════════════════════════════════════
# НАСТРОЙКИ — заполни свои ключи
# ═══════════════════════════════════════════
import os
TELEGRAM_TOKEN    = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID  = os.environ.get("TELEGRAM_CHAT_ID", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
WALLET_ADDRESS    = os.environ.get("WALLET_ADDRESS", "")

INTERVAL_MINUTES = 30
MIN_LIQUIDITY    = 5000
MAX_PRICE        = 0.08
MIN_PRICE        = 0.005

client = Anthropic(api_key=ANTHROPIC_API_KEY)

# ═══════════════════════════════════════════
# ФОРМАТИРОВАНИЕ ТАБЛИЦЫ ПОЗИЦИЙ
# ═══════════════════════════════════════════
def format_positions_table(positions: list) -> str:
    if not positions:
        return "Нет открытых позиций"

    lines = ["```"]
    lines.append(f"{'Ставка':<28} {'Сейчас':>7} {'%':>6} {'Выигрыш':>8}")
    lines.append("─" * 52)

    for p in positions:
        name = p['name'][:27]
        current = f"${p['current']:.2f}"
        pct = f"{p['change_pct']:+.0f}%"
        win = f"${p['to_win']:.0f}"

        # Иконка статуса
        if p['days_left'] <= 3:
            icon = "⚠️"
        elif p['change_pct'] >= 0:
            icon = "+"
        else:
            icon = "-"

        lines.append(f"{name:<28} {current:>7} {pct:>6} {win:>8}  {icon}")

    lines.append("─" * 52)
    total_current = sum(p['current'] for p in positions)
    total_win = sum(p['to_win'] for p in positions)
    lines.append(f"{'ИТОГО':<28} ${total_current:>6.2f} {'':>6} ${total_win:>7.0f}")
    lines.append("```")

    return "\n".join(lines)


def format_actions(actions_text: str) -> str:
    """Форматирует блок действий"""
    return actions_text


# ═══════════════════════════════════════════
# ПОЛУЧЕНИЕ РЫНКОВ
# ═══════════════════════════════════════════
async def fetch_markets():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://gamma-api.polymarket.com/markets",
                params={"active":"true","closed":"false","limit":200,
                        "order":"volume24hr","ascending":"false"}
            ) as resp:
                return await resp.json() if resp.status == 200 else []
    except:
        return []

def filter_markets(markets):
    good = []
    seen_categories = {}  # контроль диверсификации

    for m in markets:
        try:
            raw = m.get("outcomePrices","[]")
            prices = json.loads(raw) if isinstance(raw,str) else raw
            if len(prices) != 2: continue
            p = float(prices[0])
            if not (MIN_PRICE <= p <= MAX_PRICE): continue
            if float(m.get("liquidity",0)) < MIN_LIQUIDITY: continue
            if float(m.get("volume",0)) < 2000: continue

            # Категория рынка
            tags = m.get("tags", [])
            category = tags[0].get("label","other") if tags else "other"

            good.append({
                "question":  m.get("question","")[:70],
                "price_yes": p,
                "payout":    round(1/p, 1),
                "liquidity": round(float(m.get("liquidity",0))),
                "volume":    round(float(m.get("volume",0))),
                "category":  category,
                "end_date":  m.get("endDate","")[:10],
            })
        except:
            continue

    # Сортируем по ликвидности и берём топ 20 для анализа
    good.sort(key=lambda x: x["liquidity"], reverse=True)
    return good[:20]


# ═══════════════════════════════════════════
# АНАЛИЗ CLAUDE
# ═══════════════════════════════════════════
def analyze_with_claude(portfolio: dict, markets: list) -> str:
    pos = portfolio["positions"]
    pnl = portfolio["unrealized_pnl"]
    pnl_pct = (pnl/portfolio["total_invested"]*100) if portfolio["total_invested"] > 0 else 0

    # Детальный список позиций для Claude
    pos_text = "\n".join([
        f"  • {p['name']}: вложено ${p['invested']:.0f}, сейчас ${p['current']:.2f} "
        f"({p['change_pct']:+.0f}%), выиграю ${p['to_win']:.0f}, срок {p['deadline']}"
        + (" [СРОЧНО: истекает через " + str(p['days_left']) + " дн]" if p['days_left']<=5 else "")
        for p in pos
    ]) or "  Нет позиций"

    # Детальный список рынков для анализа
    markets_text = "\n".join([
        f"  • [{m['category']}] {m['question']}\n"
        f"    Шанс: {m['price_yes']*100:.1f}% | Выплата: x{m['payout']} | "
        f"Ликвидность: ${m['liquidity']:,} | Срок: {m['end_date']}"
        for m in markets
    ]) or "  Нет рынков"

    prompt = f"""Ты — личный аналитик по ставкам на Polymarket.

ДАТА: {datetime.now().strftime('%d.%m.%Y %H:%M')}

РЫНОЧНЫЙ КОНТЕКСТ:
• Война США/Израиль vs Иран — переговоры зашли в тупик
• Трамп летит к Си Цзиньпину — главная встреча недели
• BTC ~$85k | Нефть ~$100/барр | Powell под давлением Трампа
• FIFA World Cup 2026 начинается через месяц

ПОРТФЕЛЬ:
  Всего: ${portfolio['total']:.2f} | Кэш: ${portfolio['cash']:.2f}
  Вложено: ${portfolio['total_invested']:.2f} | Сейчас: ${portfolio['total_current']:.2f}
  P&L: ${pnl:+.2f} ({pnl_pct:+.1f}%) | Потенциал: ${portfolio['total_potential']:.0f}

МОИ ПОЗИЦИИ:
{pos_text}

ДОСТУПНЫЕ РЫНКИ (цена 0.5%-8%):
{markets_text}

ПРАВИЛА СИСТЕМЫ:
  Рост +100% → продать 25%
  Рост +300% → продать ещё 25%
  Срок ≤ 3 дней + убыток → продать всё
  Кэш на новые ставки: ${portfolio['cash']:.0f}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Напиши ответ строго в этом формате:

⚡ ЧТО ДЕЛАТЬ С ПОЗИЦИЯМИ

Для каждой позиции требующей действия:
🗑 ПРОДАТЬ | [название] | [причина 1 предложение]
💰 ПРОДАТЬ ПОЛОВИНУ | [название] | [причина]
✅ ДЕРЖАТЬ | [название] | [причина]
📈 ДОКУПИТЬ $X | [название] | [причина]

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📊 ОБЩАЯ ОЦЕНКА ПОРТФЕЛЯ
[3-4 предложения простым языком: что хорошо, что плохо, главный риск]

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🎯 НОВЫЕ СТАВКИ — выбери 5-6 лучших из списка рынков выше

Для КАЖДОЙ ставки пиши подробно:

🔹 [НАЗВАНИЕ СТАВКИ]
   💵 Ставлю: $[сумма] при шансе [%] → выиграю $[сумма]
   📅 Срок: [дата]
   🧠 Почему интересно: [2-3 предложения — реальное обоснование почему
      этот исход возможен, какие факторы за него работают, почему
      рынок может недооценивать этот сценарий]
   ⚠️ Риск: [что может пойти не так]

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

👀 ЗА ЧЕМ СЛЕДИТЬ СЕГОДНЯ

🔴 [Событие 1] → [конкретное действие]
🟡 [Событие 2] → [конкретное действие]
🟢 [Событие 3] → [конкретное действие]
🟡 [Событие 4] → [конкретное действие]

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Пиши чётко и по делу. Новые ставки должны быть из РАЗНЫХ категорий:
геополитика, крипто, спорт, политика, экономика."""

    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=2000,
        messages=[{"role":"user","content":prompt}]
    )
    return response.content[0].text


# ═══════════════════════════════════════════
# TELEGRAM
# ═══════════════════════════════════════════
async def send_telegram(text: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    chunks = [text[i:i+4000] for i in range(0, len(text), 4000)]
    async with aiohttp.ClientSession() as session:
        for chunk in chunks:
            try:
                resp = await session.post(url, json={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": chunk,
                    "parse_mode": "Markdown"
                })
                result = await resp.json()
                if not result.get("ok"):
                    # Если Markdown не работает — шлём без форматирования
                    clean = chunk.replace("```","").replace("*","").replace("_","")
                    await session.post(url, json={
                        "chat_id": TELEGRAM_CHAT_ID,
                        "text": clean
                    })
                    print("📨 Sent (plain)")
                else:
                    print("📨 OK")
            except Exception as e:
                print(f"❌ {e}")
            await asyncio.sleep(0.5)


async def check_commands(last_id: int) -> int:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates",
                params={"offset": last_id, "limit": 5}
            ) as resp:
                if resp.status != 200: return last_id
                data = await resp.json()
                for update in data.get("result", []):
                    last_id = update["update_id"] + 1
                    text = update.get("message", {}).get("text", "")

                    if text in ["/analyze", "/анализ"]:
                        await run_cycle()

                    elif text in ["/status", "/статус"]:
                        p = await fetch_portfolio(WALLET_ADDRESS)
                        pnl = p["unrealized_pnl"]
                        table = format_positions_table(p["positions"])
                        msg = (
                            f"💼 ПОРТФЕЛЬ [{datetime.now().strftime('%H:%M')}]\n\n"
                            f"Всего: ${p['total']:.2f} | Кэш: ${p['cash']:.2f}\n"
                            f"{'📈' if pnl>=0 else '📉'} P&L: ${pnl:+.2f} | "
                            f"Потенциал: ${p['total_potential']:.0f}\n\n"
                            f"{table}"
                        )
                        await send_telegram(msg)

                    elif text in ["/help", "/помощь"]:
                        await send_telegram(
                            "📖 КОМАНДЫ:\n\n"
                            "/analyze — полный анализ прямо сейчас\n"
                            "/status — таблица позиций\n"
                            "/help — эта подсказка\n\n"
                            f"⏱ Автоанализ каждые {INTERVAL_MINUTES} минут"
                        )
    except Exception as e:
        print(f"Команды: {e}")
    return last_id


# ═══════════════════════════════════════════
# ГЛАВНЫЙ ЦИКЛ
# ═══════════════════════════════════════════
async def run_cycle():
    print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Запускаю анализ...")

    portfolio, raw = await asyncio.gather(
        fetch_portfolio(WALLET_ADDRESS),
        fetch_markets()
    )
    markets = filter_markets(raw)
    pnl = portfolio["unrealized_pnl"]
    print(f"Портфель: ${portfolio['total']:.2f} | Кэш: ${portfolio['cash']:.2f} | Рынков: {len(markets)}")

    # Таблица позиций
    table = format_positions_table(portfolio["positions"])

    # Анализ Claude
    analysis = analyze_with_claude(portfolio, markets)

    # Собираем сообщение
    header = (
        f"🤖 *POLYMARKET {datetime.now().strftime('%H:%M %d.%m')}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💼 Всего: *${portfolio['total']:.2f}*   "
        f"💰 Кэш: *${portfolio['cash']:.2f}*\n"
        f"{'📈' if pnl>=0 else '📉'} P&L: *${pnl:+.2f}*   "
        f"🎯 Потенциал: *${portfolio['total_potential']:.0f}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📊 *МОИ ПОЗИЦИИ*\n"
        f"{table}\n\n"
    )

    footer = (
        f"\n━━━━━━━━━━━━━━━━━━━━━━\n"
        f"⏱ Следующий через {INTERVAL_MINUTES} мин\n"
        f"/analyze   /status   /help"
    )

    await send_telegram(header + analysis + footer)
    print("Отправлено!")


async def main():
    print("🤖 Polymarket Bot v3.1 запущен!")
    last_id = 0

    await send_telegram(
        "🤖 *Polymarket Bot v3.1 запущен!*\n\n"
        "Каждые 30 минут буду присылать:\n"
        "📊 Таблица всех позиций\n"
        "⚡ Что делать с каждой\n"
        "🎯 5-6 новых ставок с обоснованием\n"
        "👀 За чем следить сегодня\n\n"
        "Команды:\n"
        "/analyze — анализ сейчас\n"
        "/status — таблица позиций\n"
        "/help — помощь"
    )

    while True:
        last_id = await check_commands(last_id)
        await run_cycle()
        print(f"Жду {INTERVAL_MINUTES} минут...")
        await asyncio.sleep(INTERVAL_MINUTES * 60)


if __name__ == "__main__":
    asyncio.run(main())
