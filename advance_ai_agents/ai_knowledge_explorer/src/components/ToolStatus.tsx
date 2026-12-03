"use client";

import { useCopilotAction } from "@copilotkit/react-core";

function ToolChip({ done, label }: { done: boolean; label: string }) {
  return (
    <div className="my-1 inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-800/80 px-3 py-1 text-xs text-slate-300">
      {done ? (
        <span className="text-emerald-400">✓</span>
      ) : (
        <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-slate-500 border-t-indigo-400" />
      )}
      {label}
    </div>
  );
}

/**
 * Render-only registrations for the agent's tools so their progress shows up
 * inline in the chat while the graph is being built.
 */
export function ToolStatusRenders() {
  useCopilotAction({
    name: "extract_knowledge",
    available: "disabled",
    render: ({ status }) => (
      <ToolChip
        done={status === "complete"}
        label={status === "complete" ? "Knowledge graph built" : "Extracting knowledge…"}
      />
    ),
  });

  useCopilotAction({
    name: "expand_node",
    available: "disabled",
    render: ({ status, args }) => (
      <ToolChip
        done={status === "complete"}
        label={
          status === "complete"
            ? `Expanded ${args?.node_id ?? "node"}`
            : `Expanding ${args?.node_id ?? "node"}…`
        }
      />
    ),
  });

  useCopilotAction({
    name: "find_connections",
    available: "disabled",
    render: ({ status }) => (
      <ToolChip
        done={status === "complete"}
        label={status === "complete" ? "Connections added" : "Finding connections…"}
      />
    ),
  });

  return null;
}
