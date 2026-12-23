import { useCallback, useEffect, useRef } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import type { ResultsWeekSummary } from '@/lib/types';
import { weekLong, weekShort } from '@/lib/footballWeek';
import { cn } from '@/lib/utils';

interface Props {
  /** Every week of the season with results, oldest first — the API's order. */
  weeks: ResultsWeekSummary[];
  /** The Saturday of the week on screen. */
  selected: string;
  /** Where ‹ goes: the nearest earlier week with results in this season, or null. */
  previous: string | null;
  /** Where › goes: the nearest later week with results in this season, or null. */
  next: string | null;
  onSelect: (saturday: string) => void;
}

/**
 * Step through a season one football week at a time (Batch 275).
 *
 * The day-by-day strip of Batch 109 could only reach the three newest days the old read
 * returned; Batch 274's read names every week of the season, so the strip is a season of
 * Saturdays and the arrows go week to week. Left is earlier and right is later, as a
 * calendar reads.
 *
 * **The arrows go where the API says.** `previous` and `next` are the nearest weeks with
 * results *in this season*, so ‹ stops at the season's first week with results and › at its
 * last, and an empty week in between is stepped over rather than shown.
 */
export function ResultWeekCarousel({ weeks, selected, previous, next, onSelect }: Props) {
  const chips = useRef(new Map<string, HTMLButtonElement>());
  // Set only by the arrow keys. A tap must not pull focus back to the chip — the
  // finger is already there — but an arrow press has to carry focus with the
  // selection or the next press would move from wherever focus was left behind.
  const focusAfterSelect = useRef(false);

  useEffect(() => {
    const chip = chips.current.get(selected);
    if (!chip) return;
    // jsdom implements neither `scrollIntoView` nor layout, so the strip does not
    // scroll under test; selection is asserted instead, which is the behaviour.
    if (typeof chip.scrollIntoView === 'function') {
      /**
       * `instant`, and the container carries no `scroll-smooth`, because a smooth
       * scroll and `scroll-snap-type: mandatory` together simply refuse a long one
       * (measured in Chrome for Batch 109's season of days: the strip never moved).
       */
      chip.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'instant' });
    }
    if (focusAfterSelect.current) {
      focusAfterSelect.current = false;
      chip.focus();
    }
  }, [selected]);

  const step = useCallback(
    (saturday: string | null | undefined, withFocus: boolean) => {
      if (!saturday) return;
      focusAfterSelect.current = withFocus;
      onSelect(saturday);
    },
    [onSelect],
  );

  /**
   * Arrow keys move along the strip, Home and End jump to its ends.
   *
   * Only the selected chip is tabbable, so a season of Saturdays costs one tab stop
   * rather than forty. That is the standard trade and it is only honest if the arrows
   * work, which is why this is on the toolbar rather than left to the buttons.
   */
  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const target =
      event.key === 'ArrowLeft'
        ? previous
        : event.key === 'ArrowRight'
          ? next
          : event.key === 'Home'
            ? weeks[0]?.saturday
            : event.key === 'End'
              ? weeks[weeks.length - 1]?.saturday
              : undefined;
    if (!target || target === selected) return;
    event.preventDefault();
    step(target, true);
  };

  return (
    <nav aria-label="Result weeks" className="mb-4 space-y-2" data-testid="result-week-carousel">
      <div className="flex items-center gap-2">
        <StepButton
          label="Previous week with results"
          onClick={() => step(previous, false)}
          disabled={!previous}
          testId="result-week-previous"
        >
          <ChevronLeft className="h-4 w-4" aria-hidden />
        </StepButton>

        <div
          role="toolbar"
          aria-label="Choose a result week"
          aria-orientation="horizontal"
          onKeyDown={onKeyDown}
          className="-mx-1 flex-1 snap-x snap-mandatory overflow-x-auto px-1 py-1.5"
          data-testid="result-week-strip"
        >
          <div className="flex min-w-max items-center gap-2">
            {weeks.map((week) => {
              const isSelected = week.saturday === selected;
              return (
                <button
                  key={week.saturday}
                  ref={(node) => {
                    if (node) chips.current.set(week.saturday, node);
                    else chips.current.delete(week.saturday);
                  }}
                  type="button"
                  data-date={week.saturday}
                  data-testid={`result-week-${week.saturday}`}
                  /* `date`: the strip is a run of dates and this is the one being read. */
                  aria-current={isSelected ? 'date' : undefined}
                  tabIndex={isSelected ? 0 : -1}
                  /* The chip says "Sat 19 Dec" because a season of them share a row. The
                     accessible name says the whole thing: the count, and the year. */
                  aria-label={`Show ${week.matches} ${
                    week.matches === 1 ? 'result' : 'results'
                  } from the week of ${weekLong(week.saturday)}`}
                  onClick={() => step(week.saturday, false)}
                  className={cn(
                    // transition-none: a see-through chip that fades between themes fails
                    // axe's contrast check mid-fade (Batch 248).
                    'inline-flex snap-center items-center gap-2 whitespace-nowrap rounded-full border px-3.5 py-1.5 font-sans text-xs font-medium shadow-sm transition-none tap-target press-down',
                    'focus-visible:outline-hidden focus-visible:shadow-glow',
                    isSelected
                      ? 'border-primary/40 bg-primary/[0.08] dark:bg-primary/15 text-text-primary'
                      : 'border-border bg-surface text-text-secondary hover:border-primary/40 hover:bg-surface-elevated hover:text-text-primary',
                  )}
                >
                  <span aria-hidden>{weekShort(week.saturday)}</span>
                  <span
                    aria-hidden
                    className={cn(
                      'font-mono text-caption tabular-nums',
                      isSelected ? 'text-text-secondary' : 'text-text-muted',
                    )}
                  >
                    {week.matches}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <StepButton
          label="Next week with results"
          onClick={() => step(next, false)}
          disabled={!next}
          testId="result-week-next"
        >
          <ChevronRight className="h-4 w-4" aria-hidden />
        </StepButton>
      </div>
    </nav>
  );
}

function StepButton({
  label,
  onClick,
  disabled,
  testId,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled: boolean;
  testId: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
      data-testid={testId}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md border border-border p-1.5 tap-target focus-visible:outline-hidden focus-visible:shadow-glow',
        disabled
          ? 'cursor-not-allowed text-text-muted opacity-40'
          : 'press-down text-text-secondary hover:text-text-primary',
      )}
    >
      {children}
    </button>
  );
}
