/**
 * Markdown helpers for text that came from users. Feedback is untrusted: it must not be able to
 * mention people, inject HTML, or break out of the quote it is shown in.
 */

const HTML_ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };

/** Escapes HTML and neutralises @mentions (GitHub renders `&#64;` as "@" without notifying anyone). */
export function escapeUserText(text: string): string {
  return text.replace(/[&<>]/g, (char) => HTML_ESCAPES[char] ?? char).replace(/@/g, "&#64;");
}

/** Renders user text as a Markdown blockquote, one `> ` per line so it can't escape the quote. */
export function blockquote(text: string): string {
  // Every line break counts, including a bare CR, which CommonMark also treats as a new line.
  return escapeUserText(text)
    .split(/\r\n|\r|\n/)
    .map((line) => (line.trim() ? `> ${line}` : ">"))
    .join("\n");
}

const LINK_UNSAFE: Record<string, string> = { "(": "%28", ")": "%29", " ": "%20", "<": "%3C", ">": "%3E" };

/** Makes a URL safe inside a Markdown link: `(`, `)`, spaces and `<>` would end or break the link. */
export function linkUrl(url: string): string {
  return url.replace(/[() <>]/g, (char) => LINK_UNSAFE[char] ?? char);
}

/** A single-line, length-capped version of user text for titles and table cells. */
export function inline(text: string, maxChars = 120): string {
  const flat = escapeUserText(text).replace(/\s+/g, " ").replace(/\|/g, "\\|").trim();
  return flat.length <= maxChars ? flat : `${flat.slice(0, maxChars - 1).trimEnd()}…`;
}
