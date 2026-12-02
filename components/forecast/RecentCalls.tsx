"use client";

import * as React from "react";
import { Badge, Card, Metric, SkeletonCard } from "@/components/ui";
import { AsyncBoundary, useAsync } from "@/lib/hooks";
import { api } from "@/lib/api";
import { date, num, pct, pctPlain } from "@/lib/format";

/**
 * The model's next-day call for each recent session, beside the real close.
 * Every row was produced by a model trained only on data up to its own day.
 */
export function RecentCalls({ symbol, days = 10 }: { symbol: string; days?: number }) {
  const state = useAsync((signal) => api.recentCalls(symbol, days, signal), [symbol, days]);
  const data = state.data;

  return (
    <Card
      title="Recent predictions vs actual"
      subtitle={`${symbol} · each day's call for the next close, made with data up to that day only`}
    >
      <AsyncBoundary
        loading={state.loading}
        error={state.error ?? data?.error ?? null}
        onRetry={state.reload}
        isEmpty={!data || data.calls.length === 0}
        skeleton={<SkeletonCard height={260} />}
        emptyTitle="No track record yet"
        emptyDescription="This instrument needs real daily history before calls can be checked."
      >
        {data ? (
          <div className="stack">
            <div className="metric-grid">
              <Metric
                label="Hit rate"
                value={pctPlain(data.accuracy, 1)}
                hint={`${data.correct ?? 0} of ${data.resolved ?? 0} calls correct`}
                tone={data.accuracy != null && data.baseline_accuracy != null
                  ? data.accuracy > data.baseline_accuracy ? "bull" : data.accuracy < data.baseline_accuracy ? "bear" : "muted"
                  : "muted"}
              />
              <Metric label="Always-UP baseline" value={pctPlain(data.baseline_accuracy, 1)} hint="same days" />
              <Metric label="Avg close error" value={pctPlain(data.avg_close_error_pct, 2)} hint="expected vs actual" />
            </div>

            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Based on close of</th>
                    <th>Base close</th>
                    <th>Model call</th>
                    <th>Expected close</th>
                    <th>Actual close</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {data.calls.map((call) => (
                    <tr key={call.anchor_time}>
                      <td>{date(call.anchor_time)}</td>
                      <td>{num(call.base_close)}</td>
                      <td>
                        <Badge tone={call.direction === "UP" ? "bull" : "bear"}>{call.direction}</Badge>
                        <span className="faint" style={{ marginLeft: 8 }}>{pctPlain(call.probability, 1)}</span>
                      </td>
                      <td>{num(call.expected_close)}</td>
                      <td>
                        {call.status === "resolved" ? (
                          <>
                            {num(call.actual_close)}
                            <div className={`faint ${(call.actual_change_pct ?? 0) >= 0 ? "bull" : "bear"}`}>
                              {date(call.target_time)} · {pct(call.actual_change_pct)}
                            </div>
                          </>
                        ) : (
                          <span className="faint">next trading day</span>
                        )}
                      </td>
                      <td>
                        {call.status === "resolved" ? (
                          <Badge tone={call.correct ? "bull" : "bear"}>{call.correct ? "Correct" : "Missed"}</Badge>
                        ) : (
                          <Badge tone="warn">Waiting for close</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <p className="faint" style={{ fontSize: "var(--text-xs)" }}>
              The percentage next to each call is the model&apos;s confidence in that direction, not the size of the move.
              Expected close = base × (1 + (2p − 1) × average daily move of the last 20 sessions), where p is the
              probability of UP. A call is correct when the real close moved in the called direction. New closes
              from NSE are added automatically every evening. {data.resolved != null && data.resolved < 20
                ? `Only ${data.resolved} checked calls: too few to judge the model on their own.`
                : ""}
            </p>
          </div>
        ) : null}
      </AsyncBoundary>
    </Card>
  );
}
