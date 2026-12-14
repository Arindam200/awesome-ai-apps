"use client";

import { CopilotKit, useCoAgent, useCopilotChat } from "@copilotkit/react-core";
import { CopilotChat } from "@copilotkit/react-ui";
import { Role, TextMessage } from "@copilotkit/runtime-client-gql";
import { type DragEvent, useRef, useState } from "react";
import "@copilotkit/react-ui/styles.css";

import { KnowledgeGraph } from "@/components/KnowledgeGraph";
import { NodeDetail } from "@/components/NodeDetail";
import { ToolStatusRenders } from "@/components/ToolStatus";
import { EXAMPLES } from "@/lib/example-content";
import {
  type Document,
  DEFAULT_NODE_COLOR,
  initialKnowledgeState,
  type KnowledgeState,
  NODE_COLORS,
} from "@/lib/types";

const TEXT_EXTENSIONS = [
  ".md", ".mdx", ".txt", ".rst",
  ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".rb", ".c", ".cpp", ".h",
  ".json", ".yaml", ".yml", ".toml", ".css", ".html",
];
const MAX_FILE_BYTES = 300_000;
const EXAMPLE_ICONS: Record<string, string> = { "ai-agent-docs": "📚", "fastapi-auth": "🔐" };

export default function Page() {
  return (
    <CopilotKit runtimeUrl="/api/copilotkit" agent="knowledge_agent" enableInspector={false}>
      <Workspace />
    </CopilotKit>
  );
}

function LogoMark() {
  return (
    <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 shadow-lg shadow-indigo-500/20">
      <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="white" strokeWidth="1.8" aria-hidden>
        <circle cx="6" cy="7" r="2.2" />
        <circle cx="18" cy="6" r="2.2" />
        <circle cx="12" cy="17" r="2.6" />
        <path d="M8 8.2 10.6 15M16.4 7.6 13.4 15M8.2 7h7.6" strokeLinecap="round" />
      </svg>
    </div>
  );
}

