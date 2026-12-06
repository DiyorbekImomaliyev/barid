import { useEffect, useRef, useState } from "react";

import { StatusIcon } from "@/components/status";
import type { Tower } from "@/data/hotel";
import { cn } from "@/lib/cn";
import { useThemeName } from "@/lib/use-theme";
import { SCENE } from "@/scene/constants";
import { ScenePlaceholder } from "@/scene/placeholder";
import { renderMode } from "@/scene/render-mode";
import { whenScreenReady } from "@/scene/start";
import type { TowerLook } from "@/scene/tower-control";
import type * as TowerModule from "@/scene/tower-scene";
import type { Cam, TowerScene } from "@/scene/tower-scene";

// three.js and the tower's drawing load once the page is ready, not with the page.
const loadTower = () => import("@/scene/tower-scene");

/** The loaded drawing module and the one renderer a mounted tower keeps. */
interface Engine {
  mod: typeof TowerModule;
  renderer: ReturnType<typeof TowerModule.createRenderer>;
}

/**
 * Tonight's hotel tower in 3D (`scene/tower-scene.ts` draws it), with its floor label column. Without WebGL, or with
 * `?webgl=off`, a note stands in and the room rack beside it carries every room. Where WebGL runs on the processor the
 * tower stays 3D and draws lighter. `data-render-mode` and `data-scene` say which, and whether the first frame is drawn.
 */
export function Tower3D({
  tower,
  look,
  floor,
  onFloor,
  onRoom,
  room,
  label,
  className,
}: {
  tower: Tower;
  /** What each room tile and each floor band shows; the tower is rebuilt only when the tower or the view changes. */
  look: TowerLook;
  floor: number | null;
  onFloor: (f: number | null) => void;
  onRoom: (id: string) => void;
  room: string | null;
  label: string;
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const theme = useThemeName();
  const [mode] = useState(renderMode);
  const [failed, setFailed] = useState(false);
  const flat = mode === "flat" || failed;
  const [engine, setEngine] = useState<Engine | null>(null);
  const [drawn, setDrawn] = useState(false);
  const cb = useRef({ onFloor, onRoom });
  useEffect(() => {
    cb.current = { onFloor, onRoom };
  });
  // The previous open floor and camera, so a rebuild continues from where the view was instead of jumping.
  const prev = useRef<{ floor: number | null; cam: Cam | null }>({ floor: null, cam: null });
  const labelEls = useRef(new Map<number, HTMLDivElement>());
  // The look is applied to the scene already built: a new hour or limit recolours, it does not rebuild.
  const lookRef = useRef<TowerLook>(look);
  const applyLook = useRef<((l: TowerLook) => void) | null>(null);
  useEffect(() => {
    lookRef.current = look;
    applyLook.current?.(look);
  }, [look]);

  // Floor label column: every 5th floor, each floor with a problem, and the selected floor.
  const labels = tower.floors
    .map((f) => ({ f, status: look.floors.get(f) ?? null, selected: f === floor }))
    .filter((x) => x.f % SCENE.tower.labelEvery === 0 || x.status !== null || x.selected);

  // The objects of the view before, kept on the GPU until the next view has drawn from the same compiled programs.
  const retire = useRef<(() => void) | null>(null);

  // The tower for this floor and room: built on the renderer the mount keeps.
  useEffect(() => {
    const el = host.current;
    if (!el || !engine) return;
    const view: TowerScene = engine.mod.mountTower({
      renderer: engine.renderer,
      host: el,
      tower,
      look: lookRef.current,
      floor,
      room,
      still: mode === "software" || matchMedia("(prefers-reduced-motion: reduce)").matches,
      prev,
      labels: labelEls.current,
      onFloor: (f) => {
        cb.current.onFloor(f);
      },
      onRoom: (r) => {
        cb.current.onRoom(r);
      },
      onDraw: () => {
        setDrawn(true);
      },
    });
    retire.current?.();
    retire.current = null;
    applyLook.current = view.applyLook;
    return () => {
      applyLook.current = null;
      view.detach();
      retire.current = view.free;
    };
  }, [engine, tower, floor, room, theme, mode]);

  // One renderer per mount, made once the page is ready: the page never waits for the tower.
  useEffect(() => {
    const el = host.current;
    if (!el || flat) return;
    let gone = false;
    let made: Engine | null = null;
    const cancel = whenScreenReady(() => {
      loadTower().then(
        (mod) => {
          if (gone) return;
          try {
            made = { mod, renderer: mod.createRenderer(el, mode === "software") };
          } catch {
            // WebGL answered the probe but gave no context: the note and the rack stand in.
            setFailed(true);
            return;
          }
          setEngine(made);
        },
        () => {
          if (!gone) setFailed(true);
        },
      );
    });
    return () => {
      gone = true;
      cancel();
      retire.current?.();
      retire.current = null;
      if (made) {
        made.renderer.dispose();
        made.renderer.domElement.remove();
      }
      setEngine(null);
      setDrawn(false);
    };
  }, [flat, mode]);

  return (
    <>
      <div
        className={cn("relative isolate overflow-hidden bg-canvas", className)}
        data-render-mode={flat ? "flat" : mode}
        data-scene={flat ? undefined : drawn ? "drawn" : "loading"}
      >
        {flat ? (
          <p className="absolute inset-0 flex items-center justify-center p-6 text-center type-copy-13 text-text-2">
            3D is not available on this device. The room rack shows every room.
          </p>
        ) : (
          <>
            {drawn ? null : <ScenePlaceholder caption="Loading the 3D view" />}
            <div ref={host} role="img" aria-label={label} className="absolute inset-0 [mask-image:var(--scene-edge-mask)]" />
            {/* Floor label column (the rack beside the tower is the accessible copy). */}
            <div aria-hidden className="pointer-events-none absolute inset-0">
              {labels.map((x) => (
                <div
                  key={x.f}
                  ref={(node) => {
                    if (node) labelEls.current.set(x.f, node);
                    else labelEls.current.delete(x.f);
                  }}
                  style={{ visibility: "hidden" }}
                  className="absolute flex -translate-x-full -translate-y-1/2 items-center gap-1.5 whitespace-nowrap"
                >
                  {x.status ? <StatusIcon status={x.status} size="sm" /> : null}
                  <span className={cn("type-mono-12 tabular", x.selected ? "text-text" : "text-text-3")}>{String(x.f)}</span>
                  <span className={cn("h-0.5 w-3 rounded-(--radius-full)", x.selected ? "bg-accent" : "bg-transparent")} />
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    </>
  );
}
