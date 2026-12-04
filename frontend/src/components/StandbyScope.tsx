/** A static graticule for the idle monitor. No simulated telemetry. */
export function StandbyScope() {
  return (
    <svg className="scope-plot" viewBox="0 0 360 188" fill="none" aria-hidden="true">
      <g stroke="currentColor" opacity=".35" strokeDasharray="2 5">
        <path d="M12 94h336M180 5v178" />
        <circle cx="180" cy="94" r="83" />
      </g>
      <g transform="rotate(-18 180 94)" stroke="currentColor" strokeWidth="1">
        <circle cx="180" cy="94" r="65" />
        {[18, 43].map((r) => (
          <ellipse key={r} cx="180" cy="94" rx={r} ry="65" opacity=".65" />
        ))}
        <path
          d="M115 94h130 M124 61q56 23 112 0 M124 127q56-23 112 0 M145 39q35 11 70 0 M145 149q35-11 70 0"
          opacity=".65"
        />
      </g>
      <g transform="rotate(-23 180 94)" stroke="#dd9c55">
        <ellipse cx="180" cy="94" rx="137" ry="28" />
        <circle cx="295" cy="79" r="4" fill="#f6b867" />
      </g>
      <path
        d="M56 44v-9h12m225 0h12v9M56 144v9h12m225 0h12v-9"
        stroke="currentColor"
        opacity=".6"
      />
    </svg>
  );
}
