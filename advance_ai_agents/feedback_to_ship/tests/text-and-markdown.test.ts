import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { textFingerprint } from "../src/lib/fingerprint";
import { cleanText, joinTitleAndBody } from "../src/lib/text";
import { cosineSimilarity } from "../src/lib/vector";
import { blockquote, escapeUserText, inline } from "../src/tickets/markdown";

describe("cleanText", () => {
  it("normalises line endings, hidden characters and blank lines", () => {
    const raw = `  Hello\r\nworld${String.fromCodePoint(0x200b)}\u0007\n\n\n\nbye  `;
    assert.equal(cleanText(raw), "Hello\nworld\n\nbye");
  });

  it("caps long text", () => {
    const result = cleanText("a".repeat(50), 10);
    assert.equal(result.length, 10);
    assert.ok(result.endsWith("…"));
  });

  it("joins title and body and respects the overall cap", () => {
    assert.equal(joinTitleAndBody("Title", "Body"), "Title\n\nBody");
    assert.equal(joinTitleAndBody(null, "Body"), "Body");
    assert.ok(joinTitleAndBody("t".repeat(300), "b".repeat(5000)).length <= 4000);
  });
});

describe("markdown escaping", () => {
  it("neutralises mentions and HTML", () => {
    assert.equal(escapeUserText("cc @octocat <img src=x>"), "cc &#64;octocat &lt;img src=x&gt;");
  });

  it("keeps every line inside the quote", () => {
    assert.equal(blockquote("line one\n\n# not a heading"), "> line one\n>\n> # not a heading");
  });

  it("flattens and escapes table-breaking characters", () => {
    assert.equal(inline("a | b\nc"), "a \\| b c");
  });
});

describe("helpers", () => {
  it("fingerprints ignore whitespace differences", () => {
    assert.equal(textFingerprint("a  b\n c"), textFingerprint("a b c"));
    assert.notEqual(textFingerprint("a b"), textFingerprint("a c"));
  });

  it("computes cosine similarity", () => {
    assert.equal(cosineSimilarity([1, 0], [1, 0]), 1);
    assert.equal(cosineSimilarity([1, 0], [0, 1]), 0);
    assert.equal(cosineSimilarity([0, 0], [1, 1]), 0);
    assert.throws(() => cosineSimilarity([1], [1, 2]), RangeError);
  });
});
