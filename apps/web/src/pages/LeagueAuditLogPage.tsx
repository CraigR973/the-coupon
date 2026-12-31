import { keys } from '@/lib/queryKeys';
import { useState } from 'react';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';
import { useRouteLeague } from '@/hooks/useRouteLeague';
import { useAuth } from '@/contexts/AuthContext';
import type { LeagueAuditEntry, LeagueAuditLogResponse } from '@/lib/types';
import { formatInstant } from '@/lib/time';
import { minutesToHHMM, PICK_SCOPE_OPTIONS, WEEKDAYS } from '@/lib/leagueConfig';
import { PRIVACY_OPTIONS } from '@/lib/leagues';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { PageHeader } from '@/components/PageHeader';
import { QueryErrorState } from '@/components/QueryErrorState';

/**
 * What each recorded action is called in a sentence a league admin would use.
 *
 * The stored values are the API's enum, and some of them are approximations the writers
 * chose deliberately — `member_removed` against `profiles` is a site-level deletion, and
 * `league_updated` against `gameweeks` is a hand-entered settlement. The fallback below
 * humanises anything not listed rather than showing a raw enum.
 */
const ACTION_LABELS: Record<string, string> = {
  league_created: 'League created',
  league_updated: 'Settings changed',
  league_deleted: 'League deleted',
  league_privacy_changed: 'Privacy changed',
  league_join_code_rotated: 'Join code rotated',
  league_invite_created: 'Invite created',
  league_invite_revoked: 'Invite revoked',
  league_member_pin_reset: 'Member PIN reset',
  player_pin_reset: 'PIN reset',
  member_joined: 'Member joined',
  member_left: 'Member left',
  member_removed: 'Member removed',
  member_promoted: 'Promoted to admin',
  member_demoted: 'Admin demoted',
  join_request_created: 'Join request made',
  join_request_approved: 'Join request approved',
  join_request_rejected: 'Join request rejected',
  // Batch 301: money, and a league's fixtures. The owner's words, 29 Dec 2026.
  cash_payment_recorded: 'Cash payment recorded',
  cash_paid_out: 'Cash paid out',
  balance_adjusted: 'Balance adjusted',
  payment_matched: 'Payment matched to a member',
  fixtures_refreshed: 'Fixtures refreshed',
};

/** The entries about a member's money, whose line is who and how much (Batch 301). */
const MONEY_ACTIONS = new Set([
  'cash_payment_recorded',
  'cash_paid_out',
  'balance_adjusted',
  'payment_matched',
]);

