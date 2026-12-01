const BAND_COLOURS: Record<string, string> = {
  excellent: "#14B8A6",
  strong: "#0F9D8E",
  potential: "#F59E0B",
  low: "#94A3B8",
  excluded: "#CBD5E1",
};

/**
 * Score ring (doc 08 screens 4 and 5).
 *
 * Inline SVG rather than a chart library: one number, no interaction, and it
 * has to render server-side in a list of fifty cards.
 */
export function ScoreRing({
  score,
  band,
  size = 56,
}: {
  score: number | null;
  band: string | null;
  size?: number;
}) {
  const colour = BAND_COLOURS[band ?? "low"] ?? BAND_COLOURS.low;
  const shown = score ?? 0;
  const radius = (size - 6) / 2;
  const circumference = 2 * Math.PI * radius;
  const filled = (Math.min(100, Math.max(0, shown)) / 100) * circumference;

  return (
    <div
      className="relative shrink-0"
      style={{ width: size, height: size }}
      role="img"
      aria-label={`Score ${shown} out of 100, band ${band ?? "unknown"}`}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="#E2E8F0"
          strokeWidth="5"
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={colour}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${circumference}`}
        />
      </svg>
      <span
        className="absolute inset-0 flex items-center justify-center text-sm font-bold"
        style={{ color: colour }}
      >
        {score ?? "—"}
      </span>
    </div>
  );
}

export function BandPill({ band }: { band: string | null }) {
  const colour = BAND_COLOURS[band ?? "low"] ?? BAND_COLOURS.low;
  return (
    <span
      className="rounded-full px-2 py-0.5 text-xs font-medium capitalize"
      style={{ backgroundColor: `${colour}22`, color: colour }}
    >
      {band ?? "unscored"}
    </span>
  );
}

export { BAND_COLOURS };
