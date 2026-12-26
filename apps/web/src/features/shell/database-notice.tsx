import { DatabaseZap } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { useDatabaseAway } from "@/data/store";

export const DATABASE_AWAY = "BotDesk's database isn't answering.";
export const WORK_IS_SAVED = "Your work is saved. This page carries on by itself when it's back.";

/** On top of the app while the server's database doesn't answer (ADR 0061), so that nothing looks like your fault. */
export function DatabaseNotice() {
  if (!useDatabaseAway()) return null;
  return (
    <Alert role="status" className="flex items-center gap-3 rounded-none border-x-0 border-t-0 px-4 py-2">
      <DatabaseZap className="shrink-0" aria-hidden />
      <AlertDescription className="min-w-0 flex-1">
        <span className="font-medium text-foreground">{DATABASE_AWAY}</span> {WORK_IS_SAVED}
      </AlertDescription>
    </Alert>
  );
}
