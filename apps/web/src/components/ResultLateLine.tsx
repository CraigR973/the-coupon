/**
 * Batch 294 (UX290-01): what a member sees once a locked pick has waited 4 h past kick-off
 * for its result. The API sends `result.late` from the moment the site admins get their
 * "A result is missing" push, so the second sentence is true when it shows.
 */
export const RESULT_LATE = "A result is late. The organiser has been told.";

export function ResultLateLine({ className }: { className?: string }) {
  return (
    <p
      role="status"
      data-testid="result-late"
      className={className ?? "font-sans text-sm text-text-secondary"}
    >
      {RESULT_LATE}
    </p>
  );
}
