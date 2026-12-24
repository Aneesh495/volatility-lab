// Report realized downside summaries, not a guarantee or forecast of losses.
export function riskTailCells(comparison) {
  const percentage = value => value == null ? "–" : (value * 100).toFixed(1) + "%";
  return [percentage(comparison.worst_return), percentage(comparison.downside_5pct)];
}
