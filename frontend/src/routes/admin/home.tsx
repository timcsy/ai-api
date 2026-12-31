import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { PersonName } from "@/components/person-name";
import { Meter } from "@/components/quota-meter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { type AttentionItem, type Overview, useOverview } from "@/lib/admin-money";
import { ApiError, api } from "@/lib/api-client";

const DAY = 86_400_000;
const month = (ym: string) => `${ym.slice(0, 4)} 年 ${Number(ym.slice(5, 7))} 月`;
const percentOf = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);

/** One sentence an admin can act on, before any number. */
function verdict(o: Overview): string {
  const b = o.budget;
  if (!b || !o.period) return "還沒有設定年度預算，所以看不出夠不夠用。";
  if (b.phase === "ended") return "預算期間已經結束，請填新的年度。";
  if (b.phase === "not_started") return `預算從 ${o.period.start} 開始計算。`;
  if (b.exhausted) return `年度預算已經用完${o.period.enforce ? "，目前所有模型都暫停" : ""}。`;
  if (b.state === "saving") return "本月剩下的錢大約只夠大家用主力模型。";
  if (!b.enough_data) return "用量資料還太少，過幾天才能預測夠不夠。";
  if (b.runs_out_on) return `照最近的速度，大約 ${month(b.runs_out_on)}用完。`;
  return b.state === "tight" ? "年度還夠，但這個月會接近或超過本月的份。" : "照最近的速度，可以用到年度結束。";
}

