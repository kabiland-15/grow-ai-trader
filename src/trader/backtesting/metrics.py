"""Comprehensive strategy performance metrics (gross/net P&L, Sharpe, Sortino, drawdown, etc.)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np

from trader.domain.models import TradeRecord


def compute_performance_metrics(
    trades: list[TradeRecord], initial_capital: float = 200_000.0
) -> dict[str, Any]:
    if not trades:
        return {
            "total_trades": 0,
            "gross_pnl": 0.0,
            "total_costs": 0.0,
            "net_pnl": 0.0,
            "return_pct": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "average_win": 0.0,
            "average_loss": 0.0,
            "expectancy": 0.0,
            "max_drawdown": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe_ratio": 0.0,
            "sortino_ratio": 0.0,
            "max_consecutive_losses": 0,
            "avg_holding_minutes": 0.0,
            "ambiguous_intrabar_trades": 0,
            "monthly_performance": {},
            "by_expiry": {},
            "by_regime": {},
            "equity_curve": [],
        }

    ordered = sorted(trades, key=lambda t: t.exit_time)
    net_pnls = [t.net_pnl for t in ordered]
    gross_pnl = round(sum(t.gross_pnl for t in ordered), 2)
    total_costs = round(sum(t.total_costs for t in ordered), 2)
    net_pnl = round(sum(net_pnls), 2)

    wins = [p for p in net_pnls if p > 0]
    losses = [p for p in net_pnls if p <= 0]
    win_rate = (len(wins) / len(net_pnls)) * 100.0
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    gross_win = sum(wins)
    gross_loss_abs = abs(sum(losses))
    profit_factor = (gross_win / gross_loss_abs) if gross_loss_abs > 0 else (99.9 if gross_win > 0 else 0.0)
    expectancy = sum(net_pnls) / len(net_pnls)

    # Equity curve & drawdown
    equity = initial_capital
    peak = initial_capital
    max_dd = 0.0
    max_dd_pct = 0.0
    equity_curve: list[dict[str, Any]] = []
    for t in ordered:
        equity += t.net_pnl
        peak = max(peak, equity)
        dd = peak - equity
        dd_pct = (dd / peak) * 100.0 if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        max_dd_pct = max(max_dd_pct, dd_pct)
        equity_curve.append(
            {
                "timestamp": t.exit_time.isoformat(),
                "equity": round(equity, 2),
                "drawdown": round(dd, 2),
                "trade_pnl": round(t.net_pnl, 2),
            }
        )

    # Consecutive losses
    max_consec = 0
    cur_consec = 0
    for p in net_pnls:
        if p <= 0:
            cur_consec += 1
            max_consec = max(max_consec, cur_consec)
        else:
            cur_consec = 0

    # Daily returns for Sharpe / Sortino
    daily_pnl: dict[str, float] = defaultdict(float)
    monthly_pnl: dict[str, float] = defaultdict(float)
    by_expiry: dict[str, float] = defaultdict(float)
    by_regime: dict[str, float] = defaultdict(float)

    for t in ordered:
        daily_pnl[t.exit_time.strftime("%Y-%m-%d")] += t.net_pnl
        monthly_pnl[t.exit_time.strftime("%Y-%m")] += t.net_pnl
        by_expiry[str(t.expiry_date or "UNKNOWN")] += t.net_pnl
        by_regime[t.market_regime] += t.net_pnl

    daily_rets = np.array([v / max(initial_capital, 1.0) for v in daily_pnl.values()], dtype=float)
    mean_ret = float(np.mean(daily_rets)) if len(daily_rets) else 0.0
    std_ret = float(np.std(daily_rets, ddof=1)) if len(daily_rets) > 1 else 0.0
    downside = daily_rets[daily_rets < 0]
    down_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0

    sharpe = (mean_ret / std_ret) * math.sqrt(252) if std_ret > 0 else 0.0
    sortino = (mean_ret / down_std) * math.sqrt(252) if down_std > 0 else 0.0

    avg_hold_min = sum(t.holding_seconds for t in ordered) / (len(ordered) * 60.0)
    ambiguous = sum(1 for t in ordered if t.ambiguous_intrabar)

    return {
        "total_trades": len(ordered),
        "gross_pnl": gross_pnl,
        "total_costs": total_costs,
        "net_pnl": net_pnl,
        "return_pct": round((net_pnl / initial_capital) * 100.0, 2),
        "win_rate": round(win_rate, 2),
        "profit_factor": round(profit_factor, 2),
        "average_win": round(avg_win, 2),
        "average_loss": round(avg_loss, 2),
        "expectancy": round(expectancy, 2),
        "max_drawdown": round(max_dd, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "sharpe_ratio": round(sharpe, 2),
        "sortino_ratio": round(sortino, 2),
        "max_consecutive_losses": max_consec,
        "avg_holding_minutes": round(avg_hold_min, 1),
        "ambiguous_intrabar_trades": ambiguous,
        "monthly_performance": {k: round(v, 2) for k, v in sorted(monthly_pnl.items())},
        "by_expiry": {k: round(v, 2) for k, v in sorted(by_expiry.items())},
        "by_regime": {k: round(v, 2) for k, v in sorted(by_regime.items())},
        "equity_curve": equity_curve,
    }
