// A picture made smaller, as a JPEG file: the 3D view draws the report's size, and a tile of the start screen shows about a third of it.
const JPEG_QUALITY = 0.85;

/** The picture at *address* (a data address), *width* by *height*. */
export async function smallJpeg(address: string, width: number, height: number): Promise<Blob> {
  const image = new Image();
  image.src = address;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d")!;
  context.imageSmoothingQuality = "high";
  context.drawImage(image, 0, 0, width, height);
  return new Promise((resolve, reject) => canvas.toBlob((blob) => (blob === null ? reject(new Error("no picture")) : resolve(blob)), "image/jpeg", JPEG_QUALITY));
}
