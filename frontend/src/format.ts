const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** Formats with a fixed en-US locale so every visitor sees the same output. */
export function formatNumber(n: number): string {
  return numberFormat.format(n);
}
