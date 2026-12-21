import type { ContentfulStatusCode } from "hono/utils/http-status";

import { ZodError } from "zod";
import { ConfigError } from "../config/env";
import { InvalidTransitionError } from "../db/ticket-repo";
import { NotFoundError } from "../lib/errors";
import { log } from "../lib/logger";
import { RunConflictError } from "../pipeline/runner";
import { BusyError } from "./jobs";

/** A request the API can't read (e.g. a body that isn't JSON). Mapped to HTTP 400. */
export class InvalidRequestError extends Error {
  override readonly name = "InvalidRequestError";
}

export interface ApiError {
  readonly status: ContentfulStatusCode;
  readonly body: { readonly error: string; readonly code: string };
}

/**
 * Maps known failures to HTTP answers the dashboard can show as is. Anything unexpected becomes a
 * generic 500, logged on the server, so internals never leak to the browser.
 */
export function toApiError(error: unknown): ApiError {
  if (error instanceof ZodError) {
    const issue = error.issues[0];
    const where = issue?.path.join(".") || "body";
    return {
      status: 400,
      body: { error: `${where}: ${issue?.message ?? "invalid"}`, code: "invalid_request" },
    };
  }
  if (error instanceof InvalidRequestError) {
    return { status: 400, body: { error: error.message, code: "invalid_request" } };
  }
  if (error instanceof NotFoundError) {
    return { status: 404, body: { error: error.message, code: "not_found" } };
  }
  if (error instanceof BusyError) {
    return { status: 409, body: { error: error.message, code: "busy" } };
  }
  if (error instanceof RunConflictError || error instanceof InvalidTransitionError) {
    return { status: 409, body: { error: error.message, code: "conflict" } };
  }
  if (error instanceof ConfigError) {
    return { status: 400, body: { error: error.message, code: "not_configured" } };
  }
  log.error("Unhandled API error", {
    error: error instanceof Error ? (error.stack ?? error.message) : String(error),
  });
  return { status: 500, body: { error: "Internal error; see the server log", code: "internal" } };
}
