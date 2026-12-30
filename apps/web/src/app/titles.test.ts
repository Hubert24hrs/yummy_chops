import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { expect, it } from "vitest";

const titleIn = (file: string) => existsSync(file) && /export (const metadata|async function generateMetadata)/.test(readFileSync(file, "utf-8"));

it("every page has a title of its own, in the page or in the layout beside it: tabs and the history can be told apart", () => {
  const folders = readdirSync(__dirname, { recursive: true, encoding: "utf-8" }).filter((f) => /[\\/]page\.tsx$/.test(f)).map((f) => join(__dirname, dirname(f)));
  expect(folders.length).toBeGreaterThan(30);
  expect(folders.filter((f) => !titleIn(join(f, "page.tsx")) && !titleIn(join(f, "layout.tsx")))).toEqual([]);
});
