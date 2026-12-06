import { expect, test } from '@playwright/test'
import type { History } from '../src/speedtest'

test('benchmark UI switches mode, units, language and stays responsive', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/speedtest')
  await expect(page.getByRole('heading', { name: 'Speed Test', level: 1 })).toBeVisible()
  await page.getByRole('button', { name: 'LAN', exact: true }).click()
  await expect(page.getByText('No LAN test server configured')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start test' })).toBeDisabled()
  await page.getByRole('button', { name: 'Internet', exact: true }).click()
  await expect(page.getByLabel('Test server')).toBeVisible()
  await page.getByRole('button', { name: 'MB/s', exact: true }).click()
  await expect(page.getByRole('button', { name: 'MB/s', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('banner').getByLabel('Language').selectOption('zh-Hant')
  await expect(page.getByRole('heading', { name: '網路測速', level: 1 })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
})

test('stream a bounded benchmark, export history, then cancel a job when leaving', async ({ page, request }) => {
  await page.goto('/speedtest')
  await page.getByLabel('Data limit (MiB per direction)').fill('4')
  await page.getByRole('button', { name: 'Start test' }).click()
  await expect.poll(async () => {
    const data = await (await request.get('/api/speedtest/history?mode=tailscale')).json() as History
    return data.tests[0]?.status
  }, { timeout: 22000 }).toBe('completed')
  const result = (await (await request.get('/api/speedtest/history?mode=tailscale')).json() as History).tests[0]
  expect(result.download_bytes).toBeGreaterThan(0)
  expect(result.upload_bytes).toBeGreaterThan(0)
  expect(result.transfer_bytes).toBeLessThanOrEqual(8 * 1024 * 1024)
  expect(result.latency_ms).toBeGreaterThan(0)
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: 'CSV' }).click()
  expect((await download).suggestedFilename()).toBe('littlegateway-speedtests.csv')
  await expect(page.getByRole('button', { name: 'Start test' })).toBeEnabled({ timeout: 30000 })
  await page.getByLabel('Data limit (MiB per direction)').fill('4')
  await page.getByRole('button', { name: 'Start test' }).click()
  await expect(page.getByRole('list', { name: 'Test progress' }).locator('[aria-current="step"]')).toHaveText('Measuring latency')
  await page.getByRole('navigation').getByRole('link', { name: 'Overview' }).click()
  await expect(page.getByRole('heading', { name: 'Overview', level: 1 })).toBeVisible()
  await expect.poll(async () => {
    const data = await (await request.get('/api/speedtest/history?mode=tailscale')).json() as History
    return data.tests[0]?.id !== result.id ? data.tests[0]?.status : undefined
  }, { timeout: 9000 }).toBe('cancelled')
})
