import { useTransition } from "react";
import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/** Sign your bots' own browser out of every site, after asking: whoever needs one has to sign in there again. */
export function ForgetSitesButton() {
  const [forgetting, startForgetting] = useTransition();
  const forget = () =>
    startForgetting(async () => {
      const result = await actions.forgetBrowserSites();
      if (result.ok) toast.success("Your bots are signed out of every site");
      else toast.error(result.error);
    });
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button size="sm" variant="outline" disabled={forgetting}>{forgetting ? "Forgetting…" : "Forget sign-ins"}</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Forget your bots&apos; sign-ins?</AlertDialogTitle>
          <AlertDialogDescription>
            Your bots&apos; browser closes and is signed out of every site on this computer. A bot asks you to sign in again when it needs one.
            Your own browser stays as it is.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep them</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={forget}>Forget sign-ins</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
