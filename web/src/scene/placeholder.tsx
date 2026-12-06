import { cn } from "@/lib/cn";

/** The ground grid in the scene's own perspective, drawn in SVG: what a 3D view shows before its first frame. */
export function SceneGrid({ className }: { className?: string }) {
  const lines = Array.from({ length: 13 }, (_, i) => i - 6);
  return (
    <svg
      aria-hidden
      className={cn("absolute inset-0 size-full text-border [mask-image:var(--scene-edge-mask)]", className)}
      viewBox="-300 -160 600 320"
      preserveAspectRatio="xMidYMid slice"
    >
      <g stroke="currentColor" strokeWidth="1" fill="none" transform="translate(0 40) scale(1 0.5) rotate(35)">
        {lines.map((i) => (
          <line key={`x${String(i)}`} x1={i * 40} y1={-260} x2={i * 40} y2={260} />
        ))}
        {lines.map((i) => (
          <line key={`z${String(i)}`} x1={-260} y1={i * 40} x2={260} y2={i * 40} />
        ))}
      </g>
    </svg>
  );
}

/** Under a 3D view until the scene's first frame: the grid and one quiet line, never a blank or grey box. */
export function ScenePlaceholder({ caption }: { caption: string }) {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 flex items-center justify-center">
      <SceneGrid />
      <p className="relative type-copy-13 text-text-3">{caption}</p>
    </div>
  );
}
