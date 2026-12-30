"use client";

import Link from "next/link";
import { type ReactNode, useRef, useState } from "react";
import Markdown, { type Components, type ExtraProps } from "react-markdown";
import remarkGfm from "remark-gfm";
import { ApiError, isLive } from "@/api";
import { count, DECIDED, dateTime, SOURCE_NAME } from "@/format";
import type { Decision, Draft, Source } from "@/types";
import { errorMessage, useStore } from "./DataProvider";
import { Arrow, Icon } from "./Icon";
import { QuoteRow, Quotes } from "./Quotes";
import styles from "./Ticket.module.css";

type View = "preview" | "quotes" | "edit";

interface Props {
  readonly draft: Draft;
  /** The reviewer's version of the body, or null while it is unchanged. */
  readonly edited: string | null;
  onEdit(text: string | null): void;
  /** Called as soon as a decision is sent. */
  onDecide(): void;
  readonly onNext?: () => void;
}

/** One ticket as it will look on GitHub, with the decision underneath. */
export function Ticket({ draft, edited, onEdit, onDecide, onNext }: Props) {
  const { radar } = useStore();
  const [view, setView] = useState<View>("preview");
  /** Someone else decided while this ticket was open. */
  const [tooLate, setTooLate] = useState(false);
  const foot = useRef<HTMLElement>(null);
  const pending = draft.status === "PENDING";
  const body = (pending ? edited : null) ?? draft.bodyMarkdown;
  // Theme ids last across weeks, but the radar describes one week: only that week's drafts are on it.
  const onRadar =
    radar.data?.week === draft.week && radar.data.themes.some((theme) => theme.themeId === draft.themeId);

  const views: [View, ReactNode][] = [
    ["preview", "Ticket"],
    [
      "quotes",
      <>
        Quotes <span className={styles.amount}>{draft.quotes.length}</span>
      </>,
    ],
    ...(pending ? [["edit", "Edit"] as [View, ReactNode]] : []),
  ];
  const shown = views.some(([name]) => name === view) ? view : "preview";

  return (
    <article className={`panel ${styles.ticket}`} aria-label={draft.title}>
      <header className="panel-head">
        <Icon name="doc" />
        <h2>{draft.title}</h2>
        {onRadar && (
          <Link
            href={`/?theme=${encodeURIComponent(draft.themeId)}`}
            className={`panel-aside ${styles.theme}`}
          >
            See the theme <Arrow to="forward" />
          </Link>
        )}
      </header>

      <div className={styles.tools}>
        <div className={styles.views}>
          {views.map(([name, label]) => (
            <button key={name} type="button" aria-pressed={shown === name} onClick={() => setView(name)}>
              {label}
            </button>
          ))}
        </div>
        {pending && edited !== null && edited !== draft.bodyMarkdown && (
          <button type="button" className={styles.undo} onClick={() => onEdit(null)}>
            Undo edits
          </button>
        )}
        <ul className={styles.labels} aria-label="Labels">
          {draft.labels.map((label) => (
            <li key={label} className="chip" data-tone={label === "p0" ? "hot" : undefined}>
              {label}
            </li>
          ))}
        </ul>
      </div>

      <div className={styles.body}>
        {shown === "preview" && <Body markdown={body} />}
        {shown === "quotes" && <Quotes quotes={draft.quotes} />}
        {shown === "edit" && (
          <textarea
            className={styles.editor}
            value={body}
            onChange={(event) => onEdit(event.target.value)}
            aria-label="Ticket text, in Markdown"
            spellCheck
          />
        )}
      </div>

      <footer className={styles.foot} ref={foot} tabIndex={-1}>
        {pending ? (
          <Decide
            draft={draft}
            editedBody={edited?.trim() && edited !== draft.bodyMarkdown ? edited : undefined}
            // An emptied text would be posted as the original one, so it can't be approved.
            emptyEdit={edited !== null && edited.trim() === ""}
            onDecide={onDecide}
            onTooLate={() => setTooLate(true)}
            // The buttons change with every step; this keeps the keyboard in the same place.
            onStep={() => foot.current?.focus({ preventScroll: true })}
          />
        ) : (
          <Decided draft={draft} bySomeoneElse={tooLate} onNext={onNext} />
        )}
      </footer>
    </article>
  );
}

