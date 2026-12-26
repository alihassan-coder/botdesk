import { useRef, useState, type MouseEvent } from "react";
import { Maximize2 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useApprovalPictureUrl } from "@/data/store";
import type { Approval } from "@/data/types";

/**
 * The bot's browser window right before the press (ADR 0064). It opens larger here and not in a new tab: from the desktop
 * app a tab would open in your own browser, where you may not be signed in. On a phone it opens at the spot you tapped.
 * Only whoever may decide gets it from the API: for anyone else, and once it's gone, a line says so.
 */
export function WindowPicture({ approval }: { approval: Approval }) {
  const url = useApprovalPictureUrl(approval.id);
  const [broken, setBroken] = useState(false);
  /** How far across and down the small picture you pressed, 0 to 1. A key presses its middle. */
  const spot = useRef({ x: 0.5, y: 0.5 });

  function rememberSpot({ clientX, clientY, detail, currentTarget }: MouseEvent) {
    const box = currentTarget.getBoundingClientRect();
    spot.current = detail === 0 ? { x: 0.5, y: 0.5 } : { x: (clientX - box.left) / box.width, y: (clientY - box.top) / box.height };
  }
  /** The larger picture has its size now: bring what you pressed to the middle. */
  function goToSpot(picture: HTMLImageElement) {
    const view = picture.parentElement;
    view?.scrollTo?.(spot.current.x * picture.offsetWidth - view.clientWidth / 2, spot.current.y * picture.offsetHeight - view.clientHeight / 2);
  }

  if (!approval.hasPicture) return <p className="mt-3 text-xs text-muted-foreground">BotDesk couldn&apos;t take a picture of the window this time.</p>;
  if (!url || broken) return <p className="mt-3 text-xs text-muted-foreground">Only the person whose computer it is can see the picture of the window.</p>;
  return (
    <Dialog>
      <figure className="mt-3">
        <DialogTrigger onClick={rememberSpot} className="relative block w-full cursor-zoom-in overflow-hidden rounded-xl border outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          {/* eslint-disable-next-line @next/next/no-img-element -- the API's bytes need the session cookie; next/image would fetch them without it */}
          <img src={url} alt="The browser window right before the press" decoding="async" onError={() => setBroken(true)} className="max-h-96 w-full bg-muted/40 object-contain object-top" />
          <span className="absolute right-2 bottom-2 flex items-center gap-1.5 rounded-full bg-background/95 px-2.5 py-1 text-xs font-medium text-foreground shadow-sm ring-1 ring-foreground/10 pointer-coarse:py-2">
            <Maximize2 className="size-3.5" aria-hidden /> Enlarge
          </span>
        </DialogTrigger>
        <figcaption className="mt-1 text-xs text-muted-foreground">Taken by BotDesk right before the press. The red line is around what was pressed.</figcaption>
      </figure>
      <DialogContent className="max-w-[calc(100%-1rem)] gap-3 p-3 sm:max-w-[min(80rem,calc(100%-3rem))]">
        <DialogHeader className="gap-1 pr-10 pl-1">
          <DialogTitle>The window right before the press</DialogTitle>
          <DialogDescription>The red line is around what was pressed.<span className="sm:hidden"> Slide to see the rest.</span></DialogDescription>
        </DialogHeader>
        {/* On a phone as tall as the screen allows, so its words can be read, and as wide as that makes it. */}
        <div tabIndex={0} role="group" aria-label="The picture, larger" className="mx-auto w-fit max-w-full overflow-auto overscroll-contain rounded-lg border outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          {/* eslint-disable-next-line @next/next/no-img-element -- as above */}
          <img src={url} alt="" onLoad={(event) => goToSpot(event.currentTarget)} className="h-[75dvh] w-auto max-w-none sm:h-auto sm:max-h-[80dvh] sm:max-w-full" />
        </div>
      </DialogContent>
    </Dialog>
  );
}
