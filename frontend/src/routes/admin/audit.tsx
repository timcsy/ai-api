import * as React from "react";
import { useQuery } from "@tanstack/react-query";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ApiError, api } from "@/lib/api-client";
import { PersonName } from "@/components/person-name";
import { type Named, byName, fullName } from "@/lib/person";
import { actorLabel, eventLabel } from "@/lib/status-label";

interface AuditRow {
  id: string;
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  target_type: string | null;
  target_id: string | null;
  source_ip: string | null;
  request_id: string | null;
  created_at: string;
  details: Record<string, unknown> | null;
  redacted_message: string | null;
}

const ACTOR_TYPES = ["admin", "member", "system", "anonymous"] as const;

/** People the details name besides the actor and the target, such as a key's owner. */
function aboutIds(r: AuditRow): string[] {
  const { member_id: one, member_ids: several } = r.details ?? {};
  const ids = [one, ...(Array.isArray(several) ? several : [])].filter((i): i is string => typeof i === "string");
  return [...new Set(ids)].filter((i) => i !== r.actor_id && i !== r.target_id);
}

/** A person by name; anything else, or someone since deleted, by its id. */
function Who({ id, who }: { id: string | null; who: Record<string, Named> }) {
  if (!id) return null;
  const person = who[id];
  return person ? <PersonName person={person} /> : <div className="break-all font-mono text-muted-foreground">{id}</div>;
}

export function AdminAuditPage() {
  const [eventType, setEventType] = React.useState<string>("");
  const [actorType, setActorType] = React.useState<string>("");
  const [actorId, setActorId] = React.useState("");
  const [targetType, setTargetType] = React.useState("");
  const [targetId, setTargetId] = React.useState("");
  const [includeRoutine, setIncludeRoutine] = React.useState(false);

  const eventsQuery = useQuery<string[], ApiError>({
    queryKey: ["admin", "audit-event-types"],
    queryFn: () => api<string[]>("/admin/audit/event-types"),
  });

  const params = React.useMemo(() => {
    const p = new URLSearchParams();
    if (eventType) p.set("event_type", eventType);
    if (actorType) p.set("actor_type", actorType);
    if (actorId) p.set("actor_id", actorId);
    if (targetType) p.set("target_type", targetType);
    if (targetId) p.set("target_id", targetId);
    if (includeRoutine) p.set("include_routine", "true");
    p.set("limit", "100");
    return p.toString();
  }, [eventType, actorType, actorId, targetType, targetId, includeRoutine]);

  const members = useQuery<(Named & { id: string })[], ApiError>({
    queryKey: ["admin", "members"],
    queryFn: () => api("/admin/members"),
  });
  const query = useQuery<{ rows: AuditRow[]; people?: Record<string, Named>; limit: number; offset: number }, ApiError>({
    queryKey: ["admin", "audit", params],
    queryFn: () => api(`/admin/audit?${params}`),
  });

  const who = query.data?.people ?? {};

  return (
    <div className="container mx-auto py-8 max-w-7xl space-y-4">
      <h1 className="text-2xl font-bold">稽核紀錄</h1>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 border rounded-md p-3">
        <div>
          <Label className="text-xs">事件型別</Label>
          <Select value={eventType || "all"} onValueChange={(v) => setEventType(v === "all" ? "" : v)}>
            <SelectTrigger className="mt-1"><SelectValue placeholder="全部" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部</SelectItem>
              {eventsQuery.data?.map((e) => (
                <SelectItem key={e} value={e}>{eventLabel(e)}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label className="text-xs">操作者型別</Label>
          <Select value={actorType || "all"} onValueChange={(v) => setActorType(v === "all" ? "" : v)}>
            <SelectTrigger className="mt-1"><SelectValue placeholder="全部" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部</SelectItem>
              {ACTOR_TYPES.map((a) => (
                <SelectItem key={a} value={a}>{actorLabel(a)}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label className="text-xs">操作的人</Label>
          <Select value={actorId || "all"} onValueChange={(v) => setActorId(v === "all" ? "" : v)}>
            <SelectTrigger className="mt-1"><SelectValue placeholder="全部" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部</SelectItem>
              {[...(members.data ?? [])].sort(byName).map((m) => <SelectItem key={m.id} value={m.id}>{fullName(m)}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label className="text-xs">Target 型別</Label>
          <Input className="mt-1" value={targetType} onChange={(e) => setTargetType(e.target.value)} placeholder="member / allocation / provider_credential ..." />
        </div>
        <div>
          <Label className="text-xs">Target ID</Label>
          <Input className="mt-1" value={targetId} onChange={(e) => setTargetId(e.target.value)} />
        </div>
        <label className="col-span-2 md:col-span-5 flex items-center gap-2 text-sm cursor-pointer">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={includeRoutine}
            onChange={(e) => setIncludeRoutine(e.target.checked)}
          />
          顯示系統例行事件（異常偵測器每 5 分鐘的掃描等；預設隱藏以免洗版）
        </label>
      </div>

      <p className="text-xs text-muted-foreground">
        最近 {query.data?.rows.length ?? 0} 筆（從新到舊；最多 100）
        {!includeRoutine && "，已隱藏例行系統事件"}
      </p>

      <Table className="responsive-table">
        <TableHeader>
          <TableRow>
            <TableHead>時間</TableHead>
            <TableHead>事件</TableHead>
            <TableHead>操作者</TableHead>
            <TableHead>對象</TableHead>
            <TableHead>細節</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {query.isLoading && (
            <TableRow><TableCell colSpan={5} className="text-muted-foreground">載入中…</TableCell></TableRow>
          )}
          {query.data?.rows.length === 0 && (
            <TableRow><TableCell colSpan={5} className="text-muted-foreground">無符合條件的紀錄。</TableCell></TableRow>
          )}
          {query.data?.rows.map((r) => (
            <TableRow key={r.id}>
              <TableCell className="text-xs whitespace-nowrap" data-label="時間">
                {new Date(r.created_at).toLocaleString("zh-TW")}
              </TableCell>
              <TableCell data-label="事件">
                <Badge variant="outline" className="text-xs" title={r.event_type}>{eventLabel(r.event_type)}</Badge>
              </TableCell>
              <TableCell className="text-xs" data-label="操作者">
                <div className="min-w-0">
                  <div>{actorLabel(r.actor_type)}</div>
                  <Who id={r.actor_id} who={who} />
                </div>
              </TableCell>
              <TableCell className="text-xs" data-label="對象">
                <div className="min-w-0">
                  {r.target_type && <div>{r.target_type}</div>}
                  <Who id={r.target_id} who={who} />
                  {aboutIds(r).map((id) => <Who key={id} id={id} who={who} />)}
                </div>
              </TableCell>
              <TableCell className="text-xs" data-label="細節">
                {r.details && (
                  <details>
                    <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                      展開
                    </summary>
                    <pre className="bg-muted p-2 mt-1 text-xs overflow-x-auto max-w-md">
                      {JSON.stringify(r.details, null, 2)}
                    </pre>
                  </details>
                )}
                {r.redacted_message && (
                  <p className="text-muted-foreground">{r.redacted_message}</p>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>

      <div className="flex justify-end">
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          重新整理
        </Button>
      </div>
    </div>
  );
}
