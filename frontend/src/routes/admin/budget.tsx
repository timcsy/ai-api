import * as React from "react";
import { PersonName } from "@/components/person-name";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Link } from "react-router-dom";

import { useMoney } from "@/contexts/money";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";

type State = "ample" | "tight" | "saving";

interface Config {
  total_amount: number | null;
  currency: "TWD" | "USD";
  twd_per_usd: number;
  start_date: string;
  end_date: string;
  month_weights: number[];
  reserve_percent: number;
  borrow_percent: number;
  member_daily_alert_usd: number | null;
  member_alerts_enabled: boolean;
  enforce: boolean;
  advanced_allowance_usd: number | null;
  topup_max_usd: number | null;
  topup_max_count: number;
  topup_pool_percent: number;
  member_daily_cap_usd: number | null;
  fallback_quota_usd: number | null;
}

interface Overview {
  phase: "not_started" | "active" | "ended";
  state: State | null;
  total_usd: number;
  spent_usd: number;
  /** Set aside for organisations with a limit; not in the total. */
  organizations_usd?: number;
  reserve_usd: number;
  month_allotment_usd: number;
  month_spent_usd: number;
  month_forecast_usd: number | null;
  borrow_limit_usd: number;
  everyday_reserve_usd: number | null;
  would_affect: number;
  runs_out_on: string | null;
  enough_data: boolean;
  everyday_configured: boolean;
  unpriced_calls: number;
  alert_threshold_usd: number;
  quota_usd: number | null;
  planned_quota_usd: number | null;
  exhausted: boolean;
  in_force: { topup_max_usd: number; member_daily_cap_usd: number } | null;
}

interface BudgetDay {
  day: string;
  state: State;
  allotment_usd: number;
  spent_usd: number;
  forecast_usd: number | null;
  would_affect: number;
  alerted_members: number;
}

interface BudgetResp {
  config: Config | null;
  /** The suppliers' amounts add up to it, so it is not typed here. */
  total_from_suppliers?: boolean;
  period_from_suppliers?: boolean;
  suggested: Config;
  overview: Overview | null;
  days: BudgetDay[];
  topups: { id: string; email: string; display_name: string | null; amount_usd: number; purpose: string; created_at: string }[];
  unpriced_models: string[];
  /** Used while the field is blank. */
  fallback_quota_usd: number;
}

const STATE: Record<State, { label: string; text: string; variant: "secondary" | "default" | "destructive" }> = {
  ample: { label: "充裕", text: "照目前的速度，本月用不完。", variant: "secondary" },
  tight: { label: "偏緊", text: "連續幾天的預測都接近或超過本月額度。", variant: "default" },
  saving: { label: "省用", text: "剩下的錢大約只夠大家用主力模型到月底。", variant: "destructive" },
};

const month = (ym: string) => `${ym.slice(0, 4)} 年 ${Number(ym.slice(5))} 月`;

function Figure({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div>
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-xl font-bold tabular-nums">{value}</div>
      {note && <div className="text-xs text-muted-foreground">{note}</div>}
    </div>
  );
}

