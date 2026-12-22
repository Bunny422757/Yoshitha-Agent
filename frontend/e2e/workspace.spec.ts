import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('signs in, creates an agent through the live API, and signs out on a narrow viewport', async ({ page }) => {
  const { YA_E2E_ORGANIZATION, YA_E2E_EMAIL, YA_E2E_PASSWORD } = process.env
  if (!YA_E2E_ORGANIZATION || !YA_E2E_EMAIL || !YA_E2E_PASSWORD) {
    throw new Error('Provide a synthetic administrator through YA_E2E_ORGANIZATION, YA_E2E_EMAIL and YA_E2E_PASSWORD.')
  }
  const agentName = `Synthetic browser agent ${randomUUID()}`
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.getByLabel('Workspace slug').fill(YA_E2E_ORGANIZATION)
  await page.getByLabel('Email').fill(YA_E2E_EMAIL)
  await page.getByLabel('Password').fill(YA_E2E_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByRole('definition').filter({ hasText: /^Ready$/ })).toHaveCount(2)
  await expect(page.getByRole('definition').filter({ hasText: 'Disabled' })).toBeVisible()
  await expect(page.getByRole('navigation').getByText('Campaigns')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Campaigns' })).toBeVisible()

  await page.getByRole('link', { name: 'AI Agents', exact: true }).click()
  await page.getByRole('button', { name: 'New agent' }).click()
  await page.getByLabel('Agent name').fill(agentName)
  await page.getByLabel('Primary language').selectOption('hi-IN')
  const created = page.waitForResponse((response) => response.url().endsWith('/api/v1/agents') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Create agent' }).click()
  expect((await created).status()).toBe(201)
  await expect(page.getByRole('row').filter({ hasText: agentName })).toContainText('Hindi')
  await page.reload()
  await expect(page.getByRole('row').filter({ hasText: agentName })).toBeVisible()

  await page.getByRole('button', { name: `Configure ${agentName}`, exact: true }).click()
  await page.getByLabel('Business objective').fill('Qualify synthetic property enquiries')
  await page.getByRole('button', { name: 'Save configuration' }).click()
  await expect(page.getByRole('heading', { name: 'Agent configuration' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Contacts and Leads' }).click()
  await page.getByLabel('Lead name').fill('Synthetic lead example')
  await page.getByLabel('Fictional phone number').fill('+12025550199')
  await page.getByRole('combobox', { name: 'Agent', exact: true }).selectOption({ label: agentName })
  await page.getByRole('button', { name: 'Submit test lead' }).click()
  await expect(page.getByRole('status')).toContainText('HTTP 202 · Consent required')
  await page.getByRole('link', { name: 'Usage and Billing' }).click()
  await page.getByRole('button', { name: 'Calculate projection' }).click()
  await expect(page.getByLabel('Cost projection')).toContainText('Contribution margin')
  await page.getByRole('link', { name: 'Campaigns', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Campaign progress' })).toBeVisible()

  await page.setViewportSize({ width: 360, height: 780 })
  await page.getByRole('button', { name: 'Workspace menu' }).click()
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Dashboard', exact: true })).toBeHidden()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByRole('row').filter({ hasText: agentName })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect((await page.request.get('/api/v1/auth/me')).status()).toBe(401)
})
