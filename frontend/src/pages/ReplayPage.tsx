import React, { useEffect, useRef, useState } from 'react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Pause, Play, RotateCcw, SkipForward, Square, GitCompare } from 'lucide-react';
import { apiFetch } from '../api/client';
import { PriceOverlayChart } from '../components/PriceOverlayChart';
import { StatCard } from '../components/StatCard';

const SPEEDS = [1, 5, 10, 20, 50, 100];

export const ReplayPage: React.FC = () => {
  const [snap, setSnap] = useState<any>(null);
  const [date, setDate] = useState('2025-11-20');
  const [interval, setIntervalVal] = useState('5minute');
  const [scenario, setScenario] = useState('trend_and_reversal');
  const [dataSource, setDataSource] = useState('auto');
  const [speed, setSpeed] = useState(10);
  const [useAi, setUseAi] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [loadingSession, setLoadingSession] = useState(false);
  const [err, setErr] = useState('');
  const timerRef = useRef<number | null>(null);

  const load = async () => {
    try {
      const data = await apiFetch('/api/v1/replay/state');
      setSnap(data);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    load();
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
    };
  }, []);

  useEffect(() => {
    if (playing) {
      const ms = Math.max(80, Math.round(1200 / speed));
      timerRef.current = window.setInterval(async () => {
        try {
          const next = await apiFetch('/api/v1/replay/step', { method: 'POST' });
          setSnap(next);
          if (next.state === 'COMPLETED' || next.state === 'STOPPED') {
            setPlaying(false);
          }
        } catch (e: any) {
          setErr(e.message);
          setPlaying(false);
        }
      }, ms);
    } else if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
    };
  }, [playing, speed]);

  const createSession = async () => {
    setPlaying(false);
    setErr('');
    setLoadingSession(true);
    try {
      const data = await apiFetch('/api/v1/replay/session', {
        method: 'POST',
        body: JSON.stringify({
          trading_date: date,
          underlying: 'NIFTY',
          interval,
          speed,
          use_ai_filter: useAi,
          scenario,
          data_source: dataSource,
        }),
      });
      setSnap(data);
      return data;
    } catch (e: any) {
      setErr(e.message);
      throw e;
    } finally {
      setLoadingSession(false);
    }
  };

  const act = async (path: string) => {
    setErr('');
    const data = await apiFetch(path, { method: 'POST' });
    setSnap(data);
  };

  const runAll = async () => {
    setPlaying(false);
    try {
      await createSession();
      await act('/api/v1/replay/run');
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const compare = async () => {
    setErr('');
    const comp = await apiFetch('/api/v1/replay/compare', { method: 'POST' });
    setSnap((prev: any) => ({ ...prev, comparison: comp }));
  };

  if (!snap) return <div className="card">Loading replay engine...</div>;
  const s = snap.summary || {};
  const comp = snap.completeness_report || {};

  return (
    <>
      {snap.data_provenance?.is_synthetic && (
        <div className="banner-warn">
          SYNTHETIC_SAMPLE mode: this session is using generated sample candles. Choose a trading date and click Load Session to download Groww historical data. Simulated fills, costs, and estimated Greeks are labeled explicitly.
        </div>
      )}
      {snap.data_provenance && !snap.data_provenance.is_synthetic && (
        <div className="banner-warn">
          HISTORICAL_FACT mode: replaying Groww candles for {snap.trading_date}. Fills, costs, and Greeks remain simulated/estimated.
        </div>
      )}
      {err && <div className="banner-danger">{err}</div>}

      <div className="card">
        <div className="between" style={{ marginBottom: 10 }}>
          <h2>Historical Market Replay Controls</h2>
          <div className="row">
            <span className="badge badge-blue">Clock: {String(snap.simulated_time).slice(0, 19).replace('T', ' ')} IST</span>
            <span className="badge badge-amber">{snap.state} ({snap.progress_pct}%)</span>
          </div>
        </div>
        <div className="row">
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          <select value={interval} onChange={(e) => setIntervalVal(e.target.value)}>
            <option value="1minute">1minute</option>
            <option value="5minute">5minute</option>
            <option value="15minute">15minute</option>
          </select>
          <select value={dataSource} onChange={(e) => setDataSource(e.target.value)}>
            <option value="auto">Auto (historical if Groww token is set)</option>
            <option value="historical">Groww historical</option>
            <option value="synthetic">Synthetic sample</option>
          </select>
          {dataSource === 'synthetic' && (
            <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
              <option value="trend_and_reversal">Trend &amp; Reversal</option>
              <option value="trend_up">Trend Up</option>
              <option value="trend_down">Trend Down</option>
              <option value="ranging">Ranging</option>
            </select>
          )}
          <select
            value={speed}
            onChange={(e) => {
              const v = Number(e.target.value);
              setSpeed(v);
              apiFetch('/api/v1/replay/speed', { method: 'POST', body: JSON.stringify({ speed: v }) }).catch(() => {});
            }}
          >
            {SPEEDS.map((sp) => (
              <option key={sp} value={sp}>{sp}x</option>
            ))}
          </select>
          <label className="row" style={{ fontSize: 12 }}>
            <input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI Filter
          </label>
          <button className="btn" onClick={() => { createSession().catch(() => {}); }} disabled={loadingSession}>
            {loadingSession ? 'Loading history...' : 'Load Session'}
          </button>
          <button className="btn btn-primary" onClick={() => setPlaying((p) => !p)}>
            {playing ? <><Pause size={13} /> Pause</> : <><Play size={13} /> Play</>}
          </button>
          <button className="btn" onClick={() => act('/api/v1/replay/step')}><SkipForward size={13} /> Step Candle</button>
          <button className="btn btn-success" onClick={runAll} disabled={loadingSession}>Run All</button>
          <button className="btn" onClick={() => { setPlaying(false); act('/api/v1/replay/stop'); }}><Square size={13} /> Stop</button>
          <button className="btn" onClick={() => { setPlaying(false); act('/api/v1/replay/restart'); }}><RotateCcw size={13} /> Restart</button>
          <button className="btn" onClick={compare}><GitCompare size={13} /> Compare AI</button>
        </div>
      </div>

      <div className="grid-4">
        <StatCard label="Running Net P&L" value={`₹${(s.total_pnl ?? 0).toFixed(2)}`} tone={(s.total_pnl ?? 0) >= 0 ? 'green' : 'red'} sub={`Realized ₹${(s.realized_pnl ?? 0).toFixed(2)}`} />
        <StatCard label="Simulated Cash" value={`₹${(s.cash_available ?? 0).toFixed(0)}`} sub={`Bar ${snap.cursor} / ${snap.total_candles}`} />
        <StatCard label="Signals / Orders / Trades" value={`${s.signals_count ?? 0} / ${s.orders_count ?? 0} / ${s.trades_count ?? 0}`} sub={`${s.research_count ?? 0} AI reports`} />
        <StatCard label="Data Completeness" value={`${comp.completeness_pct ?? 0}%`} tone={(comp.completeness_pct ?? 0) >= 95 ? 'green' : 'amber'} sub={`${comp.option_contracts_available ?? 0} option contracts`} />
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>NIFTY Replay Chart (EMA 9 / EMA 21 / VWAP + Trade Markers)</h3>
          <PriceOverlayChart data={snap.chart || []} trades={snap.trades || []} />
        </div>
        <div className="card">
          <h3>Running P&amp;L Curve</h3>
          <div style={{ width: '100%', height: 300 }}>
            <ResponsiveContainer>
              <AreaChart data={snap.pnl_curve || []}>
                <CartesianGrid stroke="#243242" strokeDasharray="3 3" />
                <XAxis dataKey="time_label" stroke="#8b9bb0" fontSize={11} />
                <YAxis stroke="#8b9bb0" fontSize={11} />
                <Tooltip contentStyle={{ background: '#0d141d', border: '1px solid #243242' }} />
                <Area type="monotone" dataKey="total_pnl" stroke="#16c784" fill="rgba(22,199,132,0.18)" name="Total P&L (₹)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {snap.comparison && (
        <div className="card">
          <h3>Side-by-Side Comparison: Strategy-Only vs Strategy + AI Research</h3>
          <div className="grid-3">
            <StatCard label="Strategy Only Net P&L" value={`₹${snap.comparison.strategy_only.net_pnl}`} sub={`${snap.comparison.strategy_only.trades} trades | WR ${snap.comparison.strategy_only.win_rate}%`} />
            <StatCard label="Strategy + AI Net P&L" value={`₹${snap.comparison.strategy_plus_ai.net_pnl}`} sub={`${snap.comparison.strategy_plus_ai.trades} trades | WR ${snap.comparison.strategy_plus_ai.win_rate}%`} />
            <StatCard label="Underlying Move" value={`${snap.comparison.underlying_move_points} pts`} sub="Open to close" />
          </div>
        </div>
      )}

      <div className="grid-2">
        <div className="card scroll-x">
          <h3>Simulated Order Book</h3>
          <table>
            <thead>
              <tr><th>Ref</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Fill</th><th>Costs</th><th>Status</th></tr>
            </thead>
            <tbody>
              {(snap.orders || []).slice().reverse().slice(0, 15).map((o: any) => (
                <tr key={o.order_reference_id}>
                  <td>{o.order_reference_id}</td>
                  <td>{o.trading_symbol}</td>
                  <td className={o.side === 'BUY' ? 'text-green' : 'text-red'}>{o.side}</td>
                  <td>{o.filled_quantity}/{o.quantity}</td>
                  <td>{o.average_fill_price ?? '-'}</td>
                  <td>₹{o.costs?.total ?? 0}</td>
                  <td><span className="badge badge-blue">{o.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card scroll-x">
          <h3>AI Research &amp; Risk Decision Timeline</h3>
          <table>
            <thead>
              <tr><th>Time</th><th>Type</th><th>Detail</th></tr>
            </thead>
            <tbody>
              {(snap.timeline_events || []).slice().reverse().slice(0, 18).map((ev: any, i: number) => (
                <tr key={i}>
                  <td>{String(ev.timestamp).slice(11, 19)}</td>
                  <td><span className={`badge ${ev.type.includes('REJECT') ? 'badge-red' : ev.type === 'RESEARCH' ? 'badge-blue' : 'badge-amber'}`}>{ev.type}</span></td>
                  <td style={{ whiteSpace: 'normal', maxWidth: 360 }}>{ev.reason || ev.summary || (ev.reasons || []).join('; ') || `${ev.symbol || ''} @ ${ev.price ?? ''}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
};
