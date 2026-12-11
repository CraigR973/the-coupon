/**
 * Mark an installed Apple Home Screen app on the document (Batch 263).
 *
 * iOS blurs about 32px below the status bar of a Home Screen app, and the top bar's
 * contents sat inside that blur. `index.css` adds 32px to `--safe-top` under
 * `data-apple-standalone`, in phone layout only (under 1024px), so the top bar, the sticky
 * rows beneath it and the scroll padding all move clear of it together.
 *
 * `navigator.standalone` is Apple's own flag: true only in a Home Screen app on iOS and
 * iPadOS. A browser tab, and an Android install (`display-mode: standalone` without that
 * flag), are left unmarked. Call it before React mounts, so the first paint already has
 * the clearance.
 */
export function markAppleStandalone(root: HTMLElement = document.documentElement): boolean {
  const installed = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  root.toggleAttribute('data-apple-standalone', installed);
  return installed;
}
