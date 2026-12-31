import React from 'react';

interface Props {
  label: string;
  value: string | number;
  sub?: string;
  tone?: 'default' | 'green' | 'red' | 'amber';
}

export const StatCard: React.FC<Props> = ({ label, value, sub, tone = 'default' }) => {
  const cls =
    tone === 'green'
      ? 'stat-value text-green'
      : tone === 'red'
      ? 'stat-value text-red'
      : tone === 'amber'
      ? 'stat-value text-amber'
      : 'stat-value';
  return (
    <div className="card">
      <div className="stat-label">{label}</div>
      <div className={cls}>{value}</div>
      {sub && <div className="text-muted" style={{ marginTop: 4, fontSize: 11 }}>{sub}</div>}
    </div>
  );
};