function Workspace() {
  const { state, setState, running } = useCoAgent<KnowledgeState>({
    name: "knowledge_agent",
    initialState: initialKnowledgeState,
  });
  const { appendMessage, reset } = useCopilotChat();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [summaryHidden, setSummaryHidden] = useState(false);
  const [summaryFull, setSummaryFull] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const nodes = state?.nodes ?? [];
  const edges = state?.edges ?? [];
  const documents = state?.documents ?? [];
  const selectedNode = nodes.find((n) => n.id === selectedId) ?? null;

  const sendPrompt = (content: string) => {
    void appendMessage(new TextMessage({ content, role: Role.User }));
  };

  const loadDocuments = (docs: Document[]) => {
    if (docs.length === 0) return;
    setState({
      ...(state ?? initialKnowledgeState),
      documents: [...documents, ...docs],
    });
    const names = docs.map((d) => d.name).join(", ");
    sendPrompt(
      `I've uploaded ${docs.length} file(s): ${names}. Analyze them and build the knowledge graph.`
    );
  };

  const readFiles = async (files: File[]) => {
    const accepted = files.filter(
      (f) =>
        f.size <= MAX_FILE_BYTES &&
        TEXT_EXTENSIONS.some((ext) => f.name.toLowerCase().endsWith(ext))
    );
    const docs = await Promise.all(
      accepted.map(async (f) => ({ name: f.name, content: await f.text() }))
    );
    loadDocuments(docs);
  };

  const handleDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void readFiles(Array.from(e.dataTransfer.files));
  };

  const handleExpand = (id: string) => {
    const label = nodes.find((n) => n.id === id)?.label ?? id;
    sendPrompt(
      `Expand the node "${label}" (id: ${id}). Go deeper into its sub-concepts and details.`
    );
  };

  const startOver = () => {
    setSelectedId(null);
    setSummaryHidden(false);
    setSummaryFull(false);
    setState(initialKnowledgeState);
    reset();
  };

  const usedTypes = [...new Set(nodes.map((n) => n.type))];

  return (
    <div className="flex h-screen bg-[#070b16] text-slate-100">
      <ToolStatusRenders />

      {/* Chat panel */}
      <div className="flex w-[390px] shrink-0 flex-col border-r border-white/5 bg-[#0a1020]">
        <header className="flex items-center gap-3 border-b border-white/5 px-4 py-3.5">
          <LogoMark />
          <div className="min-w-0 flex-1">
            <h1 className="text-[15px] font-semibold tracking-tight">AI Knowledge Explorer</h1>
            <p className="truncate text-xs text-slate-400">
              Pydantic AI · CopilotKit · Nebius Token Factory
            </p>
          </div>
          {(nodes.length > 0 || documents.length > 0) && (
            <button
              onClick={startOver}
              disabled={running}
              className="rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-white/20 hover:bg-white/5 disabled:opacity-40"
            >
              New graph
            </button>
          )}
        </header>
        {documents.length > 0 && (
          <div className="flex flex-wrap gap-1.5 border-b border-white/5 px-4 py-2.5">
            {documents.map((d) => (
              <span
                key={d.name}
                className="rounded-md bg-white/5 px-2 py-0.5 font-mono text-[11px] text-slate-300"
              >
                {d.name}
              </span>
            ))}
          </div>
        )}
        <div className="knowledge-chat min-h-0 flex-1">
          <CopilotChat
            className="h-full"
            labels={{
              initial:
                "Drop documents or source files onto the canvas (or load an example) and I'll map them into an interactive knowledge graph. Click a node for details, double-click to expand it, or just ask me about the material.",
              placeholder: "Ask about the graph…",
            }}
          />
        </div>
      </div>

      {/* Graph canvas */}
      <main
        className="graph-canvas relative min-w-0 flex-1"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <KnowledgeGraph
          nodes={nodes}
          edges={edges}
          selectedId={selectedId}
          onSelect={setSelectedId}
          onExpand={handleExpand}
        />

        {/* Stats + legend */}
        {nodes.length > 0 && (
          <div className="pointer-events-none absolute left-4 top-4 rounded-xl border border-white/10 bg-slate-950/70 px-3.5 py-2.5 text-xs text-slate-300 shadow-xl backdrop-blur-md">
            <div className="flex items-center gap-2">
              <span className="font-medium text-slate-100">{nodes.length} nodes</span>
              <span className="text-slate-600">·</span>
              <span className="font-medium text-slate-100">{edges.length} edges</span>
              {state?.mode && (
                <span className="ml-1 rounded-full bg-white/5 px-2 py-0.5 text-[10px] uppercase tracking-wider text-slate-400">
                  {state.mode}
                </span>
              )}
            </div>
            <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
              {usedTypes.map((t) => (
                <span key={t} className="inline-flex items-center gap-1.5">
                  <span
                    className="inline-block h-2 w-2 rounded-full"
                    style={{
                      backgroundColor: NODE_COLORS[t] ?? DEFAULT_NODE_COLOR,
                      boxShadow: `0 0 8px ${NODE_COLORS[t] ?? DEFAULT_NODE_COLOR}`,
                    }}
                  />
                  {t}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Agent activity */}
        {running && (
          <div className="pointer-events-none absolute right-4 top-4 flex items-center gap-2 rounded-full border border-indigo-400/30 bg-indigo-500/10 px-3 py-1.5 text-xs text-indigo-200 backdrop-blur-md">
            <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-indigo-400" />
            {nodes.length === 0 ? "Reading your files…" : "Agent is working…"}
          </div>
        )}

        {/* Summary */}
        {state?.summary && nodes.length > 0 && !selectedNode && !summaryHidden && (
          <div className="absolute bottom-4 left-4 max-w-sm rounded-xl border border-white/10 bg-slate-950/80 p-3.5 shadow-xl backdrop-blur-md">
            <div className="mb-1 flex items-center justify-between">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Summary
              </p>
              <button
                onClick={() => setSummaryHidden(true)}
                className="rounded p-0.5 text-xs text-slate-500 hover:text-slate-200"
                aria-label="Hide summary"
              >
                ✕
              </button>
            </div>
            <p
              className={`text-[13px] leading-relaxed text-slate-300 ${summaryFull ? "" : "line-clamp-3"}`}
            >
              {state.summary}
            </p>
            <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
              <span>Click a node for details · double-click to expand</span>
              <button
                onClick={() => setSummaryFull((v) => !v)}
                className="font-medium text-indigo-300 hover:text-indigo-200"
              >
                {summaryFull ? "Show less" : "Show more"}
              </button>
            </div>
          </div>
        )}

        {/* First graph on its way */}
        {nodes.length === 0 && running && documents.length > 0 && (
          <div className="absolute inset-0 flex items-center justify-center p-8">
            <div className="w-full max-w-md rounded-3xl border border-white/10 bg-slate-950/60 p-8 text-center shadow-2xl backdrop-blur-sm">
              <div className="mx-auto mb-5 flex w-fit gap-2">
                {[0, 1, 2].map((i) => (
                  <span
                    key={i}
                    className="h-3 w-3 animate-bounce rounded-full bg-indigo-400"
                    style={{ animationDelay: `${i * 150}ms` }}
                  />
                ))}
              </div>
              <h2 className="text-lg font-semibold tracking-tight text-slate-100">
                Building your knowledge graph
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-400">
                The agent is reading {documents.length} file{documents.length === 1 ? "" : "s"} and
                mapping how the pieces connect. This usually takes 20 to 60 seconds.
              </p>
            </div>
          </div>
        )}

        {/* Empty state / drop zone */}
        {nodes.length === 0 && !(running && documents.length > 0) && (
          <div className="absolute inset-0 flex items-center justify-center p-8">
            <div
              className={`w-full max-w-xl rounded-3xl border p-8 text-center shadow-2xl backdrop-blur-sm transition ${
                dragging
                  ? "border-indigo-400 bg-indigo-500/10"
                  : "border-white/10 bg-slate-950/60"
              }`}
            >
              <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl border border-white/10 bg-white/5">
                <svg viewBox="0 0 24 24" className="h-7 w-7 text-indigo-300" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
                  <path d="M12 16V4m0 0-4 4m4-4 4 4M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <h2 className="text-xl font-semibold tracking-tight text-slate-100">
                Turn files into a knowledge graph
              </h2>
              <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-slate-400">
                Drop Markdown, text or source code here. The agent extracts the concepts and
                relationships and draws them as a graph you can explore.
              </p>
              <div className="mt-5 flex items-center justify-center gap-3">
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={running}
                  className="rounded-xl bg-indigo-500 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-indigo-500/25 transition hover:bg-indigo-400 disabled:opacity-50"
                >
                  Browse files
                </button>
                <span className="text-xs text-slate-500">.md .txt .py .ts .go … up to 300 KB</span>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                hidden
                onChange={(e) => {
                  void readFiles(Array.from(e.target.files ?? []));
                  e.target.value = "";
                }}
              />
              <div className="mt-7 border-t border-white/5 pt-5">
                <p className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Or start from an example
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  {EXAMPLES.map((ex) => (
                    <button
                      key={ex.id}
                      onClick={() => loadDocuments(ex.documents)}
                      disabled={running}
                      className="group rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-left transition hover:-translate-y-0.5 hover:border-indigo-400/50 hover:bg-indigo-500/5 disabled:opacity-50"
                    >
                      <span className="text-xl">{EXAMPLE_ICONS[ex.id] ?? "📄"}</span>
                      <span className="mt-2 block text-sm font-medium text-slate-100">
                        {ex.title}
                      </span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-slate-400">
                        {ex.description}
                      </span>
                      <span className="mt-3 block text-xs font-medium text-indigo-300 opacity-0 transition group-hover:opacity-100">
                        Build the graph →
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {dragging && nodes.length > 0 && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-indigo-500/10">
            <p className="rounded-xl border border-indigo-400/40 bg-slate-950/90 px-4 py-2 text-sm">
              Drop to add files to the analysis
            </p>
          </div>
        )}
      </main>

      {/* Detail panel */}
      {selectedNode && (
        <NodeDetail
          node={selectedNode}
          nodes={nodes}
          edges={edges}
          onClose={() => setSelectedId(null)}
          onExpand={handleExpand}
          onSelect={setSelectedId}
        />
      )}
    </div>
  );
}
