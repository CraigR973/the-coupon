/**
 * What to tell a member whose notifications are blocked, by where the app is running.
 *
 * Batch 320: a Home Screen app on iPhone keeps its own notification switch, like any other
 * app (WebKit, "Web Push for Web Apps on iOS and iPadOS"), so Safari's settings cannot change
 * it. The app is named "Coupon" here because that is what the iPhone lists it as, from the
 * manifest's short name, not the page title's "The Coupon" (checked on the owner's iPhone,
 * 29 Dec 2026). If the short name changes, this line changes with it.
 */
export function blockedNotificationsHint(userAgent: string, installedOnHomeScreen: boolean): string {
  const isIos = /iPhone|iPad|iPod/.test(userAgent);
  const isChrome = /Chrome/.test(userAgent) && !/Edg|OPR/.test(userAgent);
  if (isIos && installedOnHomeScreen) {
    return 'Go to iPhone Settings → Notifications → Coupon and turn on Allow Notifications.';
  }
  if (isIos) return 'Go to iOS Settings → Safari → Notifications and allow this site.';
  if (isChrome) {
    return 'Click the lock icon in the address bar, set Notifications to "Allow", then reload.';
  }
  return 'Open your browser settings and allow notifications for this site.';
}