export function actionLabel(actionType: string): string {
  const known = ACTION_LABELS[actionType];
  if (known) return known;
  const words = actionType.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Keys that say nothing to a reader who is already looking at their own league. */
const HIDDEN_CHANGE_KEYS = new Set(['scope', 'league_slug']);

interface Setting {
  /** The setting's name on the Settings screen. */
  label: string;
  /** A stored value as that screen shows it; nothing falls back to the value itself. */
  show?: (value: unknown) => string | undefined;
  /** Say only that it changed: a payment link, a link id or a long list. */
  contentsHidden?: boolean;
}

const weekday = (value: unknown) => WEEKDAYS.find((day) => day.value === value)?.label;
const clockTime = (value: unknown) =>
  typeof value === 'number' ? minutesToHHMM(value) : undefined;
const pounds = (value: unknown) =>
  typeof value === 'number'
    ? new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(value / 100)
    : undefined;

/** Every setting a league's save records, stored as `{field: {from, to}}` (Batch 316). */
const SETTINGS = new Map<string, Setting>([
  ['name', { label: 'League name' }],
  ['description', { label: 'Description' }],
  [
    'privacy',
    // The whole option: cut at the dash, both public ones would read "Public".
    {
      label: 'Privacy',
      show: (value) => PRIVACY_OPTIONS.find((option) => option.value === value)?.label,
    },
  ],
  ['max_members', { label: 'Max members' }],
  [
    'pick_scope',
    {
      label: 'What a pick claims',
      show: (value) =>
        PICK_SCOPE_OPTIONS.find((option) => option.value === value)?.label.split(' — ')[0],
    },
  ],
  ['slate_start_weekday', { label: 'Opens — day', show: weekday }],
  ['slate_start_minute', { label: 'Opens — time', show: clockTime }],
  ['slate_end_weekday', { label: 'Closes — day', show: weekday }],
  ['slate_end_minute', { label: 'Closes — time', show: clockTime }],
  ['lock_offset_minutes', { label: 'Picks lock (minutes before it opens)' }],
  ['pick_open_offset_minutes', { label: 'Picks open (minutes before it opens)' }],
  ['offered_markets', { label: 'Markets offered', contentsHidden: true }],
  ['competitions', { label: 'Competitions', contentsHidden: true }],
  ['entry_fee_pence', { label: 'Fee per round', show: pounds }],
  ['payment_link_url', { label: 'Payment link', contentsHidden: true }],
  ['monzo_link_id', { label: 'Monzo link id', contentsHidden: true }],
]);

function isNested(value: unknown): value is object {
  return typeof value === 'object' && value !== null;
}

/** A field as words: "reset_ids" is "Reset ids". */
function humanise(key: string): string {
  const words = key.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** One recorded field. Nothing here may print "[object Object]". */
function describeChange(key: string, value: unknown): string {
  const setting = SETTINGS.get(key);
  if (setting?.contentsHidden) return `${setting.label} changed`;
  if (setting && isNested(value) && ('from' in value || 'to' in value)) {
    const { from, to } = value as { from?: unknown; to?: unknown };
    if (!isNested(from) && !isNested(to)) {
      const read = (stored: unknown) =>
        stored === null || stored === undefined || stored === ''
          ? 'none'
          : (setting.show?.(stored) ?? String(stored));
      return `${setting.label}: ${read(from)} → ${read(to)}`;
    }
  }
  if (isNested(value)) return `${setting?.label ?? humanise(key)} changed`;
  return `${key.replace(/_/g, ' ')}: ${String(value)}`;
}

export function describeChanges(changes: Record<string, unknown> | null): string | null {
  if (!changes) return null;
  const parts = Object.entries(changes)
    .filter(([key]) => !HIDDEN_CHANGE_KEYS.has(key))
    .map(([key, value]) => describeChange(key, value));
  return parts.length > 0 ? parts.join(' · ') : null;
}

/**
 * A two-game switch's card, or null for any other entry (Batch 316).
 *
 * Stored as `league_updated`, like a settings change, and named by the operation inside it.
 * What switching on and resuming store is for operators (ids, instants, lists), so only a
 * suspension has a line: why.
 */
function twoGameSwitchOf(entry: LeagueAuditEntry): { title: string; detail: string | null } | null {
  if (entry.action_type !== 'league_updated' || !entry.changes) return null;
  const { operation, reason } = entry.changes;
  if (operation === 'two_game_activated') return { title: 'Two games switched on', detail: null };
  if (operation === 'two_game_resumed') return { title: 'Two games resumed', detail: null };
  if (operation !== 'two_game_suspended') return null;
  return {
    title: 'Two games suspended',
    detail: typeof reason === 'string' && reason ? `Reason: ${reason}` : null,
  };
}

/**
 * "Alice · £1.00", or "Alice → Bob · £1.00" for a top-up moved to the member it was for.
 *
 * The rest of what is stored is ids. The API names the members, so one who has deleted their
 * account since is not named here.
 */
function describeMoney(entry: LeagueAuditEntry): string | null {
  const amount = entry.changes?.amount_pence;
  const parts = [
    entry.member_names?.join(' → '),
    typeof amount === 'number' && pounds(amount),
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(' · ') : null;
}

/** What a row says under its title. */
function detailOf(entry: LeagueAuditEntry): string | null {
  if (MONEY_ACTIONS.has(entry.action_type)) return describeMoney(entry);
  // How many rounds and which dates is for operators; the title is the whole event.
  if (entry.action_type === 'fixtures_refreshed') return null;
  return describeChanges(entry.changes);
}

/**
 * A result correction's payload, or null for any other entry (Batch 315).
 *
 * A correction is stored as `league_updated`, the same as a settings change, and only the
 * action recorded inside it tells the two apart. Printed key by key, its score and its picks
 * came out as "[object Object]".
 */
function correctionOf(entry: LeagueAuditEntry): Record<string, unknown> | null {
  if (entry.action_type !== 'league_updated' || !entry.changes) return null;
  const { action } = entry.changes;
  return action === 'fixture_corrected' || action === 'pick_corrected' ? entry.changes : null;
}

/** The result entered, as the log prints it: "2–1", or "not played". */
function correctedScore(result: unknown): string | null {
  if (typeof result !== 'object' || result === null) return null;
  const { void: notPlayed, home_goals, away_goals } = result as Record<string, unknown>;
  if (notPlayed === true) return 'not played';
  if (typeof home_goals !== 'number' || typeof away_goals !== 'number') return null;
  return `${home_goals}–${away_goals}`;
}

/** One line for a correction. A detail the row does not hold is left out. */
function describeCorrection(changes: Record<string, unknown>): string | null {
  // A single-pick correction records no match and no list: it always re-scores one pick.
  const single = changes.action === 'pick_corrected';
  const fixture = !single && typeof changes.fixture === 'string' ? changes.fixture : null;
  const match = [fixture, correctedScore(changes.result)].filter(Boolean).join(': ');
  const picks = single ? 1 : Array.isArray(changes.picks) ? changes.picks.length : 0;
  const parts = [
    match,
    picks > 0 && `${picks} ${picks === 1 ? 'pick' : 'picks'} re-scored`,
    typeof changes.reason === 'string' && changes.reason && `Reason: ${changes.reason}`,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(' · ') : null;
}

function AuditRow({ entry, timezone }: { entry: LeagueAuditEntry; timezone: string }) {
  const correction = correctionOf(entry);
  const { title, detail } = correction
    ? { title: 'Result corrected', detail: describeCorrection(correction) }
    : (twoGameSwitchOf(entry) ?? {
        title: actionLabel(entry.action_type),
        detail: detailOf(entry),
      });
  const when = formatInstant(entry.timestamp, timezone, 'd MMM yyyy, HH:mm');
  return (
    <Card>
      <CardContent className="pt-3 pb-3">
        <div className="flex items-baseline justify-between gap-3">
          <p className="text-sm font-sans font-medium">{title}</p>
          <p className="text-xs text-text-muted font-sans shrink-0">{when}</p>
        </div>
        <p className="text-xs text-text-secondary font-sans mt-0.5">
          {entry.actor_name ?? 'A deleted member'}
        </p>
        {detail && (
          <p className="text-xs text-text-muted font-sans mt-1 break-words">{detail}</p>
        )}
      </CardContent>
    </Card>
  );
}

export function LeagueAuditLogPage() {
  const { slug } = useRouteLeague();
  const { player } = useAuth();
  const timezone = player?.timezone ?? 'UTC';
  const [page, setPage] = useState(1);

  const { data, isLoading, isError, refetch } = useQuery<LeagueAuditLogResponse>({
    queryKey: keys.league.auditLog(slug, page),
    queryFn: () =>
      apiFetch<LeagueAuditLogResponse>(`/api/v1/leagues/${slug}/audit-log?page=${page}`),
    // The list is a history, so the previous page staying on screen while the next one
    // loads reads as paging rather than as the screen emptying and refilling.
    placeholderData: keepPreviousData,
  });

  const entries = data?.entries ?? [];
  const total = data?.total ?? 0;
  const pageSize = data?.page_size ?? 25;
  const firstOnPage = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const lastOnPage = Math.min(page * pageSize, total);
  const hasMore = page * pageSize < total;

  return (
    <div className="space-y-6">
      <PageHeader title="Activity" back={{ to: `/leagues/${slug}`, label: 'Back' }} />

      <p className="text-xs text-text-muted font-sans">
        Every admin action recorded for this league — who changed a setting, who was
        removed, who was let in. Visible to league admins only.
      </p>

      {isLoading && (
        <div className="space-y-2">
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-16 w-full" />
          ))}
        </div>
      )}

      {isError && (
        <QueryErrorState
          title="Couldn't load league activity"
          description="Check your connection, then try again."
          onRetry={() => void refetch()}
        />
      )}

      {!isLoading && !isError && entries.length === 0 && (
        <Card>
          <CardContent className="pt-8 pb-8 text-center">
            <p className="text-text-secondary font-sans text-sm">
              Nothing has been recorded for this league yet.
            </p>
          </CardContent>
        </Card>
      )}

      {!isError && entries.length > 0 && (
        <>
          <div className="space-y-2">
            {entries.map((entry) => (
              <AuditRow key={entry.id} entry={entry} timezone={timezone} />
            ))}
          </div>

          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-text-muted font-sans" aria-live="polite">
              Showing {firstOnPage}–{lastOnPage} of {total}
            </p>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={page === 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={!hasMore}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
