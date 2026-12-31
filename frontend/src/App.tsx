import React, { useEffect, useState } from 'react';
import {
  Activity,
  BarChart3,
  Bot,
  Briefcase,
  Cpu,
  History,
  LayoutDashboard,
  Layers,
  ListOrdered,
  LogOut,
  OctagonAlert,
  PlayCircle,
  ShieldAlert,
  TrendingUp,
  Zap,
} from 'lucide-react';
import { apiFetch, clearToken, getToken, setToken } from './api/client';
import { BacktestingPage } from './pages/BacktestingPage';
import { ReplayPage } from './pages/ReplayPage';
import { SimpleDataPages } from './pages/SimpleDataPages';
import { PageId } from './types';

const NAV: { id: PageId; label: string; icon: React.ReactNode }[] = [
  { id: 'overview', label: 'Overview', icon: <LayoutDashboard size={15} /> },
  { id: 'live_market', label: 'Live Market', icon: <TrendingUp size={15} /> },
  { id: 'options_chain', label: 'Options Chain', icon: <Layers size={15} /> },
  { id: 'ai_research', label: 'AI Research', icon: <Bot size={15} /> },
  { id: 'strategies', label: 'Strategies', icon: <Cpu size={15} /> },
  { id: 'replay', label: 'Historical Replay', icon: <PlayCircle size={15} /> },
  { id: 'backtesting', label: 'Backtesting', icon: <BarChart3 size={15} /> },
  { id: 'paper_trading', label: 'Paper Trading', icon: <Activity size={15} /> },
  { id: 'live_trading', label: 'Live Trading', icon: <Zap size={15} /> },
  { id: 'positions', label: 'Open Positions', icon: <Briefcase size={15} /> },
  { id: 'orders', label: 'Order History', icon: <ListOrdered size={15} /> },
  { id: 'performance', label: 'Performance', icon: <BarChart3 size={15} /> },
  { id: 'risk', label: 'Risk Management', icon: <ShieldAlert size={15} /> },
  { id: 'health', label: 'System Health', icon: <Activity size={15} /> },
  { id: 'audit', label: 'Audit History', icon: <History size={15} /> },
];

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()));
  const [username, setUsername] = useState('operator');
  const [password, setPassword] = useState('');
  const [loginErr, setLoginErr] = useState('');
  const [page, setPage] = useState<PageId>('replay');
  const [overview, setOverview] = useState<any>(null);

  const loadOverview = async () => {
    try {
      const data = await apiFetch('/api/v1/overview');
      setOverview(data);
    } catch {
      if (!getToken()) setAuthed(false);
    }
  };

  useEffect(() => {
    if (authed) loadOverview();
  }, [authed]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginErr('');
    try {
      const res = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) throw new Error('Invalid operator credentials');
      const data = await res.json();
      setToken(data.access_token);
      setAuthed(true);
    } catch (err: any) {
      setLoginErr(err.message);
    }
  };

  const triggerKillSwitch = async () => {
    const active = overview?.kill_switch?.active;
    if (active) {
      await apiFetch('/api/v1/risk/kill-switch/reset', {
        method: 'POST',
        body: JSON.stringify({ reason: 'Operator reset from dashboard' }),
      });
    } else {
      await apiFetch('/api/v1/risk/kill-switch/activate', {
        method: 'POST',
        body: JSON.stringify({ reason: 'Emergency dashboard trigger' }),
      });
    }
    await loadOverview();
  };

  if (!authed) {
    return (
      <div className="login-wrap">
        <form className="login-card" onSubmit={handleLogin}>
          <h2 style={{ margin: 0 }}>Grow AI Trader</h2>
          <span className="text-muted">Operator authentication required (NIFTY F&amp;O Console)</span>
          {loginErr && <div className="banner-danger">{loginErr}</div>}
          <input placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} />
          <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <button className="btn btn-primary" type="submit">Sign In</button>
          <span className="text-muted" style={{ fontSize: 11 }}>Default dev login configured via ADMIN_USERNAME / ADMIN_PASSWORD in .env</span>
        </form>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <h1>Grow AI Trader</h1>
          <span>NIFTY F&amp;O • Groww + Tauric</span>
        </div>
        {NAV.map((item) => (
          <button
            key={item.id}
            className={`nav-btn ${page === item.id ? 'active' : ''}`}
            onClick={() => setPage(item.id)}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="row">
            <strong>{NAV.find((n) => n.id === page)?.label}</strong>
            {overview && (
              <span className={`badge ${overview.mode === 'LIVE_AUTO' ? 'badge-red' : 'badge-amber'}`}>
                {overview.mode}
              </span>
            )}
            {overview?.kill_switch?.active && <span className="badge badge-red">KILL SWITCH ACTIVE</span>}
          </div>
          <div className="row">
            <button className="btn btn-danger" onClick={triggerKillSwitch}>
              <OctagonAlert size={14} />
              {overview?.kill_switch?.active ? 'Reset Kill Switch' : 'EMERGENCY KILL SWITCH'}
            </button>
            <button className="btn" onClick={() => { clearToken(); setAuthed(false); }}>
              <LogOut size={14} /> Logout
            </button>
          </div>
        </header>
        <main className="content">
          {page === 'replay' && <ReplayPage />}
          {page === 'backtesting' && <BacktestingPage />}
          {page !== 'replay' && page !== 'backtesting' && (
            <SimpleDataPages page={page} onRefreshOverview={loadOverview} />
          )}
        </main>
      </div>
    </div>
  );
}
