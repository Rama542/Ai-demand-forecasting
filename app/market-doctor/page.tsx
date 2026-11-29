"use client";

import * as React from "react";
import Link from "next/link";
import { Card, Button, Badge, Field, Disclaimer, EmptyState, ScoreRing, SkeletonCard } from "@/components/ui";
import { Icon } from "@/components/ui/Icon";
import { useAsync } from "@/lib/hooks";
import { api, type Period, type HealthPoint, type HealthBacktest } from "@/lib/api";
import { date, num, pct, tone, PERIODS } from "@/lib/format";
import { PageHeader } from "@/components/shell/UserMenu";
import { SymbolInput } from "@/components/SymbolInput";

function PillarBar({ pillar, score, detail }: { pillar: string; score: number; detail: string }) {
  const colour = score >= 55 ? "var(--bull)" : score >= 35 ? "var(--warn)" : "var(--bear)";
  return (
    <div className="col gap-1">
      <div className="row-between">
        <b style={{ fontSize: "var(--text-sm)" }}>{pillar}</b>
        <span className="num" style={{ fontWeight: 600, color: colour }}>
          {score}
        </span>
      </div>
      <span style={{ height: 6, borderRadius: 3, background: "var(--bg-inset)", display: "block" }}>
        <span
          style={{
            display: "block",
            height: "100%",
            width: `${score}%`,
            borderRadius: 3,
            background: colour,
            transition: "width var(--tp-dur-slow) var(--tp-ease)",
          }}
        />
      </span>
      <span className="faint" style={{ fontSize: "var(--text-xs)" }}>
        {detail}
      </span>
    </div>
  );
}

const STRONG = 55;
const WEAK = 35;

