import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AuthProvider } from '@/contexts/AuthContext';
import { LeagueProvider } from '@/contexts/LeagueContext';
import { LeagueSettingsPage } from '@/pages/LeagueSettingsPage';

// sonner needs a <Toaster/> to render; the page only calls toast.*, so stub it out.
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const FAKE_JWT = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJwMSIsImV4cCI6OTk5OTk5OTk5OX0.fake';
const STORED_PLAYER = JSON.stringify({ id: 'p1', displayName: 'Alice', role: 'player', timezone: 'UTC' });

function stubAuth() {
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => {
      if (k === 'coupon_player') return STORED_PLAYER;
      if (k === 'coupon_access') return FAKE_JWT;
      return null;
    },
    setItem: vi.fn(),
    removeItem: vi.fn(),
    clear: vi.fn(),
  });
}

const SATURDAY_3PM = {
  start_weekday: 5,
  start_minute: 900,
  end_weekday: 5,
  end_minute: 900,
  lock_offset_minutes: 30,
  pick_open_offset_minutes: null,
};

function leagueDetail(
  overrides: Record<string, unknown> = {},
  window: Record<string, unknown> = {},
) {
  return {
    id: 'l1',
    slug: 'the-coupon',
    name: 'The Coupon',
    description: null,
    privacy: 'public_open',
    max_members: 15,
    pick_scope: 'selection',
    slate_window: { ...SATURDAY_3PM, ...window },
    competitions: null,
    offered_markets: ['MATCH_ODDS', 'BOTH_TEAMS_TO_SCORE'],
    member_count: 1,
    created_by: 'p1',
    created_at: '2026-01-01T00:00:00Z',
    join_code: null,
    members: [],
    ...overrides,
  };
}

function json(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

const REFRESH_OK = { rounds: [], fetched_dates: [], deferred_dates: [], skipped_dates: [] };

/** Route all the settings-page endpoints; capture the PATCH and ad-hoc POST bodies. */
function stubApi(
  catalogue?: Record<string, unknown>,
  window: Record<string, unknown> = {},
  gameweeks: unknown[] = [],
  refresh: { body: unknown; status?: number } = { body: REFRESH_OK },
  leagueOverrides: Record<string, unknown> = {},
  joinRequests: unknown[] = [],
) {
  const captured: {
    patch: Record<string, unknown> | null;
    post: Record<string, unknown> | null;
    refreshed: number;
    joinRequestsFetched: number;
  } = { patch: null, post: null, refreshed: 0, joinRequestsFetched: 0 };
  vi.stubGlobal('fetch', (url: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET';
    // Before the `/gameweeks` matchers: the refresh route is a suffix of neither.
    if (url.endsWith('/gameweeks/refresh') && method === 'POST') {
      captured.refreshed += 1;
      return json(refresh.body, refresh.status ?? 200);
    }
    // Before the `/leagues/{slug}` matcher below, which this URL also satisfies.
    // `LeagueProvider` wraps the page since Batch 34 and needs a list, not a detail.
    if (url.includes('/leagues/mine')) {
      return json([{ slug: 'the-coupon', name: 'The Coupon' }]);
    }
    if (url.includes('/competitions')) {
      return json(
        catalogue ?? {
          all_uk: true,
          available: [
            { slug: 'epl', name: 'English Premier League' },
            { slug: 'sl2', name: 'Scottish League Two' },
          ],
          selected: [],
        },
      );
    }
    if (url.endsWith('/gameweeks') && method === 'GET') {
      return json(gameweeks);
    }
    if (url.endsWith('/gameweeks') && method === 'POST') {
      captured.post = JSON.parse(init.body as string) as Record<string, unknown>;
      return json(
        { gameweek_id: 'g1', starts_on: '2027-12-26', status: 'open', locks_at_utc: '2027-12-26T14:30:00', picks_open_at_utc: null, fixture_count: 3, created: true },
        201,
      );
    }
    if (url.endsWith('/join-requests') && method === 'GET') {
      captured.joinRequestsFetched += 1;
      return json(joinRequests);
    }
    if (method === 'PATCH') {
      captured.patch = JSON.parse(init.body as string) as Record<string, unknown>;
      return json(leagueDetail(leagueOverrides, window));
    }
    if (/\/api\/v1\/leagues\/[^/]+$/.test(url)) {
      return json(leagueDetail(leagueOverrides, window));
    }
    return json({});
  });
  return captured;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={['/leagues/the-coupon/admin/settings']}>
      <QueryClientProvider client={qc}>
        {/* The page reads the admin's timezone to render a round's real opening
            instant (Batch 40); in the app it is always inside AuthProvider. */}
        <AuthProvider>
          <LeagueProvider>
            <Routes>
              <Route path="/leagues/:slug/admin/settings" element={<LeagueSettingsPage />} />
            </Routes>
          </LeagueProvider>
        </AuthProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  stubAuth();
});

