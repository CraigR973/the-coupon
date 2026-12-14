import type { ReactNode } from "react";
import { Star } from "lucide-react";
import { cn } from "../lib/utils";

/** A fixture row's star (Batch 267), as the row's owner passes it in. */
export interface StarOnCard {
  starred: boolean;
  onToggle: () => void;
}

/**
 * The star on a fixture row (Batch 267): a toggle that puts the fixture on the member's
 * shortlist for this game and week, and takes it off again. It sits at the row's right edge
 * beside the clubs. The icon is 32px; an invisible layer takes the tap area to 44px without
 * making the row any taller.
 */
export function ShortlistStar({
  starred,
  home,
  away,
  fixtureId,
  onToggle,
}: StarOnCard & { home: string; away: string; fixtureId: string }) {
  return (
    <button
      type="button"
      aria-pressed={starred}
      aria-label={`Shortlist ${home} v ${away}`}
      onClick={onToggle}
      data-shortlist-star=""
      data-testid={`shortlist-star-${fixtureId}`}
      className={cn(
        "relative -mr-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-none",
        "after:absolute after:-inset-1.5",
        starred ? "text-warning" : "text-text-muted hover:text-text-primary",
        "focus-visible:outline-hidden focus-visible:shadow-glow",
      )}
    >
      <Star className={cn("h-[18px] w-[18px]", starred && "fill-current")} aria-hidden />
    </button>
  );
}

export type FixtureView = "all" | "shortlist";

/**
 * Above a game's fixtures once the member has starred one (Batch 267): every fixture, or only
 * the shortlist, and a way to clear the shortlist while it is showing.
 */
export function ShortlistSwitch({
  count,
  view,
  onView,
  onClear,
}: {
  count: number;
  view: FixtureView;
  onView: (view: FixtureView) => void;
  onClear: () => void;
}) {
  const option = (value: FixtureView, label: ReactNode) => (
    <button
      type="button"
      aria-pressed={view === value}
      onClick={() => onView(value)}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 rounded-full px-3 font-sans text-sm transition-none",
        view === value
          ? "bg-surface-elevated font-semibold text-text-primary shadow-sm"
          : "font-medium text-text-secondary hover:text-text-primary",
        "focus-visible:outline-hidden focus-visible:shadow-glow",
      )}
    >
      {label}
    </button>
  );
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1"
      data-testid="shortlist-switch"
    >
      <div
        role="group"
        aria-label="Fixtures to show"
        className="inline-flex rounded-full border border-border bg-surface p-0.5"
      >
        {option("all", "All fixtures")}
        {option(
          "shortlist",
          <>
            <Star className="h-3.5 w-3.5 fill-current text-warning" aria-hidden />
            Shortlist · {count}
          </>,
        )}
      </div>
      {view === "shortlist" && (
        <button
          type="button"
          onClick={onClear}
          className="inline-flex min-h-11 items-center font-sans text-sm font-medium text-text-secondary underline-offset-4 transition-none hover:text-text-primary hover:underline focus-visible:outline-hidden focus-visible:shadow-glow"
        >
          Clear shortlist
        </button>
      )}
    </div>
  );
}
