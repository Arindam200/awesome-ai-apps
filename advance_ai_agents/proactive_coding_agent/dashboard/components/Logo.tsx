"use client";

import { useEffect, useRef, useState } from "react";
import { startMascot } from "./mascot-scene";

/**
 * The Proactive Agent mascot in the header: a real 3D model you can play with (mascot-scene.ts).
 *
 * The page arrives with a still picture of that same model in the same pose (public/mascot.png),
 * and the live model takes over in place, so it looks 3D from the first paint. The still also
 * stays if WebGL is unavailable.
 */
export function Logo() {
  const host = useRef<HTMLSpanElement>(null);
  const actor = useRef<HTMLSpanElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const bodyHit = useRef<HTMLSpanElement>(null);
  const hatHit = useRef<HTMLSpanElement>(null);
  const hatSprite = useRef<HTMLImageElement>(null);
  const [live, setLive] = useState(false);

  useEffect(() => {
    const parts = {
      host: host.current,
      actor: actor.current,
      canvas: canvas.current,
      bodyHit: bodyHit.current,
      hatHit: hatHit.current,
      hatSprite: hatSprite.current,
    };
    if (!parts.host || !parts.actor || !parts.canvas || !parts.bodyHit || !parts.hatHit || !parts.hatSprite) return;
    try {
      const stop = startMascot(parts as Parameters<typeof startMascot>[0]);
      setLive(true);
      return stop;
    } catch {
      // No WebGL: the still picture stays.
    }
  }, []);

  return (
    <span ref={host} className={`mascot${live ? " live" : ""}`} aria-hidden="true">
      {/* eslint-disable-next-line @next/next/no-img-element -- must be in the first paint, exactly under the canvas */}
      <img className="mascot-still" src="/mascot.png" alt="" width={180} height={180} draggable={false} />
      <span ref={actor} className="mascot-actor">
        <canvas ref={canvas} />
        <span ref={hatHit} className="mascot-hit mascot-hit-hat" />
        <span ref={bodyHit} className="mascot-hit mascot-hit-body" />
      </span>
      {/* eslint-disable-next-line @next/next/no-img-element -- a snapshot drawn at runtime, not a static asset */}
      <img ref={hatSprite} className="mascot-hat-sprite" alt="" draggable={false} />
    </span>
  );
}
