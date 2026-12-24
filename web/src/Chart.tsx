import { useEffect, useMemo, useRef, useState } from "react";
import type { Alert, Minute } from "./api";
import { day, dayTime, percent } from "./format";

const HEIGHT = 340;
const MARGIN = { top: 34, right: 12, bottom: 28, left: 44 };
const DAY = 86_400_000;

type Props = {
  from: number;
  to: number;
  reported: { start: number; end: number } | null;
  minutes: Minute[];
  limits: { opens: number; closes: number };
  alerts: Alert[];
};

export function Chart({ from, to, reported, minutes, limits, alerts }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);

  const right = width - MARGIN.right;
  const bottom = HEIGHT - MARGIN.bottom;
  const x = (at: number) => MARGIN.left + ((at - from) / (to - from)) * (right - MARGIN.left);
  const y = (score: number) => bottom - score * (bottom - MARGIN.top);

  const points = useMemo(
    () => minutes.map((m) => ({ at: Date.parse(m.minute), score: m.score })),
    [minutes],
  );
  // A break in the line means there was not enough data. Drawing across it would invent some.
  const line = useMemo(() => {
    let path = "";
    let previous = -Infinity;
    for (const { at, score } of points) {
      if (score === null) continue;
      path += `${at - previous > 60_000 ? "M" : "L"}${x(at).toFixed(1)} ${y(score).toFixed(1)}`;
      previous = at;
    }
    return path;
  }, [points, width, from, to]);

  const days = [];
  for (let at = Math.ceil(from / DAY) * DAY; at < to; at += DAY) days.push(at);
  const near = hover === null ? undefined : nearest(points, hover);
  const visible = alerts.filter((alert) => Date.parse(alert.opened_at) < to);

  return (
    <div className="chart" ref={box}>
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        aria-label="Share of the last four hours that the compressor spent under load"
        onPointerMove={(event) => {
          const left = event.currentTarget.getBoundingClientRect().left;
          const share = (event.clientX - left - MARGIN.left) / (right - MARGIN.left);
          setHover(from + share * (to - from));
        }}
        onPointerLeave={() => setHover(null)}
      >
        {reported && (
          <g>
            <rect
              className="reported"
              x={x(reported.start)}
              y={MARGIN.top}
              width={Math.max(3, x(Math.min(reported.end, to)) - x(reported.start))}
              height={bottom - MARGIN.top}
            />
            <text className="label" x={x(reported.start)} y={MARGIN.top - 20} textAnchor="end">
              Reported failure
            </text>
            <path
              className="leader"
              d={`M${x(reported.start) + 4} ${MARGIN.top - 24}h6v22`}
              fill="none"
            />
          </g>
        )}
        {[0, 0.5, 1].map((level) => (
          <g key={level}>
            <line className="grid" x1={MARGIN.left} x2={right} y1={y(level)} y2={y(level)} />
            <text className="tick" x={MARGIN.left - 8} y={y(level) + 4} textAnchor="end">
              {percent(level)}
            </text>
          </g>
        ))}
        {days.map((at) => (
          <text key={at} className="tick" x={x(at)} y={HEIGHT - 8} textAnchor="middle">
            {day(at)}
          </text>
        ))}
        {(["opens", "closes"] as const).map((name) => (
          <line
            key={name}
            className="limit"
            x1={MARGIN.left}
            x2={right}
            y1={y(limits[name])}
            y2={y(limits[name])}
          />
        ))}
        <path className="line" d={line} />
        {(["opens", "closes"] as const).map((name) => (
          <text key={name} className="tick" x={MARGIN.left + 6} y={y(limits[name]) - 6}>
            {name === "opens" ? "Alert opens above" : "Closes below"} {percent(limits[name])}
          </text>
        ))}
        {visible.map((alert) => {
          const at = x(Date.parse(alert.opened_at));
          return (
            <g key={alert.id}>
              <line className="opened" x1={at} x2={at} y1={MARGIN.top} y2={bottom} />
              <circle className="opened-dot" cx={at} cy={y(alert.details.score)} r={6} />
            </g>
          );
        })}
        {near && (
          <line className="cross" x1={x(near.at)} x2={x(near.at)} y1={MARGIN.top} y2={bottom} />
        )}
      </svg>
      <p className="readout" aria-hidden={!near}>
        {near
          ? `${dayTime(near.at)}: ${near.score === null ? "not enough data" : `${percent(near.score)} of the last four hours under load`}`
          : "Point at the chart to read a value."}
      </p>
    </div>
  );
}

function nearest(points: { at: number; score: number | null }[], at: number) {
  let low = 0;
  let high = points.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (points[middle]!.at < at) low = middle + 1;
    else high = middle;
  }
  const [before, after] = [points[low - 1], points[low]];
  if (!before || !after) return undefined;
  return at - before.at < after.at - at ? before : after;
}
