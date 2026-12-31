/**
 * Phase 0 check: does Omega's built-in Nebius provider work for structured output and embeddings?
 * Run: npm run check:nebius
 */
import { agent, createOmega, createOpenAIEmbedder, createProviderFromModel } from "@future-agi/omega-core";
import { z } from "zod";
import { ConfigError, loadModelEnv } from "../src/config/env";
import { cosineSimilarity } from "../src/lib/vector";

const NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1";

const Triage = z.object({
  category: z.enum(["bug", "feature", "ux", "billing", "question"]),
  urgency: z.enum(["p0", "p1", "p2"]),
  summary: z.string().max(120),
  exactQuote: z.string(),
});

const FEEDBACK =
  "Since yesterday's update I can't log in on Safari at all. It just spins and times out. " +
  "We're on the Enterprise plan and half my team is locked out.";

async function checkChat(model: string): Promise<boolean> {
  console.log(`\n1) Structured output via Omega's built-in provider: ${model}`);
  const provider = createProviderFromModel(model);
  const triage = agent({
    id: "triage",
    name: "Feedback triage",
    model: provider.id,
    instructions: "Classify one piece of user feedback. exactQuote must be copied word for word from it.",
  });
  const app = createOmega({ providers: [provider], agents: [triage] });
  const started = Date.now();
  const result = await app.runJson("triage", FEEDBACK, { output: Triage });
  const quoteOk = FEEDBACK.includes(result.value.exactQuote);
  console.log("   result:", result.value);
  console.log(
    `   schema valid: yes | quote is exact: ${quoteOk ? "yes" : "NO"} | ${Date.now() - started} ms`,
  );
  console.log("   usage:", JSON.stringify(result.run.usage ?? {}));
  return quoteOk;
}

async function embeddingLength(apiKey: string, model: string): Promise<number> {
  const response = await fetch(`${NEBIUS_BASE_URL}/embeddings`, {
    method: "POST",
    headers: { authorization: `Bearer ${apiKey}`, "content-type": "application/json" },
    body: JSON.stringify({ model, input: "hello" }),
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) {
    throw new Error(`embeddings endpoint returned ${response.status}`);
  }
  const parsed = z
    .object({ data: z.array(z.object({ embedding: z.array(z.number()) })).min(1) })
    .parse(await response.json());
  return parsed.data[0]?.embedding.length ?? 0;
}

async function checkEmbeddings(apiKey: string, model: string): Promise<boolean> {
  console.log(`\n2) Embeddings via Omega's OpenAI-compatible embedder: ${model}`);
  const dimensions = await embeddingLength(apiKey, model);
  console.log(`   vector length from API: ${dimensions}`);

  // The embedder silently falls back to lexical vectors on failure, so catch that explicitly.
  let fallbackReason: string | undefined;
  const embedder = createOpenAIEmbedder({
    baseUrl: NEBIUS_BASE_URL,
    apiKey,
    model,
    dimensions,
    sendDimensions: false,
    onFallback: (reason) => {
      fallbackReason = reason;
    },
  });
  const [safariA, safariB, darkMode] = await Promise.all(
    [
      "Login on Safari keeps timing out",
      "Can't sign in using Safari, it just spins forever",
      "Please add a dark mode",
    ].map((text) => embedder.embed(text)),
  );
  if (fallbackReason) {
    throw new Error(`embedder fell back to lexical vectors: ${fallbackReason}`);
  }
  if (!safariA || !safariB || !darkMode) {
    throw new Error("embedder returned no vectors");
  }

  const same = cosineSimilarity(safariA, safariB);
  const different = cosineSimilarity(safariA, darkMode);
  console.log(`   similarity, two Safari login complaints: ${same.toFixed(3)}`);
  console.log(`   similarity, Safari login vs dark mode:    ${different.toFixed(3)}`);
  console.log(`   duplicates score higher: ${same > different ? "yes" : "NO"}`);
  return same > different;
}

async function main(): Promise<number> {
  const env = loadModelEnv();
  const checks: [string, () => Promise<boolean>][] = [
    ["chat", () => checkChat(env.FEEDBACK_MODEL)],
    ["embeddings", () => checkEmbeddings(env.NEBIUS_API_KEY, env.EMBEDDING_MODEL)],
  ];
  let ok = true;
  for (const [name, check] of checks) {
    try {
      ok = (await check()) && ok;
    } catch (error) {
      ok = false;
      console.error(`   ${name} FAILED:`, error instanceof Error ? error.message : error);
    }
  }
  console.log(ok ? "\nAll Nebius checks passed." : "\nSome checks failed.");
  return ok ? 0 : 1;
}

main()
  .then((code) => process.exit(code))
  .catch((error: unknown) => {
    console.error(error instanceof ConfigError ? error.message : error);
    process.exit(1);
  });
