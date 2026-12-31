import { keys } from '@/lib/queryKeys';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch } from '@/lib/api';
import { PRIVACY_OPTIONS, type LeaguePrivacy } from '@/lib/leagues';
import { useRouteLeague } from '@/hooks/useRouteLeague';
import type {
  CompetitionCatalogue,
  CompetitionRef,
  GameweekSummary,
  JoinRequest,
  LeagueSummary,
  PickMarket,
  PickScope,
  RefreshRoundsResult,
  SlateWindow,
} from '@/lib/types';
import {
  ALL_MARKETS,
  DEFAULT_PICK_OPEN_OFFSET_MINUTES,
  describeLeadTime,
  hhmmToMinutes,
  minutesToHHMM,
  PICK_SCOPE_OPTIONS,
  SATURDAY_3PM_WINDOW,
  WEEKDAYS,
} from '@/lib/leagueConfig';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Toggle } from '@/components/ui/toggle';
import { PageHeader } from '@/components/PageHeader';
import { PickOpenSchedule } from '@/components/PickOpenSchedule';
import { gameweekListKey } from '@/hooks/usePickEditor';
import { useAuth } from '@/contexts/AuthContext';
import { parsePounds, penceToInput } from '@/lib/money';

/** The most a round may cost, as the API caps it (Batch 205): £100. */
const MAX_ENTRY_FEE_PENCE = 10_000;

const SELECT_CLASS =
  'flex h-10 w-full items-center rounded-md border border-border bg-surface px-3 py-2 ' +
  'text-sm text-text-primary font-sans focus:outline-hidden focus:ring-2 focus:ring-primary';

/** A Monzo payment-link id as a payment through the link carries it (Batch 208). */
const MONZO_LINK_ID = /^unipaylink_[A-Za-z0-9]{1,53}$/;

