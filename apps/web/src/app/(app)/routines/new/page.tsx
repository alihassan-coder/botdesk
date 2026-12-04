import { Suspense } from "react";
import type { Metadata } from "next";
import { RoutineFormSkeleton } from "@/components/page-skeletons";
import { CreateRoutineScreen } from "@/features/routines/create-routine-screen";

export const metadata: Metadata = { title: "New routine" };

const one = (value: string | string[] | undefined) => (typeof value === "string" && value ? value : undefined);

/* `/routine` in a chat opens ?botId=…&instructions=…. Search params resolve inside <Suspense>. */
export default function NewRoutinePage({ searchParams }: PageProps<"/routines/new">) {
  return (
    <Suspense fallback={<RoutineFormSkeleton />}>
      {searchParams.then((params) => (
        <CreateRoutineScreen prefill={{ botId: one(params.botId), instructions: one(params.instructions) }} />
      ))}
    </Suspense>
  );
}
