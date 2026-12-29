import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider } from '@/contexts/AuthContext';
import { SettingsPage } from '@/pages/SettingsPage';

/**
 * Batch 320: Settings with notifications blocked, on an iPhone. The install check is the real
 * one, so only the phone's own `navigator.standalone` tells the two cases apart.
 */
vi.mock('@/hooks/usePushSubscription', () => ({
  usePushSubscription: () => ({
    permission: 'denied',
    isSubscribed: false,
    isLoading: false,
    subscribe: vi.fn(),
    unsubscribe: vi.fn(),
  }),
}));

const IPHONE =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148';

function renderSettings(standalone: boolean) {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(IPHONE);
  Object.defineProperty(navigator, 'standalone', { configurable: true, value: standalone });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <AuthProvider>
          <SettingsPage />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  // Signed in, with a token that does not expire.
  const stored: Record<string, string> = {
    coupon_player: JSON.stringify({ id: 'p1', displayName: 'Alice', role: 'player', timezone: 'UTC' }),
    coupon_access: 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJwMSIsImV4cCI6OTk5OTk5OTk5OX0.fake',
  };
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored[key] ?? null,
    setItem: () => {},
    removeItem: () => {},
    clear: () => {},
  });
  // Answered, so the page's own reads do not look like an expired session.
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve(
            url.includes('/api/v1/notifications/preferences')
              ? { global_mute: false, quiet_hours_start: null, quiet_hours_end: null, leagues: [] }
              : { avatar_uploads: false },
          ),
      }),
    ),
  );
  Object.defineProperty(window, 'PushManager', { configurable: true, writable: true, value: {} });
  Object.defineProperty(navigator, 'serviceWorker', { configurable: true, writable: true, value: {} });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, 'standalone');
});

describe('Batch 320: Settings with notifications blocked on an iPhone', () => {
  it("sends the installed app to the phone's notification settings", () => {
    renderSettings(true);
    expect(screen.getByText('Notifications blocked')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Go to iPhone Settings → Notifications → Coupon and turn on Allow Notifications.',
      ),
    ).toBeInTheDocument();
  });

  it("keeps a browser tab on Safari's settings", () => {
    renderSettings(false);
    expect(
      screen.getByText('Go to iOS Settings → Safari → Notifications and allow this site.'),
    ).toBeInTheDocument();
  });
});
