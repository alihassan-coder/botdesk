import { useState } from "react";
import Link from "next/link";
import { Download, FolderOpen } from "lucide-react";
import {
  Attachment, AttachmentAction, AttachmentActions, AttachmentContent, AttachmentDescription, AttachmentMedia, AttachmentTitle, AttachmentTrigger,
} from "@/components/ui/attachment";
import { useFileDownloadUrl, useFileUrl } from "@/data/store";
import type { FilePart as FilePartData } from "@/data/types";
import { FileTypeIcon } from "@/features/files/file-type-icon";
import { fileNameOf, hasThumbnail } from "@/lib/attachments";
import { fileKind, filesPageFor } from "@/lib/files";
import { formatBytes } from "@/lib/format";

/**
 * A file a bot made, with its reply (ADR 0053): what it is and how big, with a way to download it and to find it
 * again in Files. A picture (a chart it drew) shows itself, large enough to read. The rest of the card opens it.
 */
export function MadeFilePart({ part }: { part: FilePartData }) {
  const url = useFileUrl(part);
  const downloadUrl = useFileDownloadUrl(part);
  const name = fileNameOf(part.path);
  // One that doesn't load (deleted since, or signed out) falls back to its icon.
  const [broken, setBroken] = useState(false);
  const picture = url && !broken && hasThumbnail(part.contentType);

  return (
    <Attachment className="w-full max-w-sm overflow-hidden has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring/50" title={part.path}>
      {picture && (
        // eslint-disable-next-line @next/next/no-img-element -- the API's bytes need the session cookie; next/image would fetch them without it
        <img src={url} alt={name} loading="lazy" decoding="async" onError={() => setBroken(true)}
          className="max-h-72 min-h-24 w-full basis-full border-b bg-muted/40 object-contain" />
      )}
      <AttachmentMedia>
        <FileTypeIcon type={part.contentType} className="size-5 text-muted-foreground" />
      </AttachmentMedia>
      <AttachmentContent>
        <AttachmentTitle>{name}</AttachmentTitle>
        <AttachmentDescription>{fileKind(part)} · {formatBytes(part.sizeBytes)}</AttachmentDescription>
      </AttachmentContent>
      <AttachmentActions className="gap-0.5 pr-2">
        {downloadUrl && (
          <AttachmentAction asChild size="icon-sm" className="pointer-coarse:size-9">
            <a href={downloadUrl} download={name} aria-label={`Download ${name}`} title="Download"><Download /></a>
          </AttachmentAction>
        )}
        <AttachmentAction asChild size="icon-sm" className="pointer-coarse:size-9">
          <Link href={filesPageFor(part.botId)} aria-label={`Open ${name} in Files`} title="Open in Files"><FolderOpen /></Link>
        </AttachmentAction>
      </AttachmentActions>
      {url && (
        <AttachmentTrigger asChild>
          <a href={url} target="_blank" rel="noreferrer" aria-label={name} />
        </AttachmentTrigger>
      )}
    </Attachment>
  );
}