describe('LeagueSettingsPage — admin configuration (Batch 15)', () => {
  it('saves the offered-market set, dropping an unticked market', async () => {
    const api = stubApi();
    renderPage();
    // Both markets load ticked.
    const btts = await screen.findByLabelText(/both teams to score/i);
    expect((btts as HTMLInputElement).checked).toBe(true);

    fireEvent.click(btts); // untick BTTS
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.offered_markets).toEqual(['MATCH_ODDS']);
    // All-UK by default → competitions saved as null.
    expect(api.patch?.competitions).toBeNull();
    // The window is round-tripped.
    expect(api.patch?.slate_start_weekday).toBe(5);
    expect(api.patch?.lock_offset_minutes).toBe(30);
  });

  it('saves an explicit competition selection when All UK is switched off', async () => {
    const api = stubApi();
    renderPage();
    const allUk = await screen.findByRole('switch', { name: /all uk leagues/i });
    fireEvent.click(allUk); // turn the group off → the checklist appears

    const epl = await screen.findByLabelText(/english premier league/i);
    fireEvent.click(epl); // select the EPL
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.competitions).toEqual([{ slug: 'epl', name: 'English Premier League' }]);
  });

  it('widens the window and saves the new range', async () => {
    const api = stubApi();
    renderPage();
    const openDay = await screen.findByLabelText(/opens — day/i);
    fireEvent.change(openDay, { target: { value: '4' } }); // Friday
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.slate_start_weekday).toBe(4);
  });

  it('keeps a stored selection the provider no longer lists ticked and saveable', async () => {
    // Batch 21: `available` is the provider's catalogue, so a competition it has dropped
    // survives only by being unioned back in from `selected`.
    const api = stubApi({
      all_uk: false,
      available: [{ slug: 'epl', name: 'English Premier League' }],
      selected: [{ slug: 'retired', name: 'Retired Cup' }],
    });
    renderPage();

    const retired = await screen.findByLabelText(/retired cup/i);
    expect((retired as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.competitions).toEqual([{ slug: 'retired', name: 'Retired Cup' }]);
  });

  it('offers no way to add a one-off round (Batch 112)', async () => {
    // The card and its endpoint are gone: a league's rounds are its cadence and nothing
    // else, because an off-cadence round is one `retire_stranded_rounds` cannot tell from
    // one a window edit left behind without storing where it came from. An extra week
    // becomes a deployment-level fact in Batch 113 instead. Asserted rather than deleted,
    // so the card cannot quietly return without this failing.
    stubApi();
    renderPage();
    await screen.findByRole('button', { name: /save changes/i });

    expect(screen.queryByLabelText(/round date/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /create round/i })).toBeNull();
    expect(screen.queryByText(/one-off round/i)).toBeNull();
  });
});

