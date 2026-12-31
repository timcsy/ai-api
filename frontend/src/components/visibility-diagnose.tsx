import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { byName, fullName } from "@/lib/person";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiError, api } from "@/lib/api-client";

interface VisibilityCheck {
  check: "credential_gate" | "organization" | "denied_groups" | "default_access" | "allowed_groups";
  pass: boolean;
  provider?: string;
  open?: boolean;
  groups?: string[];
}

interface VisibilityResult {
  visible: boolean;
  reason_chain: VisibilityCheck[];
}

interface AdminMember {
  id: string;
  email: string;
  display_name?: string | null;
  status: string;
}

interface CatalogModel {
  slug: string;
  display_name: string;
  provider: string;
}

interface Props {
  /** Pre-fill model side; member side becomes picker */
  modelSlug?: string;
  /** Pre-fill member side; model side becomes picker */
  memberId?: string;
  /** Compact mode for embedding inside a card */
  compact?: boolean;
}

export function VisibilityDiagnose({ modelSlug, memberId, compact = false }: Props) {
  const [selectedMember, setSelectedMember] = React.useState(memberId ?? "");
  const [selectedModel, setSelectedModel] = React.useState(modelSlug ?? "");

  const members = useQuery<AdminMember[], ApiError>({
    queryKey: ["admin", "members"],
    queryFn: () => api<AdminMember[]>("/admin/members"),
    enabled: !memberId,
  });
  const models = useQuery<CatalogModel[], ApiError>({
    queryKey: ["admin", "catalog-models-admin"],
    queryFn: () => api<CatalogModel[]>("/admin/catalog/models"),
    enabled: !modelSlug,
  });
  const enabled = !!(selectedMember && selectedModel);
  const result = useQuery<VisibilityResult, ApiError>({
    queryKey: ["admin", "diagnose", selectedMember, selectedModel],
    queryFn: () =>
      api<VisibilityResult>(
        `/admin/diagnose/visibility?member_id=${encodeURIComponent(selectedMember)}&model_slug=${encodeURIComponent(selectedModel)}`,
      ),
    enabled,
  });

  return (
    <Card>
      <CardHeader className={compact ? "pb-3" : undefined}>
        <CardTitle className="text-base">為什麼能用或不能用</CardTitle>
        <CardDescription>
          看某個人能不能用某個模型，以及原因。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          {!memberId && (
            <div>
              <Select value={selectedMember} onValueChange={setSelectedMember}>
                <SelectTrigger><SelectValue placeholder="選成員" /></SelectTrigger>
                <SelectContent>
                  {[...(members.data ?? [])].sort(byName).map((m) => (
                    <SelectItem key={m.id} value={m.id}>{fullName(m)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          {!modelSlug && (
            <div>
              <Select value={selectedModel} onValueChange={setSelectedModel}>
                <SelectTrigger><SelectValue placeholder="選模型" /></SelectTrigger>
                <SelectContent>
                  {models.data?.map((m) => (
                    <SelectItem key={m.slug} value={m.slug}>{m.slug}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
        </div>

        {!enabled && (
          <p className="text-xs text-muted-foreground">選好人和模型就會顯示。</p>
        )}

        {result.isLoading && enabled && <p className="text-sm">檢查中…</p>}

        {result.data && (
          <div className="space-y-2">
            <div>
              <Badge variant={result.data.visible ? "default" : "outline"} className={result.data.visible ? "" : "text-amber-700 border-amber-500"}>
                {result.data.visible ? "✓ 可以用" : "✗ 不能用"}
              </Badge>
            </div>
            <ol className="text-xs space-y-1">
              {result.data.reason_chain.map((check, i) => (
                <li key={i} className="flex items-start gap-2 border-l-2 pl-2 border-muted">
                  <span className="font-mono">{check.pass ? "✓" : "✗"}</span>
                  <span className="flex-1">{explain(check)}</span>
                </li>
              ))}
            </ol>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** One check in plain words. */
function explain(c: VisibilityCheck): React.ReactNode {
  const groups = (c.groups ?? []).map((g) => `「${g}」`).join("、");
  switch (c.check) {
    case "credential_gate":
      return c.pass ? (
        "供應商有可用的憑證"
      ) : (
        <>
          供應商 {c.provider} 沒有可用的憑證。
          <Link to="/admin/providers" className="text-primary underline">
            去新增
          </Link>
        </>
      );
    case "organization":
      return "這個模型只給其他組織使用";
    case "denied_groups":
      return c.pass ? "不在排除的群組" : `在排除的群組 ${groups}，移出後就能用`;
    case "default_access":
      return c.open ? "開放給所有人" : "只開放給指定的群組";
    case "allowed_groups":
      if (c.pass) return `在可以用的群組 ${groups}`;
      return groups ? `不在可以用的群組。加入 ${groups} 其中一個就能用` : "還沒有指定任何群組，所以沒有人能用";
  }
}
