import { Badge } from "@/components/ui/badge";
import { ROLE_LABEL, useModelRoles } from "@/lib/model-roles";

/** 主力 / 進階. What a model costs is shown separately, by ModelCost. */
export function ModelRoleBadge({ slug, className = "" }: { slug: string; className?: string }) {
  const { configured, roleOf } = useModelRoles();
  if (!configured) return null;
  const { role } = roleOf(slug);
  return (
    <Badge
      variant={role === "everyday" ? "default" : "outline"}
      className={`shrink-0 whitespace-nowrap ${className}`}
    >
      {ROLE_LABEL[role]}
    </Badge>
  );
}

export function ModelRoleHint({ className = "" }: { className?: string }) {
  const { configured } = useModelRoles();
  if (!configured) return null;
  return (
    <p className={`text-sm text-muted-foreground ${className}`}>
      日常問答、草稿、小程式用主力模型。重要、規則很多或不能出錯的工作，建議換進階模型；主力模型比較容易漏掉少見的情況。
    </p>
  );
}
