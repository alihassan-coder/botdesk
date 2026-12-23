import { describe, expect, it } from "vitest";
import { jpegName, smallerPhoto } from "./photos";

describe("a photo's name as a JPEG", () => {
  it.each([
    ["chat/IMG_4021.HEIC", "chat/IMG_4021.jpg"],
    ["screenshot 2026.12.23.png", "screenshot 2026.12.23.jpg"],
    ["holiday.jpeg", "holiday.jpeg"],
    ["IMG_1.JPG", "IMG_1.JPG"],
    ["no ending", "no ending.jpg"],
  ])("%s becomes %s", (name, jpeg) => expect(jpegName(name)).toBe(jpeg));
});

it("leaves alone what isn't a photo", async () => {
  await expect(smallerPhoto(new File(["%PDF"], "report.pdf", { type: "application/pdf" }), 1)).resolves.toBeNull();
  await expect(smallerPhoto(new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }), 1)).resolves.toBeNull();
});
