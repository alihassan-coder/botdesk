"use client";

import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/**
 * Try the demo: opens the demo team as a guest (sample data, in this browser only), then the app.
 * The same door as "Explore the demo" on the sign-in page, except that someone already signed in
 * keeps their own team.
 */
export function TryDemoButton({ className }: { className?: string }) {
  const router = useRouter();
  return (
    <Button
      className={className}
      onClick={async () => {
        await actions.openDemo();
        router.push("/home");
      }}
    >
      Try the demo
    </Button>
  );
}
