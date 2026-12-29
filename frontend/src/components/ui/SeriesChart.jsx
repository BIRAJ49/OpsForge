import { useId } from 'react'
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useReducedMotion } from '../../hooks/useReducedMotion'
import { ChartTooltip, SeriesGradient } from './ChartCard'
import { chartMargin, legendStyle } from './chartStyle'

/** Measurements over time. `lines` is a list of [key, name, colour]. The unit is shown with each value. */
export function SeriesChart({ data, lines, unit = '' }) {
  const still = useReducedMotion()
  // Several charts of one page can show the same key in different colours.
  const fill = `series-${useId().replaceAll(/\W/g, '')}`
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart margin={chartMargin} data={data}>
        {lines.map(([key, , color]) => <SeriesGradient key={key} id={`${fill}-${key}`} color={color} />)}
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
        <XAxis dataKey="time" tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis width="auto" tickLine={false} axisLine={false} unit={unit === '%' ? unit : ''} />
        <Tooltip content={<ChartTooltip />} cursor={{ stroke: 'var(--forge-strong-rule)', strokeDasharray: '3 3' }} />
        {lines.length > 1 && <Legend wrapperStyle={legendStyle} />}
        {lines.map(([key, name, color]) => (
          <Area
            key={key} type="linear" dataKey={key} name={name} unit={unit} stroke={color} strokeWidth={2}
            fill={`url(#${fill}-${key})`} fillOpacity={1} isAnimationActive={!still} animationDuration={350}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  )
}
