import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ProtectedRoute } from '@/components/ProtectedRoute';
import { YourDataSection } from '@/components/YourDataSection';
import { AuthProvider } from '@/contexts/AuthContext';
import { JoinPage } from '@/pages/JoinPage';
import { LoginPage } from '@/pages/LoginPage';
import { SetPinPage } from '@/pages/SetPinPage';
import { SettingsPage } from '@/pages/SettingsPage';

/**
 * Batch 303. The site admin's account has a PIN of 6 to 12 digits; everybody else has four.
 *
 * Two things matter as much as the longer PIN itself: nobody who is not signed in can tell
 * which account it belongs to, and no member sees any difference beyond one small link.
 */

const LINK = 'My PIN is longer than 4 digits';
const REFUSED = "This account's PIN needs 6 to 12 digits.";
const LONG = '83514926';

const jwt = (exp: number) => `x.${btoa(JSON.stringify({ sub: 'p1', exp }))}.x`;
const LIVE = jwt(9_999_999_999);
const EXPIRED = jwt(1);

type Reply = { status?: number; body?: unknown } | 'offline';
type Handler = (body: Record<string, unknown>) => Reply;

/** A pretend API: one handler for each `METHOD /path`, and every request it was sent. */
function api(handlers: Record<string, Handler | Reply>) {
  const calls: { key: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      const key = `${init?.method ?? 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ key, body });
      const handler = handlers[key];
      const reply = typeof handler === 'function' ? handler(body) : handler;
      if (reply === 'offline') return Promise.reject(new TypeError('Failed to fetch'));
      const status = reply?.status ?? (reply ? 200 : 404);
      return Promise.resolve({
        ok: status < 400,
        status,
        json: () => Promise.resolve(reply?.body ?? {}),
      });
    }),
  );
  return { calls, sent: (key: string) => calls.filter((call) => call.key === key).map((c) => c.body) };
}

const wire = (over: Record<string, unknown> = {}) => ({
  id: 'p1',
  display_name: 'Alice',
  role: 'admin',
  timezone: 'UTC',
  odds_format: 'decimal',
  avatar_url: null,
  ...over,
});
const session = (over: Record<string, unknown> = {}) => ({
  body: { access_token: LIVE, refresh_token: 'refresh-2', player: wire(over) },
});

function store(player: Record<string, unknown>, access = LIVE) {
  localStorage.setItem(
    'coupon_player',
    JSON.stringify({ id: 'p1', displayName: 'Alice', timezone: 'UTC', ...player }),
  );
  localStorage.setItem('coupon_access', access);
  localStorage.setItem('coupon_refresh', 'refresh-1');
}
const storedPlayer = () => JSON.parse(localStorage.getItem('coupon_player') ?? 'null');

function Where() {
  const { pathname, search } = useLocation();
  return <p data-testid="where">{pathname + search}</p>;
}

function open(entry: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[entry]}>
        <AuthProvider>
          <Where />
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/set-pin" element={<SetPinPage />} />
            <Route path="/join/:token" element={<JoinPage />} />
            <Route element={<ProtectedRoute />}>
              <Route path="/" element={<p>Home</p>} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/your-data" element={<YourDataSection />} />
              <Route path="/leagues/:slug" element={<p>A league</p>} />
              <Route element={<ProtectedRoute requireAdmin />}>
                <Route path="/admin/players" element={<p>Players</p>} />
              </Route>
            </Route>
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const typeBoxes = (label: string, digits: string) =>
  [...digits].forEach((digit, i) => type(`${label} digit ${i + 1}`, digit));
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const link = () => screen.getByRole('button', { name: LINK });

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal('caches', { delete: vi.fn().mockResolvedValue(true) });
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('the link under the four boxes', () => {
  it('swaps the boxes for one field on the sign-in screen, and back', () => {
    api({});
    open('/login');
    expect(screen.getByLabelText('PIN digit 4')).toBeTruthy();
    expect(link().getAttribute('aria-pressed')).toBe('false');
    expect(link().getAttribute('type')).toBe('button');

    fireEvent.click(link());
    const field = screen.getByLabelText('PIN', { selector: 'input' });
    expect(field.getAttribute('type')).toBe('password');
    expect(field.getAttribute('inputmode')).toBe('numeric');
    expect(field.getAttribute('autocomplete')).toBe('current-password');
    expect(field.className).toContain('h-11');
    expect(screen.queryByLabelText('PIN digit 1')).toBeNull();
    expect(link().getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(link());
    expect(screen.getByLabelText('PIN digit 1')).toBeTruthy();
  });

  it('stays out of the way between the last digit and Sign in', () => {
    api({});
    open('/login');
    const after = (first: HTMLElement, second: HTMLElement) =>
      Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);
    const signIn = screen.getByRole('button', { name: 'Sign in' });
    expect(after(screen.getByLabelText('PIN digit 4'), signIn)).toBe(true);
    expect(after(signIn, link())).toBe(true);
  });

  it('takes digits only, and twelve at most', () => {
    api({});
    open('/login');
    fireEvent.click(link());
    type('PIN', '8351 49-26 1730 55');
    expect(screen.getByLabelText<HTMLInputElement>('PIN', { selector: 'input' }).value).toBe('835149261730');
  });

  it('is remembered on the phone, through a log-out', async () => {
    api({ 'POST /auth/login': session({ must_choose_longer_pin: false }) });
    const first = open('/login');
    fireEvent.click(link());
    type('Display name', 'Alice');
    type('PIN', LONG);
    press('Sign in');
    await screen.findByText('Home');
    first.unmount();
    ['coupon_player', 'coupon_access', 'coupon_refresh'].forEach((key) => localStorage.removeItem(key));

    open('/login');
    expect(screen.getByLabelText('PIN', { selector: 'input' })).toBeTruthy();
  });

  it('still signs a member in with four digits from the single field', async () => {
    const { sent } = api({ 'POST /auth/login': session({ role: 'player', must_choose_longer_pin: false }) });
    open('/login');
    fireEvent.click(link());
    type('Display name', 'Alice');
    type('PIN', '8351');
    press('Sign in');
    await screen.findByText('Home');
    expect(sent('POST /auth/login')).toEqual([{ display_name: 'Alice', pin: '8351' }]);
  });

  it('says exactly what it always said about a wrong PIN, whatever its length', async () => {
    api({ 'POST /auth/login': { status: 401, body: { detail: 'Invalid credentials' } } });
    open('/login');
    fireEvent.click(link());
    type('Display name', 'Alice');
    type('PIN', LONG);
    press('Sign in');
    expect((await screen.findByRole('alert')).textContent).toBe('Invalid display name or PIN.');
  });

  it('works when storage refuses to remember it', () => {
    api({});
    const real = localStorage;
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => {
        if (key === 'coupon.long-pin') throw new Error('refused');
        return real.getItem(key);
      },
      setItem: () => {
        throw new Error('refused');
      },
      removeItem: () => {
        throw new Error('refused');
      },
      clear: () => real.clear(),
    });
    open('/login');
    fireEvent.click(link());
    expect(screen.getByLabelText('PIN', { selector: 'input' })).toBeTruthy();
  });

  it('is on the screen that unlocks a saved session, for a member too', async () => {
    store({ role: 'player' }, EXPIRED);
    const { sent } = api({
      'POST /auth/refresh': { status: 401 },
      'POST /auth/login': session({ role: 'player' }),
    });
    open('/');
    const unlock = await screen.findByRole<HTMLButtonElement>('button', { name: 'Unlock with PIN' });
    fireEvent.click(link());
    type('PIN', '835');
    expect(unlock.disabled).toBe(true);
    type('PIN', LONG);
    expect(unlock.disabled).toBe(false);
    fireEvent.click(unlock);
    await screen.findByText('Home');
    expect(sent('POST /auth/login')).toEqual([{ display_name: 'Alice', pin: LONG }]);
  });

  it('is on the account-deletion confirmation', async () => {
    store({ role: 'player' });
    const { sent } = api({ 'POST /me/delete': { status: 403, body: { detail: "That PIN isn't right." } } });
    open('/your-data');
    press('Delete my account');
    expect(screen.getByLabelText('Confirm PIN digit 4')).toBeTruthy();
    fireEvent.click(link());
    type('Confirm PIN', LONG);
    press('Delete my account permanently');
    expect((await screen.findByRole('alert')).textContent).toBe("That PIN isn't right.");
    expect(sent('POST /me/delete')).toEqual([{ pin: LONG }]);
  });
});

describe('the screen that asks for a longer PIN', () => {
  const change = (current: string, next: string, confirm = next) => {
    type('Current PIN', current);
    type('New PIN', next);
    type('Confirm new PIN', confirm);
    press('Change PIN');
  };

  it.each(['/', '/admin/players', '/leagues/hibs', '/settings', '/join/some-invite'])(
    'opens in place of %s',
    async (entry) => {
      store({ role: 'admin', mustChooseLongerPin: true });
      api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) } });
      open(entry);
      const gate = await screen.findByTestId('longer-pin-gate');
      expect(within(gate).getByRole('heading', { level: 1 }).textContent).toBe('Choose a longer PIN');
      expect(gate.textContent).toContain(
        "This account can record money and reset other people's PINs, so its PIN needs 6 to 12 digits.",
      );
      expect(screen.getByTestId('where').textContent).toBe(entry);
      expect(screen.queryByText(/^(Home|Players|A league|Join league)$/)).toBeNull();
    },
  );

  it('follows a sign-in with the old PIN, then opens the app without another one', async () => {
    let pin = '8351';
    const { sent } = api({
      'POST /auth/login': (body) =>
        body.pin === pin
          ? session({ must_choose_longer_pin: pin.length === 4 })
          : { status: 401, body: { detail: 'Invalid credentials' } },
      'GET /auth/me': () => ({ body: wire({ must_choose_longer_pin: pin.length === 4 }) }),
      'PUT /auth/me/pin': (body) => {
        pin = String(body.new_pin);
        return { status: 204 };
      },
    });
    open('/login?next=%2Fleagues%2Fhibs');
    type('Display name', 'Alice');
    typeBoxes('PIN', '8351');
    press('Sign in');
    await screen.findByTestId('longer-pin-gate');

    change('8351', LONG);
    await screen.findByText('A league');
    expect(sent('PUT /auth/me/pin')).toEqual([{ current_pin: '8351', new_pin: LONG }]);
    expect(sent('POST /auth/login').map((body) => body.pin)).toEqual(['8351', LONG]);
    expect(storedPlayer().mustChooseLongerPin).toBe(false);
    // This phone's owner has a longer PIN now, so it asks for one next time.
    expect(localStorage.getItem('coupon.long-pin')).toBe('1');
  });

  it('reaches a phone that was already signed in, the next time it opens', async () => {
    store({ role: 'admin' });
    api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) } });
    open('/admin/players');
    await screen.findByTestId('longer-pin-gate');
    expect(storedPlayer().mustChooseLongerPin).toBe(true);
  });

  it('reaches a phone whose session had to be resumed first', async () => {
    store({ role: 'admin' }, EXPIRED);
    const { calls } = api({
      'POST /auth/refresh': { body: { access_token: LIVE, refresh_token: 'refresh-2' } },
      'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) },
    });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    expect(calls.map((call) => call.key)).toEqual(['POST /auth/refresh', 'GET /auth/me']);
  });

  it('reaches an app left open, when it comes back to the front', async () => {
    store({ role: 'admin' });
    const rule: { must_choose_longer_pin?: boolean } = {};
    api({ 'GET /auth/me': () => ({ body: wire(rule) }) });
    open('/');
    await screen.findByText('Home');
    rule.must_choose_longer_pin = true;
    fireEvent(document, new Event('visibilitychange'));
    await screen.findByTestId('longer-pin-gate');
  });

  it.each([
    ['83514', '83514', REFUSED],
    ['123456', '123456', 'That PIN is too common — choose one that is not a run or a repeat.'],
    [LONG, '83514927', 'Those two PINs are different.'],
  ])('refuses %s then %s without spending an attempt', async (next, confirm, words) => {
    store({ role: 'admin', mustChooseLongerPin: true });
    const { sent } = api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) } });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    change('8351', next, confirm);
    expect(screen.getByRole('alert').textContent).toBe(words);
    expect(sent('PUT /auth/me/pin')).toEqual([]);
  });

  it('spends one attempt on a mistyped current PIN, and leaves the account signed in', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    const { sent } = api({
      'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) },
      'PUT /auth/me/pin': { status: 401, body: { detail: 'Current PIN is incorrect' } },
    });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    change('8352', LONG);
    expect((await screen.findByRole('alert')).textContent).toBe('Current PIN is incorrect');
    expect(sent('PUT /auth/me/pin')).toHaveLength(1);
    expect(sent('POST /auth/refresh')).toHaveLength(0);
    expect(localStorage.getItem('coupon_refresh')).toBe('refresh-1');
    // What was typed for the new PIN is kept; only the wrong one has to be typed again.
    expect(screen.getByLabelText<HTMLInputElement>('New PIN').value).toBe(LONG);
  });

  it.each<[Reply, string]>([
    [{ status: 422, body: { detail: REFUSED } }, REFUSED],
    [{ status: 429, body: { error: 'x' } }, 'Too many attempts just now. Wait a few minutes and try again.'],
    ['offline', 'Could not reach the server. Check your connection and try again.'],
    [{ status: 500 }, 'Could not set that PIN.'],
  ])('says why when the change is refused (%j)', async (reply, words) => {
    store({ role: 'admin', mustChooseLongerPin: true });
    api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) }, 'PUT /auth/me/pin': reply });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    change('8351', LONG);
    expect((await screen.findByRole('alert')).textContent).toBe(words);
  });

  it('goes when the change landed but its answer was lost', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    let short = true;
    api({
      'GET /auth/me': () => ({ body: wire({ must_choose_longer_pin: short }) }),
      'PUT /auth/me/pin': () => {
        short = false;
        return 'offline';
      },
    });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    change('8351', LONG);
    await screen.findByText('Home');
  });

  it('goes when the PIN was already changed on another phone', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: false }) } });
    open('/');
    await screen.findByText('Home');
  });

  it('goes even if signing in again with the new PIN fails', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    api({
      'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) },
      'PUT /auth/me/pin': { status: 204 },
      'POST /auth/login': { status: 429 },
    });
    open('/');
    await screen.findByTestId('longer-pin-gate');
    change('8351', LONG);
    await screen.findByText('Home');
  });

  it('goes if the API is put back to one from before the rule', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    api({ 'GET /auth/me': { body: wire() } });
    open('/');
    await screen.findByText('Home');
    expect('mustChooseLongerPin' in storedPlayer()).toBe(false);
  });

  it('offers a way to log out', async () => {
    store({ role: 'admin', mustChooseLongerPin: true });
    api({ 'GET /auth/me': { body: wire({ must_choose_longer_pin: true }) } });
    open('/admin/players');
    await screen.findByTestId('longer-pin-gate');
    press('Log out');
    await screen.findByRole('button', { name: 'Sign in' });
    expect(localStorage.getItem('coupon_access')).toBeNull();
  });
});

describe('everybody else', () => {
  it.each([undefined, false])('a signed-in member is never asked, and asks nothing (%s)', async (flag) => {
    store({ role: 'player', mustChooseLongerPin: flag });
    const { calls } = api({});
    open('/leagues/hibs');
    await screen.findByText('A league');
    fireEvent(document, new Event('visibilitychange'));
    expect(calls).toEqual([]);
  });

  it('a site admin whose PIN is fine asks nothing either', async () => {
    store({ role: 'admin', mustChooseLongerPin: false });
    const { calls } = api({});
    open('/admin/players');
    await screen.findByText('Players');
    expect(calls).toEqual([]);
  });

  it('a site admin on an API from before the rule carries on as today', async () => {
    api({ 'POST /auth/login': session(), 'GET /auth/me': { body: wire() } });
    open('/login?next=%2Fsettings');
    type('Display name', 'Alice');
    typeBoxes('PIN', '8351');
    press('Sign in');
    expect(await screen.findByText('Enter your current PIN, then choose a new 4-digit PIN.')).toBeTruthy();
    expect(screen.queryByTestId('longer-pin-gate')).toBeNull();
  });

  it('a background answer of "signed out" does not sign the site admin out', async () => {
    store({ role: 'admin' });
    const { calls } = api({ 'GET /auth/me': { status: 401 } });
    open('/');
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(await screen.findByText('Home')).toBeTruthy();
    expect(localStorage.getItem('coupon_access')).toBe(LIVE);
  });
});

describe('changing the PIN in Settings', () => {
  it('is unchanged for a member', async () => {
    store({ role: 'player', mustChooseLongerPin: false });
    api({});
    open('/settings');
    expect(await screen.findByText('Enter your current PIN, then choose a new 4-digit PIN.')).toBeTruthy();
    expect(screen.getAllByLabelText('PIN digit 1')).toHaveLength(2);
    expect(screen.queryByLabelText('Confirm new PIN')).toBeNull();
    expect(screen.queryByText(/6 to 12 digits/)).toBeNull();
  });

  it('takes a longer PIN on the site admin account', async () => {
    store({ role: 'admin', mustChooseLongerPin: false });
    const { sent } = api({ 'PUT /auth/me/pin': { status: 204 } });
    open('/settings');
    expect(
      await screen.findByText('Enter your current PIN, then choose a new one with 6 to 12 digits.'),
    ).toBeTruthy();
    expect(screen.queryByLabelText('PIN digit 1')).toBeNull();
    type('Current PIN', LONG);
    type('New PIN', LONG);
    type('Confirm new PIN', LONG);
    press('Change PIN');
    expect(screen.getByRole('alert').textContent).toBe('New PIN must differ from current PIN.');
    type('New PIN', '190784');
    type('Confirm new PIN', '190784');
    press('Change PIN');
    await waitFor(() =>
      expect(sent('PUT /auth/me/pin')).toEqual([{ current_pin: LONG, new_pin: '190784' }]),
    );
    await waitFor(() =>
      expect(screen.getByLabelText<HTMLInputElement>('New PIN').value).toBe(''),
    );
  });
});

describe('choosing a PIN after a reset', () => {
  it('swaps its boxes for the single field when the API says this account needs more', async () => {
    const { sent } = api({
      'POST /auth/pin/set': (body) =>
        String(body.pin).length < 6 ? { status: 422, body: { detail: REFUSED } } : { status: 204 },
    });
    open('/set-pin?name=Alice');
    typeBoxes('New PIN', '8351');
    typeBoxes('Confirm new PIN', '8351');
    press('Set PIN and sign in');
    expect((await screen.findByRole('alert')).textContent).toBe(REFUSED);

    type('New PIN', LONG);
    type('Confirm new PIN', LONG);
    press('Set PIN and sign in');
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/login?name=Alice'));
    expect(sent('POST /auth/pin/set').map((body) => body.pin)).toEqual(['8351', LONG]);
    expect(screen.getByLabelText('PIN', { selector: 'input' })).toBeTruthy();
  });

  it('keeps the four boxes on any other refusal', async () => {
    api({ 'POST /auth/pin/set': { status: 422, body: { detail: 'Choose a 4-digit PIN.' } } });
    open('/set-pin?name=Alice');
    typeBoxes('New PIN', '8351');
    typeBoxes('Confirm new PIN', '8351');
    press('Set PIN and sign in');
    await screen.findByRole('alert');
    expect(screen.getByLabelText('New PIN digit 1')).toBeTruthy();
  });
});
