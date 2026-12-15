import { useId } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

const axis = { fill: 'var(--color-text)', fontSize: 10 };
const tooltip = {
  contentStyle: {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 6,
    color: 'var(--color-heading)',
    fontSize: 11,
  },
  labelStyle: { color: 'var(--color-text)', marginBottom: 5 },
  itemStyle: { color: 'var(--color-heading)' },
};

export function UsageChart({ data = [], height = 260, showLegend = false, color = 'var(--chart-usage)' }) {
  const gradientId = `usage-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  return (
    <div className="chart" style={{ height }}>
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.18} />
              <stop offset="95%" stopColor={color} stopOpacity={0.01} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="var(--color-border)" strokeDasharray="2 6" vertical={false} />
          {showLegend && <Legend align="left" verticalAlign="top" height={28} iconType="circle" wrapperStyle={{ color: 'var(--color-text)', fontSize: 10 }} />}
          <XAxis dataKey="billing_period" tick={axis} tickLine={false} axisLine={false} />
          <YAxis tick={axis} tickLine={false} axisLine={false} />
          <Tooltip
            {...tooltip}
            formatter={(value) => value == null ? ['No bill recorded', 'Usage'] : [`${Number(value).toFixed(2)} kWh`, 'Usage']}
          />
          <Area
            connectNulls={false}
            type="monotone"
            dataKey="units_consumed_kwh"
            stroke={color}
            strokeWidth={2}
            fill={`url(#${gradientId})`}
            activeDot={{ r: 4, fill: color, stroke: 'var(--color-surface)', strokeWidth: 2 }}
            name="Usage (kWh)"
            isAnimationActive={!reducedMotion}
            animationDuration={720}
            animationEasing="ease-out"
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function AmountChart({ data = [], showLegend = false }) {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  return (
    <div className="chart" style={{ height: 260 }}>
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <CartesianGrid stroke="var(--color-border)" strokeDasharray="2 6" vertical={false} />
          {showLegend && <Legend align="left" verticalAlign="top" height={28} iconType="circle" wrapperStyle={{ color: 'var(--color-text)', fontSize: 10 }} />}
          <XAxis dataKey="billing_period" tick={axis} tickLine={false} axisLine={false} />
          <YAxis tick={axis} tickLine={false} axisLine={false} />
          <Tooltip {...tooltip} formatter={(value) => value == null ? ['No amount recorded', 'Bill amount'] : [`Rs ${Number(value).toFixed(2)}`, 'Bill amount']} />
          <Bar dataKey="total_payable" fill="var(--chart-bill)" stroke="var(--color-text)" strokeWidth={0.75} radius={[3, 3, 0, 0]} maxBarSize={38} name="Bill amount" isAnimationActive={!reducedMotion} animationDuration={720} animationEasing="ease-out" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
