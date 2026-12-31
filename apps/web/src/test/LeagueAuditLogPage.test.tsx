import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider } from '@/contexts/AuthContext';
import { LeagueProvider } from '@/contexts/LeagueContext';
import {
  LeagueAuditLogPage,
  actionLabel,
  describeChanges,
} from '@/pages/LeagueAuditLogPage';
import type { LeagueAuditEntry } from '@/lib/types';

const FAKE_JWT = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJwMSIsImV4cCI6OTk5OTk5OTk5OX0.fake';
const STORED_PLAYER = JSON.stringify({
  id: 'p1',
  displayName: 'Alice',
  role: 'player',
  timezone: 'UTC',
});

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

function entry(overrides: Record<string, unknown> = {}) {
  return {
    id: `e-${Math.random().toString(16).slice(2)}`,
    actor_name: 'Alice',
    action_type: 'member_removed',
    target_table: 'league_memberships',
    target_id: 'l1',
    changes: { player_id: 'p9' },
    timestamp: '2026-08-28T14:30:00',
    ...overrides,
  };
}

/** Stub the audit-log fetch, capturing every URL the page asks for. */
function stubApi(pages: Record<number, unknown>): { urls: string[] } {
  const urls: string[] = [];
  vi.stubGlobal('fetch', (url: string) => {
    urls.push(url);
    if (url.includes('/audit-log')) {
      const page = Number(new URL(url, 'http://test').searchParams.get('page') ?? '1');
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve(pages[page]),
      });
    }
    // LeagueProvider wraps the page in the app and reads the member's leagues; without
    // this it dereferences an empty list and the render throws before the page mounts.
    if (url.includes('/api/v1/leagues/mine')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve([{ slug: 'the-coupon', name: 'The Coupon' }]),
      });
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([]) });
  });
  return { urls };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={['/leagues/the-coupon/admin/audit-log']}>
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <LeagueProvider>
            <Routes>
              <Route path="/leagues/:slug/admin/audit-log" element={<LeagueAuditLogPage />} />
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

