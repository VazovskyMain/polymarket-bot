"""
Polymarket Auto Portfolio Fetcher
Автоматически получает данные портфеля по адресу кошелька
Endpoint: https://data-api.polymarket.com/positions?user={wallet}
"""

import asyncio
import aiohttp
from datetime import datetime


DATA_API = "https://data-api.polymarket.com"


async def fetch_portfolio(wallet_address: str) -> dict:
    """
    Получает портфель пользователя по адресу кошелька.
    Возвращает dict совместимый с PORTFOLIO в bot.py
    """
    async with aiohttp.ClientSession() as session:

        # 1. Получаем позиции
        positions_url = f"{DATA_API}/positions"
        params = {
            "user": wallet_address,
            "sizeThreshold": 0.01,
            "sortBy": "CURRENT",
            "sortDirection": "DESC",
            "limit": 100
        }

        async with session.get(positions_url, params=params) as resp:
            if resp.status != 200:
                raise Exception(f"Ошибка API: {resp.status}")
            raw_positions = await resp.json()

        # 2. Кэш считаем из позиций (Data API не всегда возвращает баланс)
        cash = 0.0
        try:
            value_url = f"{DATA_API}/value"
            async with session.get(value_url, params={"user": wallet_address}) as resp:
                if resp.status == 200:
                    cash_data = await resp.json()
                    # API может вернуть dict или list
                    if isinstance(cash_data, dict):
                        cash = float(cash_data.get("cashBalance", 0))
                    elif isinstance(cash_data, list) and len(cash_data) > 0:
                        cash = float(cash_data[0].get("cashBalance", 0))
        except Exception:
            cash = 0.0  # если не удалось получить — ставим 0

    # 3. Парсим позиции
    positions = []
    total_current = 0
    total_invested = 0
    total_potential = 0

    for p in raw_positions:
        try:
            current_value  = float(p.get("currentValue", 0))
            initial_value  = float(p.get("initialValue", 0))
            cash_pnl       = float(p.get("cashPnl", 0))
            percent_pnl    = float(p.get("percentPnl", 0))
            to_win         = float(p.get("size", 0))  # shares * $1 = potential win
            cur_price      = float(p.get("curPrice", 0))
            title          = p.get("title", "Unknown")[:60]
            end_date       = p.get("endDate", "")

            # Форматируем дедлайн
            if end_date:
                try:
                    dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
                    deadline = dt.strftime("%Y-%m-%d")
                    days_left = (dt.replace(tzinfo=None) - datetime.now()).days
                except:
                    deadline = end_date[:10]
                    days_left = 999
            else:
                deadline = "N/A"
                days_left = 999

            if current_value < 0.005:
                continue  # пропускаем мёртвые позиции

            positions.append({
                "name": title,
                "invested": round(initial_value, 2),
                "current": round(current_value, 2),
                "to_win": round(to_win, 2),
                "change_pct": round(percent_pnl, 1),
                "cash_pnl": round(cash_pnl, 2),
                "deadline": deadline,
                "days_left": days_left,
                "price_now": round(cur_price, 4),
            })

            total_current  += current_value
            total_invested += initial_value
            total_potential += to_win

        except Exception as e:
            print(f"Ошибка парсинга позиции: {e}")
            continue

    # Сортируем: сначала самые крупные
    positions.sort(key=lambda x: x["current"], reverse=True)

    total = cash + total_current

    return {
        "cash": round(cash, 2),
        "total": round(total, 2),
        "total_invested": round(total_invested, 2),
        "total_current": round(total_current, 2),
        "total_potential": round(total_potential, 2),
        "unrealized_pnl": round(total_current - total_invested, 2),
        "positions": positions,
        "updated_at": datetime.now().strftime("%H:%M %d.%m.%Y"),
        "wallet": wallet_address[:8] + "..." + wallet_address[-6:]
    }


def format_portfolio_summary(portfolio: dict) -> str:
    """Форматирует портфель для отображения"""
    p = portfolio
    pnl = p["unrealized_pnl"]
    pnl_emoji = "🟢" if pnl >= 0 else "🔴"

    lines = [
        f"💼 Портфель: ${p['total']:.2f}",
        f"💰 Кэш: ${p['cash']:.2f}",
        f"📊 Позиций: {len(p['positions'])}",
        f"{pnl_emoji} P&L: ${pnl:+.2f}",
        f"🎯 Потенциал: ${p['total_potential']:.0f}",
        f"🕐 Обновлено: {p['updated_at']}",
        "",
        "── ПОЗИЦИИ ──"
    ]

    for pos in p["positions"]:
        emoji = "🟢" if pos["change_pct"] >= 0 else "🔴"
        urgent = " ⚠️" if pos["days_left"] <= 3 else ""
        lines.append(
            f"{emoji} {pos['name'][:45]}\n"
            f"   ${pos['invested']:.0f}→${pos['current']:.2f} "
            f"({pos['change_pct']:+.0f}%) | "
            f"WIn:${pos['to_win']:.0f} | "
            f"{pos['deadline']}{urgent}"
        )

    return "\n".join(lines)


async def main():
    """Тест — запусти чтобы проверить"""
    wallet = input("Введи адрес кошелька Polymarket (0x...): ").strip()

    print("\n⏳ Загружаю портфель...")
    portfolio = await fetch_portfolio(wallet)

    print("\n" + "="*50)
    print(format_portfolio_summary(portfolio))
    print("="*50)
    print(f"\n✅ Найдено позиций: {len(portfolio['positions'])}")


if __name__ == "__main__":
    asyncio.run(main())
