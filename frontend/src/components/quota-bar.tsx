import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";
import { cn } from "@/lib/utils";

export interface Quota {
  status: "not_started" | "counting" | "saving" | "exhausted" | "stopped" | "org_saving" | "org_stopped";
  percent: number | null;
  enforced: boolean;
  resets_on: string;
  starts_on: string | null;
  topup: { max_percent: number; left: number } | null;
  /** In the order they are used. */
  sources?: QuotaSource[];
}
export interface QuotaSource {
  kind: "personal" | "group";
  name: string | null;
  percent: number;
  expires_on: string | null;
  note: string | null;
}

/** Whether it lasts at the recent pace; null when there is too little to go on. */
export interface Outlook {
  runs_out_on: string | null;
  advice: "expensive_model" | "long_context" | null;
  suggested_model: string | null;
}
const NEARLY = 80;

const monthDay = (iso: string) => `${Number(iso.slice(5, 7))} 月 ${Number(iso.slice(8, 10))} 日`;
/** Groups end at a moment; months at the start of a day. */
const until = (s: QuotaSource) =>
  s.expires_on === null
    ? "沒有期限"
    : s.kind === "personal"
      ? `${monthDay(s.expires_on)}重新計算`
      : `到 ${new Date(s.expires_on).toLocaleString("zh-TW", { month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })}`;
/** 01/21（20 日後）, counted from today in Taiwan, where the month is kept. */
function dayAhead(iso: string): string {
  const today = new Date(Date.now() + 8 * 3_600_000).toISOString().slice(0, 10);
  const days = Math.round((Date.parse(iso) - Date.parse(today)) / 86_400_000);
  return `${iso.slice(5, 7)}/${iso.slice(8, 10)}（${days <= 0 ? "今天" : `${days} 日後`}）`;
}
const fullDate = (iso: string) => `${iso.slice(0, 4)} 年 ${monthDay(iso)}`;

const onlyGroups = (q: Quota) => !!q.sources?.length && q.enforced && q.sources.every((s) => s.kind === "group");

function afterwards(q: Quota): string {
  if (q.status === "exhausted") return "年度預算已用完，所有模型都暫停。請向管理員詢問何時恢復。";
  if (q.status === "saving") {
    return `本月預算只夠大家使用主力模型，其他模型暫停到 ${monthDay(q.resets_on)}。`;
  }
  if (q.status === "org_stopped") return "你所屬組織的年度額度已用完，所有模型都停止。需要繼續請找組織的管理者。";
  if (q.status === "org_saving") return "你所屬組織的年度額度已用完，目前只能使用主力模型。";
  if (q.status === "stopped") return "所有模型都已停止。需要繼續使用請找主辦人。";
  if (onlyGroups(q)) return "用完後所有模型都會停止。";
  if (!q.enforced) return "目前只提醒，不會停用任何模型。";
  return "用完後主力模型照常可用，其他模型可以自己加額，或等下個月。";
}

/** At most one thing to change, and only when it would make a difference. */
function Pace({ outlook: o }: { outlook: Outlook }) {
  if (!o.runs_out_on) return <p>照最近的速度，夠用到月底。</p>;
  return (
    <div className="space-y-1">
      <p className="font-medium">照最近的速度，大約 {dayAhead(o.runs_out_on)}用完。</p>
      {o.advice === "expensive_model" && (
        <p className="text-sm text-muted-foreground">
          主要是用了較貴的模型。日常工作換成 {o.suggested_model} 最省；重要的工作，仍值得用好的模型。
        </p>
      )}
      {o.advice === "long_context" && (
        <p className="text-sm text-muted-foreground">主要是對話很長，每一步都會重讀。做完一件事就開新對話，最省。</p>
      )}
    </div>
  );
}

/** What is left, like a battery. No amounts: money reads like credit to spend.
 * The date it starts over is named only when it helps, so as not to invite using it up. */