export function LeagueSettingsPage() {
  const { slug } = useRouteLeague();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { player } = useAuth();
  const timezone = player?.timezone ?? 'UTC';
  // Batch 206 (ADR 0009). The entry fee and the payment link are a site admin's alone —
  // the API refuses a league admin who sends either, so nobody can swap in a link of
  // their own — and so the fields are only drawn for a site admin.
  const isSiteAdmin = player?.role === 'admin';

  const { data: league } = useQuery<LeagueSummary>({
    queryKey: keys.league.detail(slug),
    queryFn: () => apiFetch<LeagueSummary>(`/api/v1/leagues/${slug}`),
  });

  // The competition picker's catalogue — admin-only, and the provider memoises it, so
  // opening settings costs no upstream request on the common path.
  const { data: catalogue } = useQuery<CompetitionCatalogue>({
    queryKey: keys.league.competitions(slug),
    queryFn: () => apiFetch<CompetitionCatalogue>(`/api/v1/leagues/${slug}/competitions`),
  });

  // The season, so the pick-open control can show what the rounds already on the board
  // will actually do (Batch 40). Shares `gameweekListKey` with the coupon surfaces, so
  // this is usually a cache hit and the ad-hoc-round handler below already invalidates it.
  const { data: gameweeks } = useQuery<GameweekSummary[]>({
    queryKey: gameweekListKey(slug),
    queryFn: () => apiFetch<GameweekSummary[]>(`/api/v1/leagues/${slug}/gameweeks`),
    staleTime: 60_000,
  });

  const { data: joinRequests, isSuccess: joinRequestsLoaded } = useQuery<JoinRequest[]>({
    queryKey: keys.league.joinRequests(slug),
    queryFn: () => apiFetch<JoinRequest[]>(`/api/v1/leagues/${slug}/join-requests`),
  });

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [privacy, setPrivacy] = useState<LeaguePrivacy | null>(null);
  const [maxMembers, setMaxMembers] = useState('');
  const [pickScope, setPickScope] = useState<PickScope>('selection');
  const [window, setWindow] = useState<SlateWindow>(SATURDAY_3PM_WINDOW);
  const [markets, setMarkets] = useState<Set<PickMarket>>(new Set(ALL_MARKETS.map((m) => m.value)));
  const [allUk, setAllUk] = useState(true);
  const [selectedSlugs, setSelectedSlugs] = useState<Set<string>>(new Set());
  // Once the admin touches the competition controls, a late-arriving (or refetched)
  // catalogue must not overwrite their in-progress choice.
  const catalogueTouched = useRef(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isRefreshingRounds, setIsRefreshingRounds] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState('');
  const [entryFee, setEntryFee] = useState('');
  const [paymentLink, setPaymentLink] = useState('');
  const [monzoLink, setMonzoLink] = useState('');

  useEffect(() => {
    if (league) {
      setName(league.name);
      setDescription(league.description ?? '');
      setPrivacy(league.privacy);
      setMaxMembers(league.max_members?.toString() ?? '');
      setPickScope(league.pick_scope ?? 'selection');
      if (league.slate_window) setWindow(league.slate_window);
      if (league.offered_markets?.length) setMarkets(new Set(league.offered_markets));
      setEntryFee(penceToInput(league.entry_fee_pence));
      setPaymentLink(league.payment_link_url ?? '');
      setMonzoLink(league.monzo_link_id ?? '');
    }
  }, [league]);

  useEffect(() => {
    if (catalogue && !catalogueTouched.current) {
      setAllUk(catalogue.all_uk);
      setSelectedSlugs(new Set(catalogue.selected.map((c) => c.slug)));
    }
  }, [catalogue]);

  // The choosable competitions: what the provider carries, unioned with any stored
  // selection (so a competition dropped from the provider's list still shows as ticked).
  const competitionOptions = useMemo<CompetitionRef[]>(() => {
    const bySlug = new Map<string, CompetitionRef>();
    for (const c of catalogue?.available ?? []) bySlug.set(c.slug, c);
    for (const c of catalogue?.selected ?? []) if (!bySlug.has(c.slug)) bySlug.set(c.slug, c);
    return [...bySlug.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [catalogue]);

  function toggleMarket(market: PickMarket) {
    setMarkets((prev) => {
      const next = new Set(prev);
      if (next.has(market)) next.delete(market);
      else next.add(market);
      return next;
    });
  }

  function toggleCompetition(slug: string) {
    catalogueTouched.current = true;
    setSelectedSlugs((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  }

  function setAllUkTouched(next: boolean) {
    catalogueTouched.current = true;
    setAllUk(next);
  }

  function updateWindow(patch: Partial<SlateWindow>) {
    setWindow((prev) => ({ ...prev, ...patch }));
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (markets.size === 0) {
      toast.error('Offer at least one market.');
      return;
    }
    const competitions = allUk
      ? null
      : competitionOptions.filter((c) => selectedSlugs.has(c.slug)).map((c) => ({ ...c }));
    if (competitions !== null && competitions.length === 0) {
      toast.error('Pick at least one competition, or switch on “All UK leagues”.');
      return;
    }
    // Both offsets count back from the window opening, so picks opening *later* than
    // they lock is a claim period that never happens. The API refuses it too; catching
    // it here says so against the field rather than as a toast after a round trip.
    if (
      window.pick_open_offset_minutes !== null &&
      window.pick_open_offset_minutes < window.lock_offset_minutes
    ) {
      toast.error('Picks must open before they lock — give them a longer lead time.');
      return;
    }
    if (privacy === null) return;

    // Checked here so the mistake is named against its field rather than as a toast after
    // a round trip; the API refuses all three as well.
    let feePence: number | null = null;
    let link: string | null = null;
    let monzoLinkId: string | null = null;
    if (isSiteAdmin) {
      if (entryFee.trim()) {
        feePence = parsePounds(entryFee);
        if (feePence === null || feePence < 1 || feePence > MAX_ENTRY_FEE_PENCE) {
          toast.error('Enter the fee in pounds, between £0.01 and £100 — or leave it blank for no fee.');
          return;
        }
      }
      link = paymentLink.trim() || null;
      if (link !== null && !/^https:\/\/[^\s/]+\S*$/.test(link)) {
        toast.error('The payment link must be a full https:// address.');
        return;
      }
      monzoLinkId = monzoLink.trim() || null;
      if (monzoLinkId !== null && !MONZO_LINK_ID.test(monzoLinkId)) {
        toast.error('The Monzo link id is unipaylink_ followed by letters and digits.');
        return;
      }
      if (feePence !== null && privacy !== 'private') {
        toast.error('A league that charges a fee must be private.');
        return;
      }
    }

    const pendingRequestCount =
      joinRequests?.filter((request) => request.status === 'pending').length ?? 0;
    const willAutoApprove = league?.privacy === 'public_request' && privacy === 'public_open';
    const willCancel = league?.privacy !== privacy && privacy === 'private';
    if ((willAutoApprove || willCancel) && !joinRequestsLoaded) {
      toast.error('Wait for pending join requests to load before changing privacy.');
      return;
    }
    if (pendingRequestCount > 0 && willAutoApprove) {
      const requestLabel = pendingRequestCount === 1 ? 'request' : 'requests';
      if (
        !globalThis.window.confirm(
          `Changing to Public — anyone can join instantly will automatically approve ${pendingRequestCount} pending join ${requestLabel}. Continue?`,
        )
      ) {
        return;
      }
    }
    if (pendingRequestCount > 0 && willCancel) {
      const requestLabel = pendingRequestCount === 1 ? 'request' : 'requests';
      if (
        !globalThis.window.confirm(
          `Changing to Private will cancel ${pendingRequestCount} pending join ${requestLabel}. Continue?`,
        )
      ) {
        return;
      }
    }

    setIsSaving(true);
    try {
      const body: Record<string, unknown> = { name: name.trim(), privacy };
      if (description.trim()) body.description = description.trim();
      if (maxMembers) body.max_members = Number(maxMembers);
      body.pick_scope = pickScope;
      body.slate_start_weekday = window.start_weekday;
      body.slate_start_minute = window.start_minute;
      body.slate_end_weekday = window.end_weekday;
      body.slate_end_minute = window.end_minute;
      body.lock_offset_minutes = window.lock_offset_minutes;
      // Explicitly null when the league announces no opening: the API reads this one
      // from the keys actually sent, so omitting it would mean "leave it alone" and an
      // admin could never switch the announcement back off.
      body.pick_open_offset_minutes = window.pick_open_offset_minutes;
      // Only the markets the game knows — a stale value in state cannot widen the enum.
      body.offered_markets = ALL_MARKETS.map((m) => m.value).filter((v) => markets.has(v));
      body.competitions = competitions;
      // Only a site admin sends these: from anyone else the API refuses the whole save.
      // Explicit nulls, because null is meaningful here — no fee, no link.
      if (isSiteAdmin) {
        body.entry_fee_pence = feePence;
        body.payment_link_url = link;
        // Only when it changed (Batch 210): a page loaded from an API older than Batch 208
        // sees no id, and saving it must not clear one a newer API holds.
        if (monzoLinkId !== (league?.monzo_link_id ?? null)) body.monzo_link_id = monzoLinkId;
      }

      await apiFetch(`/api/v1/leagues/${slug}`, { method: 'PATCH', body: JSON.stringify(body) });
      toast.success('League settings saved');
      queryClient.invalidateQueries({ queryKey: keys.league.detail(slug) });
      queryClient.invalidateQueries({ queryKey: keys.leagues.mine() });
      queryClient.invalidateQueries({ queryKey: keys.league.joinRequests(slug) });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to save';
      toast.error(
        message.includes('PICK_SCOPE_CONFLICT')
          ? 'Two members already share a game this week — one of them must move before one-pick-per-match can be turned on.'
          : message.includes('FEE_REQUIRES_PRIVATE')
            ? 'A league that charges a fee must be private.'
            : message.includes('MONZO_LINK_IN_USE')
              ? 'Another league already uses that Monzo link id.'
              : message,
      );
    } finally {
      setIsSaving(false);
    }
  }

  // Rebuild the cadence rounds now rather than waiting for the 06:00 discovery run.
  // Almost always free: the fixtures for the window this league plays are already in the
  // shared pool, so this only reaches the odds provider for a window nothing has fetched.
  async function handleRefreshRounds() {
    setIsRefreshingRounds(true);
    try {
      const result = await apiFetch<RefreshRoundsResult>(
        `/api/v1/leagues/${slug}/gameweeks/refresh`,
        { method: 'POST' },
      );
      const created = result.rounds.filter((r) => r.created).length;
      const toppedUp = result.rounds.length - created;
      if (created || toppedUp) {
        const parts = [];
        if (created) parts.push(`${created} round${created === 1 ? '' : 's'} created`);
        if (toppedUp) parts.push(`${toppedUp} refreshed`);
        if (result.deferred_dates.length) {
          parts.push(`${result.deferred_dates.length} still to come`);
        }
        toast.success(parts.join(' · '));
      } else if (result.deferred_dates.length) {
        toast.success('Nothing stored for those dates yet — tomorrow morning’s run will pick them up.');
      } else if (result.fetched_dates.length) {
        // It did go upstream; the provider simply has no card for those dates yet, which
        // is the ordinary out-of-season answer and not the same as "nothing to do".
        toast.success('No fixtures published for those dates yet.');
      } else {
        toast.success('Rounds are already up to date');
      }
      queryClient.invalidateQueries({ queryKey: gameweekListKey(slug) });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to refresh rounds';
      toast.error(
        message.includes('PROVIDER_BUDGET_EXHAUSTED')
          ? 'This league’s window has no fixtures stored yet, and today’s allowance for fetching them is spent. Tomorrow morning’s run will fill them in.'
          : message,
      );
    } finally {
      setIsRefreshingRounds(false);
    }
  }

  async function handleDelete() {
    if (deleteConfirm !== league?.name) {
      toast.error('Type the league name exactly to confirm deletion');
      return;
    }
    setIsDeleting(true);
    try {
      // The API checks the name too: without it, it refused every delete from this screen.
      await apiFetch(`/api/v1/leagues/${slug}`, {
        method: 'DELETE',
        body: JSON.stringify({ confirm_name: deleteConfirm }),
      });
      toast.success('League deleted');
      queryClient.invalidateQueries({ queryKey: keys.leagues.mine() });
      navigate('/leagues', { replace: true });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to delete');
      setIsDeleting(false);
    }
  }

  // Wait for the league before rendering the form: its data seeds every field, and
  // letting the admin edit an unseeded form would let a late load overwrite their input.
  if (!league || privacy === null) {
    return (
      <div className="max-w-lg mx-auto space-y-6">
        <PageHeader title="League Settings" back={{ to: `/leagues/${slug}`, label: 'Back' }} />
        <p className="text-sm text-text-muted font-sans">Loading…</p>
      </div>
    );
  }

  return (
    <div className="max-w-lg mx-auto space-y-6">
      <PageHeader title="League Settings" back={{ to: `/leagues/${slug}`, label: 'Back' }} />

      <form onSubmit={handleSave} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Details</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-4">
              <div className="space-y-1">
                <Label htmlFor="name">League name</Label>
                <Input
                  id="name"
                  required
                  maxLength={30}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>

              <div className="space-y-1">
                <Label htmlFor="description">Description</Label>
                <Input
                  id="description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>

              <div className="space-y-1">
                <Label htmlFor="privacy">Privacy</Label>
                <select
                  id="privacy"
                  value={privacy}
                  onChange={(e) => setPrivacy(e.target.value as LeaguePrivacy)}
                  className={SELECT_CLASS}
                  aria-describedby="settings-privacy-help"
                >
                  {PRIVACY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <p id="settings-privacy-help" className="text-xs font-sans text-text-muted">
                  {PRIVACY_OPTIONS.find((option) => option.value === privacy)?.help}
                </p>
              </div>

              <div className="space-y-1">
                <Label htmlFor="maxMembers">Max members (blank = unlimited)</Label>
                <Input
                  id="maxMembers"
                  type="number"
                  min={2}
                  max={500}
                  value={maxMembers}
                  onChange={(e) => setMaxMembers(e.target.value)}
                  placeholder="Unlimited"
                />
              </div>

              <div className="space-y-1">
                <Label htmlFor="pickScope">What a pick claims</Label>
                <select
                  id="pickScope"
                  value={pickScope}
                  onChange={(e) => setPickScope(e.target.value as PickScope)}
                  className={SELECT_CLASS}
                >
                  {PICK_SCOPE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <p className="text-xs font-sans text-text-muted">
                  One member per game makes picks scarcer: it takes roughly five times more
                  fixtures to go round, so a {league?.max_members ?? 15}-member league needs at
                  least that many matches on the slate.
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        {isSiteAdmin && (
          <Card data-testid="entry-fee-card">
            <CardHeader>
              <CardTitle className="text-base">Entry fee</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-xs font-sans text-text-muted">
                Only site admins see this. With a fee set, every member owes it each round
                and must be paid up to pick, and the league has to stay private. Leave the
                fee blank for a free league.
              </p>
              <div className="space-y-1">
                <Label htmlFor="entryFee">Fee per round (£)</Label>
                <Input
                  id="entryFee"
                  inputMode="decimal"
                  value={entryFee}
                  onChange={(e) => setEntryFee(e.target.value)}
                  placeholder="No fee"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="paymentLink">Payment link</Label>
                <Input
                  id="paymentLink"
                  type="url"
                  value={paymentLink}
                  onChange={(e) => setPaymentLink(e.target.value)}
                  placeholder="https://"
                />
                <p className="text-xs font-sans text-text-muted">
                  Members who owe see it on the round screen as a Pay button.
                </p>
              </div>
              <div className="space-y-1">
                <Label htmlFor="monzoLinkId">Monzo link id</Label>
                <Input
                  id="monzoLinkId"
                  value={monzoLink}
                  onChange={(e) => setMonzoLink(e.target.value)}
                  placeholder="unipaylink_…"
                  autoComplete="off"
                  spellCheck={false}
                />
                <p className="text-xs font-sans text-text-muted">
                  The id Monzo gives this payment link. Once Monzo is connected, payments
                  carrying it are recorded here automatically. Leave it blank to record
                  payments by hand.
                </p>
              </div>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Fixture window</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs font-sans text-text-muted">
              When this league’s slate runs. The default is the Saturday 3pm kick-offs; widen it
              to any range, such as Friday evening through Monday night.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="startDay">Opens — day</Label>
                <select
                  id="startDay"
                  value={window.start_weekday}
                  onChange={(e) => updateWindow({ start_weekday: Number(e.target.value) })}
                  className={SELECT_CLASS}
                >
                  {WEEKDAYS.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="startTime">Opens — time</Label>
                <Input
                  id="startTime"
                  type="time"
                  value={minutesToHHMM(window.start_minute)}
                  onChange={(e) =>
                    updateWindow({ start_minute: hhmmToMinutes(e.target.value, window.start_minute) })
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="endDay">Closes — day</Label>
                <select
                  id="endDay"
                  value={window.end_weekday}
                  onChange={(e) => updateWindow({ end_weekday: Number(e.target.value) })}
                  className={SELECT_CLASS}
                >
                  {WEEKDAYS.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="endTime">Closes — time</Label>
                <Input
                  id="endTime"
                  type="time"
                  value={minutesToHHMM(window.end_minute)}
                  onChange={(e) =>
                    updateWindow({ end_minute: hhmmToMinutes(e.target.value, window.end_minute) })
                  }
                />
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="lockOffset">Picks lock (minutes before it opens)</Label>
              <Input
                id="lockOffset"
                type="number"
                min={0}
                value={window.lock_offset_minutes}
                onChange={(e) =>
                  updateWindow({ lock_offset_minutes: Math.max(0, Number(e.target.value) || 0) })
                }
              />
            </div>

            <div className="space-y-3 rounded-md border border-border bg-surface p-3">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-sans text-text-primary">Announce when picks open</p>
                  <p className="text-xs font-sans text-text-muted">
                    Off: a round is claimable the moment its fixtures are published, which
                    lands at no fixed time. On: picks open at the hour you set, every week.
                  </p>
                </div>
                <Toggle
                  checked={window.pick_open_offset_minutes !== null}
                  onCheckedChange={(on) =>
                    updateWindow({
                      pick_open_offset_minutes: on ? DEFAULT_PICK_OPEN_OFFSET_MINUTES : null,
                    })
                  }
                  label="Announce when picks open"
                />
              </div>

              {window.pick_open_offset_minutes !== null && (
                <div className="space-y-1">
                  <Label htmlFor="pickOpenOffset">Picks open (minutes before it opens)</Label>
                  <Input
                    id="pickOpenOffset"
                    type="number"
                    min={0}
                    value={window.pick_open_offset_minutes}
                    onChange={(e) =>
                      updateWindow({
                        pick_open_offset_minutes: Math.max(0, Number(e.target.value) || 0),
                      })
                    }
                  />
                  <p className="text-xs font-sans text-text-muted">
                    {describeLeadTime(window.pick_open_offset_minutes)} before{' '}
                    {WEEKDAYS[window.start_weekday]?.label ?? 'the window'}{' '}
                    {minutesToHHMM(window.start_minute)}. Must be longer than the lock.
                  </p>
                </div>
              )}

              <PickOpenSchedule
                gameweeks={gameweeks ?? []}
                timezone={timezone}
                announced={window.pick_open_offset_minutes !== null}
              />
            </div>

            <Button
              type="button"
              variant="outline"
              className="w-full"
              onClick={() => setWindow(SATURDAY_3PM_WINDOW)}
            >
              Reset to Saturday 3pm
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Markets offered</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <p className="text-xs font-sans text-text-muted">
              Which markets members can pick from. At least one is required.
            </p>
            {ALL_MARKETS.map((m) => (
              <label
                key={m.value}
                className="flex items-center gap-3 rounded-md border border-border bg-surface px-3 py-2 text-sm font-sans text-text-primary"
              >
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-primary"
                  checked={markets.has(m.value)}
                  onChange={() => toggleMarket(m.value)}
                />
                <span>{m.label}</span>
              </label>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Competitions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-sans text-text-primary">All UK leagues</p>
                <p className="text-xs font-sans text-text-muted">
                  Every British competition the odds source carries.
                </p>
              </div>
              <Toggle checked={allUk} onCheckedChange={setAllUkTouched} label="All UK leagues" />
            </div>

            {!allUk && (
              <div className="space-y-2">
                {competitionOptions.length === 0 ? (
                  <p className="text-xs font-sans text-text-muted">
                    Competitions appear here once the first slate has been fetched. Until then,
                    keep “All UK leagues” on.
                  </p>
                ) : (
                  competitionOptions.map((c) => (
                    <label
                      key={c.slug}
                      className="flex items-center gap-3 rounded-md border border-border bg-surface px-3 py-2 text-sm font-sans text-text-primary"
                    >
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-primary"
                        checked={selectedSlugs.has(c.slug)}
                        onChange={() => toggleCompetition(c.slug)}
                      />
                      <span>{c.name}</span>
                    </label>
                  ))
                )}
              </div>
            )}
          </CardContent>
        </Card>

        <Button type="submit" disabled={isSaving} className="w-full">
          {isSaving ? 'Saving…' : 'Save changes'}
        </Button>
      </form>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Rounds</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs font-sans text-text-muted">
            Rounds are built automatically each morning. Refresh them here to pick up a change to
            the window or competitions straight away. Times already announced to members — when
            picks open and when they lock — never move, and rounds that have locked are left
            alone.
          </p>
          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={isRefreshingRounds}
            onClick={handleRefreshRounds}
          >
            {isRefreshingRounds ? 'Refreshing…' : 'Refresh rounds'}
          </Button>
        </CardContent>
      </Card>

      <Card className="border-error/30">
        <CardHeader>
          <CardTitle className="text-base text-error">Danger zone</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-sm text-text-secondary font-sans">
            To delete this league, type its name exactly: <strong>{league?.name}</strong>
          </p>
          <Input
            value={deleteConfirm}
            onChange={(e) => setDeleteConfirm(e.target.value)}
            placeholder="Type league name to confirm"
          />
          <Button
            variant="outline"
            className="w-full border-error/40 text-error hover:text-text-primary hover:bg-error/[0.08] dark:hover:bg-error/15"
            disabled={isDeleting}
            onClick={handleDelete}
          >
            {isDeleting ? 'Deleting…' : 'Delete league'}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
