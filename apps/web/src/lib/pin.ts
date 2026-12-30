/**
 * The longer PIN on the site admin's account (Batch 303). Everybody else has exactly four
 * digits, and nothing here changes that.
 *
 * The API decides; these are the same rules said early, so that a PIN it would refuse never
 * spends one of the few attempts an hour that changing a PIN allows.
 */
export const LONG_PIN_MIN = 6;
export const LONG_PIN_MAX = 12;

/** The API's own words for a PIN of the wrong length on this account. `/set-pin` routes on it. */
export const LONG_PIN_REFUSED = "This account's PIN needs 6 to 12 digits.";
export const COMMON_PIN_REFUSED =
  'That PIN is too common — choose one that is not a run or a repeat.';

/** Every step up by one, or every step down by one, with 9 and 0 next to each other. */
function isStraightRun(digits: string): boolean {
  const steps = new Set(
    [...digits].slice(1).map((digit, i) => (Number(digit) - Number(digits[i]) + 10) % 10),
  );
  return steps.size === 1 && (steps.has(1) || steps.has(9));
}

/**
 * `is_weak_pin` in the API's `src/auth.py`, for PINs longer than four digits: a digit or a
 * short block repeated, or a straight run with each digit once or doubled up. Both test files
 * hold the same examples; change the two together.
 */
export function isCommonLongPin(pin: string): boolean {
  for (let block = 1; block <= Math.floor(pin.length / 2); block += 1) {
    if (pin.slice(block) === pin.slice(0, -block)) return true;
    const heads = [...pin].filter((_, i) => i % block === 0).join('');
    const doubledUp = [...heads].map((digit) => digit.repeat(block)).join('') === pin;
    if (doubledUp && isStraightRun(heads)) return true;
  }
  return false;
}

/** Why this PIN would be refused on the site admin's account, or null when it would not be. */
export function longPinRefusal(pin: string): string | null {
  if (pin.length < LONG_PIN_MIN || pin.length > LONG_PIN_MAX) return LONG_PIN_REFUSED;
  return isCommonLongPin(pin) ? COMMON_PIN_REFUSED : null;
}

const CHOICE_KEY = 'coupon.long-pin';

/** Whether this phone was last asked for the single field rather than the four boxes. */
export function readLongPinChoice(): boolean {
  try {
    return localStorage.getItem(CHOICE_KEY) === '1';
  } catch {
    return false;
  }
}

/** Remembered on the phone, not the account, so it outlives a log-out and says nothing online. */
export function rememberLongPinChoice(long: boolean): void {
  try {
    if (long) localStorage.setItem(CHOICE_KEY, '1');
    else localStorage.removeItem(CHOICE_KEY);
  } catch {
    // Storage refused (a private window): the choice lasts for this screen only.
  }
}
