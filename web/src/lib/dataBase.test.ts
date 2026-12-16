import { describe, expect, it } from "vitest";
import { dataBase, PUBLIC_DATA } from "./dataBase";

const search = "?data=http://127.0.0.1:8765/";

describe("dataBase", () => {
  it("honours ?data= on a local page", () => {
    for (const hostname of ["localhost", "127.0.0.1", "[::1]"]) {
      expect(dataBase({ hostname, search })).toBe("http://127.0.0.1:8765/");
    }
  });

  it("ignores ?data= everywhere else", () => {
    for (const hostname of ["tunatemp.com", "kdole.github.io", "localhost.evil.example"]) {
      expect(dataBase({ hostname, search })).toBe(PUBLIC_DATA);
    }
  });

  it("uses the fallback without ?data=", () => {
    expect(dataBase({ hostname: "localhost", search: "" })).toBe(PUBLIC_DATA);
    expect(dataBase({ hostname: "localhost", search: "" }, "http://x/")).toBe("http://x/");
  });
});
