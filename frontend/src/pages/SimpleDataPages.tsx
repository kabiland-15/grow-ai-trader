import React, { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import { PriceOverlayChart } from '../components/PriceOverlayChart';
import { StatCard } from '../components/StatCard';

export const SimpleDataPages: React.FC<{ page: string; onRefreshOverview: () => void }> = ({
  page,
  onRefreshOverview,
}) => {
  const [data, setData] = useState<any>(null);
  const [msg, setMsg] = useState('');
  const [checks, setChecks] = useState({
    confirmed_risk_limits: false,
    confirmed_static_ip: false,
    confirmed_compliance: false,
    confirmed_broker_auth: false,
  });

  const load = async () => {
    setMsg('');
    const endpoints: Record<string, string> = {
      overview: '/api/v1/overview',
      live_market: '/api/v1/market/snapshot',
      options_chain: '/api/v1/market/option-chain',
      ai_research: '/api/v1/research/reports',
      strategies: '/api/v1/strategies',
      paper_trading: '/api/v1/trading/positions',
      live_trading: '/api/v1/overview',
      positions: '/api/v1/trading/positions',
      orders: '/api/v1/trading/orders',
      performance: '/api/v1/analytics/performance',
      risk: '/api/v1/risk/status',
      health: '/api/v1/health',
      audit: '/api/v1/audit/logs',
    };
    const ep = endpoints[page];
    if (ep) {
      const res = await apiFetch(ep);
      setData(res);
    }
  };

  useEffect(() => {
    load().catch((e) => setMsg(e.message));
  }, [page]);

  if (!data) return <div className="card">Loading {page.replace('_', ' ')}...</div>;

  if (page === 'overview') {
    const rs = data.replay_summary || {};
    return (
      <>
        <div className="grid-4">
          <StatCard label="Active Mode" value={data.mode} tone={data.mode === 'LIVE_AUTO' ? 'red' : 'amber'} sub={`LIVE_AUTO gate: ${data.live_auto_gate_env ? 'UNLOCKED' : 'LOCKED'}`} />
          <StatCard label="Replay Net P&L" value={`₹${(rs.total_pnl ?? 0).toFixed(2)}`} tone={(rs.total_pnl ?? 0) >= 0 ? 'green' : 'red'} sub={`${rs.trades_count ?? 0} simulated trades`} />
          <StatCard label="Kill Switch" value={data.kill_switch?.active ? 'ACTIVE' : 'READY'} tone={data.kill_switch?.active ? 'red' : 'green'} sub={`Reconciliation: ${data.reconciliation_ok ? 'OK' : 'BLOCKED'}`} />
          <StatCard label="AI Research" value={data.latest_research?.market_bias || 'STANDBY'} sub={data.research_status?.active_provider} />
        </div>
        <div className="card scroll-x">
          <h3>Registered Quantitative Strategies</h3>
          <table>
            <thead><tr><th>Strategy</th><th>Version</th><th>Enabled</th><th>Description</th></tr></thead>
            <tbody>
              {(data.strategies || []).map((st: any) => (
                <tr key={st.name}><td>{st.name}</td><td>{st.version}</td><td><span className={`badge ${st.enabled ? 'badge-green' : 'badge-red'}`}>{st.enabled ? 'ON' : 'OFF'}</span></td><td>{st.description}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </>
    );
  }

  if (page === 'live_market') {
    return (
      <div className="card">
        <div className="between"><h3>{data.underlying} Market Stream ({data.mode})</h3><span className="badge badge-blue">Clock: {String(data.simulated_time).slice(0, 19).replace('T', ' ')}</span></div>
        <PriceOverlayChart data={data.candles || []} height={360} />
      </div>
    );
  }

  if (page === 'options_chain') {
    return (
      <div className="card scroll-x">
        <div className="between" style={{ marginBottom: 10 }}>
          <h3>{data.underlying} Options Chain ({data.count} contracts)</h3>
          <span className="badge badge-amber">As of {String(data.as_of).slice(0, 19).replace('T', ' ')}</span>
        </div>
        <table>
          <thead><tr><th>Strike</th><th>Type</th><th>Symbol</th><th>Lot</th><th>LTP</th><th>Bid</th><th>Ask</th><th>Vol</th><th>OI</th><th>Delta</th><th>Theta</th><th>Greeks Source</th></tr></thead>
          <tbody>
            {(data.contracts || []).map((c: any) => (
              <tr key={c.groww_symbol}>
                <td>{c.strike_price}</td>
                <td className={c.option_type === 'CE' ? 'text-green' : 'text-red'}>{c.option_type}</td>
                <td>{c.trading_symbol}</td>
                <td>{c.lot_size}</td>
                <td>{c.ltp}</td>
                <td>{c.bid ?? '-'}</td>
                <td>{c.ask ?? '-'}</td>
                <td>{c.volume}</td>
                <td>{c.open_interest ?? '-'}</td>
                <td>{c.greeks?.delta ?? '-'}</td>
                <td>{c.greeks?.theta ?? '-'}</td>
                <td><span className={`badge ${c.greeks?.is_estimated ? 'badge-amber' : 'badge-green'}`}>{c.greeks?.is_estimated ? 'ESTIMATE' : 'BROKER'}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (page === 'ai_research') {
    return (
      <>
        <div className="card">
          <h3>Tauric Research TradingAgents Status</h3>
          <div className="row">
            <span className="badge badge-blue">Provider: {data.status?.active_provider}</span>
            <span className="badge badge-amber">Interval: {data.status?.schedule_interval_minutes} min</span>
            <span className="text-muted">AI confidence is informational only and never bypasses RiskEngine.</span>
          </div>
        </div>
        {(data.reports || []).slice().reverse().map((r: any) => (
          <div className="card" key={r.report_id}>
            <div className="between">
              <h3>{r.market_bias} ({(r.confidence * 100).toFixed(0)}% informational score) — {r.market_regime}</h3>
              <span className="text-muted">{String(r.timestamp).slice(0, 19).replace('T', ' ')}</span>
            </div>
            <p>{r.summary}</p>
            <div className="grid-2">
              <div><strong className="text-green">Supporting:</strong><ul>{(r.supporting_evidence || []).map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>
              <div><strong className="text-amber">Risks / Missing:</strong><ul>{[...(r.risks || []), ...(r.missing_information || [])].slice(0, 6).map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>
            </div>
          </div>
        ))}
        {(data.reports || []).length === 0 && <div className="card text-muted">Run a historical replay session to populate specialist AI research reports.</div>}
      </>
    );
  }

  if (page === 'strategies') {
    const toggle = async (name: string, enabled: boolean) => {
      await apiFetch(`/api/v1/strategies/${name}`, { method: 'PATCH', body: JSON.stringify({ enabled: !enabled }) });
      await load();
      onRefreshOverview();
    };
    return (
      <div className="card scroll-x">
        <h3>Strategy Plugin Management</h3>
        <table>
          <thead><tr><th>Name</th><th>Version</th><th>Status</th><th>Parameters</th><th>Action</th></tr></thead>
          <tbody>
            {(data.strategies || []).map((s: any) => (
              <tr key={s.name}>
                <td><strong>{s.name}</strong></td>
                <td>{s.version}</td>
                <td><span className={`badge ${s.enabled ? 'badge-green' : 'badge-red'}`}>{s.enabled ? 'ENABLED' : 'DISABLED'}</span></td>
                <td style={{ whiteSpace: 'normal', maxWidth: 420, fontSize: 11 }}>{JSON.stringify(s.params)}</td>
                <td><button className="btn" onClick={() => toggle(s.name, s.enabled)}>{s.enabled ? 'Disable' : 'Enable'}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (page === 'live_trading') {
    const activate = async () => {
      try {
        await apiFetch('/api/v1/trading/live/activate', { method: 'POST', body: JSON.stringify(checks) });
        setMsg('LIVE_AUTO activated.');
        await load();
        onRefreshOverview();
      } catch (e: any) {
        setMsg(e.message);
      }
    };
    const deactivate = async () => {
      await apiFetch('/api/v1/trading/live/deactivate', { method: 'POST' });
      setMsg('LIVE_AUTO deactivated.');
      await load();
      onRefreshOverview();
    };
    return (
      <div className="card">
        <h3>LIVE_AUTO Automated Execution Gate</h3>
        <div className="banner-warn" style={{ marginBottom: 12 }}>
          LIVE_AUTO is disabled by default on every deployment. Real orders require ENABLE_LIVE_AUTO=true on the server, Groww credentials, static IP whitelisting, and explicit operator confirmation below.
        </div>
        {msg && <div className="banner-danger" style={{ marginBottom: 10 }}>{msg}</div>}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 14 }}>
          <label><input type="checkbox" checked={checks.confirmed_risk_limits} onChange={(e) => setChecks({ ...checks, confirmed_risk_limits: e.target.checked })} /> I have verified all RiskEngine daily loss &amp; per-trade limits.</label>
          <label><input type="checkbox" checked={checks.confirmed_static_ip} onChange={(e) => setChecks({ ...checks, confirmed_static_ip: e.target.checked })} /> I have whitelisted my static public IPv4 on Groww Developer Console.</label>
          <label><input type="checkbox" checked={checks.confirmed_compliance} onChange={(e) => setChecks({ ...checks, confirmed_compliance: e.target.checked })} /> I have reviewed SEBI/NSE retail algo-trading compliance requirements.</label>
          <label><input type="checkbox" checked={checks.confirmed_broker_auth} onChange={(e) => setChecks({ ...checks, confirmed_broker_auth: e.target.checked })} /> Groww API authentication and margin are verified.</label>
        </div>
        <div className="row">
          <button className="btn btn-danger" onClick={activate}>Explicitly Activate LIVE_AUTO</button>
          <button className="btn" onClick={deactivate}>Deactivate LIVE_AUTO</button>
          <span className={`badge ${data.live_auto_active ? 'badge-red' : 'badge-green'}`}>Current: {data.live_auto_active ? 'LIVE_AUTO ACTIVE' : 'SAFE / DISABLED'}</span>
        </div>
      </div>
    );
  }

  if (page === 'positions' || page === 'paper_trading') {
    const list = page === 'paper_trading' ? data.paper_positions || [] : [...(data.replay_positions || []), ...(data.paper_positions || [])];
    return (
      <>
        <div className="grid-3">
          <StatCard label="Paper Available Cash" value={`₹${data.margin?.net_available ?? 0}`} />
          <StatCard label="Open Positions" value={list.length} />
          <StatCard label="Active Mode" value={data.mode} />
        </div>
        <div className="card scroll-x">
          <h3>Open Positions</h3>
          <table>
            <thead><tr><th>Symbol</th><th>Strategy</th><th>Qty</th><th>Entry</th><th>Current</th><th>SL</th><th>Target</th><th>Unrealized</th></tr></thead>
            <tbody>
              {list.map((p: any) => (
                <tr key={p.position_id}>
                  <td>{p.trading_symbol}</td><td>{p.strategy_name}</td><td>{p.quantity}</td>
                  <td>{p.average_entry_price}</td><td>{p.current_price}</td><td>{p.stop_loss_price ?? '-'}</td><td>{p.target_price ?? '-'}</td>
                  <td className={p.unrealized_pnl >= 0 ? 'text-green' : 'text-red'}>₹{p.unrealized_pnl}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {list.length === 0 && <div className="text-muted" style={{ padding: 14 }}>No open positions.</div>}
        </div>
      </>
    );
  }

  if (page === 'orders') {
    const all = [...(data.replay_orders || []), ...(data.paper_orders || [])];
    return (
      <div className="card scroll-x">
        <h3>Order History</h3>
        <table>
          <thead><tr><th>Ref ID</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Price</th><th>Costs</th><th>Status</th><th>Sim</th></tr></thead>
          <tbody>
            {all.slice().reverse().map((o: any) => (
              <tr key={o.order_reference_id}>
                <td>{o.order_reference_id}</td><td>{o.trading_symbol}</td><td>{o.side}</td>
                <td>{o.filled_quantity}/{o.quantity}</td><td>{o.average_fill_price ?? o.requested_price}</td>
                <td>₹{o.costs?.total ?? 0}</td><td><span className="badge badge-blue">{o.status}</span></td><td>{o.is_simulated ? 'SIM' : 'LIVE'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (page === 'performance') {
    const m = data.replay_metrics || {};
    return (
      <div className="grid-4">
        <StatCard label="Net P&L" value={`₹${m.net_pnl ?? 0}`} tone={(m.net_pnl ?? 0) >= 0 ? 'green' : 'red'} />
        <StatCard label="Win Rate" value={`${m.win_rate ?? 0}%`} sub={`${m.total_trades ?? 0} trades`} />
        <StatCard label="Profit Factor" value={m.profit_factor ?? 0} sub={`Expectancy ₹${m.expectancy ?? 0}`} />
        <StatCard label="Sharpe / Max DD" value={`${m.sharpe_ratio ?? 0} / ₹${m.max_drawdown ?? 0}`} />
      </div>
    );
  }

  if (page === 'risk') {
    const reconcile = async () => {
      await apiFetch('/api/v1/risk/reconcile', { method: 'POST' });
      await load();
    };
    return (
      <>
        <div className="card">
          <div className="between">
            <h3>Deterministic Risk Engine &amp; Kill Switch</h3>
            <button className="btn" onClick={reconcile}>Run Broker Reconciliation</button>
          </div>
          <pre style={{ fontSize: 11, color: '#8b9bb0', overflowX: 'auto' }}>{JSON.stringify(data.limits, null, 2)}</pre>
        </div>
        <div className="card scroll-x">
          <h3>Recent Risk Decisions</h3>
          <table>
            <thead><tr><th>Time</th><th>Order Ref</th><th>Decision</th><th>Reasons</th></tr></thead>
            <tbody>
              {(data.recent_decisions || []).slice().reverse().map((r: any) => (
                <tr key={r.decision_id}>
                  <td>{String(r.timestamp).slice(11, 19)}</td>
                  <td>{r.order_reference_id}</td>
                  <td><span className={`badge ${r.decision === 'APPROVED' ? 'badge-green' : 'badge-red'}`}>{r.decision}</span></td>
                  <td>{(r.reasons || []).join('; ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </>
    );
  }

  if (page === 'health') {
    return (
      <div className="card">
        <h3>System Health</h3>
        <pre style={{ fontSize: 12, color: '#e6edf3', overflowX: 'auto' }}>{JSON.stringify(data, null, 2)}</pre>
      </div>
    );
  }

  return (
    <div className="card scroll-x">
      <h3>Append-Only Audit History</h3>
      <table>
        <thead><tr><th>Timestamp</th><th>Actor</th><th>Action</th><th>Resource</th><th>Mode</th><th>Details</th></tr></thead>
        <tbody>
          {(data.logs || []).map((l: any) => (
            <tr key={l.id}>
              <td>{String(l.timestamp).slice(0, 19).replace('T', ' ')}</td>
              <td>{l.actor}</td><td><span className="badge badge-blue">{l.action}</span></td>
              <td>{l.resource_type}:{l.resource_id}</td><td>{l.mode}</td>
              <td style={{ whiteSpace: 'normal', maxWidth: 340, fontSize: 11 }}>{JSON.stringify(l.details)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};
