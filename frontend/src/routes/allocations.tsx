import { Alert, AlertDescription } from "@/components/ui/alert";
import { AllocationList } from "@/components/allocation-list";

export function AllocationsPage() {
  return (
    <div className="container mx-auto py-8 space-y-6">
      <section>
        <h1 className="text-3xl font-bold tracking-tight">分配</h1>
        <Alert className="mt-3">
          <AlertDescription>
            開放的模型不用領取，任何一把<strong>金鑰</strong>都能直接使用；<strong>分配</strong>＝你用過的模型與每月上限。
          </AlertDescription>
        </Alert>
      </section>
      <AllocationList />
    </div>
  );
}
