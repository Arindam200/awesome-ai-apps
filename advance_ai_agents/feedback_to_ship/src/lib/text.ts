import { MAX_FEEDBACK_CHARS } from "../domain/feedback";

/** Zero-width space, non-joiner, joiner, word joiner and byte-order mark. */
const INVISIBLE = new Set([0x200b, 0x200c, 0x200d, 0x2060, 0xfeff]);
const TAB = 0x09;
const NEWLINE = 0x0a;

/** Drops control characters (except tab and newline) and invisible zero-width characters. */
function stripHidden(value: string): string {
  let out = "";
  for (const char of value) {
    const code = char.codePointAt(0) ?? 0;
    const isControl = (code < 0x20 && code !== TAB && code !== NEWLINE) || code === 0x7f;
    if (!isControl && !INVISIBLE.has(code)) {
      out += char;
    }
  }
  return out;
}

/**
 * Cleans feedback text the same way for every source: unifies line endings, removes invisible and
 * control characters, collapses runs of blank lines and caps the length. Quotes are later verified
 * against this cleaned text, so cleaning must happen exactly once, at ingest.
 */
export function cleanText(raw: string, maxChars = MAX_FEEDBACK_CHARS): string {
  const cleaned = stripHidden(raw.replace(/\r\n?/g, "\n"))
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return cleaned.length <= maxChars ? cleaned : `${cleaned.slice(0, maxChars - 1).trimEnd()}…`;
}

/** Joins an optional title and a body into the text the model sees. */
export function joinTitleAndBody(title: string | null, body: string): string {
  const cleanTitle = title ? cleanText(title, 300) : "";
  return cleanText(cleanTitle ? `${cleanTitle}\n\n${body}` : body);
}
