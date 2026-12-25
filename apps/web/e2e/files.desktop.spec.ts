import { expect, test } from "./fixtures";

/* Desktop: Files. What needs a real browser: opening a picture and drawing it smaller. */

test("a photo that's too big is made smaller instead of refused", async ({ page }) => {
  await page.goto("/files");
  // In main: while the page streams in, its content is there a second time, hidden, outside it.
  const picker = page.getByRole("main").getByLabel("Upload files to Shared");
  await expect(picker).toBeAttached();
  // A real 4000 × 3000 picture, half of it see-through, padded to 26 MB: the demo takes 25 MB a file.
  await picker.evaluate(async (input: HTMLInputElement) => {
    const canvas = Object.assign(document.createElement("canvas"), { width: 4000, height: 3000 });
    const pen = canvas.getContext("2d")!;
    pen.fillStyle = "#3b30ff";
    pen.fillRect(0, 0, 2000, 3000);
    const picture = await new Promise<Blob>((done) => canvas.toBlob((blob) => done(blob!), "image/png"));
    const picked = new DataTransfer();
    picked.items.add(new File([picture, new Uint8Array(26 * 1024 * 1024)], "Receipt.png", { type: "image/png" }));
    input.files = picked.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });

  await expect(page.getByText("A photo was made smaller to fit.")).toBeVisible({ timeout: 20_000 });
  const saved = page.getByRole("list", { name: "Shared files" }).getByRole("link", { name: "Receipt.jpg" });
  await expect(saved).toBeVisible();
  const picture = await page.evaluate(async (url) => {
    const blob = await (await fetch(url)).blob();
    const opened = await createImageBitmap(blob);
    const canvas = Object.assign(document.createElement("canvas"), { width: opened.width, height: opened.height });
    const pen = canvas.getContext("2d")!;
    pen.drawImage(opened, 0, 0);
    const colorAt = (x: number) => [...pen.getImageData(x, 100, 1, 1).data];
    return { type: blob.type, width: opened.width, height: opened.height, left: colorAt(100), right: colorAt(opened.width - 100) };
  }, (await saved.getAttribute("href"))!);
  expect(picture).toMatchObject({ type: "image/jpeg", width: 2560, height: 1920 });
  expect(picture.left[2]).toBeGreaterThan(200); // still blue
  expect(picture.right.every((channel) => channel > 245)).toBe(true); // see-through became white, not black
});