/** Health score (0–100, left axis) drawn over the instrument's close (right axis). */
function HealthHistoryChart({ points, name }: { points: HealthPoint[]; name: string }) {
  const width = 900;
  const height = 260;
  const pad = { top: 14, right: 64, bottom: 24, left: 34 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  if (points.length < 2) {
    return <EmptyState icon="info" title="No history" description="Not enough scored days in this window." />;
  }

  const closes = points.map((p) => p.close);
  let lo = Math.min(...closes);
  let hi = Math.max(...closes);
  if (hi === lo) {
    hi += 1;
    lo -= 1;
  }
  const x = (i: number) => pad.left + (i / (points.length - 1)) * innerW;
  const yHealth = (v: number) => pad.top + innerH - (v / 100) * innerH;
  const yPrice = (v: number) => pad.top + innerH - ((v - lo) / (hi - lo)) * innerH;
  const path = (y: (p: HealthPoint) => number) =>
    points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ");

  const xLabels = [0, Math.round((points.length - 1) / 3), Math.round((2 * (points.length - 1)) / 3), points.length - 1];
  const last = points[points.length - 1];

  return (
    <div className="chart-box">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="chart-svg"
        style={{ height }}
        preserveAspectRatio="none"
        role="img"
        aria-label={`Health score history for ${name} from ${date(points[0].time)} to ${date(last.time)}, latest ${last.health}`}
      >
        {/* Bands: strong above 55, weak below 35 */}
        <rect x={pad.left} y={yHealth(100)} width={innerW} height={yHealth(STRONG) - yHealth(100)} fill="var(--bull)" opacity="0.06" />
        <rect x={pad.left} y={yHealth(WEAK)} width={innerW} height={yHealth(0) - yHealth(WEAK)} fill="var(--bear)" opacity="0.06" />
        {[0, WEAK, STRONG, 100].map((v) => (
          <g key={v}>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={yHealth(v)}
              y2={yHealth(v)}
              stroke="var(--chart-grid)"
              strokeDasharray={v === WEAK || v === STRONG ? "3 3" : undefined}
            />
            <text x={pad.left - 6} y={yHealth(v)} textAnchor="end" dominantBaseline="middle" fontSize="10" fill="var(--text-tertiary)">
              {v}
            </text>
          </g>
        ))}
        {[lo, (lo + hi) / 2, hi].map((v) => (
          <text key={v} x={width - pad.right + 6} y={yPrice(v)} dominantBaseline="middle" fontSize="10" fill="var(--text-tertiary)" className="num">
            {num(v, 0)}
          </text>
        ))}
        {xLabels.map((i, k) => (
          <text
            key={`${i}-${k}`}
            x={x(i)}
            y={height - 6}
            textAnchor={k === 0 ? "start" : k === xLabels.length - 1 ? "end" : "middle"}
            fontSize="10"
            fill="var(--text-tertiary)"
          >
            {date(points[i].time)}
          </text>
        ))}
        <path d={path((p) => yPrice(p.close))} fill="none" stroke="var(--text-tertiary)" strokeWidth="1.4" opacity="0.7" />
        <path d={path((p) => yHealth(p.health))} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" />
        <circle cx={x(points.length - 1)} cy={yHealth(last.health)} r="3.5" fill="var(--accent)" />
      </svg>
      <div className="row gap-4 wrap faint" style={{ fontSize: "var(--text-xs)", marginTop: "var(--sp-2)" }}>
        <span>
          <span style={{ display: "inline-block", width: 14, height: 2, background: "var(--accent)", verticalAlign: "middle", marginRight: 6 }} />
          Health score (left, 0–100)
        </span>
        <span>
          <span style={{ display: "inline-block", width: 14, height: 2, background: "var(--text-tertiary)", verticalAlign: "middle", marginRight: 6 }} />
          {name} close (right)
        </span>
        <span>Green band = strong (55+) · Red band = weak (below 35)</span>
      </div>
    </div>
  );
}

function HealthBacktestCard({ backtest, name }: { backtest: HealthBacktest; name: string }) {
  const [horizon, setHorizon] = React.useState(backtest.horizons[backtest.horizons.length - 1]?.horizon_days ?? 20);
  const current = backtest.horizons.find((h) => h.horizon_days === horizon) ?? backtest.horizons[0];

  return (
    <Card
      title="Does the score work?"
      subtitle={`${num(backtest.tested_days, 0)} scored days of ${name}, ${date(backtest.from_time)} – ${date(backtest.to_time)}. What happened next after each kind of day.`}
      actions={
        <div className="row gap-2">
          {backtest.horizons.map((h) => (
            <Button
              key={h.horizon_days}
              size="sm"
              variant={h.horizon_days === horizon ? "primary" : "secondary"}
              onClick={() => setHorizon(h.horizon_days)}
            >
              Next {h.horizon_days} days
            </Button>
          ))}
        </div>
      }
    >
      {!current ? (
        <EmptyState icon="info" title="Not enough history" description={backtest.summary} />
      ) : (
        <>
          <div className="table-wrap">
            <table className="data" style={{ minWidth: 480 }}>
              <thead>
                <tr>
                  <th>Health on the day</th>
                  <th style={{ textAlign: "right" }}>Days</th>
                  <th style={{ textAlign: "right" }}>Avg return, next {current.horizon_days}d</th>
                  <th style={{ textAlign: "right" }}>Up %</th>
                </tr>
              </thead>
              <tbody>
                {current.rows.map((row) => (
                  <tr key={row.bucket} style={row.bucket.startsWith("All") ? { fontWeight: 600 } : undefined}>
                    <td>{row.bucket}</td>
                    <td className="num" style={{ textAlign: "right" }}>{num(row.days, 0)}</td>
                    <td className={`num ${tone(row.avg_return_pct)}`} style={{ textAlign: "right" }}>{pct(row.avg_return_pct)}</td>
                    <td className="num" style={{ textAlign: "right" }}>{row.hit_rate_pct === null ? "—" : `${num(row.hit_rate_pct, 1)}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p style={{ fontSize: "var(--text-sm)", marginTop: "var(--sp-3)" }}>{backtest.summary}</p>
          <p className="faint" style={{ fontSize: "var(--text-xs)", marginTop: "var(--sp-2)" }}>{backtest.note}</p>
        </>
      )}
    </Card>
  );
}

export default function MarketDoctorPage() {
  const [symbol, setSymbol] = React.useState("NIFTY 50");
  const [draft, setDraft] = React.useState(symbol);
  const [period, setPeriod] = React.useState<Period>("Last 1 year");

  const condition = useAsync(
    (signal) => api.marketCondition({ symbol, period }, signal),
    [symbol, period],
  );

  const data = condition.data;

  return (
    <main className="page">
      <PageHeader
        eyebrow="Analysis"
        title="Market Doctor"
        description="A seven-pillar read on the current regime, each pillar scored from measured indicators rather than opinion."
        actions={
          <Button variant="secondary" icon="refresh" onClick={condition.reload} loading={condition.loading}>
            Re-diagnose
          </Button>
        }
      />

      <Card style={{ marginBottom: "var(--sp-5)" }}>
        <div className="row wrap gap-3" style={{ alignItems: "flex-end" }}>
          <div style={{ width: 190 }}>
            <Field label="Instrument" htmlFor="doc-symbol">
              <SymbolInput id="doc-symbol" value={draft} onChange={setDraft} onCommit={setSymbol} />
            </Field>
          </div>
          <div style={{ width: 165 }}>
            <Field label="Window">
              <select className="select" value={period} onChange={(event) => setPeriod(event.target.value as Period)}>
                {PERIODS.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          {data ? (
            <>
              <div className="grow" />
              <div className="row gap-3 wrap" style={{ alignSelf: "center" }}>
                <Badge tone={data.health_score >= 55 ? "bull" : data.health_score >= 35 ? "warn" : "bear"}>
                  {data.verdict}
                </Badge>
                <Badge tone="neutral">
                  {data.candles} candles · {data.period}
                </Badge>
              </div>
            </>
          ) : null}
        </div>
      </Card>

      {condition.loading && !data ? (
        <SkeletonCard height={420} />
      ) : condition.error || !data ? (
        <Card>
          <EmptyState
            icon="alert"
            title="Diagnosis unavailable"
            description={condition.error ?? "The service returned no result for this instrument and window."}
            action={
              <Button variant="secondary" icon="refresh" onClick={condition.reload}>
                Try again
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="stack">
          <div className="grid grid-sidebar">
            <Card title="Health score">
              <div className="col" style={{ alignItems: "center", gap: "var(--sp-3)" }}>
                <ScoreRing score={data.health_score} label="of 100" />
                <Badge tone={data.health_score >= 55 ? "bull" : data.health_score >= 35 ? "warn" : "bear"}>
                  {data.verdict}
                </Badge>
              </div>

              <div className="divider" style={{ margin: "var(--sp-4) 0" }} />
              <div className="col gap-2" style={{ fontSize: "var(--text-sm)" }}>
                <div className="row-between">
                  <span className="muted">Instrument</span>
                  <b>
                    {data.name} <span className="faint num">· {data.symbol}</span>
                  </b>
                </div>
                <div className="row-between">
                  <span className="muted">Pillars scored</span>
                  <b className="num">{data.pillars.length}</b>
                </div>
                <div className="row-between">
                  <span className="muted">Weakest pillar</span>
                  <b className="num" style={{ color: "var(--bear)" }}>
                    {[...data.pillars].sort((a, b) => a.score - b.score)[0]?.pillar ?? "—"}
                  </b>
                </div>
                <div className="row-between">
                  <span className="muted">Strongest pillar</span>
                  <b className="num" style={{ color: "var(--bull)" }}>
                    {[...data.pillars].sort((a, b) => b.score - a.score)[0]?.pillar ?? "—"}
                  </b>
                </div>
              </div>
              <div className="divider" style={{ margin: "var(--sp-4) 0" }} />
              <p className="faint" style={{ fontSize: "var(--text-xs)" }}>
                {data.historical_context}
              </p>
            </Card>

            <Card title="Seven pillars" subtitle="Each pillar is an independent 0–100 score. The health score is their mean.">
              <div className="stack col gap-4">
                {data.pillars.map((pillar) => (
                  <PillarBar
                    key={pillar.pillar}
                    pillar={pillar.pillar}
                    score={pillar.score}
                    detail={pillar.detail}
                  />
                ))}
              </div>
            </Card>
          </div>

          <Card
            title="Health score history"
            subtitle={`The same seven-pillar score, recomputed for every day in the window using only data up to that day.`}
          >
            <HealthHistoryChart points={data.health_history ?? []} name={data.name} />
          </Card>

          {data.backtest ? <HealthBacktestCard backtest={data.backtest} name={data.name} /> : null}

          <div className="grid grid-2">
            <Card title="Observations" subtitle={`${data.observations.length} statements derived from the scored pillars.`}>
              {data.observations.length === 0 ? (
                <EmptyState icon="info" title="No observations" description="The diagnosis produced no narrative statements." />
              ) : (
                <ul className="prose" style={{ margin: 0 }}>
                  {data.observations.map((line, index) => (
                    <li key={index}>{line}</li>
                  ))}
                </ul>
              )}

              <div className="divider" style={{ margin: "var(--sp-4) 0" }} />
              <span className="field-label">Risks</span>
              {data.risks.length === 0 ? (
                <p className="faint" style={{ fontSize: "var(--text-sm)", marginTop: "var(--sp-2)" }}>
                  No risk flags were raised in this window.
                </p>
              ) : (
                <ul className="prose" style={{ margin: "var(--sp-2) 0 0" }}>
                  {data.risks.map((line, index) => (
                    <li key={index} style={{ color: "var(--warn)" }}>
                      {line}
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card title="What to monitor" subtitle="Concrete levels and events that would change this read.">
              {data.monitor.length === 0 ? (
                <EmptyState icon="info" title="Nothing flagged" description="The diagnosis produced no monitoring triggers." />
              ) : (
                <ul className="prose" style={{ margin: 0 }}>
                  {data.monitor.map((line, index) => (
                    <li key={index}>{line}</li>
                  ))}
                </ul>
              )}

              {data.sector_leaders.length > 0 ? (
                <>
                  <div className="divider" style={{ margin: "var(--sp-4) 0" }} />
                  <span className="field-label">Leading sectors in this window</span>
                  <div className="stack-sm col gap-2" style={{ marginTop: "var(--sp-2)" }}>
                    {data.sector_leaders.map((leader) => (
                      <div key={leader.sector} className="row-between" style={{ fontSize: "var(--text-sm)" }}>
                        <span className="muted">{leader.sector}</span>
                        <b className={`num ${tone(leader.change_pct)}`}>{pct(leader.change_pct)}</b>
                      </div>
                    ))}
                  </div>
                </>
              ) : null}

              <div className="divider" style={{ margin: "var(--sp-4) 0" }} />
              <Disclaimer>{data.disclaimer}</Disclaimer>
              <p className="faint" style={{ fontSize: "var(--text-xs)", marginTop: "var(--sp-2)" }}>
                Scored on {num(data.candles, 0)} candles for {data.name}.{" "}
                <Link href="/research" className="muted">
                  Change instrument →
                </Link>
              </p>
            </Card>
          </div>
        </div>
      )}
    </main>
  );
}