function Money({ o }: { o: Overview }) {
  const { format } = useMoney();
  const b = o.budget;
  const now = new Date();
  const active = b?.phase === "active";
  const start = o.period ? Date.parse(o.period.start) : 0;
  const end = o.period ? Date.parse(o.period.end) + DAY : 0;
  const elapsed = o.period ? Math.round(((now.getTime() - start) / (end - start)) * 100) : 0;
  const days = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-lg">{verdict(o)}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {b && (
          <div className="grid gap-5 md:grid-cols-3">
            <div className="space-y-1">
              <div className="text-sm text-muted-foreground">年度</div>
              <div className="text-xl font-bold tabular-nums">
                {active ? `剩 ${format(Math.max(b.total_usd - b.spent_usd, 0))}` : format(b.total_usd)}
              </div>
              {active && (
                <>
                  <Meter percent={percentOf(b.spent_usd, b.total_usd)} mark={elapsed} label="年度已用" />
                  <div className="text-xs text-muted-foreground">
                    用了 {percentOf(b.spent_usd, b.total_usd)}%；直線是時間，過了 {elapsed}%
                  </div>
                </>
              )}
              {!!b.organizations_usd && (
                <div className="text-xs text-muted-foreground">
                  另有 {format(b.organizations_usd)} 分給有自己上限的組織，不在這裡面
                </div>
              )}
            </div>
            {active && (
              <div className="space-y-1">
                <div className="text-sm text-muted-foreground">本月</div>
                <div className="text-xl font-bold tabular-nums">
                  剩 {format(Math.max(b.month_allotment_usd - b.month_spent_usd, 0))}
                </div>
                <Meter
                  percent={percentOf(b.month_spent_usd, b.month_allotment_usd)}
                  mark={Math.round((now.getDate() / days) * 100)}
                  label="本月已用"
                />
                <div className="text-xs text-muted-foreground">
                  用了 {format(b.month_spent_usd)}，本月的份是 {format(b.month_allotment_usd)}
                  {b.month_forecast_usd !== null && `；依近 7 天，月底約 ${format(b.month_forecast_usd)}`}
                </div>
              </div>
            )}
            {active && (
              <div className="space-y-1">
                <div className="text-sm text-muted-foreground">每人每月額度</div>
                <div className="text-xl font-bold tabular-nums">
                  {b.quota_usd === null ? "計算中" : format(b.quota_usd)}
                </div>
                <div className="text-xs text-muted-foreground">
                  {o.people_near_limit.used_up} 人用完、{o.people_near_limit.close} 人用超過八成。
                  {o.period?.enforce ? "用完後仍可用主力模型。" : "目前只計算，不會擋人。"}{" "}
                  <Link to="/admin/member" className="underline">
                    看成員
                  </Link>
                </div>
              </div>
            )}
          </div>
        )}
        {o.suppliers.length > 0 && (
          <div className="space-y-3 border-t pt-4">
            <div className="flex items-center justify-between text-sm">
              <span className="font-medium">各供應商剩多少</span>
              <Link to="/admin/providers" className="text-muted-foreground underline">
                供應商
              </Link>
            </div>
            {o.suppliers.map((s) => (
              <div key={s.id} className="space-y-1 text-sm">
                <div className="flex flex-wrap justify-between gap-x-3">
                  <span>{s.name}</span>
                  <span className="tabular-nums">
                    {s.amount_usd === null
                      ? `已用 ${format(s.spent_usd)}，還沒填金額`
                      : `剩 ${format(Math.max(s.amount_usd - s.spent_usd, 0))}（用了 ${s.percent}%）`}
                  </span>
                </div>
                {s.percent !== null && <Meter percent={s.percent} label={`${s.name} 已用`} />}
                <div className="text-xs text-muted-foreground">
                  {[
                    s.runs_out_on && (!s.end_date || s.runs_out_on < s.end_date)
                      ? `依近 7 天的速度，${s.runs_out_on} 用完`
                      : s.amount_usd !== null && "依近 7 天的速度，用得到到期",
                    s.end_date && `${s.end_date} 到期`,
                  ]
                    .filter(Boolean)
                    .join("・")}
                </div>
              </div>
            ))}
          </div>
        )}
        {!b && (
          <Button asChild size="sm">
            <Link to={o.suppliers.some((s) => s.amount_usd !== null) ? "/admin/observability/budget" : "/admin/providers"}>
              設定年度預算
            </Link>
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function Attention({ items, refused }: { items: AttentionItem[]; refused: Overview["refused_7d"] }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const resume = useMutation<unknown, ApiError, AttentionItem>({
    mutationFn: (i) =>
      api(`/admin/allocations/${i.allocation_id}/${i.status === "paused" ? "resume" : "unquarantine"}`, {
        method: "POST",
      }),
    onSuccess: () => {
      toast({ title: "已恢復" });
      void qc.invalidateQueries({ queryKey: ["admin"] });
    },
    onError: (e) => toast({ title: "沒有恢復", description: e.message, variant: "destructive" }),
  });
  return (
    <Card className={items.length > 0 ? "border-amber-500" : undefined}>
      <CardHeader className="pb-3">
        <CardTitle className="text-lg">
          {items.length > 0 ? `需要處理（${items.length}）` : "目前沒有需要處理的事"}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {items.length > 0 && (
          <ul className="divide-y">
            {items.map((i) => (
              <li key={i.allocation_id ?? i.kind + i.title} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="min-w-0">
                  <div className="break-words font-medium">{i.title}</div>
                  <div className="text-xs text-muted-foreground">{i.detail}</div>
                </div>
                <div className="flex gap-2">
                  {i.kind === "stopped" && (
                    <Button size="sm" disabled={resume.isPending} onClick={() => resume.mutate(i)}>
                      恢復
                    </Button>
                  )}
                  <Button asChild size="sm" variant="outline">
                    <Link to={i.to}>去看</Link>
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <p className="text-muted-foreground">
          {refused.calls > 0
            ? `近 7 天有 ${refused.people} 人因為額度用完被擋下，共 ${refused.calls} 次。`
            : "近 7 天沒有人因為額度用完被擋下。"}
        </p>
      </CardContent>
    </Card>
  );
}

interface Line {
  key: string;
  name: React.ReactNode;
  cost: number;
}

/** The last line is always the rest, so the list adds up to the total. */
function Ranking({ title, lines, rest, restLabel, total, all }: {
  title: string;
  lines: Line[];
  rest: number;
  restLabel: string | null;
  total: number;
  all: string;
}) {
  const { format } = useMoney();
  const rows = restLabel ? [...lines, { key: "rest", name: restLabel, cost: rest }] : lines;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-sm">
        <h3 className="font-medium">{title}</h3>
        <Link to={all} className="text-muted-foreground underline">
          看全部
        </Link>
      </div>
      <ul className="space-y-2 text-sm">
        {rows.map((r) => (
          <li key={r.key}>
            <div className="flex justify-between gap-3">
              <span className="min-w-0 truncate">{r.name}</span>
              <span className="shrink-0 tabular-nums">
                {format(r.cost)}
                <span className="ml-2 inline-block w-10 text-right text-muted-foreground">{percentOf(r.cost, total)}%</span>
              </span>
            </div>
            <div className="mt-1 h-1.5 rounded-full bg-muted">
              <div
                className={`h-1.5 rounded-full ${r.key === "rest" ? "bg-muted-foreground/40" : "bg-primary/70"}`}
                style={{ width: `${percentOf(r.cost, total)}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Where({ s }: { s: Overview["spending"] }) {
  const { format } = useMoney();
  const p = s.payers;
  const others = [
    p.group_usd > 0 && `群組額度出 ${format(p.group_usd)}`,
    p.service_usd > 0 && `固定服務用 ${format(p.service_usd)}`,
    p.removed_usd > 0 && `已移除的帳號 ${format(p.removed_usd)}`,
  ].filter(Boolean);
  const morePeople = s.people_count - s.people.length;
  const moreModels = s.models_count - s.models.length;
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-lg">錢花在哪裡</CardTitle>
        <p className="text-sm text-muted-foreground">
          近 {s.days} 天共 {format(s.total_usd)}，{s.people_count} 人用過。
          {others.length > 0 && `其中不算在個人額度裡的：${others.join("、")}。`}
        </p>
      </CardHeader>
      <CardContent className="grid gap-8 md:grid-cols-2">
        <Ranking
          title="哪些人"
          total={s.total_usd}
          lines={s.people.map((x) => ({
            key: x.id,
            cost: x.cost_usd,
            name: (
              <Link to={`/admin/member/${x.id}`} className="hover:underline">
                {x.email ? <PersonName person={{ email: x.email, display_name: x.name }} /> : x.name}
                {x.service && <span className="text-xs text-muted-foreground">固定服務</span>}
              </Link>
            ),
          }))}
          rest={s.people_rest_usd}
          restLabel={morePeople > 0 ? `其他 ${morePeople} 人` : p.removed_usd > 0 ? "已移除的帳號" : null}
          all="/admin/observability/usage"
        />
        <Ranking
          title="哪些模型"
          total={s.total_usd}
          lines={s.models.map((x) => ({
            key: x.slug,
            cost: x.cost_usd,
            name: (
              <Link to={`/admin/model/${x.slug}`} className="hover:underline">
                {x.name}
              </Link>
            ),
          }))}
          rest={s.models_rest_usd}
          restLabel={moreModels > 0 ? `其他 ${moreModels} 個模型` : null}
          all="/admin/observability/usage?group_by=model"
        />
      </CardContent>
    </Card>
  );
}

export function AdminHomePage() {
  const q = useOverview();
  return (
    <div className="container mx-auto max-w-5xl space-y-6 py-8">
      <h1 className="text-3xl font-bold">總覽</h1>
      {q.isLoading && <p className="text-muted-foreground">載入中…</p>}
      {q.error && (
        <Alert variant="destructive">
          <AlertDescription>無法載入：{q.error.message}</AlertDescription>
        </Alert>
      )}
      {q.data && (
        <>
          <Money o={q.data} />
          <Attention items={q.data.attention} refused={q.data.refused_7d} />
          <Where s={q.data.spending} />
        </>
      )}
    </div>
  );
}
