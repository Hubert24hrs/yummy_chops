/** Enough to see what is wrong with an order, or to read an ID card. */
const LONG_SIDE = 1600;

/**
 * A photo as we send it: small enough for mobile data, the right way up, and without what the phone wrote into it, such as
 * the place where it was taken. Fails when the browser can't open it.
 */
export async function smallerPhoto(photo: Blob): Promise<string> {
  try {
    // Browsers that don't know the option turn the photo by themselves.
    const bitmap = await createImageBitmap(photo, { imageOrientation: "from-image" }).catch(() => createImageBitmap(photo));
    const scale = Math.min(1, LONG_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const drawing = canvas.getContext("2d")!;
    drawing.fillStyle = "#fff"; // the see-through parts of a picture would turn black
    drawing.fillRect(0, 0, canvas.width, canvas.height);
    drawing.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.8);
  } catch {
    throw new Error("We can't open this photo. Choose another one, or take a new one.");
  }
}
