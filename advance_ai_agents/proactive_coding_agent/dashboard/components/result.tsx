import { RESULT_LABEL } from "@/lib/stats";
import type { Result } from "@/lib/types";
import { Icon, type IconName } from "./Icon";

export const RESULT_ICON: Record<Result, IconName> = { acted: "ok", quiet: "quiet", failed: "down" };

const CHIP: Record<Result, string> = { acted: "chip chip-green", quiet: "chip", failed: "chip chip-red" };

/** A result is always an icon plus a word, never colour alone. */
export function ResultChip({ result, className = "" }: { result: Result; className?: string }) {
  return (
    <span className={`${CHIP[result]} ${className}`.trimEnd()}>
      <Icon name={RESULT_ICON[result]} />
      {RESULT_LABEL[result]}
    </span>
  );
}
