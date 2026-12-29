import type { UseMutationResult } from "@tanstack/react-query";
import * as React from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useMoney } from "@/contexts/money";
import type { ApiError } from "@/lib/api-client";
import type { Organization } from "@/lib/organizations";

type Change = UseMutationResult<Organization, ApiError, { method: string; path?: string; body?: unknown }>;

/** What an organisation may spend. Platform admins set the limit; its own admins share it out. */
export function OrgBudgetCard({ org: o, platform, change }: { org: Organization; platform: boolean; change: Change }) {
  const { format } = useMoney();
  const [editing, setEditing] = React.useState(false);
  const over = o.limit_usd === null ? 0 : o.spent_usd - o.limit_usd;
  const percent = o.limit_usd === null ? 0 : Math.floor((o.spent_usd / o.limit_usd) * 100);
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="text-lg">今年的預算</CardTitle>
            <CardDescription>
              {o.limit_usd === null
                ? "沒有自己的上限，和其他人共用平台的預算與規則。"
                : "這個組織的花費只算在自己的上限裡，用完不影響其他組織。"}
            </CardDescription>
          </div>
          {(platform || o.limit_usd !== null) && !editing && (
            <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
              {platform ? "設定上限" : "設定每月額度"}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <p>
          已用 <span className="text-xl font-bold tabular-nums">{format(o.spent_usd)}</span>
          {o.limit_usd !== null && (
            <span className="text-muted-foreground">
              ／{format(o.limit_usd)}（{percent}%）
            </span>
          )}
        </p>
        {o.limit_usd !== null && (
          <ul className="list-disc space-y-1 pl-5">
            {over >= 0 ? (
              <li className="text-destructive">
                上限已用完{over > 0 && `，超出 ${format(over)}，由平台預算支付`}。
              </li>
            ) : (
              <li>
                {o.runs_out_on
                  ? `照最近一週的速度，大約 ${new Date(`${o.runs_out_on}T00:00:00`).toLocaleDateString("zh-TW", { month: "long", day: "numeric" })}用完。`
                  : "照最近一週的速度，可以用到年度結束。"}
              </li>
            )}
            <li>
              用完後：{o.when_used_up === "stop" ? "所有模型都停止。" : "一般成員只能用主力模型，花費會超過上限；暫時帳號停止。"}
            </li>
            <li>
              {o.member_quota_usd === null
                ? "每人每月額度：和平台相同。"
                : `每人每月額度：${format(o.member_quota_usd)}，用完後主力模型照常可用。`}
            </li>
          </ul>
        )}
        {editing &&
          (platform ? (
            <LimitForm org={o} change={change} onClose={() => setEditing(false)} />
          ) : (
            <QuotaForm org={o} change={change} onClose={() => setEditing(false)} />
          ))}
      </CardContent>
    </Card>
  );
}

/** An amount in the shown currency; untouched text gives back exactly what was stored. */
function useAmount(was: number | null) {
  const { fromUsd, toUsd } = useMoney();
  const before = was === null ? "" : String(fromUsd(was));
  const [text, setText] = React.useState(before);
  const usd = text === before ? was : text.trim() ? toUsd(Number(text)) : null;
  return { text, setText, usd, bad: usd !== null && !(usd > 0) };
}

type FormProps = { org: Organization; change: Change; onClose: () => void };

function LimitForm({ org: o, change, onClose }: FormProps) {
  const { format, currency } = useMoney();
  const limit = useAmount(o.limit_usd);
  const [when, setWhen] = React.useState(o.when_used_up);
  const p = o.platform;
  // Money already gone counts even where it exceeds a limit, as the server does.
  const mine = (l: number | null) => (l === null ? 0 : Math.max(l, o.spent_usd));
  const promised = p ? p.organizations_usd - mine(o.limit_usd) + mine(limit.usd) : 0;
  const others = p ? p.others_spent_usd - (o.limit_usd === null && limit.usd !== null ? o.spent_usd : 0) : 0;
  const left = p ? p.total_usd - promised - others : 0;
  return (
    <form
      className="space-y-4 rounded-md border p-4"
      onSubmit={(e) => {
        e.preventDefault();
        change.mutate(
          { method: "PATCH", body: { limit_usd: limit.usd, when_used_up: when } },
          { onSuccess: onClose },
        );
      }}
    >
      <div>
        <Label htmlFor="org-limit">年度上限（{currency === "TWD" ? "台幣" : "美金"}）</Label>
        <Input
          id="org-limit"
          className="mt-1 max-w-48"
          inputMode="decimal"
          value={limit.text}
          onChange={(e) => limit.setText(e.target.value)}
        />
        <p className="mt-1 text-xs text-muted-foreground">
          從平台的年度預算分出來，馬上生效，不需要先「正式啟用」。空白＝沒有自己的上限。
        </p>
      </div>
      {limit.usd !== null && (
        <fieldset className="space-y-2">
          <legend className="font-medium">用完後</legend>
          {(
            [
              ["everyday", "一般成員續用主力模型", "花費會超過上限，超出的部分由平台預算支付。暫時帳號一律停止。"],
              ["stop", "全部停止", "不會再增加花費，但所有人都不能用，直到調高上限。"],
            ] as const
          ).map(([value, label, hint]) => (
            <label key={value} className="flex cursor-pointer items-start gap-2">
              <input type="radio" name="when" className="mt-1" checked={when === value} onChange={() => setWhen(value)} />
              <span>
                {label}
                <span className="block text-xs text-muted-foreground">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {p ? (
        <p className={left < 0 ? "text-destructive" : "text-muted-foreground"} role={left < 0 ? "alert" : undefined}>
          平台年度預算 {format(p.total_usd)}，分給各組織共 {format(promised)}，其他人已用 {format(others)}，
          {left < 0 ? `超過 ${format(-left)}。其他人的額度會不夠用。` : `還剩 ${format(left)}。`}
        </p>
      ) : (
        <p className="text-muted-foreground">
          還沒有設定平台的<Link to="/admin/observability/budget" className="text-primary underline">年度預算</Link>，上限以今年 1 月到 12 月計算。
        </p>
      )}
      <Buttons bad={limit.bad} change={change} onClose={onClose} />
    </form>
  );
}

function QuotaForm({ org: o, change, onClose }: FormProps) {
  const { currency } = useMoney();
  const quota = useAmount(o.member_quota_usd);
  return (
    <form
      className="space-y-4 rounded-md border p-4"
      onSubmit={(e) => {
        e.preventDefault();
        change.mutate({ method: "PATCH", body: { member_quota_usd: quota.usd } }, { onSuccess: onClose });
      }}
    >
      <div>
        <Label htmlFor="org-quota">每人每月額度（{currency === "TWD" ? "台幣" : "美金"}）</Label>
        <Input
          id="org-quota"
          className="mt-1 max-w-48"
          inputMode="decimal"
          value={quota.text}
          onChange={(e) => quota.setText(e.target.value)}
        />
        <p className="mt-1 text-xs text-muted-foreground">
          用完後主力模型照常可用，其他模型停到下個月。空白＝和平台相同。
        </p>
      </div>
      <Buttons bad={quota.bad} change={change} onClose={onClose} />
    </form>
  );
}

function Buttons({ bad, change, onClose }: { bad: boolean; change: Change; onClose: () => void }) {
  return (
    <div className="space-y-2">
      {bad && <p className="text-destructive">請填大於 0 的金額，或留空。</p>}
      {change.error && <p className="text-destructive">沒有儲存成功：{change.error.message}</p>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={bad || change.isPending}>
          儲存
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onClose}>
          取消
        </Button>
      </div>
    </div>
  );
}