/** Why the pipeline drafted this ticket, with the numbers behind it when that week is loaded. */
export function Reason({ draft }: { draft: Draft }) {
  const { radar } = useStore();
  const theme =
    radar.data?.week === draft.week
      ? radar.data.themes.find((item) => item.themeId === draft.themeId)
      : undefined;
  return (
    <>
      <span className="hot">
        {draft.reason === "spike" ? `Spiking${theme ? ` ${theme.spikeRatio}x` : ""}` : "P0"}
      </span>
      {theme && <span>{count(theme.reporters, "person", "people")}</span>}
    </>
  );
}

const MARKDOWN: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
  // A remote image would load from wherever the text points; show it as a link instead.
  img: ({ src, alt }) => (
    <a href={typeof src === "string" ? src : undefined} target="_blank" rel="noreferrer">
      {alt || "Image"}
    </a>
  ),
  table: ({ children }) => (
    <div className={styles.table}>
      <table>{children}</table>
    </div>
  ),
  ul: ({ node, children }) =>
    node?.properties.quotes ? (
      <ul className={`card rows ${styles.quotes}`}>{children}</ul>
    ) : (
      <ul>{children}</ul>
    ),
  li: ({ node, children }) => {
    const source = node?.properties.source;
    return source ? (
      <QuoteRow source={source as Source}>
        <div>{children}</div>
      </QuoteRow>
    ) : (
      <li>{children}</li>
    );
  },
};

type Element = NonNullable<ExtraProps["node"]>;

const isTag = (node: { type: string }, ...tags: string[]): node is Element =>
  node.type === "element" && tags.includes((node as Element).tagName);

/**
 * A table with a single row is really a list of facts, and reads better as one: it fits every screen, where
 * a wide table gets cut off.
 */
function singleRowTablesToFacts() {
  return (tree: { children: Element["children"] }) => {
    for (const table of tree.children) {
      if (!isTag(table, "table")) {
        continue;
      }
      const [names, values, more] = table.children
        .flatMap((part) => (isTag(part, "thead", "tbody") ? part.children : []))
        .filter((row) => isTag(row, "tr"))
        .map((row) => row.children.filter((cell) => isTag(cell, "th", "td")));
      if (!names || !values || more) {
        continue;
      }
      table.tagName = "dl";
      table.children = names.map((name, index) => ({
        type: "element",
        tagName: "div",
        properties: {},
        children: [
          { ...name, tagName: "dt" },
          { ...name, tagName: "dd", children: values[index]?.children ?? [] },
        ],
      }));
    }
  };
}

const textOf = (node: Element["children"][number]): string =>
  node.type === "text" ? node.value : "children" in node ? node.children.map(textOf).join("") : "";

type Text = Extract<Element["children"][number], { type: "text" }>;

const firstText = (node: Element["children"][number]): Text | undefined =>
  node.type === "text"
    ? node
    : "children" in node
      ? node.children.map(firstText).find((text) => text !== undefined)
      : undefined;

/** "discord · pro plan · 2026-12-15", the line the pipeline writes under every quote. */
const QUOTE_ORIGIN = /^\s*(github|discord|email) · /;

/** Quotes with the line that says where they come from become the same rows as everywhere else in the app. */
function quotesToRows() {
  return (tree: { children: Element["children"] }) => {
    const children: Element["children"] = [];
    const parts = tree.children.filter((node) => textOf(node).trim() || node.type === "element");
    for (let index = 0; index < parts.length; index++) {
      const [quote, origin] = [parts[index], parts[index + 1]];
      const source =
        quote && origin && isTag(quote, "blockquote") && isTag(origin, "p")
          ? QUOTE_ORIGIN.exec(textOf(origin))?.[1]
          : undefined;
      if (!quote || !origin || !source) {
        if (quote) {
          children.push(quote);
        }
        continue;
      }
      const name = firstText(origin);
      if (name) {
        name.value = name.value.replace(source, SOURCE_NAME[source as Source]);
      }
      const row: Element = {
        type: "element",
        tagName: "li",
        properties: { source },
        children: [quote as Element, origin as Element],
      };
      const list = children.at(-1);
      if (list && isTag(list, "ul") && list.properties.quotes) {
        list.children.push(row);
      } else {
        children.push({ type: "element", tagName: "ul", properties: { quotes: true }, children: [row] });
      }
      index++;
    }
    tree.children = children;
  };
}

/** The ticket body. `skipHtml` drops raw HTML tags, so nothing in the text can become markup. */
function Body({ markdown }: { markdown: string }) {
  return (
    <div className={styles.markdown}>
      <Markdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[singleRowTablesToFacts, quotesToRows]}
        skipHtml
        components={MARKDOWN}
      >
        {markdown}
      </Markdown>
    </div>
  );
}

