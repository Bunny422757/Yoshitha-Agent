import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('reviews a synthetic document and retrieves approved evidence on desktop and mobile', async ({ page }) => {
  const { YA_E2E_ORGANIZATION, YA_E2E_EMAIL, YA_E2E_PASSWORD, YA_E2E_KNOWLEDGE_EVIDENCE } = process.env
  if (!YA_E2E_ORGANIZATION || !YA_E2E_EMAIL || !YA_E2E_PASSWORD) throw new Error('Configure a synthetic test administrator.')
  const name = 'Synthetic Project ' + randomUUID().slice(0, 6)
  await page.goto('/')
  await page.getByLabel('Workspace slug').fill(YA_E2E_ORGANIZATION)
  await page.getByLabel('Email').fill(YA_E2E_EMAIL)
  await page.getByLabel('Password').fill(YA_E2E_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('link', { name: 'Knowledge Base', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Knowledge Base' })).toBeVisible()
  await page.getByLabel('File').setInputFiles({
    name: name + '.txt', mimeType: 'text/plain',
    buffer: Buffer.from('# Amenities\nSynthetic fixture: a shaded walking loop and a butterfly garden.\n# Location\nSynthetic fixture: Meadow Borough.'),
  })
  await page.getByRole('button', { name: 'Upload for review' }).click()
  await expect(page.getByRole('region', { name: 'Document preview' })).toContainText('butterfly garden')
  await page.getByRole('button', { name: 'Submit for review' }).click()
  await page.getByRole('button', { name: 'Approve document' }).click()
  await expect(page.getByRole('region', { name: 'Document preview' })).toContainText('approved')
  await page.getByRole('button', { name: 'Projects', exact: true }).click()
  await page.getByRole('button', { name: 'Add verified project' }).click()
  await page.getByLabel('Project name').fill(name)
  await page.getByLabel('Region', { exact: true }).fill('Meadow Borough')
  await page.getByLabel('Approved source document').selectOption({ label: name + '.txt · v1' })
  await page.getByRole('button', { name: 'Save verified project' }).click()
  await expect(page.getByRole('button', { name, exact: true })).toBeVisible()
  if (YA_E2E_KNOWLEDGE_EVIDENCE) await page.screenshot({ path: YA_E2E_KNOWLEDGE_EVIDENCE + '/knowledge-base.png', fullPage: true })

  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('link', { name: 'Retrieval Playground' }).click()
  await page.getByLabel('Customer query').fill('What amenities are there at ' + name + '?')
  await page.getByRole('button', { name: 'Run retrieval' }).click()
  await expect(page.locator('.knowledge-answer')).toContainText('butterfly garden')
  await expect(page.getByRole('heading', { name: 'Citations' })).toBeVisible()
  if (YA_E2E_KNOWLEDGE_EVIDENCE) await page.screenshot({ path: YA_E2E_KNOWLEDGE_EVIDENCE + '/retrieval-playground.png', fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('heading', { name: 'Retrieval Playground' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (YA_E2E_KNOWLEDGE_EVIDENCE) await page.screenshot({ path: YA_E2E_KNOWLEDGE_EVIDENCE + '/retrieval-mobile.png', fullPage: true })
  await page.getByLabel('Customer query').fill('What is the current price at ' + name + '?')
  await page.getByRole('button', { name: 'Run retrieval' }).click()
  await expect(page.locator('.knowledge-answer')).toContainText('confirmed information')
})
