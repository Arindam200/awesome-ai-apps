import { randomUUID } from "node:crypto";
import { access, mkdir, rename, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { loadPrices } from "../config/env";
import { CONTRACT_FILES, CONTRACT_VERSION, type EvalsFile } from "../contract/schemas";
import type { Repositories } from "../pipeline/context";
import { buildApprovalsFile, buildRadarFile, buildRunsFile } from "./build";

type ContractName = keyof typeof CONTRACT_FILES;

/** Validates against the contract, then writes atomically so the dashboard never reads half a file. */
export async function writeContractFile(outDir: string, name: ContractName, value: unknown): Promise<void> {
  const parsed = CONTRACT_FILES[name].parse(value);
  await mkdir(outDir, { recursive: true });
  const target = join(outDir, name);
  // Unique per call, so two exports at the same moment never rename each other's temp file.
  const temporary = `${target}.${process.pid}.${randomUUID()}.tmp`;
  await writeFile(temporary, `${JSON.stringify(parsed, null, 2)}\n`);
  await rename(temporary, target);
}

async function exists(path: string): Promise<boolean> {
  return access(path).then(
    () => true,
    () => false,
  );
}

/** Writes runs, radar and approvals. evals.json belongs to `npm run eval`; only a placeholder is written here. */
export async function exportAll(repos: Repositories, outDir: string, week?: string): Promise<string[]> {
  const written: ContractName[] = [];
  await writeContractFile(outDir, "runs.json", buildRunsFile(repos, loadPrices()));
  written.push("runs.json");
  const radar = buildRadarFile(repos, week);
  if (radar) {
    await writeContractFile(outDir, "radar.json", radar);
    written.push("radar.json");
  }
  await writeContractFile(outDir, "approvals.json", buildApprovalsFile(repos));
  written.push("approvals.json");

  if (!(await exists(join(outDir, "evals.json")))) {
    const placeholder: EvalsFile = {
      schemaVersion: CONTRACT_VERSION,
      generatedAt: new Date().toISOString(),
      runId: null,
      week: null,
      checks: [],
      costPer100Items: null,
    };
    await writeContractFile(outDir, "evals.json", placeholder);
    written.push("evals.json");
  }
  return written;
}
