import React, { useState } from 'react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiFetch } from '../api/client';
import { StatCard } from '../components/StatCard';

export const BacktestingPage: React.FC = () => {
  const [strategy, setStrategy] = useState('trend_following');
  const [days, setDays] = useState(12);
  const [slippage, setSlippage] = useState(5);
  const [useAi, setUseAi] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [validation, setValidation] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const runBt = async () => {
    setLoading(true);
    try {
      const data = await apiFetch('/api/v1/backtest/run', {
        method: 'POST',
        body: JSON.stringify({ strategy_name: strategy, num_days: days, slippage_bps: slippage, use_ai_filter: useAi }),
      });
      setRes(data);
    } finally {
      setLoading(false);
    }
  };

  const runVal = async () => {
    setLoading(true);
    try {
      const data = await apiFetch('/api/v1/backtest/validate', {
        method: 'POST',
        body: JSON.stringify({ strategy_name: strategy, num_days: days, slippage_bps: slippage, use_ai_filter: useAi }),
      });
      setValidation(data);
    } finally {
      setLoading(false);
    }
  };

  const m = res?.metrics;
  return (
    <>
      <div className="card">
        <h2>Event-Driven Backtesting &amp; Walk-Forward Validation</h2>
        <div className="row">
          <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            <option value="trend_following">Trend Following</option>
            <option value="breakout">Breakout</option>
            <option value="mean_reversion">Mean Reversion</option>
          </select>
          <input type="number" min={2} max={60} value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 80 }} />
          <span className="text-muted">days</span>
          <input type="number" min={0} max={50} value={slippage} onChange={(e) => setSlippage(Number(e.target.value))} style={{ width: 80 }} />
          <span className="text-muted">bps slip</span>
          <label className="row"><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI Research Filter</label>
          <button className="btn btn-primary" disabled={loading} onClick={runBt}>{loading ? 'Running...' : 'Run Backtest'}</button>
          <button className="btn" disabled={loading} onClick={runVal}>Walk-Forward &amp; Cost Sensitivity</button>
        </div>
      </div>

      {m && (
        <>
          <div className="banner-warn">{res.disclaimer}</div>
          <div className="grid-4">
            <StatCard label="Net P&L" value={`₹${m.net_pnl}`} tone={m.net_pnl >= 0 ? 'green' : 'red'} sub={`Gross ₹${m.gross_pnl} | Costs ₹${m.total_costs}`} />
            <StatCard label="Win Rate / PF" value={`${m.win_rate}% / ${m.profit_factor}`} sub={`${m.total_trades} trades | Exp ₹${m.expectancy}`} />
            <StatCard label="Max Drawdown" value={`₹${m.max_drawdown} (${m.max_drawdown_pct}%)`} tone="amber" sub={`Max consec losses: ${m.max_consecutive_losses}`} />
            <StatCard label="Sharpe / Sortino" value={`${m.sharpe_ratio} / ${m.sortino_ratio}`} sub={`Avg hold: ${m.avg_holding_minutes} min`} />
          </div>
          <div className="card">
            <h3>Equity Curve</h3>
            <div style={{ width: '100%', height: 260 }}>
              <ResponsiveContainer>
                <AreaChart data={m.equity_curve || []}>
                  <CartesianGrid stroke="#243242" strokeDasharray="3 3" />
                  <XAxis dataKey="timestamp" tickFormatter={(v) => String(v).slice(5, 10)} stroke="#8b9bb0" fontSize={11} />
                  <YAxis domain={['auto', 'auto']} stroke="#8b9bb0" fontSize={11} />
                  <Tooltip contentStyle={{ background: '#0d141d', border: '1px solid #243242' }} />
                  <Area type="monotone" dataKey="equity" stroke="#3b82f6" fill="rgba(59,130,246,0.18)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      )}

      {validation && (
        <div className="grid-2">
          <div className="card scroll-x">
            <h3>Walk-Forward Train / Out-of-Sample</h3>
            <table>
              <thead><tr><th>Split</th><th>Trades</th><th>Net P&amp;L</th><th>Win Rate</th><th>Sharpe</th><th>Max DD</th></tr></thead>
              <tbody>
                <tr><td>In-Sample ({validation.walk_forward.train_days.length}d)</td><td>{validation.walk_forward.in_sample.total_trades}</td><td>₹{validation.walk_forward.in_sample.net_pnl}</td><td>{validation.walk_forward.in_sample.win_rate}%</td><td>{validation.walk_forward.in_sample.sharpe_ratio}</td><td>₹{validation.walk_forward.in_sample.max_drawdown}</td></tr>
                <tr><td>Out-of-Sample ({validation.walk_forward.test_days.length}d)</td><td>{validation.walk_forward.out_of_sample.total_trades}</td><td>₹{validation.walk_forward.out_of_sample.net_pnl}</td><td>{validation.walk_forward.out_of_sample.win_rate}%</td><td>{validation.walk_forward.out_of_sample.sharpe_ratio}</td><td>₹{validation.walk_forward.out_of_sample.max_drawdown}</td></tr>
              </tbody>
            </table>
          </div>
          <div className="card scroll-x">
            <h3>Transaction-Cost / Slippage Sensitivity</h3>
            <table>
              <thead><tr><th>Slippage (bps)</th><th>Gross P&amp;L</th><th>Costs</th><th>Net P&amp;L</th><th>Win Rate</th></tr></thead>
              <tbody>
                {validation.cost_sensitivity.map((c: any) => (
                  <tr key={c.slippage_bps}>
                    <td>{c.slippage_bps}</td>
                    <td>₹{c.gross_pnl}</td>
                    <td>₹{c.total_costs}</td>
                    <td className={c.net_pnl >= 0 ? 'text-green' : 'text-red'}>₹{c.net_pnl}</td>
                    <td>{c.win_rate}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
};
