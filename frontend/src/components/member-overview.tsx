import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { SpendingCard } from "@/components/spending-card";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { UsageDetails } from "@/components/usage-details";
import { ApiError, api } from "@/lib/api-client";

/** Spec 062: how much is left, and where to go next. Everything else is one tap away. */
export function MemberOverview() {
  const keys = useQuery<{ id: string; status: string }[], ApiError>({
    queryKey: ["me", "credentials"],
    queryFn: () => api("/me/credentials"),
  });
  const started = (keys.data ?? []).some((k) => k.status === "active");

  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <h1 className="text-3xl font-bold tracking-tight">首頁</h1>
      <SpendingCard />
      {keys.isSuccess && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
            <div className="min-w-0">
              <div className="font-medium">{started ? "換一台電腦，或接上其他工具？" : "還沒開始用嗎？"}</div>
              <p className="text-sm text-muted-foreground">選一個工具，照步驟做就能開始。</p>
            </div>
            <Button asChild variant={started ? "outline" : "default"}>
              <Link to="/start">開始使用</Link>
            </Button>
          </CardContent>
        </Card>
      )}
      <UsageDetails />
    </div>
  );
}
