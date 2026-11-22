export const WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY = "com.runjuu.refine.wavy-underline-highlight.v1";
export const BASE_HIGHLIGHT_STYLES = ["underline", "dashedUnderline", "highlight"] as const;
export const WAVY_UNDERLINE_HIGHLIGHT_STYLES = [...BASE_HIGHLIGHT_STYLES, "wavyUnderline"] as const;

export function highlightStyles(activatedCapabilities: readonly string[]): readonly string[] {
  return activatedCapabilities.includes(WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY)
    ? WAVY_UNDERLINE_HIGHLIGHT_STYLES : BASE_HIGHLIGHT_STYLES;
}
