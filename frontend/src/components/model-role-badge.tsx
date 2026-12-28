import { Badge } from "@/components/ui/badge";
import { ROLE_LABEL, useModelRoles } from "@/lib/model-roles";

/** 主力 / 進階 plus the approximate cost relative to the default 主力 model. */
export function ModelRoleBadge({ slug, className = "" }: { slug: string; className?: string }) {
  const { configured, roleOf } = useModelRoles();
  if (!configured) return null;
  const { role, cost_multiple } = roleOf(slug);
  const showCost = cost_multiple !== null && cost_multiple !== 1;
  return (
    <Badge
      variant={role === "everyday" ? "default" : "outline"}
      className={`shrink-0 whitespace-nowrap ${className}`}
      title={showCost ? "以寫程式助理的一般用法估算，和預設的主力模型相比" : undefined}
    >
      {showCost ? `${ROLE_LABEL[role]}・花費約 ${cost_multiple} 倍` : ROLE_LABEL[role]}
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
