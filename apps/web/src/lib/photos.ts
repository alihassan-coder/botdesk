/*
 * A photo that's too big for the server is made smaller here, in the browser, instead of refused: phones
 * take 5 to 12 MB photos, and a bot reads a receipt just as well from a smaller one.
 */

const PHOTO = /^image\/(jpeg|png|webp|heic|heif|avif|bmp)$/;
/** The longest side to try, in pixels, from the best down. The first that fits is used. */
const LONGEST_SIDES = [2560, 1920, 1280];
const QUALITY = 0.85;

/** The photo as a JPEG of at most `maxBytes`; null when it isn't a photo this browser can open, or won't get that small. */
export async function smallerPhoto(file: File, maxBytes: number): Promise<File | null> {
  if (!PHOTO.test(file.type)) return null;
  const url = URL.createObjectURL(file);
  try {
    const photo = new Image(); // turned the way it was taken, unlike a decoded blob in older browsers
    photo.src = url;
    await photo.decode();
    for (const side of LONGEST_SIDES) {
      const drawn = await draw(photo, side);
      if (drawn && drawn.size <= maxBytes) return new File([drawn], jpegName(file.name), { type: "image/jpeg", lastModified: file.lastModified });
    }
    return null;
  } catch {
    return null; // not a photo after all, or one this browser can't open (HEIC outside Safari)
  } finally {
    URL.revokeObjectURL(url);
  }
}

function draw(photo: HTMLImageElement, longestSide: number): Promise<Blob | null> {
  const scale = Math.min(1, longestSide / Math.max(photo.naturalWidth, photo.naturalHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(photo.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(photo.naturalHeight * scale));
  const pen = canvas.getContext("2d");
  if (!pen) return Promise.resolve(null);
  // A JPEG has no see-through parts: without this they'd turn black.
  pen.fillStyle = "white";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.imageSmoothingQuality = "high";
  pen.drawImage(photo, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
}

/** "chat/IMG_4021.HEIC" → "chat/IMG_4021.jpg"; a name that already says JPEG stays. */
export function jpegName(name: string): string {
  if (/\.jpe?g$/i.test(name)) return name;
  return `${name.replace(/\.(png|webp|hei[cf]|avif|bmp)$/i, "")}.jpg`;
}
