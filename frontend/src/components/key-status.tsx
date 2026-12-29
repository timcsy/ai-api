import { Badge } from "@/components/ui/badge";

const LABEL: Record<string, string> = {
  active: "使用中",
  revoked: "已撤回",
  expired: "已到期",
  disabled: "太久沒用，已停用",
};

export function KeyStatusBadge({ status, idle }: { status: string; idle?: boolean }) {
  const active = status === "active";
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <Badge variant={active ? "default" : "secondary"}>{LABEL[status] ?? status}</Badge>
      {active && idle && <Badge variant="outline">超過 90 天沒使用</Badge>}
    </span>
  );
}
