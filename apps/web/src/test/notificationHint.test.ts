import { describe, expect, it } from "vitest";
import { blockedNotificationsHint } from "../lib/notificationHint";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15";
const CHROME = "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/131.0 Safari/537.36";
const FIREFOX = "Mozilla/5.0 (Macintosh; rv:133.0) Gecko/20100101 Firefox/133.0";
const EDGE = `${CHROME} Edg/131.0`;

describe("Batch 320: where to unblock notifications", () => {
  it("sends the installed iPhone app to its own notification settings", () => {
    expect(blockedNotificationsHint(IPHONE, true)).toBe(
      "Go to iPhone Settings → Notifications → Coupon and turn on Allow Notifications.",
    );
  });

  it("keeps Safari's settings for an iPhone browser tab", () => {
    expect(blockedNotificationsHint(IPHONE, false)).toBe(
      "Go to iOS Settings → Safari → Notifications and allow this site.",
    );
  });

  it("keeps the address-bar route in Chrome, installed or not", () => {
    expect(blockedNotificationsHint(CHROME, false)).toMatch(/lock icon in the address bar/);
    expect(blockedNotificationsHint(CHROME, true)).toMatch(/lock icon in the address bar/);
  });

  it("keeps the browser's own settings everywhere else, installed or not", () => {
    for (const agent of [FIREFOX, EDGE]) {
      for (const installed of [false, true]) {
        expect(blockedNotificationsHint(agent, installed)).toBe(
          "Open your browser settings and allow notifications for this site.",
        );
      }
    }
  });
});
