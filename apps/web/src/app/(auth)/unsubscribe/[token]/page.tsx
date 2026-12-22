import { Suspense } from "react";
import type { Metadata } from "next";
import { UnsubscribeScreen } from "@/features/auth/unsubscribe-screen";

export const metadata: Metadata = { title: "Stop the daily email", robots: { index: false }, referrer: "no-referrer" };

/* The link at the bottom of the daily email. The token resolves inside <Suspense>. */
export default function UnsubscribePage({ params }: PageProps<"/unsubscribe/[token]">) {
  return (
    <Suspense fallback={null}>
      {params.then(({ token }) => (
        <UnsubscribeScreen token={token} />
      ))}
    </Suspense>
  );
}
