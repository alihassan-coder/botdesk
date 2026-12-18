import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/** Unlink a computer, after asking: its tools stop working for your bots until it's linked again. */
export function UnlinkDesktopButton({ desktopId, name, thisComputer = false }: { desktopId: string; name: string; thisComputer?: boolean }) {
  const unlink = async () => {
    const result = await actions.unlinkDesktop(desktopId);
    if (!result.ok) return void toast.error(result.error);
    toast.success(`${name} unlinked`);
  };
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive">Unlink</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Unlink {name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {thisComputer ? "This computer" : "It"} stops working for your bots, and anything it&apos;s doing for them stops.
            Bots set to its tools use their backup model for you until you link a computer again.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={unlink}>Unlink</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