describe('LeagueSettingsPage — privacy consequences (Batch 103)', () => {
  const pendingRequests = [
    {
      id: 'r1',
      player_id: 'p2',
      display_name: 'Bob',
      requested_at: '2026-08-30T10:00:00Z',
      status: 'pending',
      note: null,
    },
    {
      id: 'r2',
      player_id: 'p3',
      display_name: 'Carol',
      requested_at: '2026-08-30T11:00:00Z',
      status: 'pending',
      note: null,
    },
  ];

  it('states the real consequence of every privacy option', async () => {
    stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    renderPage();
    await screen.findByDisplayValue('The Coupon');

    const privacy = screen.getByLabelText(/privacy/i) as HTMLSelectElement;
    expect(privacy.getAttribute('aria-describedby')).toBe('settings-privacy-help');
    const help = () => document.getElementById('settings-privacy-help')!.textContent!;

    expect(help()).toMatch(/hidden from discover/i);
    expect(help()).toMatch(/join code/i);

    fireEvent.change(privacy, { target: { value: 'public_request' } });
    expect(help()).toMatch(/approve or decline/i);

    fireEvent.change(privacy, { target: { value: 'public_open' } });
    expect(help()).toMatch(/anyone with an account/i);
    expect(help()).toMatch(/without asking you/i);
  });

  it('names how many requests will be auto-approved before saving an open transition', async () => {
    const api = stubApi(
      undefined,
      {},
      [],
      undefined,
      { privacy: 'public_request' },
      pendingRequests,
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderPage();
    await screen.findByDisplayValue('The Coupon');
    await waitFor(() => expect(api.joinRequestsFetched).toBe(1));

    fireEvent.change(screen.getByLabelText(/privacy/i), { target: { value: 'public_open' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    expect(confirm).toHaveBeenCalledTimes(1);
    expect(String(confirm.mock.calls[0][0])).toMatch(/automatically approve 2 pending join requests/i);
    expect(api.patch).toBeNull();
  });

  it('names how many requests will be cancelled before saving a private transition', async () => {
    const api = stubApi(
      undefined,
      {},
      [],
      undefined,
      { privacy: 'public_request' },
      pendingRequests.slice(0, 1),
    );
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderPage();
    await screen.findByDisplayValue('The Coupon');
    await waitFor(() => expect(api.joinRequestsFetched).toBe(1));

    fireEvent.change(screen.getByLabelText(/privacy/i), { target: { value: 'private' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    expect(confirm).toHaveBeenCalledTimes(1);
    expect(String(confirm.mock.calls[0][0])).toMatch(/cancel 1 pending join request/i);
    expect(api.patch).toBeNull();
  });

  it('cannot submit the open fallback before a non-open league has populated the form', async () => {
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderPage();

    expect(screen.queryByRole('button', { name: /save changes/i })).toBeNull();
    await screen.findByDisplayValue('The Coupon');
    expect((screen.getByLabelText(/privacy/i) as HTMLSelectElement).value).toBe('private');

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));
    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.privacy).toBe('private');
    expect(confirm).not.toHaveBeenCalled();
  });
});

describe('LeagueSettingsPage — when picks open (Batch 27)', () => {
  /**
   * Wait for the form to be *populated* from the league query, not merely rendered.
   *
   * The page renders its skeleton until `league` arrives, so the pick-open switch
   * appearing only proves that query resolved — the effect copying `league.name` into
   * the name field runs after that commit. Clicking Save in between submits a form
   * whose `required` name input is still empty, and jsdom then refuses to dispatch
   * `submit` at all: no handler, no toast, no PATCH, and a `waitFor` that can only
   * time out. Raising the timeout does not help, because nothing is in flight.
   *
   * The league name landing in the input is the moment the whole effect has run.
   */
  const formReady = () => screen.findByDisplayValue('The Coupon');

  it('sends null while the league announces no opening, and hides the field', async () => {
    const api = stubApi();
    renderPage();
    await screen.findByRole('switch', { name: /announce when picks open/i });
    expect(screen.queryByLabelText(/picks open \(minutes/i)).toBeNull();
    await formReady();

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));
    await waitFor(() => expect(api.patch).not.toBeNull());
    // Explicitly null, not omitted: the API reads this field from the keys sent, so
    // omitting it would mean "unchanged" and the setting could never be turned off.
    expect(api.patch).toHaveProperty('pick_open_offset_minutes', null);
  });

  it('switching it on seeds a week and saves the offset', async () => {
    const api = stubApi();
    renderPage();
    const toggle = await screen.findByRole('switch', { name: /announce when picks open/i });
    fireEvent.click(toggle);

    const field = (await screen.findByLabelText(/picks open \(minutes/i)) as HTMLInputElement;
    expect(field.value).toBe(String(7 * 24 * 60));

    fireEvent.change(field, { target: { value: '2880' } }); // two days
    await formReady();
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.pick_open_offset_minutes).toBe(2880);
  });

  it('refuses a claim period that would close before it opened', async () => {
    // Both offsets count back from the same anchor, so a pick-open offset smaller than
    // the lock offset means picks open *after* they lock — a round nobody could play.
    const api = stubApi(undefined, { lock_offset_minutes: 120 });
    // `vi.mock` builds the sonner spies once per file and `restoreAllMocks` does not
    // clear call history, so without this the assertion below could be satisfied by an
    // error toast raised in an earlier test.
    vi.mocked(toast.error).mockClear();
    renderPage();
    const toggle = await screen.findByRole('switch', { name: /announce when picks open/i });
    fireEvent.click(toggle);

    const field = await screen.findByLabelText(/picks open \(minutes/i);
    fireEvent.change(field, { target: { value: '60' } });
    await formReady();
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    // The toast has to come from *this* click, so the guard is what is being proven —
    // not a form that silently refused to submit for an unrelated reason.
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(api.patch).toBeNull();
  });

  it('loads a stored offset with the switch already on', async () => {
    stubApi(undefined, { pick_open_offset_minutes: 4320 }); // three days
    renderPage();
    // The switch mounts default-off and turns on when the league detail lands, and two
    // of the assertions below do not retry — so waiting for the element is not enough.
    // `leagueDetail` carries the name and the offset in one response, so this is a
    // barrier for the very data under test rather than a proxy for it.
    await formReady();

    const toggle = await screen.findByRole('switch', { name: /announce when picks open/i });
    expect(toggle).toHaveAttribute('aria-checked', 'true');
    const field = (await screen.findByLabelText(/picks open \(minutes/i)) as HTMLInputElement;
    expect(field.value).toBe('4320');
    expect(screen.getByText(/3 days before Saturday 15:00/i)).toBeTruthy();
  });
});

// ── Batch 40's schedule block, corrected in Batch 73 ──────────────────────────
//
// Batch 40 wrote this against a forward-only rule: the settings PATCH never restamped an
// existing round. **Batch 65 changed that** — `rederive_claim_periods` now moves both ends
// of the claim period on every round that has not locked — so the copy this block asserts
// is the copy an admin reads while making that change, and it said the opposite.
//
// What survived is the half that was load-bearing: a round that has already locked keeps
// its deadline, because members were told it and claimed against it. And a round with
// `picks_open_at_utc = null` has no gate at all rather than an older offset, which is the
// case that reads as "my setting was ignored".
//
// The clock is pinned below. These fixtures carry absolute dates, and Batch 73 made the
// list depend on `locks_at_utc` rather than on `status` alone — so against the real clock
// they would pass today and start failing on 2026-08-29, which is precisely the failure
// `fix/round-population-clock-bomb` had just been landed to remove from the backend.
const NOW = '2026-08-20T12:00:00Z'; // gw-29 and gw-22 ahead of their deadlines, gw-15 past

const ROUNDS = [
  // Newest first, exactly as `GET /leagues/{slug}/gameweeks` returns them.
  {
    gameweek_id: 'gw-29',
    starts_on: '2026-08-29',
    status: 'scheduled',
    locks_at_utc: '2026-08-29T13:30:00Z',
    picks_open_at_utc: '2026-08-29T02:00:00Z',
    number: 4,
    fixture_count: 10,
    pick_count: 0,
  },
  {
    gameweek_id: 'gw-22',
    starts_on: '2026-08-22',
    status: 'open',
    locks_at_utc: '2026-08-22T13:30:00Z',
    picks_open_at_utc: null, // discovered before the setting existed — no gate at all
    number: 3,
    fixture_count: 10,
    pick_count: 0,
  },
  {
    gameweek_id: 'gw-15',
    starts_on: '2026-08-15',
    status: 'locked',
    locks_at_utc: '2026-08-15T13:30:00Z',
    picks_open_at_utc: null,
    number: 2,
    fixture_count: 10,
    pick_count: 1,
  },
];

describe('LeagueSettingsPage — when picks actually open', () => {
  // The same barrier the sibling block uses: `leagueDetail` carries the name and the
  // offset in one response, so waiting for the name waits for the data under test.
  const formReady = () => screen.findByDisplayValue('The Coupon');

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(NOW));
  });
  afterEach(() => vi.useRealTimers());

  it('names a scheduled round that has no opening gate at all', async () => {
    // The production case on 2026-08-20, and the one that reads as "my setting was
    // ignored". It is not on an older offset; it has no gate.
    stubApi(undefined, { pick_open_offset_minutes: 720 }, ROUNDS);
    renderPage();
    await formReady();

    const row = await screen.findByTestId('pick-open-round-gw-22');
    expect(row.textContent).toMatch(/open now/i);
    expect(row.textContent).toMatch(/no opening time was set/i);
  });

  it('shows the real opening instant for a round that has one', async () => {
    // 02:00 UTC on the member's clock. The suite runs in America/New_York, so reading
    // this as local time would render 21:00 the previous evening (Batch 43).
    stubApi(undefined, { pick_open_offset_minutes: 720 }, ROUNDS);
    renderPage();
    await formReady();

    const row = await screen.findByTestId('pick-open-round-gw-29');
    expect(row.textContent).toMatch(/Picks open Sat 29 Aug, 02:00/);
  });

  it('lists only rounds an opening time can still apply to', async () => {
    stubApi(undefined, { pick_open_offset_minutes: 720 }, ROUNDS);
    renderPage();
    await formReady();

    await screen.findByTestId('pick-open-schedule');
    // A locked round's opening is history, and `rederive_claim_periods` bounds itself on
    // `locks_at_utc > now`, so listing one would promise a restamp that will not happen.
    expect(screen.queryByTestId('pick-open-round-gw-15')).toBeNull();
  });

  it('drops a round still labelled open whose deadline has already passed', async () => {
    // Batch 73, and the same defect as the round badge: `status` is only what the hourly
    // lock job has caught up with. Filtering on it alone listed this round as something
    // the setting still moves, an hour after the API had stopped moving it.
    const stale = [
      {
        ...ROUNDS[0],
        gameweek_id: 'gw-stale',
        status: 'open',
        // Opened, then locked — an hour before NOW, with the hourly job not yet run. Both
        // instants are in the past on purpose: `pick_refusal` tests the opening gate first,
        // so a round that has not opened answers PICKS_NOT_OPEN and is still restampable.
        picks_open_at_utc: '2026-08-20T08:00:00Z',
        locks_at_utc: '2026-08-20T11:00:00Z',
      },
    ];
    stubApi(undefined, { pick_open_offset_minutes: 720 }, stale);
    renderPage();
    await formReady();

    expect(screen.queryByTestId('pick-open-round-gw-stale')).toBeNull();
  });

  it('says the change reaches the rounds it is listing, and stops at a locked one', async () => {
    // Batch 73. This copy told the admin the opposite of what the API does: since Batch 65
    // the PATCH restamps every unlocked round, so "these keep the opening they were created
    // with" was false about the very rounds printed directly above it.
    stubApi(undefined, { pick_open_offset_minutes: 720 }, ROUNDS);
    renderPage();
    await formReady();

    const block = await screen.findByTestId('pick-open-schedule');
    expect(block.textContent).toMatch(/moves the opening on every round listed here/i);
    expect(block.textContent).toMatch(/applies to rounds discovered from now on/i);
    expect(block.textContent).toMatch(/already locked keeps its deadline/i);
    expect(block.textContent).not.toMatch(/keep the opening they were created with/i);
  });

  it('renders nothing when no round is still ahead', async () => {
    stubApi(undefined, { pick_open_offset_minutes: 720 }, [ROUNDS[2]]);
    renderPage();
    await formReady();

    expect(screen.queryByTestId('pick-open-schedule')).toBeNull();
  });

  it('survives an API that answers the gameweek list with an unexpected shape', async () => {
    // The web app deploys ahead of the API; a settings page that throws is worse than
    // one that shows nothing.
    stubApi(undefined, { pick_open_offset_minutes: 720 }, {} as unknown as unknown[]);
    renderPage();
    await formReady();

    expect(screen.queryByTestId('pick-open-schedule')).toBeNull();
  });
});


describe('LeagueSettingsPage — refresh rounds (Batch 47)', () => {
  it('reports what the rebuild produced, in the admin\u2019s terms', async () => {
    const api = stubApi(undefined, {}, [], {
      body: {
        rounds: [
          { gameweek_id: 'g1', starts_on: '2026-08-22', status: 'open', number: 7, fixture_count: 9, created: true },
          { gameweek_id: 'g2', starts_on: '2026-08-29', status: 'scheduled', number: 8, fixture_count: 8, created: false },
        ],
        fetched_dates: [],
        deferred_dates: [],
        skipped_dates: [],
      },
    });
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /refresh rounds/i }));

    await waitFor(() => expect(api.refreshed).toBe(1));
    expect(toast.success).toHaveBeenCalledWith('1 round created · 1 refreshed');
  });

  it('says so plainly when there was nothing to change', async () => {
    stubApi();
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /refresh rounds/i }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Rounds are already up to date'));
  });

  it('does not claim "up to date" when it went upstream and found no card', async () => {
    // The out-of-season answer, seen live against tests/e2e_server: both cadence dates
    // were fetched and the provider had nothing for either. That is not "nothing to do".
    stubApi(undefined, {}, [], {
      body: {
        rounds: [],
        fetched_dates: ['2026-08-22', '2026-08-29'],
        deferred_dates: [],
        skipped_dates: [],
      },
    });
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /refresh rounds/i }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('No fixtures published for those dates yet.'),
    );
  });

  it('explains an exhausted provider budget rather than showing its error code', async () => {
    // The one refusal an admin can actually hit: this league's window has nothing pooled,
    // so every date needs a provider sweep and today's allowance is spent.
    stubApi(undefined, {}, [], { body: { detail: 'PROVIDER_BUDGET_EXHAUSTED' }, status: 429 });
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /refresh rounds/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    const message = vi.mocked(toast.error).mock.calls[0][0] as string;
    expect(message).toMatch(/allowance/i);
    expect(message).not.toMatch(/PROVIDER_BUDGET_EXHAUSTED/);
  });
});

