"use client";

import dynamic from "next/dynamic";
import { type ComponentType, type RefObject, useEffect, useMemo, useRef, useState } from "react";
import {
  DEFAULT_NODE_COLOR,
  type KnowledgeEdge,
  type KnowledgeNode,
  NODE_COLORS,
} from "@/lib/types";

interface GraphNode {
  id: string;
  label: string;
  type: string;
  importance: number;
  expanded: boolean;
  x?: number;
  y?: number;
}

interface GraphLink {
  source: string | GraphNode;
  target: string | GraphNode;
  label: string;
}

interface ForceGraphProps {
  graphData: { nodes: GraphNode[]; links: GraphLink[] };
  width: number;
  height: number;
  backgroundColor: string;
  nodeId: string;
  nodeVal: (node: GraphNode) => number;
  nodeLabel: (node: GraphNode) => string;
  nodeCanvasObject: (
    node: GraphNode,
    ctx: CanvasRenderingContext2D,
    globalScale: number
  ) => void;
  linkColor: () => string;
  linkLabel: (link: GraphLink) => string;
  linkDirectionalArrowLength: number;
  linkDirectionalArrowRelPos: number;
  onNodeClick: (node: GraphNode) => void;
  onBackgroundClick: () => void;
  onEngineStop: () => void;
  cooldownTicks: number;
  fgRef: RefObject<ForceGraphHandle | null>;
}

interface ForceGraphHandle {
  zoomToFit: (durationMs?: number, padding?: number) => void;
}

// react-force-graph renders to canvas, so it must only load in the browser.
// next/dynamic doesn't forward refs, so the ref travels in as a plain prop.
const ForceGraph2D = dynamic(
  async () => {
    const Graph = (await import("react-force-graph-2d")).default as unknown as ComponentType<
      Omit<ForceGraphProps, "fgRef"> & { ref: RefObject<ForceGraphHandle | null> }
    >;
    return function ForceGraphWithRef({ fgRef, ...props }: ForceGraphProps) {
      return <Graph ref={fgRef} {...props} />;
    };
  },
  { ssr: false }
) as unknown as ComponentType<ForceGraphProps>;

const DOUBLE_CLICK_MS = 350;

interface KnowledgeGraphProps {
  nodes: KnowledgeNode[];
  edges: KnowledgeEdge[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onExpand: (id: string) => void;
}

export function KnowledgeGraph({
  nodes,
  edges,
  selectedId,
  onSelect,
  onExpand,
}: KnowledgeGraphProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const lastClick = useRef<{ id: string; time: number }>({ id: "", time: 0 });
  const fgRef = useRef<ForceGraphHandle | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => {
      setSize({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // The force simulation mutates node objects (positions), so hand it copies
  // and only rebuild when the underlying graph actually changes.
  const graphData = useMemo(() => {
    const ids = new Set(nodes.map((n) => n.id));
    return {
      nodes: nodes.map((n) => ({ ...n })),
      links: edges
        .filter((e) => ids.has(e.source) && ids.has(e.target))
        .map((e) => ({ ...e })),
    };
  }, [nodes, edges]);

  const handleNodeClick = (node: GraphNode) => {
    const now = Date.now();
    const isDouble =
      lastClick.current.id === node.id &&
      now - lastClick.current.time < DOUBLE_CLICK_MS;
    lastClick.current = { id: node.id, time: now };
    if (isDouble) {
      onExpand(node.id);
    } else {
      onSelect(node.id);
    }
  };

  return (
    <div ref={containerRef} className="h-full w-full">
      {size.width > 0 && (
        <ForceGraph2D
          graphData={graphData}
          width={size.width}
          height={size.height}
          backgroundColor="rgba(0,0,0,0)"
          nodeId="id"
          nodeVal={(node) => 2 + node.importance}
          nodeLabel={(node) => node.label}
          nodeCanvasObject={(node, ctx, globalScale) => {
            const radius = 3 + node.importance * 0.7;
            const color = NODE_COLORS[node.type] ?? DEFAULT_NODE_COLOR;
            const isSelected = node.id === selectedId;

            const x = node.x ?? 0;
            const y = node.y ?? 0;

            // Soft halo, stronger for the selected node.
            const halo = ctx.createRadialGradient(x, y, radius * 0.6, x, y, radius * (isSelected ? 3 : 2));
            halo.addColorStop(0, `${color}${isSelected ? "66" : "33"}`);
            halo.addColorStop(1, `${color}00`);
            ctx.beginPath();
            ctx.arc(x, y, radius * (isSelected ? 3 : 2), 0, 2 * Math.PI);
            ctx.fillStyle = halo;
            ctx.fill();

            ctx.beginPath();
            ctx.arc(x, y, radius, 0, 2 * Math.PI);
            ctx.fillStyle = color;
            ctx.globalAlpha = node.expanded ? 1 : 0.9;
            ctx.fill();
            ctx.globalAlpha = 1;

            if (node.expanded || isSelected) {
              ctx.lineWidth = (isSelected ? 2 : 1.2) / globalScale;
              ctx.strokeStyle = isSelected ? "#f8fafc" : "rgba(248, 250, 252, 0.55)";
              ctx.stroke();
            }

            if (globalScale > 1.1 || isSelected || node.importance >= 8) {
              const fontSize = Math.max(11 / globalScale, 2.5);
              ctx.font = `${isSelected ? 600 : 500} ${fontSize}px ui-sans-serif, system-ui, sans-serif`;
              ctx.textAlign = "center";
              ctx.textBaseline = "top";
              ctx.lineWidth = 3 / globalScale;
              ctx.strokeStyle = "rgba(7, 11, 22, 0.85)";
              ctx.strokeText(node.label, x, y + radius + 2);
              ctx.fillStyle = isSelected ? "#f8fafc" : "#cbd5e1";
              ctx.fillText(node.label, x, y + radius + 2);
            }
          }}
          linkColor={() => "rgba(148, 163, 184, 0.28)"}
          linkLabel={(link) => link.label}
          linkDirectionalArrowLength={3}
          linkDirectionalArrowRelPos={1}
          onNodeClick={handleNodeClick}
          onBackgroundClick={() => onSelect(null)}
          onEngineStop={() => fgRef.current?.zoomToFit(500, 90)}
          fgRef={fgRef}
          cooldownTicks={120}
        />
      )}
    </div>
  );
}
