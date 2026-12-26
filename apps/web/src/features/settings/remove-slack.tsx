import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/** Takes Slack away for the whole organization. */
export function RemoveSlack({ workspace }: { workspace: string }) {
  async function remove() {
    const result = await actions.removeSlack();
    if (result.ok) toast.success("Slack removed");
    else toast.error(result.error);
  }
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive max-sm:h-11">Remove Slack</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove Slack?</AlertDialogTitle>
          <AlertDialogDescription>
            Bots stop answering in {workspace}, and everyone&apos;s connection ends. Chats stay in BotDesk. The app itself stays in
            Slack without a working key: delete it there, at api.slack.com/apps, if you don&apos;t need it any more.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => void remove()}>Remove Slack</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