export function QuotaBar({ quota: q, outlook }: { quota: Quota; outlook?: Outlook | null }) {
  if (q.percent === null) {
    return (
      <p className="text-sm text-muted-foreground">
        {q.starts_on
          ? `每月額度從 ${fullDate(q.starts_on)}開始計算，之後這裡會顯示還剩幾 %。`
          : "每月額度還沒開始計算，目前沒有限制。"}
      </p>
    );
  }
  const left = Math.max(0, 100 - q.percent);
  const sources = q.sources ?? [];
  const monthly = sources.length === 0 ? q.status !== "stopped" : sources.some((s) => s.kind === "personal");
  const nearly = q.percent >= NEARLY || !!outlook?.runs_out_on;
  const explain = nearly || q.status !== "counting" || !q.enforced || onlyGroups(q);
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm text-muted-foreground">{monthly ? "本月還剩" : "還剩"}</span>
        <span className="text-3xl font-bold tabular-nums">{left}%</span>
      </div>
      <div
        role="progressbar"
        aria-label="剩餘額度"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={left}
        className="h-3 overflow-hidden rounded-full bg-muted"
      >
        <div
          className={cn("h-full rounded-full", q.percent >= NEARLY ? "bg-amber-500" : "bg-primary")}
          style={{ width: `${left}%` }}
        />
      </div>
      {outlook && q.status === "counting" && <Pace outlook={outlook} />}
      <p className="text-sm text-muted-foreground">
        {explain ? afterwards(q) : "沒用到的不會浪費，會留給之後的月份和大家。"}
        {nearly && monthly && q.status === "counting" && `${dayAhead(q.resets_on)}重新計算。`}
      </p>
      {sources.some((s) => s.kind === "group") && <Sources sources={sources} />}
      {q.topup && nearly && <Topup topup={q.topup} />}
    </div>
  );
}

/** One percentage above; where it comes from only for those who ask. */
function Sources({ sources }: { sources: QuotaSource[] }) {
  return (
    <details className="rounded-md border p-3 text-sm">
      <summary className="cursor-pointer font-medium">額度從哪裡來</summary>
      <ul className="mt-3 space-y-2">
        {sources.map((s, i) => (
          <li key={i} className="flex justify-between gap-3">
            <span className="min-w-0 break-words">
              {s.name ?? "每月個人額度"}
              <span className="block text-xs text-muted-foreground">
                {until(s)}
                {s.note && `。${s.note}`}
              </span>
            </span>
            <span className="shrink-0 tabular-nums">還剩 {Math.max(0, 100 - s.percent)}%</span>
          </li>
        ))}
      </ul>
      {sources.length > 1 && <p className="mt-3 text-xs text-muted-foreground">由上往下依序使用，先用最快到期的。</p>}
    </details>
  );
}

/** More for this month without asking anyone; the purpose is kept for admins to look back at. */
function Topup({ topup }: { topup: NonNullable<Quota["topup"]> }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const [open, setOpen] = React.useState(false);
  const [percent, setPercent] = React.useState("");
  const [purpose, setPurpose] = React.useState("");
  const n = Number(percent);
  const valid = Number.isInteger(n) && n >= 1 && n <= topup.max_percent && purpose.trim().length >= 5;

  const add = useMutation<Quota, ApiError, void>({
    mutationFn: () =>
      api("/me/budget/topups", {
        method: "POST",
        body: JSON.stringify({ percent: n, purpose: purpose.trim() }),
      }),
    onSuccess: () => {
      toast({ title: "已加額，立即可用" });
      setOpen(false);
      setPercent("");
      setPurpose("");
      void qc.invalidateQueries({ queryKey: ["me", "spending"] });
    },
    onError: (e) => toast({ title: "無法加額", description: e.message, variant: "destructive" }),
  });

  if (topup.left === 0) {
    return <p className="text-xs text-muted-foreground">本月加額次數已用完。</p>;
  }
  if (!open) {
    return (
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        我要加額
      </Button>
    );
  }
  return (
    <div className="space-y-3 rounded-md border p-3 text-sm">
      <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
        <div className="space-y-1">
          <Label htmlFor="topup-purpose">用途（至少 5 個字）</Label>
          <Input id="topup-purpose" maxLength={200} value={purpose} onChange={(e) => setPurpose(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="topup-percent">加多少 %（最多 {topup.max_percent}）</Label>
          <Input id="topup-percent" inputMode="numeric" value={percent} onChange={(e) => setPercent(e.target.value)} />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        送出後立即可用，不需要審核；到月底為止。本月還能加 {topup.left} 次。
      </p>
      <div className="flex gap-2">
        <Button size="sm" disabled={!valid || add.isPending} onClick={() => add.mutate()}>
          立即加額
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          取消
        </Button>
      </div>
    </div>
  );
}
