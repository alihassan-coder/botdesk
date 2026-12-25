import { Suspense } from "react";
import type { Metadata } from "next";
import { FilesScreen } from "@/features/files/files-screen";

export const metadata: Metadata = { title: "Files" };

/* A file's card in a chat opens ?folder=<the bot's id>. Search params resolve inside <Suspense>. */
export default function FilesPage({ searchParams }: PageProps<"/files">) {
  return (
    <Suspense fallback={<FilesScreen />}>
      {searchParams.then(({ folder }) => <FilesScreen folder={typeof folder === "string" ? folder : undefined} />)}
    </Suspense>
  );
}
