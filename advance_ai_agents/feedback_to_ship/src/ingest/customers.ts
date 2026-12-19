import { readFile } from "node:fs/promises";
import { parse } from "csv-parse/sync";
import { z } from "zod";
import type { Source, Tier } from "../domain/feedback";

/**
 * The customer directory: a CRM export that maps the handles people use on each channel to their
 * account and plan. GitHub, Discord and email don't know who pays, so this is where tiers come from.
 */

const optionalHandle = z
  .string()
  .trim()
  .transform((value) => (value === "" ? null : value.toLowerCase()));

const CustomerRowSchema = z.object({
  account_id: z.string().trim().min(1),
  company: z.string().trim().min(1),
  plan: z.enum(["free", "pro", "enterprise"]),
  email: optionalHandle,
  github: optionalHandle,
  discord: optionalHandle,
});

export interface Customer {
  readonly accountId: string;
  readonly company: string;
  readonly tier: Exclude<Tier, "unknown">;
}

export interface CustomerMatch {
  readonly accountId: string | null;
  readonly tier: Tier;
}

const UNKNOWN: CustomerMatch = { accountId: null, tier: "unknown" };

export class CustomerDirectory {
  private readonly byEmail = new Map<string, Customer>();
  private readonly byGitHub = new Map<string, Customer>();
  private readonly byDiscord = new Map<string, Customer>();

  static empty(): CustomerDirectory {
    return new CustomerDirectory();
  }

  static fromCsv(csv: string): CustomerDirectory {
    const rows: unknown[] = parse(csv, { columns: true, skip_empty_lines: true, bom: true });
    const directory = new CustomerDirectory();
    rows.forEach((row, index) => {
      const parsed = CustomerRowSchema.safeParse(row);
      // Row numbers are 1-based and skip the header, to match what a spreadsheet shows.
      if (!parsed.success) {
        throw new Error(`customers CSV row ${index + 2}: ${parsed.error.issues[0]?.message}`);
      }
      directory.add(parsed.data);
    });
    return directory;
  }

  static async fromFile(path: string): Promise<CustomerDirectory> {
    return CustomerDirectory.fromCsv(await readFile(path, "utf8"));
  }

  /**
   * The directory is optional: without a CRM export every reporter counts as "unknown" (weight 1),
   * and duplicates are still merged per channel handle.
   */
  static async fromFileIfExists(path: string): Promise<CustomerDirectory> {
    try {
      return await CustomerDirectory.fromFile(path);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") {
        return CustomerDirectory.empty();
      }
      throw error;
    }
  }

  private add(row: z.infer<typeof CustomerRowSchema>): void {
    const customer: Customer = { accountId: row.account_id, company: row.company, tier: row.plan };
    if (row.email) {
      this.byEmail.set(row.email, customer);
    }
    if (row.github) {
      this.byGitHub.set(row.github, customer);
    }
    if (row.discord) {
      this.byDiscord.set(row.discord, customer);
    }
  }

  /** Matches an author by email first (any source can carry one), then by the source's own handle. */
  lookup(source: Source, author: string): CustomerMatch {
    const key = author.trim().toLowerCase();
    const customer =
      this.byEmail.get(key) ??
      (source === "github" ? this.byGitHub.get(key) : undefined) ??
      (source === "discord" ? this.byDiscord.get(key) : undefined);
    return customer ? { accountId: customer.accountId, tier: customer.tier } : UNKNOWN;
  }
}