function Decide({
  draft,
  editedBody,
  emptyEdit,
  onDecide,
  onTooLate,
  onStep,
}: {
  draft: Draft;
  editedBody: string | undefined;
  emptyEdit: boolean;
  onDecide(): void;
  onTooLate(): void;
  onStep(): void;
}) {
  const { decide, job } = useStore();
  const [step, setStep] = useState<"choose" | "approve" | "reject">("choose");
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const back = () => {
    setStep("choose");
    onStep();
  };
  const send = async (decision: Decision) => {
    setSending(true);
    setError(null);
    onDecide();
    try {
      await decide(draft.draftId, decision);
      onStep();
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === "conflict") {
        onTooLate();
      }
      setError(errorMessage(failure));
      back();
    }
    setSending(false);
  };

  if (step === "choose") {
    return (
      <div className={styles.bar}>
        {error || emptyEdit ? (
          <p className="error" role="alert">
            {error ?? "The ticket text is empty. Write it again or undo your edits."}
          </p>
        ) : (
          <p className={styles.hint}>
            {isLive
              ? "Approving posts this ticket to GitHub."
              : "This is sample data, so nothing is posted to GitHub."}
          </p>
        )}
        <button type="button" className="button" onClick={() => setStep("reject")} disabled={job !== null}>
          Reject
        </button>
        <button
          type="button"
          className="button primary"
          onClick={() => setStep("approve")}
          disabled={job !== null || emptyEdit}
        >
          Approve
        </button>
      </div>
    );
  }

  const approving = step === "approve";
  return (
    <form
      className={styles.bar}
      onSubmit={(event) => {
        event.preventDefault();
        void send(
          approving
            ? { decision: "approve", ...(editedBody && { editedBody }) }
            : { decision: "reject", ...(note.trim() && { note: note.trim() }) },
        );
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !sending) {
          back();
        } else if (event.key === "Enter" && event.repeat) {
          event.preventDefault(); // Holding Enter on "Approve" must not confirm it as well.
        }
      }}
    >
      {approving ? (
        <p className={styles.question}>
          {isLive ? "Post this ticket to GitHub" : "Approve this ticket"}
          {editedBody ? " with your edits?" : "?"}
        </p>
      ) : (
        <input
          className={styles.note}
          value={note}
          onChange={(event) => setNote(event.target.value)}
          maxLength={2_000}
          placeholder="Why not? (optional)"
          aria-label="Reason for rejecting (optional)"
          // Opening this step is a deliberate click, so the cursor belongs here.
          autoFocus
          disabled={sending}
        />
      )}
      <button type="button" className="button" onClick={back} disabled={sending}>
        Cancel
      </button>
      <button
        type="submit"
        className="button primary"
        disabled={sending || (approving && emptyEdit)}
        autoFocus={approving}
      >
        {approving
          ? sending
            ? "Posting…"
            : isLive
              ? "Yes, post it"
              : "Yes, approve"
          : sending
            ? "Rejecting…"
            : "Reject ticket"}
      </button>
    </form>
  );
}

function Decided({
  draft,
  bySomeoneElse,
  onNext,
}: {
  draft: Draft;
  bySomeoneElse: boolean;
  onNext?: () => void;
}) {
  const { runs } = useStore();
  if (draft.status === "PENDING") {
    return null;
  }
  const { label, icon } = DECIDED[draft.status];
  // Approved but not published, and the run gave up: the ticket never reached GitHub.
  const run = runs.data?.runs.find((item) => item.runId === draft.runId);
  const stuck = draft.status === "APPROVED" && run?.status === "failed";
  return (
    <div className={styles.bar}>
      <p className="status" role="status">
        <Icon name={stuck ? "alert" : icon} />
        <span className={styles.decided}>
          {stuck
            ? "Approved, but not posted yet"
            : bySomeoneElse
              ? `Someone else already ${label.toLowerCase()} this`
              : label}
          {draft.decidedAt && !stuck && <span> {dateTime(draft.decidedAt)}</span>}
        </span>
      </p>
      {stuck && (
        <Link href={`/runs?run=${encodeURIComponent(draft.runId)}`} className="button">
          See what went wrong
        </Link>
      )}
      {draft.publishedUrl && (
        <a href={draft.publishedUrl} target="_blank" rel="noreferrer" className="button">
          Open on GitHub <Arrow to="external" />
        </a>
      )}
      {onNext && (
        <button type="button" className="button primary" onClick={onNext}>
          Next ticket
        </button>
      )}
    </div>
  );
}
