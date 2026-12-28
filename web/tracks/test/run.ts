import { expect, test as base, type Page } from '@playwright/test';

/** `run` calls a function in the page of `page/main.ts`, where `stage` is. An error there fails the test. */
export const test = base.extend<{ run: Page['evaluate'] }>({
  run: async ({ page }, use) => {
    const messages: string[] = [];
    page.on('pageerror', (error) => messages.push(error.message));
    await page.goto('/');
    await page.waitForFunction('window.stage');
    await use(page.evaluate.bind(page) as Page['evaluate']);
    expect(messages).toEqual([]);
  },
});
