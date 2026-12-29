import { Link, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { getApplication } from "@/lib/applications";

/** Phase 28: the steps for one tool. */
export function AppDetailPage() {
  const { appId } = useParams();
  const app = getApplication(appId);

  if (!app) {
    return (
      <div className="container mx-auto py-10 max-w-md text-center space-y-4">
        <h1 className="text-xl font-semibold">找不到這個工具</h1>
        <Button asChild variant="outline">
          <Link to="/start">回開始使用</Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="container mx-auto py-8 max-w-3xl space-y-6">
      <Link to="/start" className="text-sm text-muted-foreground hover:underline">← 開始使用</Link>
      <section className="flex items-start gap-4">
        <div className="shrink-0 rounded-md bg-muted p-3 text-foreground">
          <app.Logo className="h-10 w-10" />
        </div>
        <div>
          <h1 className="text-3xl font-bold tracking-tight">{app.name}</h1>
          <p className="text-muted-foreground mt-1">{app.blurb}</p>
        </div>
      </section>
      <app.Detail />
    </div>
  );
}