function OverviewCard({ o, preview, enforce }: { o: Overview; preview: boolean; enforce: boolean }) {
  const { format } = useMoney();
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          {preview ? "預覽（尚未儲存）" : "目前狀況"}
          {o.state && <Badge variant={STATE[o.state].variant}>{STATE[o.state].label}</Badge>}
        </CardTitle>
        <CardDescription>
          {o.phase === "not_started" && "預算期間還沒開始。"}
          {o.phase === "ended" && "預算期間已經結束，請填新的年度。"}
          {o.state && STATE[o.state].text}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Figure label="年度總額" value={format(o.total_usd)} note={`已用 ${format(o.spent_usd)}`} />
          {o.phase === "active" && (
            <>
              <Figure
                label="本月額度"
                value={format(o.month_allotment_usd)}
                note={`最多再向後面借 ${format(o.borrow_limit_usd)}`}
              />
              <Figure label="本月已用" value={format(o.month_spent_usd)} />
              <Figure
                label="預計月底"
                value={o.month_forecast_usd === null ? "—" : format(o.month_forecast_usd)}
                note={o.enough_data ? "依近 7 天平均，誤差可能不小" : "資料太少，還不能預測"}
              />
            </>
          )}
        </div>
        {o.phase === "active" && (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {o.enough_data && (
              <li>
                {o.runs_out_on
                  ? `照最近的速度，大約 ${month(o.runs_out_on)}用完；使用人數增加會更早。`
                  : "照最近的速度，可以用到年度結束；使用人數增加時要再看。"}
              </li>
            )}
            {!!o.organizations_usd && (
              <li>另外有 {format(o.organizations_usd)} 分給有自己上限的組織，不在上面的總額與花費裡。</li>
            )}
            {o.exhausted && <li>年度總額已經用完{enforce && "，目前所有模型都暫停"}。</li>}
            <li>
              本月每人的額度是 {format(o.quota_usd ?? 0)}，所有模型都算在內。
              {enforce ? "" : "如果啟用年度預算，"}預計用完額度、其他模型會暫停的有 {o.would_affect} 人。
            </li>
            {o.planned_quota_usd !== null && o.quota_usd !== null && o.planned_quota_usd < o.quota_usd && (
              <li>
                照現在的設定應該是 {format(o.planned_quota_usd)}；月中不調降，下個月 1 日再重新計算。
              </li>
            )}
            {!o.everyday_configured && (
              <li>還沒有設定主力模型，所以無法判斷「省用」。請到「模型」頁設定一個主力並勾選新安裝預設。</li>
            )}
            {o.unpriced_calls > 0 && <li>有 {o.unpriced_calls} 筆用量的模型還沒定價，花費被低估。</li>}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

// Text fields stay text while typing; converted once on preview / save.
const PLAIN = ["twd_per_usd", "reserve_percent", "borrow_percent", "topup_max_count", "topup_pool_percent"] as const;
// Blank means "work it out from usage".
const AUTO = ["member_daily_alert_usd", "advanced_allowance_usd", "topup_max_usd", "member_daily_cap_usd", "fallback_quota_usd"] as const;
type TextKey = "total_amount" | (typeof PLAIN)[number] | (typeof AUTO)[number];
type Form = Omit<Config, TextKey | "month_weights"> & Record<TextKey, string> & { month_weights: string[] };

const text = (n: number | null | undefined) => (n == null ? "" : String(n));
const num = (s: string) => (s.trim() === "" ? NaN : Number(s));

function toForm(c: Config): Form {
  const texts = Object.fromEntries((["total_amount", ...PLAIN, ...AUTO] as const).map((k) => [k, text(c[k])]));
  return { ...c, ...(texts as Record<TextKey, string>), month_weights: c.month_weights.map(String) };
}

function toConfig(f: Form): Config | null {
  const plain = Object.fromEntries(PLAIN.map((k) => [k, num(f[k])])) as Record<(typeof PLAIN)[number], number>;
  const auto = Object.fromEntries(
    AUTO.map((k) => [k, f[k].trim() === "" ? null : num(f[k])]),
  ) as Record<(typeof AUTO)[number], number | null>;
  const c: Config = {
    ...f,
    ...plain,
    ...auto,
    total_amount: num(f.total_amount),
    month_weights: f.month_weights.map(num),
  };
  const within = (n: number, lo: number, hi: number) => Number.isInteger(n) && n >= lo && n <= hi;
  const ok =
    Number(c.total_amount) > 0 &&
    c.twd_per_usd > 0 &&
    c.start_date !== "" &&
    c.end_date > c.start_date &&
    c.month_weights.every((w) => within(w, 0, 1000)) &&
    c.month_weights.some((w) => w > 0) &&
    within(c.reserve_percent, 0, 50) &&
    within(c.borrow_percent, 0, 100) &&
    within(c.topup_max_count, 0, 20) &&
    within(c.topup_pool_percent, 0, 100) &&
    AUTO.every((k) => c[k] === null || Number(c[k]) > 0);
  return ok ? c : null;
}

function BudgetForm({ data }: { data: BudgetResp }) {
  const { format } = useMoney();
  const qc = useQueryClient();
  const { toast } = useToast();
  const [form, setForm] = React.useState<Form>(() => toForm(data.config ?? data.suggested));
  const [preview, setPreview] = React.useState<Overview | null>(null);
  const config = toConfig(form);

  const set = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
    setPreview(null);
  };
  const fail = (title: string) => (e: ApiError) =>
    toast({ title, description: e.message, variant: "destructive" });

  const previewMut = useMutation<Overview, ApiError, Config>({
    mutationFn: (c) => api("/admin/budget/preview", { method: "POST", body: JSON.stringify(c) }),
    onSuccess: setPreview,
    onError: fail("無法預覽"),
  });
  const saveMut = useMutation<BudgetResp, ApiError, Config>({
    mutationFn: (c) => api("/admin/budget", { method: "PUT", body: JSON.stringify(c) }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["exchange-rate"] });
      toast({ title: "預算已儲存" });
      setPreview(null);
      qc.setQueryData(["admin", "budget"], r);
    },
    onError: fail("儲存失敗"),
  });

  const shown = preview ?? data.overview;
  const auto = (k: TextKey, now: number | null | undefined, more: string) =>
    `${form[k].trim() === "" ? `空白＝自動${now ? `，目前約 ${format(now)}` : ""}。` : ""}${more}`;
  const field = (id: TextKey | "start_date" | "end_date", label: string, type = "text", hint?: string) => (
    <div className="space-y-1">
      <Label htmlFor={`b-${id}`}>{label}</Label>
      <Input
        id={`b-${id}`}
        type={type}
        inputMode={type === "text" ? "decimal" : undefined}
        value={form[id]}
        onChange={(e) => set({ [id]: e.target.value })}
      />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );

  return (
    <>
      {shown && <OverviewCard o={shown} preview={preview !== null} enforce={form.enforce} />}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">怎麼分給每個人</CardTitle>
          <CardDescription>
            {data.total_from_suppliers ? (
              <>
                總額{data.period_from_suppliers && "與起訖日"}來自
                <Link to="/admin/providers" className="mx-1 underline">
                  供應商
                </Link>
                ，要改請到那裡。這裡的設定都有建議值，可以不改。
              </>
            ) : (
              "只需要填總額與起訖日，其他都有建議值。"
            )}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 empty:hidden sm:grid-cols-2 lg:grid-cols-4">
            {!data.total_from_suppliers && (
              <>
                {field("total_amount", "年度總額")}
                <div className="space-y-1">
                  <Label htmlFor="b-currency">幣別</Label>
                  <select
                    id="b-currency"
                    className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                    value={form.currency}
                    onChange={(e) => set({ currency: e.target.value as Config["currency"] })}
                  >
                    <option value="TWD">台幣</option>
                    <option value="USD">美元</option>
                  </select>
                </div>
              </>
            )}
            {!data.period_from_suppliers && (
              <>
                {field("start_date", "開始日", "date")}
                {field("end_date", "結束日", "date")}
              </>
            )}
          </div>
          <details className="rounded-md border p-3">
            <summary className="cursor-pointer text-sm font-medium">進階設定（可以不改）</summary>
            <div className="mt-4 space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                {field("twd_per_usd", "匯率（1 美元＝幾台幣）")}
                {field("reserve_percent", "預備金（%）", "text", "先留著不分配，最後兩個月自動釋出。")}
                {field("borrow_percent", "本月最多向後面借（%）", "text", "借了，後面幾個月會變少。")}
              </div>
              <fieldset>
                <legend className="text-sm font-medium">各月比重</legend>
                <p className="text-xs text-muted-foreground">數字越大分到越多；寒暑假可以調低。</p>
                <div className="mt-2 grid grid-cols-3 gap-2 sm:grid-cols-6 lg:grid-cols-12">
                  {form.month_weights.map((w, i) => (
                    <div key={i}>
                      <Label htmlFor={`b-w${i}`} className="text-xs">
                        {i + 1} 月
                      </Label>
                      <Input
                        id={`b-w${i}`}
                        inputMode="numeric"
                        value={w}
                        onChange={(e) =>
                          set({ month_weights: form.month_weights.map((x, j) => (j === i ? e.target.value : x)) })
                        }
                      />
                    </div>
                  ))}
                </div>
              </fieldset>
              <div className="flex items-center gap-2">
                <Switch
                  id="b-alerts"
                  checked={form.member_alerts_enabled}
                  onCheckedChange={(v) => set({ member_alerts_enabled: v })}
                />
                <Label htmlFor="b-alerts">成員當天花費異常時提醒本人（儀表板與 email，每天最多一封）</Label>
              </div>
              <div className="sm:max-w-xs">
                {field(
                  "member_daily_alert_usd",
                  "提醒門檻（美元／天）",
                  "text",
auto("member_daily_alert_usd", shown?.alert_threshold_usd, "還要達到本人平常的三倍才會提醒。"),
                )}
              </div>
            </div>
          </details>
          <div className="space-y-4 rounded-md border p-3">
            <div className="flex items-start gap-2">
              <Switch id="b-enforce" checked={form.enforce} onCheckedChange={(v) => set({ enforce: v })} />
              <div>
                <Label htmlFor="b-enforce">啟用年度預算</Label>
                <p className="text-xs text-muted-foreground">
                  開啟：每人每月額度依年度總額計算。關閉或不在預算期間：每人每月用下面的固定上限。約一分鐘生效，隨時可以改。
                  兩種都是所有模型一起算，用完後主力模型照常可用；給固定服務用的金鑰不受個人額度限制。
                </p>
              </div>
            </div>
            <div className="sm:max-w-xs">
              {field("fallback_quota_usd", "沒有年度預算時，每人每月上限（美元）", "text",
                `空白＝US$${data.fallback_quota_usd}。`)}
            </div>
            {form.enforce && data.unpriced_models.length > 0 && (
              <p className="break-words text-sm text-amber-700">
                ⚠ 這些模型還沒定價，啟用後會被拒絕，請先到「模型」頁補上：{data.unpriced_models.join("、")}
              </p>
            )}
            {form.enforce && shown && !shown.everyday_configured && (
              <p className="text-sm text-amber-700">⚠ 還沒有設定主力模型，啟用後額度用完就沒有模型可用。</p>
            )}
            <details>
              <summary className="cursor-pointer text-sm font-medium">額度與加額（可以不改）</summary>
              <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {field("advanced_allowance_usd", "每人每月額度（美元）", "text",
                  auto("advanced_allowance_usd", shown?.planned_quota_usd, "調高馬上生效；調低從下個月生效。"))}
                {field("topup_max_usd", "自助加額，單次最多（美元）", "text",
                  auto("topup_max_usd", shown?.in_force?.topup_max_usd, ""))}
                {field("topup_max_count", "自助加額，每人每月次數")}
                {field("topup_pool_percent", "加額總量（本月額度的 %）")}
                {field("member_daily_cap_usd", "個人每日安全上限（美元）", "text",
                  auto("member_daily_cap_usd", shown?.in_force?.member_daily_cap_usd, "防止金鑰外流或程式失控。"))}
              </div>
            </details>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              disabled={!config || previewMut.isPending}
              onClick={() => config && previewMut.mutate(config)}
            >
              預覽
            </Button>
            <Button disabled={!config || saveMut.isPending} onClick={() => config && saveMut.mutate(config)}>
              儲存
            </Button>
          </div>
        </CardContent>
      </Card>
    </>
  );
}

