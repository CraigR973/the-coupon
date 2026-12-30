import type { Page } from "@playwright/test";

/**
 * Wait for the route's own fade to end before axe reads a colour. Every route fades in
 * over 220 ms (`page-enter`, on PageTransition's wrapper), and text read part-way through
 * it looks like low contrast.
 *
 * It waits for that fade and nothing else, on purpose. A chip or button that fails
 * contrast while its own colours change (the fault Batch 248 fixed) must still fail the
 * scan, so never widen this to every animation on the page. Call it before a theme flip,
 * not after it, so that nothing comes between the flip and the scan.
 *
 * The wrapper has to be there before "no fade" means anything: a page that has not
 * mounted yet has no fade to find, and would be scanned too soon.
 */
export async function waitForPageFade(page: Page): Promise<void> {
  await page.waitForFunction(() => {
    const wrapper = document.querySelector(".animate-page-enter");
    return (
      wrapper !== null &&
      !wrapper
        .getAnimations()
        .some((animation) => (animation as CSSAnimation).animationName === "page-enter")
    );
  });
}
