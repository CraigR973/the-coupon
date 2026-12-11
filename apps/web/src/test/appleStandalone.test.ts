import { afterEach, describe, expect, it } from 'vitest';
import { markAppleStandalone } from '../lib/appleStandalone';

// Batch 263: an installed iPhone app gets 32px more above its top bar, below the blur iOS
// draws under the status bar. These cases pin who is marked; the seeded journey measures
// the top bar's height in a real browser with and without the mark.

function setStandalone(value: boolean | undefined) {
  Object.defineProperty(navigator, 'standalone', { configurable: true, writable: true, value });
}

afterEach(() => {
  setStandalone(undefined);
  document.documentElement.removeAttribute('data-apple-standalone');
});

describe('markAppleStandalone', () => {
  it('marks a Home Screen app on an iPhone or iPad', () => {
    setStandalone(true);
    expect(markAppleStandalone()).toBe(true);
    expect(document.documentElement.hasAttribute('data-apple-standalone')).toBe(true);
  });

  it('leaves a browser tab and an Android install unmarked, and clears a stale mark', () => {
    document.documentElement.setAttribute('data-apple-standalone', '');
    setStandalone(false);
    expect(markAppleStandalone()).toBe(false);
    expect(document.documentElement.hasAttribute('data-apple-standalone')).toBe(false);
    // An Android install reports `display-mode: standalone` but has no Apple flag at all.
    setStandalone(undefined);
    expect(markAppleStandalone()).toBe(false);
    expect(document.documentElement.hasAttribute('data-apple-standalone')).toBe(false);
  });
});
