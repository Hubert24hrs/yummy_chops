import { afterEach, describe, expect, it, vi } from "vitest";
import { smallerPhoto } from "./photo";

const drawing = { fillStyle: "", fillRect: vi.fn(), drawImage: vi.fn() };
let drawn: HTMLCanvasElement;

function browser(open: (photo: Blob, options?: ImageBitmapOptions) => Promise<{ width: number; height: number }>) {
  const opened = vi.fn(open);
  vi.stubGlobal("createImageBitmap", opened);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    drawn = this; // eslint-disable-line @typescript-eslint/no-this-alias -- the page never shows it
    return drawing as unknown as CanvasRenderingContext2D;
  } as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockImplementation((type?: string) => `data:${type};base64,AAAA`);
  return opened;
}
const photo = new Blob(["a photo"], { type: "image/jpeg" });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a photo before it is sent", () => {
  it("is at most 1600 px on its long side, the right way up, and a JPEG without what the phone wrote into it", async () => {
    const opened = browser(async () => ({ width: 3000, height: 4000 }));
    expect(await smallerPhoto(photo)).toBe("data:image/jpeg;base64,AAAA");
    expect(opened).toHaveBeenCalledWith(photo, { imageOrientation: "from-image" });
    expect([drawn.width, drawn.height]).toEqual([1200, 1600]);
  });

  it("is not made larger", async () => {
    browser(async () => ({ width: 640, height: 480 }));
    await smallerPhoto(photo);
    expect([drawn.width, drawn.height]).toEqual([640, 480]);
  });

  it("also in a browser that does not know how to be asked to turn it, and does it by itself", async () => {
    browser(async (_photo, options) => {
      if (options) throw new TypeError("not a value of the option");
      return { width: 100, height: 50 };
    });
    expect(await smallerPhoto(photo)).toMatch(/^data:image\/jpeg/);
  });

  it("one that can't be opened is never sent as it is", async () => {
    browser(async () => { throw new Error("not an image"); });
    await expect(smallerPhoto(photo)).rejects.toThrow("We can't open this photo. Choose another one, or take a new one.");
    vi.stubGlobal("createImageBitmap", undefined); // a very old browser
    await expect(smallerPhoto(photo)).rejects.toThrow("We can't open this photo.");
  });
});
