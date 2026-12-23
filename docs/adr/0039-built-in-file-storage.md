# 0039: Built-in file storage in the database

- Status: accepted (the builder's decision under the owner's hand-over of 2026-12-22)
- Date: 2026-12-22
- Changes: [ADR 0017](0017-bot-browsers-and-file-storage.md) §2 and [ADR 0032](0032-public-server-on-vercel.md) decision 4
- Based on: [ADR 0008](0008-free-and-open-source.md) (free), [ADR 0017](0017-bot-browsers-and-file-storage.md) (file storage)

## Context

The public server's disk is wiped, so it runs with `LOCAL_FILES=false`, and every new organization had to set up S3 or Cloudinary before anyone could attach a photo or a bot could save a report. Almost nobody will.

## Decision

1. Where there is no lasting disk, the default storage is the database BotDesk already has: `DatabaseStorage`, behind the same `FileStorage` interface. Self-hosted servers with a disk keep Local.
2. One row a file in its own table, `file_blobs`, keyed by organization and storage key. `files` stays the list of record, so details and lists never load bytes. No chunks: files are small, and the API already holds a whole file in memory to take or send it.
3. It works inside the caller's transaction, so bytes and row are saved or removed together, and there are no leftovers. Writers take turns with a Postgres advisory lock held to commit, so two servers can't both take the last space. Removing a file or organization removes the bytes. Removing a bot deletes, after its rows are gone and in the same transaction, every blob of the organization that no `files` row points to: its own, one uploaded while it was being removed, and any a server of the older version left during a deploy. That removal is the only time this clean-up runs.
4. Limits, all server settings: 4 MB a file, 100 MB an organization, 300 MB for the server, and 200 MB an hour written by an organization (Postgres keeps replaced bytes until vacuum, which no quota sees; counted per server process). As a ceiling every process shares, nothing more is written once the table takes 600 MB on disk (`DATABASE_FILES_TABLE_MAX_MB`). The table doesn't shrink by itself, so past that an operator runs `VACUUM FULL file_blobs`. Neon's free plan holds [1 GB](https://neon.com/blog/neon-free-plan-1-gb-per-project), shared with chats, run events, the job queue and memories, which grow with use.
5. Choosing S3 or Cloudinary sends new files there. Files already built in stay, open as before and count until deleted (unlike Local or an old bucket, the database is always reachable). Nothing is copied over.

## Considered options

- **Vercel Blob or another hosted store with the maintainers' keys.** Another account, limit and secret to run.
- **Copying files to the new storage on a switch.** A background job that can half fail; not worth it for at most 100 MB.

## Consequences

- A file is at most 4 MB because Vercel refuses request bodies over [4.5 MB](https://vercel.com/docs/functions/limitations#request-body-size). The web says so before uploading, and sends a smaller copy of a photo that's over it (a JPEG, at most 2560 pixels on its longest side). Downloads are streamed.
- Deleted bytes are reused by Postgres after vacuum; the database doesn't shrink at once.
- The 300 MB is shared, so about three organizations can fill it. That is the free server's limit; a self-hoster raises it.
