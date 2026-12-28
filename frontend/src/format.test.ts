import { formatNumber } from "./format";

describe("formatNumber", () => {
  it("formats with en-US grouping and at most two decimals", () => {
    expect(formatNumber(215992)).toBe("215,992");
    expect(formatNumber(139.885)).toBe("139.89");
    expect(formatNumber(0.5)).toBe("0.5");
  });

  it("ignores the environment's default locale", () => {
    const Original = Intl.NumberFormat;
    // Make every formatter created without an explicit locale use en-IN (2,15,992 grouping).
    const spy = vi
      .spyOn(Intl, "NumberFormat")
      .mockImplementation(function (locales?: Intl.LocalesArgument, options?: Intl.NumberFormatOptions) {
        return new Original(locales ?? "en-IN", options);
      });
    expect(new Intl.NumberFormat().format(215992)).toBe("2,15,992");

    vi.resetModules();
    return import("./format").then(({ formatNumber: fresh }) => {
      expect(spy).toHaveBeenCalled();
      expect(fresh(215992)).toBe("215,992");
      expect(fresh(139.885)).toBe("139.89");
      expect(fresh(0.5)).toBe("0.5");
    });
  });
});
