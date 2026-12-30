import type { ReactNode } from "react";
import { day, SOURCE_NAME, TIER_NAME } from "@/format";
import type { Quote, Source } from "@/types";
import { Arrow, Icon } from "./Icon";
import styles from "./Quotes.module.css";

/** What users wrote, word for word. React renders it as text, so markup in it stays harmless. */
export function Quotes({ quotes }: { quotes: readonly Quote[] }) {
  return (
    <ul className="card rows">
      {quotes.map((quote) => (
        <QuoteRow key={quote.itemId} source={quote.source}>
          <div className={styles.words}>
            <blockquote>{quote.text}</blockquote>
            <p className="row-note">
              <span>{quote.author}</span>
              {quote.tier !== "unknown" && <span>{TIER_NAME[quote.tier]}</span>}
              <time dateTime={quote.createdAt}>{day(quote.createdAt)}</time>
            </p>
          </div>
          {quote.url && (
            <a
              className={styles.original}
              href={quote.url}
              target="_blank"
              rel="noreferrer"
              title={`Open the original on ${SOURCE_NAME[quote.source]}`}
            >
              Original <Arrow to="external" />
            </a>
          )}
        </QuoteRow>
      ))}
    </ul>
  );
}

/** One quote, with the logo of the place it comes from. */
export function QuoteRow({ source, children }: { source: Source; children: ReactNode }) {
  return (
    <li className="row">
      <Icon name={source} />
      {children}
    </li>
  );
}