describe('LeagueSettingsPage — the entry fee (Batch 206)', () => {
  beforeEach(() => {
    vi.mocked(toast.error).mockClear();
  });

  /** The same stub, signed in as a site admin — the only role the fee fields are for. */
  function stubSiteAdmin() {
    const admin = JSON.stringify({ id: 'p1', displayName: 'Alice', role: 'admin', timezone: 'UTC' });
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => {
        if (k === 'coupon_player') return admin;
        if (k === 'coupon_access') return FAKE_JWT;
        return null;
      },
      setItem: vi.fn(),
      removeItem: vi.fn(),
      clear: vi.fn(),
    });
  }

  it('shows a league admin no fee fields, and sends none', async () => {
    // A league admin who sent either field would have the whole save refused.
    const api = stubApi();
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(screen.queryByTestId('entry-fee-card')).toBeNull();
    expect(screen.queryByLabelText(/fee per round/i)).toBeNull();
    expect(api.patch).not.toHaveProperty('entry_fee_pence');
    expect(api.patch).not.toHaveProperty('payment_link_url');
  });

  it('shows a site admin the stored fee and link, and saves them in pence', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, {
      privacy: 'private',
      entry_fee_pence: 100,
      payment_link_url: 'https://monzo.me/organiser/pot',
    });
    renderPage();

    const fee = (await screen.findByLabelText(/fee per round/i)) as HTMLInputElement;
    expect(fee.value).toBe('1');
    const link = screen.getByLabelText(/payment link/i) as HTMLInputElement;
    expect(link.value).toBe('https://monzo.me/organiser/pot');

    fireEvent.change(fee, { target: { value: '1.50' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.entry_fee_pence).toBe(150);
    expect(api.patch?.payment_link_url).toBe('https://monzo.me/organiser/pot');
  });

  it('sends explicit nulls when a site admin clears both fields', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    renderPage();

    await screen.findByLabelText(/fee per round/i);
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.entry_fee_pence).toBeNull();
    expect(api.patch?.payment_link_url).toBeNull();
  });

  it('refuses a fee on a league that is not private, before any request', async () => {
    stubSiteAdmin();
    const api = stubApi();
    renderPage();

    fireEvent.change(await screen.findByLabelText(/fee per round/i), { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(vi.mocked(toast.error).mock.calls[0][0]).toMatch(/must be private/i);
    expect(api.patch).toBeNull();
  });

  it('refuses a payment link that is not an https address', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    renderPage();

    fireEvent.change(await screen.findByLabelText(/payment link/i), {
      target: { value: 'http://monzo.me/organiser' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(vi.mocked(toast.error).mock.calls[0][0]).toMatch(/https:\/\//);
    expect(api.patch).toBeNull();
  });
});

describe('LeagueSettingsPage — the Monzo link id (Batch 210)', () => {
  beforeEach(() => {
    vi.mocked(toast.error).mockClear();
  });

  const LINK = 'unipaylink_0000Abc123';

  function stubSiteAdmin() {
    const admin = JSON.stringify({ id: 'p1', displayName: 'Alice', role: 'admin', timezone: 'UTC' });
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => {
        if (k === 'coupon_player') return admin;
        if (k === 'coupon_access') return FAKE_JWT;
        return null;
      },
      setItem: vi.fn(),
      removeItem: vi.fn(),
      clear: vi.fn(),
    });
  }

  it('shows a site admin the stored id and sends a changed one', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private', monzo_link_id: LINK });
    renderPage();

    const field = (await screen.findByLabelText(/monzo link id/i)) as HTMLInputElement;
    expect(field.value).toBe(LINK);
    fireEvent.change(field, { target: { value: ' unipaylink_0000New456 ' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.monzo_link_id).toBe('unipaylink_0000New456');
  });

  it('sends no id when it is unchanged, or when an older API sent none', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private', monzo_link_id: LINK });
    renderPage();
    await screen.findByLabelText(/monzo link id/i);
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));
    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch).not.toHaveProperty('monzo_link_id');
  });

  it('sends an explicit null when a site admin clears the id', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private', monzo_link_id: LINK });
    renderPage();

    fireEvent.change(await screen.findByLabelText(/monzo link id/i), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(api.patch).not.toBeNull());
    expect(api.patch?.monzo_link_id).toBeNull();
  });

  it('refuses an id that is not a Monzo link id, before any request', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    renderPage();

    fireEvent.change(await screen.findByLabelText(/monzo link id/i), {
      target: { value: 'https://monzo.me/organiser/pot' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(vi.mocked(toast.error).mock.calls[0][0]).toMatch(/unipaylink_/);
    expect(api.patch).toBeNull();
  });

  it('says plainly when another league already uses the id', async () => {
    stubSiteAdmin();
    const api = stubApi(undefined, {}, [], undefined, { privacy: 'private' });
    const routed = globalThis.fetch;
    vi.stubGlobal('fetch', (url: string, init: RequestInit = {}) => {
      if (init.method === 'PATCH') {
        api.patch = JSON.parse(init.body as string) as Record<string, unknown>;
        return json({ detail: 'MONZO_LINK_IN_USE' }, 409);
      }
      return routed(url, init);
    });
    renderPage();

    fireEvent.change(await screen.findByLabelText(/monzo link id/i), { target: { value: LINK } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(api.patch?.monzo_link_id).toBe(LINK);
    expect(vi.mocked(toast.error).mock.calls[0][0]).toBe(
      'Another league already uses that Monzo link id.',
    );
  });
});

describe('LeagueSettingsPage — deleting the league (Batch 301)', () => {
  const HOLDS_MONEY =
    "This league has a weekly fee or payments on record, so it can't be deleted.";

  /** What the API answers a delete with, and the body it was sent. */
  function stubDelete(status: number, body: unknown): { sent: string[] } {
    stubApi();
    const rest = globalThis.fetch;
    const sent: string[] = [];
    vi.stubGlobal('fetch', (url: string, init: RequestInit = {}) => {
      if (init.method !== 'DELETE') return rest(url, init);
      sent.push(String(init.body));
      return json(body, status);
    });
    return { sent };
  }

  async function typeTheNameAndDelete() {
    renderPage();
    fireEvent.change(await screen.findByPlaceholderText('Type league name to confirm'), {
      target: { value: 'The Coupon' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Delete league' }));
  }

  it('sends the typed name, which the API checks as well', async () => {
    const api = stubDelete(204, null);
    await typeTheNameAndDelete();
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('League deleted'));
    expect(api.sent.map((body) => JSON.parse(body))).toEqual([{ confirm_name: 'The Coupon' }]);
  });

  it('says why a league that holds money stays', async () => {
    stubDelete(409, { detail: HOLDS_MONEY });
    await typeTheNameAndDelete();
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(HOLDS_MONEY));
    expect(screen.getByRole('button', { name: 'Delete league' })).toBeEnabled();
  });
});
