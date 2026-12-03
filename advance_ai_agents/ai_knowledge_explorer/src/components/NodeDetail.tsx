"use client";

import {
  DEFAULT_NODE_COLOR,
  type KnowledgeEdge,
  type KnowledgeNode,
  NODE_COLORS,
} from "@/lib/types";

interface NodeDetailProps {
  node: KnowledgeNode;
  nodes: KnowledgeNode[];
  edges: KnowledgeEdge[];
  onClose: () => void;
  onExpand: (id: string) => void;
  onSelect: (id: string) => void;
}

export function NodeDetail({
  node,
  nodes,
  edges,
  onClose,
  onExpand,
  onSelect,
}: NodeDetailProps) {
  const labelOf = (id: string) => nodes.find((n) => n.id === id)?.label ?? id;
  const connections = edges
    .filter((e) => e.source === node.id || e.target === node.id)
    .map((e) => {
      const outgoing = e.source === node.id;
      const otherId = outgoing ? e.target : e.source;
      return { otherId, otherLabel: labelOf(otherId), label: e.label, outgoing };
    });
  const color = NODE_COLORS[node.type] ?? DEFAULT_NODE_COLOR;

  return (
    <aside className="flex w-[340px] shrink-0 flex-col gap-5 overflow-y-auto border-l border-white/5 bg-[#0a1020] p-5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <span
            className="mb-2 inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium uppercase tracking-wider"
            style={{ borderColor: `${color}55`, color, backgroundColor: `${color}14` }}
          >
            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: color }} />
            {node.type}
          </span>
          <h2 className="break-words text-lg font-semibold leading-snug tracking-tight text-slate-100">
            {node.label}
          </h2>
        </div>
        <button
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-500 transition hover:bg-white/5 hover:text-slate-200"
          aria-label="Close details"
        >
          ✕
        </button>
      </div>

      {node.description && (
        <p className="text-sm leading-relaxed text-slate-300">{node.description}</p>
      )}

      <div>
        <div className="mb-1.5 flex items-center justify-between text-xs text-slate-400">
          <span>Importance</span>
          <span>
            <span className="font-medium text-slate-200">{node.importance}</span>/10
            {node.expanded && <span className="ml-2 text-emerald-400">expanded</span>}
          </span>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-white/5">
          <div
            className="h-full rounded-full"
            style={{ width: `${node.importance * 10}%`, backgroundColor: color }}
          />
        </div>
      </div>

      <button
        onClick={() => onExpand(node.id)}
        className="rounded-xl bg-indigo-500 px-3 py-2.5 text-sm font-medium text-white shadow-lg shadow-indigo-500/20 transition hover:bg-indigo-400"
      >
        {node.expanded ? "Expand further" : "Expand this node"}
      </button>

      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
          Connections ({connections.length})
        </h3>
        <ul className="space-y-1">
          {connections.map((c, i) => (
            <li key={i}>
              <button
                onClick={() => onSelect(c.otherId)}
                className="w-full rounded-lg px-2.5 py-1.5 text-left text-sm text-slate-300 transition hover:bg-white/5 hover:text-white"
              >
                <span className="mr-1.5 text-xs text-slate-500">
                  {c.outgoing ? `${c.label} →` : `← ${c.label}`}
                </span>
                {c.otherLabel}
              </button>
            </li>
          ))}
          {connections.length === 0 && (
            <li className="text-sm text-slate-500">No connections yet.</li>
          )}
        </ul>
      </div>
    </aside>
  );
}
