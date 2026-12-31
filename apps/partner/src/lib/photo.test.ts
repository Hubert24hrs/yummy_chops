import { afterEach, describe, expect, it, vi } from "vitest";
import { shrinkPhoto } from "./photo";

const small = new File(["a photo that says where it was taken"], "jollof.jpg", { type: "image/jpeg" });
let drawn: HTMLCanvasElement;

function browser(width: number, height: number) {
  vi.stubGlobal("createImageBitmap", async () => ({ width, height }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    drawn = this; // eslint-disable-line @typescript-eslint/no-this-alias -- the page never shows it
    return { fillRect: vi.fn(), drawImage: vi.fn() } as unknown as CanvasRenderingContext2D;
  } as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockImplementation((type?: string) => `data:${type};base64,DRAWN`);
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a shop's photo before it is sent", () => {
  it("is drawn again also when it is small: everybody can open a menu's photos, and the phone wrote the place into it", async () => {
    browser(800, 600);
    expect(await shrinkPhoto(small)).toBe("data:image/jpeg;base64,DRAWN");
    expect([drawn.width, drawn.height]).toEqual([800, 600]);
  });

  it("is at most 1200 px on its longer side, or what the page asks for", async () => {
    browser(3000, 4000);
    await shrinkPhoto(small);
    expect([drawn.width, drawn.height]).toEqual([900, 1200]);
    await shrinkPhoto(small, 1600);
    expect([drawn.width, drawn.height]).toEqual([1200, 1600]);
  });

  it("is not sent at all when the browser can't open it, or when it is something else", async () => {
    vi.stubGlobal("createImageBitmap", async () => { throw new Error("not an image"); });
    await expect(shrinkPhoto(small)).rejects.toThrow("We can't open this photo.");
    await expect(shrinkPhoto(new File(["x"], "menu.pdf", { type: "application/pdf" }))).rejects.toThrow("Choose a JPEG, PNG or WebP photo");
  });
});