describe('LeagueAuditLogPage — the league its own trail (Batch 94)', () => {
  it('asks only for this league, and renders what came back', async () => {
    const api = stubApi({
      1: { entries: [entry()], total: 1, page: 1, page_size: 25 },
    });
    renderPage();

    expect(await screen.findByText('Member removed')).toBeTruthy();
    expect(screen.getByText('Alice')).toBeTruthy();
    // The route is league-scoped: nothing here may ask for a global feed.
    expect(api.urls.some((u) => u.includes('/api/v1/leagues/the-coupon/audit-log'))).toBe(true);
    expect(api.urls.some((u) => u.includes('/admin/dashboard'))).toBe(false);
  });

  it('shows the changes payload, which is the "who did what to whom"', async () => {
    stubApi({
      1: {
        entries: [entry({ changes: { player_id: 'p9' } })],
        total: 1,
        page: 1,
        page_size: 25,
      },
    });
    renderPage();

    expect(await screen.findByText(/player id: p9/i)).toBeTruthy();
  });

  it('pages rather than stopping at the first 25', async () => {
    const api = stubApi({
      1: {
        entries: [entry({ action_type: 'league_created' })],
        total: 30,
        page: 1,
        page_size: 25,
      },
      2: {
        entries: [entry({ action_type: 'member_promoted' })],
        total: 30,
        page: 2,
        page_size: 25,
      },
    });
    renderPage();

    expect(await screen.findByText('League created')).toBeTruthy();
    expect(screen.getByText(/showing 1–25 of 30/i)).toBeTruthy();
    expect((screen.getByRole('button', { name: /previous/i }) as HTMLButtonElement).disabled).toBe(
      true,
    );

    fireEvent.click(screen.getByRole('button', { name: /next/i }));

    expect(await screen.findByText('Promoted to admin')).toBeTruthy();
    await waitFor(() => expect(api.urls.some((u) => u.includes('page=2'))).toBe(true));
    expect(screen.getByText(/showing 26–30 of 30/i)).toBeTruthy();
    expect((screen.getByRole('button', { name: /next/i }) as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it('says so when a league has no history yet', async () => {
    stubApi({ 1: { entries: [], total: 0, page: 1, page_size: 25 } });
    renderPage();

    expect(await screen.findByText(/nothing has been recorded/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /next/i })).toBeNull();
  });
});

describe('LeagueAuditLogPage — rendering helpers', () => {
  it('names every action a league admin can cause', () => {
    expect(actionLabel('member_promoted')).toBe('Promoted to admin');
    expect(actionLabel('league_privacy_changed')).toBe('Privacy changed');
    expect(actionLabel('join_request_rejected')).toBe('Join request rejected');
  });

  it('humanises an action it has never seen rather than showing the raw enum', () => {
    expect(actionLabel('something_new_entirely')).toBe('Something new entirely');
  });

  it('drops the keys that say nothing to someone reading their own league', () => {
    // `league_slug` is how the reader found the row; `scope` is a site-console detail.
    expect(describeChanges({ league_slug: 'the-coupon', scope: 'site' })).toBeNull();
    expect(describeChanges({ league_slug: 'the-coupon', player_id: 'p9' })).toBe('player id: p9');
    expect(describeChanges(null)).toBeNull();
  });
});

// A correction is stored as `league_updated`, with its score and picks as objects.
const LEAGUE_ID = '0f4c2b7e-1111-4222-8333-944445555666';

function moved(count: number) {
  return Array.from({ length: count }, (_, i) => ({
    pick_id: `9a1b2c3d-0000-4000-8000-00000000000${i}`,
    league_slug: 'the-coupon',
    status_before: 'won',
    status: 'lost',
  }));
}

function matchCorrection(changes: Record<string, unknown>) {
  return entry({
    action_type: 'league_updated',
    target_table: 'fixtures',
    changes: {
      action: 'fixture_corrected',
      league_slug: 'the-coupon',
      league_id: LEAGUE_ID,
      fixture: 'Forfar v Brechin',
      result: { home_goals: 2, away_goals: 1 },
      reason: 'Wrong score',
      picks: moved(3),
      ...changes,
    },
  });
}

function pickCorrection(changes: Record<string, unknown>) {
  return entry({
    action_type: 'league_updated',
    target_table: 'picks',
    changes: {
      action: 'pick_corrected',
      league_id: LEAGUE_ID,
      gameweek_id: '5e6f7a8b-0000-4000-8000-000000000001',
      result: { home_goals: 0, away_goals: 0 },
      before: { status: 'won', points: 25 },
      after: { status: 'lost', points: 0 },
      reason: 'Finished level',
      ...changes,
    },
  });
}

/** The one card on the page, once the log has loaded: its title and its detail line. */
async function card(row: unknown): Promise<{ title: string; detail: string; all: string }> {
  stubApi({ 1: { entries: [row], total: 1, page: 1, page_size: 25 } });
  renderPage();
  const actor = await screen.findByText('Alice');
  const lines = Array.from(actor.parentElement?.querySelectorAll('p') ?? []);
  return {
    title: lines[0]?.textContent ?? '',
    detail: lines[3]?.textContent ?? '',
    all: actor.parentElement?.textContent ?? '',
  };
}

async function expectCorrection(row: unknown, detail: string) {
  const shown = await card(row);
  expect(shown.title).toBe('Result corrected');
  expect(shown.detail).toBe(detail);
  expect(shown.all).not.toContain('[object Object]');
  expect(shown.all).not.toContain(LEAGUE_ID);
}

describe('LeagueAuditLogPage — result corrections (Batch 315)', () => {
  it('gives the match, the score, how many picks moved and why', async () => {
    await expectCorrection(
      matchCorrection({}),
      'Forfar v Brechin: 2–1 · 3 picks re-scored · Reason: Wrong score',
    );
  });

  it('says "not played" in place of the score', async () => {
    await expectCorrection(
      matchCorrection({ result: { void: true }, reason: 'Abandoned', picks: moved(2) }),
      'Forfar v Brechin: not played · 2 picks re-scored · Reason: Abandoned',
    );
  });

  it('says "1 pick" for one', async () => {
    await expectCorrection(
      matchCorrection({ picks: moved(1) }),
      'Forfar v Brechin: 2–1 · 1 pick re-scored · Reason: Wrong score',
    );
  });

  it('leaves the teams out of a correction to a single pick', async () => {
    await expectCorrection(pickCorrection({}), '0–0 · 1 pick re-scored · Reason: Finished level');
  });

  it('says a single pick’s match was not played', async () => {
    await expectCorrection(
      pickCorrection({ result: { void: true }, reason: 'Abandoned' }),
      'not played · 1 pick re-scored · Reason: Abandoned',
    );
  });

  it('leaves out a detail the row does not hold', async () => {
    await expectCorrection(
      matchCorrection({ fixture: undefined, result: undefined, picks: undefined }),
      'Reason: Wrong score',
    );
  });

  it('keeps the title and details of any other league update', async () => {
    const shown = await card(
      entry({
        action_type: 'league_updated',
        target_table: 'gameweeks',
        changes: {
          action: 'manual_settlement',
          league_slug: 'the-coupon',
          fixtures: 2,
          picks_resolved: 4,
        },
      }),
    );
    expect(shown.title).toBe('Settings changed');
    expect(shown.detail).toBe('action: manual_settlement · fixtures: 2 · picks resolved: 4');
  });
});

describe('LeagueAuditLogPage — settings changes (Batch 316)', () => {
  const moved = (from: unknown, to: unknown) => ({ from, to });

  it.each([
    ['name', moved('The Coupon', 'The Acca'), 'League name: The Coupon → The Acca'],
    ['description', moved('Old words', 'New words'), 'Description: Old words → New words'],
    [
      'privacy',
      moved('private', 'public_open'),
      'Privacy: Private — invite only → Public — anyone can join instantly',
    ],
    ['max_members', moved(12, 14), 'Max members: 12 → 14'],
    ['pick_scope', moved('selection', 'fixture'), 'What a pick claims: One selection → The whole match'],
    ['slate_start_weekday', moved(5, 4), 'Opens — day: Saturday → Friday'],
    ['slate_start_minute', moved(900, 1140), 'Opens — time: 15:00 → 19:00'],
    ['slate_end_weekday', moved(5, 0), 'Closes — day: Saturday → Monday'],
    ['slate_end_minute', moved(900, 0), 'Closes — time: 15:00 → 00:00'],
    ['lock_offset_minutes', moved(30, 60), 'Picks lock (minutes before it opens): 30 → 60'],
    ['pick_open_offset_minutes', moved(null, 10080), 'Picks open (minutes before it opens): none → 10080'],
    ['entry_fee_pence', moved(100, 150), 'Fee per round: £1.00 → £1.50'],
  ])('reads %s by the Settings screen’s name and words', (field, value, line) => {
    expect(describeChanges({ [field]: value })).toBe(line);
  });

  it('reads an empty old or new value as none', () => {
    expect(describeChanges({ description: moved(null, '') })).toBe('Description: none → none');
    expect(describeChanges({ entry_fee_pence: moved(100, null) })).toBe('Fee per round: £1.00 → none');
    expect(describeChanges({ max_members: moved(undefined, 14) })).toBe('Max members: none → 14');
  });

  it.each([
    ['payment_link_url', 'Payment link changed'],
    ['monzo_link_id', 'Monzo link id changed'],
    ['competitions', 'Competitions changed'],
    ['offered_markets', 'Markets offered changed'],
  ])('says only that %s changed, whatever shape the row has', (field, line) => {
    const secret = 'https://example.test/pay/made-up';
    for (const value of [moved(null, secret), moved([{ name: secret }], null), secret, [secret], null]) {
      expect(describeChanges({ [field]: value })).toBe(line);
    }
  });

  it('joins several settings in one row', () => {
    expect(
      describeChanges({
        max_members: moved(12, 14),
        competitions: moved(null, [{ slug: 'a', name: 'A' }]),
        entry_fee_pence: moved(null, 100),
      }),
    ).toBe('Max members: 12 → 14 · Competitions changed · Fee per round: none → £1.00');
  });

  it('says a field it does not know changed rather than printing what is inside', () => {
    expect(describeChanges({ reset_ids: ['a', 'b'] })).toBe('Reset ids changed');
    expect(describeChanges({ window_rules: moved({ a: 1 }, { a: 2 }) })).toBe('Window rules changed');
  });

  it('shows a settings change on its card, never as [object Object]', async () => {
    const shown = await card(
      entry({
        action_type: 'league_updated',
        target_table: 'leagues',
        changes: { max_members: moved(12, 14), name: moved('Old', 'New') },
      }),
    );
    expect(shown.title).toBe('Settings changed');
    expect(shown.detail).toBe('Max members: 12 → 14 · League name: Old → New');
    expect(shown.all).not.toContain('[object Object]');
  });

  it('keeps "Privacy changed", with the other settings saved alongside', async () => {
    const shown = await card(
      entry({
        action_type: 'league_privacy_changed',
        target_table: 'leagues',
        changes: { privacy: moved('public_request', 'private'), max_members: moved(12, 14) },
      }),
    );
    expect(shown.title).toBe('Privacy changed');
    expect(shown.detail).toBe(
      'Privacy: Public — anyone can ask to join → Private — invite only · Max members: 12 → 14',
    );
  });

  it.each([
    ['two_game_activated', 'Two games switched on', ''],
    ['two_game_suspended', 'Two games suspended', 'Reason: Prices are wrong'],
    ['two_game_resumed', 'Two games resumed', ''],
  ])('titles the %s switch and shows only what a reader needs', async (operation, title, detail) => {
    const shown = await card(
      entry({
        action_type: 'league_updated',
        target_table: 'leagues',
        changes: {
          operation,
          league_slug: 'the-coupon',
          scope: 'site',
          reason: 'Prices are wrong',
          at: '2026-12-29T10:00:00+00:00',
          first_week: '2027-01-02',
          reconciliation: { league_id: LEAGUE_ID, games: [{ id: LEAGUE_ID }] },
        },
      }),
    );
    expect(shown.title).toBe(title);
    expect(shown.detail).toBe(detail);
    expect(shown.all).not.toContain('[object Object]');
    expect(shown.all).not.toContain(LEAGUE_ID);
  });
});

describe('LeagueAuditLogPage — money, and a league’s fixtures (Batch 301)', () => {
  const ids = { entry_id: 'e1', player_id: 'p9', from_player_id: 'p1', moved_entry_id: 'e0' };

  async function card(over: Partial<LeagueAuditEntry>, title: string) {
    stubApi({ 1: { entries: [entry(over)], total: 1, page: 1, page_size: 25 } });
    renderPage();
    return (await screen.findByText(title)).closest('.pt-3') as HTMLElement;
  }

  it.each([
    ['cash_payment_recorded', 'Cash payment recorded', 300, ['Bob'], 'Bob · £3.00'],
    ['cash_paid_out', 'Cash paid out', -200, ['Bob'], 'Bob · -£2.00'],
    ['balance_adjusted', 'Balance adjusted', -150, ['Bob'], 'Bob · -£1.50'],
    ['balance_adjusted', 'Balance adjusted', 100, ['Alice', 'Bob'], 'Alice → Bob · £1.00'],
    ['payment_matched', 'Payment matched to a member', 100, ['Bob'], 'Bob · £1.00'],
  ])('says whose and how much for %s', async (action_type, title, amount, names, line) => {
    const row = await card(
      { action_type, changes: { ...ids, amount_pence: amount }, member_names: names },
      title,
    );
    expect(row.textContent).toContain(line);
    // Ids are how the API finds the names, not something to read.
    expect(row.textContent).not.toMatch(/player id|entry id|p9|e1/);
  });

  it('still says how much when the API names nobody', async () => {
    const row = await card(
      { action_type: 'cash_payment_recorded', changes: { ...ids, amount_pence: 100 } },
      'Cash payment recorded',
    );
    expect(row.textContent).toContain('£1.00');
    expect(row.textContent).not.toContain('undefined');
  });

  it('gives a fixtures refresh its title and nothing for operators', async () => {
    const row = await card(
      { action_type: 'fixtures_refreshed', changes: { rounds: 3, created: 1, fetched_dates: [] } },
      'Fixtures refreshed',
    );
    expect(row.textContent).not.toMatch(/rounds|created|dates/i);
  });
});
