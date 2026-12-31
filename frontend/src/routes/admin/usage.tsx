import { useQuery } from "@tanstack/react-query";
import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";

import { PersonName } from "@/components/person-name";
import { useMoney } from "@/contexts/money";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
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
import { UsageCharts } from "@/components/admin-usage-charts";
import { TimeRangeSelect } from "@/components/time-range-select";
import { ApiError, api } from "@/lib/api-client";
import { apiBlob, triggerDownload } from "@/lib/download";
import { type RangePreset, type TimeRange } from "@/lib/time-range";

interface UsageItem {
  group_key: string;
  display_name: string | null;
  email?: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  cached_tokens: number;
  total_cost_usd: number;
  call_count: number;
}

interface UsageResponse {
  from: string;
  to: string;
  group_by: string;
  items: UsageItem[];
}

interface GroupMembersResponse {
  group_id: string;
  members: UsageItem[];
}

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function thirtyDaysAgo(): string {
  const d = new Date();
  d.setDate(d.getDate() - 30);
  return isoDate(d);
}

export function AdminUsagePage() {
  const { format } = useMoney();
  const [params, setParams] = useSearchParams();
  const { toast } = useToast();

  const from = params.get("from") ?? thirtyDaysAgo();
  const to = params.get("to") ?? isoDate(new Date());
  const groupBy = (params.get("group_by") ?? "member") as "member" | "model" | "group";
  const serviceOnly = params.get("service_only") === "true";

  const fromIso = `${from}T00:00:00Z`;
  const toIso = `${to}T23:59:59Z`;

  // Phase 14 US3: a shared <TimeRangeSelect> drives from/to (stored in the URL so
  // the range survives reloads/sharing). Default preset is 自訂 to preserve the
  // page's historical explicit-date behaviour.
  const range: TimeRange = {
    preset: (params.get("preset") as RangePreset | null) ?? "custom",
    from,
    to,
  };
  const onRangeChange = (next: TimeRange) => {
    setParams((prev) => {
      const n = new URLSearchParams(prev);
      n.set("preset", next.preset);
      n.set("from", next.from);
      n.set("to", next.to);
      return n;
    });
  };

  const setParam = (key: string, value: string | null) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value === null) next.delete(key);
      else next.set(key, value);
      return next;
    });
  };

  const query = useQuery<UsageResponse, ApiError>({
    queryKey: ["admin", "usage", { from, to, groupBy, serviceOnly }],
    queryFn: () => {
      const sp = new URLSearchParams();
      sp.set("from", fromIso);
      sp.set("to", toIso);
      sp.set("group_by", groupBy);
      if (serviceOnly) sp.set("service_only", "true");
      return api<UsageResponse>(`/admin/usage?${sp.toString()}`);
    },
  });

  const [tokens, setTokens] = React.useState(false);
  const items = [...(query.data?.items ?? [])].sort((a, b) => b.total_cost_usd - a.total_cost_usd);
  const total = items.reduce((sum, it) => sum + it.total_cost_usd, 0);

  const download = async (format: "csv" | "json") => {
    try {
      const sp = new URLSearchParams();
      sp.set("from", fromIso);
      sp.set("to", toIso);
      sp.set("group_by", groupBy);
      if (serviceOnly) sp.set("service_only", "true");
      const blob = await apiBlob(`/admin/usage.${format}?${sp.toString()}`);
      triggerDownload(`usage-${from}-${to}.${format}`, blob);
    } catch (err) {
      toast({
        title: "下載失敗",
        description: err instanceof Error ? err.message : String(err),
        variant: "destructive",
      });
    }
  };

  return (
    <div className="container mx-auto py-8 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-3xl font-bold">用量</h1>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => void download("csv")}>
            下載 CSV
          </Button>
          <Button variant="outline" onClick={() => void download("json")}>
            下載 JSON
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3 p-4 bg-card rounded-lg border">
        <TimeRangeSelect value={range} onChange={onRangeChange} />
        <div>
          <Label htmlFor="group_by">分組</Label>
          <Select value={groupBy} onValueChange={(v) => setParam("group_by", v)}>
            <SelectTrigger id="group_by" className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="member">依成員</SelectItem>
              <SelectItem value="model">依模型</SelectItem>
              <SelectItem value="group">依群組</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-2 pl-3">
          <Switch
            id="service_only"
            checked={serviceOnly}
            onCheckedChange={(checked) => setParam("service_only", checked ? "true" : null)}
          />
          <Label htmlFor="service_only">只看固定服務</Label>
        </div>
      </div>

      {groupBy === "group" && (
        <Alert>
          <AlertDescription>
            一個人可以在多個群組，各群組的加總<strong>可能重複計算</strong>、不等於平台總用量。
            點一列可展開該群組的成員明細。
          </AlertDescription>
        </Alert>
      )}

      {query.isLoading && <p className="text-muted-foreground">載入中…</p>}
      {query.error && (
        <Alert variant="destructive">
          <AlertDescription>
            {query.error.code === "invalid_time_range"
              ? "時間區間不合法"
              : query.error.message}
          </AlertDescription>
        </Alert>
      )}

      {query.data && (
        <>
          <div className="flex items-center justify-between gap-3">
            <p className="text-sm text-muted-foreground">
              {groupBy === "group" ? "依花費排序。" : `依花費排序，共 ${format(total)}。`}
              快取輸入比一般輸入便宜很多，所以 token 多不代表花得多。
            </p>
            <Button variant="outline" size="sm" aria-pressed={tokens} onClick={() => setTokens((v) => !v)}>
              {tokens ? "收起 token 明細" : "看 token 明細"}
            </Button>
          </div>
          <Table className="responsive-table">
            <TableHeader>
              <TableRow>
                <TableHead>{{ member: "成員", model: "模型", group: "群組" }[groupBy]}</TableHead>
                <TableHead className="text-right">花費</TableHead>
                {groupBy !== "group" && <TableHead className="text-right">占比</TableHead>}
                <TableHead className="text-right">呼叫次數</TableHead>
                {tokens && TOKENS.map(([name]) => (
                  <TableHead key={name} className="text-right">{name}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((it) =>
                groupBy === "group" ? (
                  <GroupRow key={it.group_key} item={it} tokens={tokens} fromIso={fromIso} toIso={toIso} />
                ) : (
                  <TableRow key={it.group_key}>
                    <TableCell className="font-medium" data-label="對象">
                      <Link
                        to={groupBy === "member" ? `/admin/member/${it.group_key}` : `/admin/model/${it.group_key}`}
                        className="block max-w-[240px] truncate hover:underline"
                      >
                        <ItemName it={it} />
                      </Link>
                    </TableCell>
                    <Numbers it={it} tokens={tokens} total={total} />
                  </TableRow>
                ),
              )}
              {items.length === 0 && (
                <TableRow>
                  <TableCell colSpan={4} className="py-8 text-center text-muted-foreground">
                    此區間沒有使用紀錄
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </>
      )}

      <UsageCharts fromIso={fromIso} toIso={toIso} />
    </div>
  );
}

const ItemName = ({ it }: { it: UsageItem }) =>
  it.email ? <PersonName person={{ email: it.email, display_name: it.display_name }} /> : (it.display_name ?? it.group_key);

const cachedShare = (it: UsageItem) =>
  it.prompt_tokens > 0 ? `${Math.round((it.cached_tokens / it.prompt_tokens) * 100)}%` : "—";

const TOKENS: [string, (it: UsageItem) => string][] = [
  ["輸入 token", (it) => it.prompt_tokens.toLocaleString()],
  ["其中快取", cachedShare],
  ["輸出 token", (it) => it.completion_tokens.toLocaleString()],
  ["其中推理", (it) => it.reasoning_tokens.toLocaleString()],
];

/** `total` left out: these rows overlap, so a share would mislead. */
function Numbers({ it, tokens, total }: { it: UsageItem; tokens: boolean; total?: number }) {
  const { format } = useMoney();
  return (
    <>
      <TableCell className="text-right tabular-nums" data-label="花費">{format(it.total_cost_usd)}</TableCell>
      {total !== undefined && (
        <TableCell className="text-right tabular-nums" data-label="占比">
          {total > 0 ? Math.round((it.total_cost_usd / total) * 100) : 0}%
        </TableCell>
      )}
      <TableCell className="text-right tabular-nums" data-label="呼叫次數">{it.call_count.toLocaleString()}</TableCell>
      {tokens && TOKENS.map(([name, value]) => (
        <TableCell key={name} className="text-right tabular-nums text-muted-foreground" data-label={name}>
          {value(it)}
        </TableCell>
      ))}
    </>
  );
}

function GroupRow({ item, tokens, fromIso, toIso }: {
  item: UsageItem;
  tokens: boolean;
  fromIso: string;
  toIso: string;
}) {
  const { format } = useMoney();
  const [open, setOpen] = React.useState(false);
  const drill = useQuery<GroupMembersResponse, ApiError>({
    queryKey: ["admin", "usage", "group-members", item.group_key, fromIso, toIso],
    enabled: open,
    queryFn: () => {
      const sp = new URLSearchParams({ from: fromIso, to: toIso });
      return api<GroupMembersResponse>(
        `/admin/usage/group/${encodeURIComponent(item.group_key)}/members?${sp.toString()}`,
      );
    },
  });

  return (
    <>
      <TableRow className="cursor-pointer hover:bg-muted/50" onClick={() => setOpen((v) => !v)}>
        <TableCell className="font-medium" data-label="群組">
          {open ? "▾ " : "▸ "}
          {item.display_name ?? item.group_key}
        </TableCell>
        <Numbers it={item} tokens={tokens} />
      </TableRow>
      {open && (
        <TableRow>
          <TableCell colSpan={8} className="bg-muted/30 p-0">
            <div className="p-3">
              <div className="mb-1 text-xs text-muted-foreground">
                {item.display_name ?? item.group_key} 的成員明細
              </div>
              {drill.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
              {drill.data && drill.data.members.length === 0 && (
                <p className="text-sm text-muted-foreground">此群組在區間內無用量。</p>
              )}
              {drill.data && drill.data.members.length > 0 && (
                <table className="w-full text-sm block overflow-x-auto sm:table">
                  <tbody>
                    {[...drill.data.members].sort((a, b) => b.total_cost_usd - a.total_cost_usd).map((m) => (
                      <tr key={m.group_key} className="border-t border-border/50">
                        <td className="py-1"><ItemName it={m} /></td>
                        <td className="py-1 text-right">{format(m.total_cost_usd)}</td>
                        <td className="py-1 text-right">{m.call_count} 次</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </TableCell>
        </TableRow>
      )}
    </>
  );
}