export function AdminBudgetPage() {
  const { format } = useMoney();
  const q = useQuery<BudgetResp, ApiError>({
    queryKey: ["admin", "budget"],
    queryFn: () => api<BudgetResp>("/admin/budget"),
  });
  return (
    <div className="container mx-auto space-y-6 py-8">
      <div>
        <h1 className="text-3xl font-bold">額度</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {q.data?.config?.enforce
            ? "已正式啟用：狀態每小時更新一次，年度用完到開始暫停最多差一小時。"
            : "目前沒有啟用年度預算，每人每月用固定上限。"}
          花費只包含經過這個系統的用量。
        </p>
      </div>
      {q.error && (
        <Alert variant="destructive">
          <AlertDescription>{q.error.message}</AlertDescription>
        </Alert>
      )}
      {q.data && <BudgetForm data={q.data} />}
      {q.data && q.data.topups.length > 0 && (
        <section>
          <h2 className="mb-3 text-xl font-semibold">本月自助加額</h2>
          <Table className="responsive-table">
            <TableHeader>
              <TableRow>
                <TableHead>成員</TableHead>
                <TableHead className="text-right">金額</TableHead>
                <TableHead>用途</TableHead>
                <TableHead>時間</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data.topups.map((t) => (
                <TableRow key={t.id}>
                  <TableCell data-label="成員"><PersonName person={t} /></TableCell>
                  <TableCell data-label="金額" className="text-right">{format(t.amount_usd)}</TableCell>
                  <TableCell data-label="用途">{t.purpose}</TableCell>
                  <TableCell data-label="時間">{new Date(t.created_at).toLocaleString("zh-TW")}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
      {q.data && q.data.days.length > 0 && (
        <section>
          <h2 className="mb-3 text-xl font-semibold">每日紀錄</h2>
          <Table className="responsive-table">
            <TableHeader>
              <TableRow>
                <TableHead>日期</TableHead>
                <TableHead>狀態</TableHead>
                <TableHead className="text-right">本月額度</TableHead>
                <TableHead className="text-right">本月已用</TableHead>
                <TableHead className="text-right">預計月底</TableHead>
                <TableHead className="text-right">若啟用會影響</TableHead>
                <TableHead className="text-right">提醒人數</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {q.data.days.map((d) => (
                <TableRow key={d.day}>
                  <TableCell data-label="日期">{d.day}</TableCell>
                  <TableCell data-label="狀態">{STATE[d.state].label}</TableCell>
                  <TableCell data-label="本月額度" className="text-right">{format(d.allotment_usd)}</TableCell>
                  <TableCell data-label="本月已用" className="text-right">{format(d.spent_usd)}</TableCell>
                  <TableCell data-label="預計月底" className="text-right">
                    {d.forecast_usd === null ? "—" : format(d.forecast_usd)}
                  </TableCell>
                  <TableCell data-label="若啟用會影響" className="text-right">{d.would_affect} 人</TableCell>
                  <TableCell data-label="提醒人數" className="text-right">{d.alerted_members} 人</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
    </div>
  );
}
