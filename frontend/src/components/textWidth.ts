export const TICK_FONT_SIZE = 12;

let context: CanvasRenderingContext2D | null | undefined;

/** Width in px of axis-label text, estimated when there is no canvas to measure with. */
export function textWidth(text: string): number {
  if (context === undefined) {
    context = document.createElement("canvas").getContext("2d");
    if (context) {
      const family = getComputedStyle(document.documentElement).fontFamily;
      context.font = `${TICK_FONT_SIZE}px ${family}`;
    }
  }
  return context ? context.measureText(text).width : text.length * TICK_FONT_SIZE * 0.5;
}
