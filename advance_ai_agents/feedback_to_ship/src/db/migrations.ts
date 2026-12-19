/**
 * Schema migrations, applied in order and tracked with SQLite's `user_version`. Once a version has
 * been released, never edit it; append a new migration instead.
 */
export const MIGRATIONS: readonly string[] = [
  `
  CREATE TABLE feedback_items (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL CHECK (source IN ('github', 'discord', 'email')),
    week        TEXT NOT NULL,
    author      TEXT NOT NULL,
    account_id  TEXT,
    tier        TEXT NOT NULL CHECK (tier IN ('free', 'pro', 'enterprise', 'unknown')),
    created_at  TEXT NOT NULL,
    title       TEXT,
    text        TEXT NOT NULL,
    url         TEXT,
    ingested_at TEXT NOT NULL
  );
  CREATE INDEX idx_feedback_week ON feedback_items (week);

  CREATE TABLE runs (
    run_id        TEXT PRIMARY KEY,
    week          TEXT NOT NULL,
    mode          TEXT NOT NULL CHECK (mode IN ('offline', 'live', 'history')),
    create_drafts INTEGER NOT NULL CHECK (create_drafts IN (0, 1)),
    status        TEXT NOT NULL CHECK (status IN ('running', 'paused', 'completed', 'failed')),
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    items_total   INTEGER NOT NULL DEFAULT 0,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    sources_json  TEXT NOT NULL DEFAULT '[]',
    trace_id      TEXT,
    error         TEXT
  );
  CREATE INDEX idx_runs_week ON runs (week);

  -- The workflow input and latest Omega checkpoint of each run, saved on every checkpoint event.
  CREATE TABLE run_progress (
    run_id          TEXT PRIMARY KEY REFERENCES runs (run_id) ON DELETE CASCADE,
    input_json      TEXT NOT NULL,
    checkpoint_json TEXT,
    updated_at      TEXT NOT NULL
  );

  CREATE TABLE triage_results (
    item_id        TEXT PRIMARY KEY REFERENCES feedback_items (id) ON DELETE CASCADE,
    run_id         TEXT NOT NULL REFERENCES runs (run_id),
    category       TEXT NOT NULL,
    urgency        TEXT NOT NULL CHECK (urgency IN ('p0', 'p1', 'p2')),
    summary        TEXT NOT NULL,
    exact_quote    TEXT NOT NULL,
    quote_verified INTEGER NOT NULL CHECK (quote_verified IN (0, 1)),
    input_tokens   INTEGER NOT NULL DEFAULT 0,
    output_tokens  INTEGER NOT NULL DEFAULT 0
  );

  -- Embedding cache, so the same text is never embedded (or paid for) twice.
  CREATE TABLE embeddings (
    key    TEXT NOT NULL,
    model  TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (key, model)
  );

  CREATE TABLE themes (
    theme_id        TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    category        TEXT NOT NULL,
    first_seen_week TEXT NOT NULL,
    centroid        BLOB NOT NULL,
    member_count    INTEGER NOT NULL,
    created_at      TEXT NOT NULL
  );

  CREATE TABLE theme_members (
    item_id    TEXT PRIMARY KEY REFERENCES feedback_items (id) ON DELETE CASCADE,
    theme_id   TEXT NOT NULL REFERENCES themes (theme_id) ON DELETE CASCADE,
    week       TEXT NOT NULL,
    similarity REAL NOT NULL
  );
  CREATE INDEX idx_theme_members_theme_week ON theme_members (theme_id, week);

  CREATE TABLE theme_weeks (
    theme_id           TEXT NOT NULL REFERENCES themes (theme_id) ON DELETE CASCADE,
    week               TEXT NOT NULL,
    reporters          INTEGER NOT NULL,
    items              INTEGER NOT NULL,
    weighted_impact    INTEGER NOT NULL,
    baseline_avg       REAL NOT NULL,
    spike_ratio        REAL NOT NULL,
    is_spike           INTEGER NOT NULL CHECK (is_spike IN (0, 1)),
    urgency            TEXT NOT NULL CHECK (urgency IN ('p0', 'p1', 'p2')),
    grounding          TEXT NOT NULL CHECK (grounding IN ('NEW', 'ALREADY_TRACKED', 'ANSWERED_IN_DOCS')),
    grounding_ref_json TEXT,
    PRIMARY KEY (theme_id, week)
  );

  CREATE TABLE ticket_drafts (
    draft_id      TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs (run_id),
    theme_id      TEXT NOT NULL REFERENCES themes (theme_id),
    week          TEXT NOT NULL,
    reason        TEXT NOT NULL CHECK (reason IN ('p0', 'spike')),
    title         TEXT NOT NULL,
    body_md       TEXT NOT NULL,
    labels_json   TEXT NOT NULL,
    quotes_json   TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PUBLISHED')),
    approval_id   TEXT,
    created_at    TEXT NOT NULL,
    decided_at    TEXT,
    decided_by    TEXT,
    decision_note TEXT,
    published_url TEXT,
    UNIQUE (theme_id, week)
  );
  `,
];
