import { expect, test } from '@playwright/test';

const viewports = [360, 390, 768, 1280, 1440];

for (const width of viewports) {
  test(`landing page fits a ${width}px viewport`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /discover the story behind every image/i })).toBeVisible();
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
    await expect(page.getByRole('button', { name: /start image analysis/i })).toBeVisible();
  });
}
