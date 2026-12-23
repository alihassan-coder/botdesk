import { Button } from "@/components/ui/button";

/** A small button on the waiting line, tall enough for a finger on a touch screen. */
export function LineButton(props: React.ComponentProps<typeof Button>) {
  return <Button size="sm" variant="outline" className="pointer-coarse:h-11 pointer-coarse:px-4" {...props} />;
}
