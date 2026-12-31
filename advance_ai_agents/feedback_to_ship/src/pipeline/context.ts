import type { TextEmbedder } from "../ai/embeddings";
import type { ModelClient } from "../ai/models";
import type { Database } from "../db/connection";
import { FeedbackRepository } from "../db/feedback-repo";
import { RunRepository } from "../db/run-repo";
import { ThemeRepository } from "../db/theme-repo";
import { TicketRepository } from "../db/ticket-repo";
import { TriageRepository } from "../db/triage-repo";
import type { KnowledgeSource } from "../grounding/knowledge";
import type { Publisher } from "../publishers/types";

export interface Repositories {
  readonly feedback: FeedbackRepository;
  readonly triage: TriageRepository;
  readonly themes: ThemeRepository;
  readonly tickets: TicketRepository;
  readonly runs: RunRepository;
}

export function createRepositories(db: Database): Repositories {
  return {
    feedback: new FeedbackRepository(db),
    triage: new TriageRepository(db),
    themes: new ThemeRepository(db),
    tickets: new TicketRepository(db),
    runs: new RunRepository(db),
  };
}

/** Everything the workflow's tools need for one run. Built fresh for every start or resume. */
export interface PipelineContext {
  readonly db: Database;
  readonly repos: Repositories;
  readonly runId: string;
  readonly week: string;
  readonly models: ModelClient;
  readonly embedder: TextEmbedder;
  readonly knowledge: KnowledgeSource;
  readonly publisher: Publisher;
  /** False for history runs: they build the baseline and never draft tickets. */
  readonly createDrafts: boolean;
  /** Set for the resume demo: the run fails after `after` newly triaged items. */
  readonly crash: CrashSwitch | null;
}

/** Counts newly triaged items in this start or resume and trips after `after` of them. */
export interface CrashSwitch {
  readonly after: number;
  triaged: number;
}
