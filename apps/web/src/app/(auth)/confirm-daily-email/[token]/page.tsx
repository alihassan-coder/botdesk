import { Suspense } from "react";
import type { Metadata } from "next";
import { ConfirmDailyEmailScreen } from "@/features/auth/confirm-daily-email-screen";

export const metadata: Metadata = { title: "Confirm your daily email", robots: { index: false }, referrer: "no-referrer" };

/* The link we send to an address before the first daily email. The token resolves inside <Suspense>. */
export default function ConfirmDailyEmailPage({ params }: PageProps<"/confirm-daily-email/[token]">) {
  return (
    <Suspense fallback={null}>
      {params.then(({ token }) => (
        <ConfirmDailyEmailScreen token={token} />
      ))}
    </Suspense>
  );
}
