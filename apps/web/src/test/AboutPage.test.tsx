import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AboutPage } from '@/pages/AboutPage';
import { OddsGuide } from '@/components/OddsGuide';
import { ApiError } from '@/lib/api';

/**
 * Batch 280 — the rules describe the game the member actually plays.
 *
 * A member of a two-game league reads the Group pick and the Fantasy picks; a member only
 * on the one-pick format keeps the old rules. Both read the 90-minute rule (Batch 278).
 */

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return { ...actual, apiFetch };
});

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ player: { id: 'p1', display_name: 'Alice' } }),
}));

function league(slug: string, twoGames: boolean) {
  return { league_id: slug, slug, name: slug, two_games_enabled: twoGames, games: [] };
}

function games(...leagues: ReturnType<typeof league>[]) {
  apiFetch.mockImplementation((path: string) =>
    path === '/api/v1/me/games' ? Promise.resolve({ leagues }) : Promise.reject(new Error(path)),
  );
}

function renderAbout() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <AboutPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const NINETY = /a match counts the score after 90 minutes/i;

beforeEach(() => {
  vi.clearAllMocks();
});

describe('About & scoring rules', () => {
  it('explains both games, their locks and Fantasy scoring to a two-game member', async () => {
    games(league('2-1-hibs', true));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Group pick (locks Sat 14:30)' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Fantasy picks (locks Sat 12:00)' })).toBeTruthy();
    expect(screen.getByText(/pay what you owe, including any earlier weeks, before you pick in either/i)).toBeTruthy();
    expect(screen.getByText(/one match, one member/i)).toBeTruthy();
    expect(screen.getByText(/each winner scores price × 10/i)).toBeTruthy();
    expect(screen.getByText(/nobody sees your picks until 12:00/i)).toBeTruthy();
    expect(screen.getByText(NINETY)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'If a Fantasy pick wins' })).toBeTruthy();
    // No one-pick rules for a member who plays no one-pick league.
    expect(screen.queryByText(/one pick a week/i)).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Your other leagues' })).toBeNull();
  });

  it('keeps the one-pick rules, plus the 90-minute rule, for a member on the old format only', async () => {
    games(league('yer-leagues-a-joke', false));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'How it works' })).toBeTruthy();
    expect(screen.getByText(/one pick a week/i)).toBeTruthy();
    expect(screen.getByText(/picks lock at 14:30/i)).toBeTruthy();
    expect(screen.getByText(NINETY)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'If your pick wins' })).toBeTruthy();
    expect(screen.queryByText(/fantasy/i)).toBeNull();
  });

  it('adds the one-pick rules under "Your other leagues" for a member of both kinds', async () => {
    games(league('2-1-hibs', true), league('yer-leagues-a-joke', false));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Your other leagues' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Group pick (locks Sat 14:30)' })).toBeTruthy();
    expect(screen.getByText(/one pick a week/i)).toBeTruthy();
    expect(screen.getAllByText(NINETY)).toHaveLength(2);
  });

  it('shows the one-pick rules when the two-game format is switched off site-wide', async () => {
    apiFetch.mockRejectedValue(new ApiError(404, 'Not found'));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'How it works' })).toBeTruthy();
    expect(screen.getByText(NINETY)).toBeTruthy();
  });
});

describe('the old pick screen guide', () => {
  it('carries the 90-minute rule beside the one-pick rules', () => {
    render(<OddsGuide storageKey="about-test-guide" defaultOpen />);

    expect(screen.getByText(/one pick a week/i)).toBeTruthy();
    expect(screen.getByText(NINETY)).toBeTruthy();
  });
});

describe('the Fantasy reserve rules (Batch 284)', () => {
  it('says what the prize is, in the money card’s words (Batch 298)', async () => {
    games(league('2-1-hibs', true));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Prize' })).toBeTruthy();
    expect(screen.getByText(/it all goes to the season’s winner, and a tie splits it/i)).toBeTruthy();
    expect(screen.getByText(/never holds or moves money/i)).toBeTruthy();
  });

  it('keeps the prize paragraph to the weekly-fee format', async () => {
    games(league('legacy', false));
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'How it works' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Prize' })).toBeNull();
  });

  it('adds the reserve rules once a week takes a reserve', async () => {
    games({
      ...league('2-1-hibs', true),
      games: [{ game_kind: 'fantasy', reserve_available: true }] as never[],
    });
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Fantasy reserve' })).toBeTruthy();
    expect(screen.getByText(/it comes in if a starter's match is called off/i)).toBeTruthy();
    expect(screen.getByText(/covers one called-off pick only, and never an empty slot/i)).toBeTruthy();
    expect(screen.getByText(/if all six starters play, it scores nothing/i)).toBeTruthy();
    expect(screen.getByText(/others see it from 12:00/i)).toBeTruthy();
  });

  it('shows nothing about a reserve before its first week', async () => {
    games({
      ...league('2-1-hibs', true),
      games: [{ game_kind: 'fantasy', reserve_available: false }] as never[],
    });
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Fantasy picks (locks Sat 12:00)' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Fantasy reserve' })).toBeNull();
    expect(screen.queryByText(/reserve/i)).toBeNull();
  });
});

describe('the void rule (Batch 294)', () => {
  const RULE = /a match not played by the monday 00:00 that ends its week counts as void/i;

  it('states the owner’s rule for every match, with the reserve once a week takes one', async () => {
    games({
      ...league('2-1-hibs', true),
      games: [{ game_kind: 'fantasy', reserve_available: true, void_rule: true }] as never[],
    });
    renderAbout();

    const rule = (await screen.findByText(RULE)).closest('li');
    expect(rule?.textContent).toBe(
      'A match not played by the Monday 00:00 that ends its week counts as void, and a reserve ' +
        'can come in for it. A late result for a match played in time still counts.',
    );
  });

  it('leaves the reserve out of the rule before the first reserve week', async () => {
    games({
      ...league('2-1-hibs', true),
      games: [{ game_kind: 'fantasy', reserve_available: false, void_rule: true }] as never[],
    });
    renderAbout();

    const rule = (await screen.findByText(RULE)).closest('li');
    expect(rule?.textContent).toBe(
      'A match not played by the Monday 00:00 that ends its week counts as void. A late result ' +
        'for a match played in time still counts.',
    );
  });

  it('says nothing of the rule until the API says it applies it', async () => {
    games({
      ...league('2-1-hibs', true),
      games: [{ game_kind: 'fantasy', reserve_available: true }] as never[],
    });
    renderAbout();

    expect(await screen.findByRole('heading', { name: 'Every match' })).toBeTruthy();
    expect(screen.getByText(NINETY)).toBeTruthy();
    expect(screen.queryByText(RULE)).toBeNull();
  });
});
