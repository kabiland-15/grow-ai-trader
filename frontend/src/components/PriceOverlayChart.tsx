import React from 'react';
import {
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

interface Props {
  data: any[];
  trades?: any[];
  height?: number;
}

export const PriceOverlayChart: React.FC<Props> = ({ data, trades = [], height = 300 }) => {
  if (!data || data.length === 0) {
    return (
      <div className="text-muted" style={{ padding: 32, textAlign: 'center' }}>
        No candles loaded yet. Press Step or Run Replay to stream bars.
      </div>
    );
  }

  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer>
        <ComposedChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="#243242" strokeDasharray="3 3" />
          <XAxis dataKey="time_label" stroke="#8b9bb0" fontSize={11} />
          <YAxis domain={['auto', 'auto']} stroke="#8b9bb0" fontSize={11} />
          <Tooltip
            contentStyle={{ background: '#0d141d', border: '1px solid #243242', fontSize: 12 }}
          />
          <Line type="monotone" dataKey="close" stroke="#e6edf3" strokeWidth={2} dot={false} name="Close" />
          <Line type="monotone" dataKey="ema_9" stroke="#16c784" strokeWidth={1.3} dot={false} name="EMA 9" />
          <Line type="monotone" dataKey="ema_21" stroke="#f59e0b" strokeWidth={1.3} dot={false} name="EMA 21" />
          <Line type="monotone" dataKey="vwap" stroke="#3b82f6" strokeWidth={1.5} strokeDasharray="4 2" dot={false} name="VWAP" />
          {trades.slice(0, 10).map((t, i) => {
            const label = t.entry_time ? String(t.entry_time).slice(11, 16) : '';
            const pt = data.find((d) => d.time_label === label);
            if (!pt) return null;
            return (
              <ReferenceDot
                key={i}
                x={pt.time_label}
                y={pt.close}
                r={5}
                fill={t.net_pnl >= 0 ? '#16c784' : '#ea3943'}
                stroke="#fff"
              />
            );
          })}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
};
