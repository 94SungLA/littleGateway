import { expect, test } from '@playwright/test'

const pages = ['Overview', 'Network', 'Tailscale', 'Traffic', 'Speed Test', 'System', 'Diagnostics', 'Logs', 'Settings']
const layouts = [
  { name: 'desktop', width: 1440, height: 960 },
  { name: 'tablet', width: 820, height: 1000 },
  { name: 'phone', width: 390, height: 844 },
]

for (const layout of layouts) {
  test(`${layout.name} navigation and responsive layouts`, async ({ page }) => {
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await page.setViewportSize(layout)
    await page.goto('/')
    await expect(page.getByText('Live', { exact: true })).toBeVisible()
    const current = page.getByRole('main')
    await expect(current.getByText(/\d+(\.\d+)?%/).first()).toBeVisible()
    for (const label of pages) {
      if (layout.name === 'phone') await page.getByRole('button', { name: 'Open sidebar' }).click()
      await page.getByRole('navigation').getByRole('link', { name: label, exact: true }).click()
      await expect(page.getByRole('heading', { level: 1, name: label })).toBeVisible()
      await expect(page.getByRole('main').getByLabel('Loading')).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
    }
    await page.getByRole('banner').getByLabel('Theme').selectOption('light')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.getByRole('banner').getByLabel('Theme').selectOption('system')
    await page.emulateMedia({ colorScheme: 'light' })
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.getByRole('banner').getByLabel('Language').selectOption('zh-Hant')
    await expect(page.getByRole('heading', { level: 1, name: '設定' })).toBeVisible()
    expect(errors).toEqual([])
  })
}

test('dashboard accurately presents missing data and a restricted diagnostic', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Not verified', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Run diagnostics' }).click()
  await page.getByLabel('Test type').selectOption('ping')
  await expect(page.getByRole('button', { name: 'Run test' })).toBeDisabled()
  await expect(page.getByText('No target is authorized for this test.')).toBeVisible()
  await page.getByLabel('Test type').selectOption('forwarding')
  await page.getByRole('button', { name: 'Run test' }).click()
  await expect(page.getByRole('heading', { name: 'Diagnostic output' })).toBeVisible()
  await expect(page.getByText('0 ms', { exact: true })).toBeVisible()
  await page.goto('/settings')
  await expect(page.getByText('Controls are disabled on this gateway.')).toBeVisible()
})
