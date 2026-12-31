/**
 * Minimal leveled logger writing to stderr, so stdout stays clean for command output.
 * Set LOG_LEVEL=debug for more detail. Never pass secrets to it.
 */

const LEVELS = ["debug", "info", "warn", "error"] as const;
type Level = (typeof LEVELS)[number];

function threshold(): number {
  const configured = (process.env.LOG_LEVEL ?? "info").toLowerCase();
  const index = LEVELS.indexOf(configured as Level);
  return index === -1 ? 1 : index;
}

function write(level: Level, message: string, fields?: Record<string, unknown>): void {
  if (LEVELS.indexOf(level) < threshold()) {
    return;
  }
  const suffix = fields && Object.keys(fields).length > 0 ? ` ${JSON.stringify(fields)}` : "";
  process.stderr.write(`[${level}] ${message}${suffix}\n`);
}

export const log = {
  debug: (message: string, fields?: Record<string, unknown>) => write("debug", message, fields),
  info: (message: string, fields?: Record<string, unknown>) => write("info", message, fields),
  warn: (message: string, fields?: Record<string, unknown>) => write("warn", message, fields),
  error: (message: string, fields?: Record<string, unknown>) => write("error", message, fields),
};
