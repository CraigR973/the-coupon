import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  COMMON_PIN_REFUSED,
  LONG_PIN_REFUSED,
  isCommonLongPin,
  longPinRefusal,
  readLongPinChoice,
  rememberLongPinChoice,
} from '@/lib/pin';

// The same examples as `test_site_admin_pin.py`, so the web and the API cannot drift apart.
const COMMON = [
  '000000', '7777777', '999999999999',
  '121212', '1212121', '123123', '839839', '12341234', '483920483920',
  '123456', '654321', '890123', '210987', '123456789012', '987654321098',
  '112233', '332211', '111222', '990011', '111222333444',
];
const FINE = ['835149', '8351492', '83514926', '190784', '246813', '123457', '112234', '483920174652'];

describe('the longer PIN rule', () => {
  it.each(COMMON)('calls %s too common', (pin) => {
    expect(isCommonLongPin(pin)).toBe(true);
    expect(longPinRefusal(pin)).toBe(COMMON_PIN_REFUSED);
  });

  it.each(FINE)('accepts %s', (pin) => {
    expect(longPinRefusal(pin)).toBeNull();
  });

  it.each(['', '8351', '83514', '8351492617305'])('refuses %j for its length', (pin) => {
    expect(longPinRefusal(pin)).toBe(LONG_PIN_REFUSED);
  });
});

describe('which way this phone asks for a PIN', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it('starts with the four boxes, and remembers a change either way', () => {
    expect(readLongPinChoice()).toBe(false);
    rememberLongPinChoice(true);
    expect(readLongPinChoice()).toBe(true);
    rememberLongPinChoice(false);
    expect(readLongPinChoice()).toBe(false);
  });

  it('falls back to the four boxes when storage refuses', () => {
    const refuse = () => {
      throw new Error('storage refused');
    };
    vi.stubGlobal('localStorage', { getItem: refuse, setItem: refuse, removeItem: refuse, clear: () => {} });
    expect(() => rememberLongPinChoice(true)).not.toThrow();
    expect(() => rememberLongPinChoice(false)).not.toThrow();
    expect(readLongPinChoice()).toBe(false);
  });
});
