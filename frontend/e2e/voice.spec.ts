import { mkdirSync, writeFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

async function openPlayground(page: Page, mode: 'mock' | 'live-fixture' = 'mock') {
  const { YA_E2E_ORGANIZATION, YA_E2E_EMAIL, YA_E2E_PASSWORD } = process.env
  if (!YA_E2E_ORGANIZATION || !YA_E2E_EMAIL || !YA_E2E_PASSWORD) throw new Error('Provide a synthetic E2E administrator.')
  await page.goto('/#voice', { waitUntil: 'commit' })
  await page.getByLabel('Workspace slug').fill(YA_E2E_ORGANIZATION)
  await page.getByLabel('Email').fill(YA_E2E_EMAIL)
  await page.getByLabel('Password').fill(YA_E2E_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Voice Playground' })).toBeVisible()
  if (mode === 'mock') await expect(page.getByText('Mock providers', { exact: true })).toBeVisible()
}

test('explains the offline live-pilot layout and requires consent before microphone access', async ({ page }) => {
  await page.route('**/api/v1/voice/options', route => route.fulfill({ json: {
    mode: 'live', enabled: true, llm_provider: 'local', provider_availability: 'configured',
    stt_model: 'saaras:v4', tts_model: 'bulbul:v4-flash',
    duration_seconds: 180, languages: ['te-IN', 'hi-IN', 'en-IN'], voices: ['Telugu conversation', 'Hindi customer care'],
  } }))
  await openPlayground(page, 'live-fixture')
  await expect(page.getByText('Live pilot · Sarvam speech · Local grounded responses')).toBeVisible()
  await expect(page.getByText('saaras:v4 · bulbul:v4-flash', { exact: false })).toBeVisible()
  const start = page.getByRole('button', { name: 'Start conversation', exact: true })
  await expect(start).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Start with simulated input' })).toHaveCount(0)
  await page.getByRole('checkbox', { name: /agree to send audio to Sarvam/ }).check()
  await expect(start).toBeEnabled()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const evidence = process.env.YA_E2E_VOICE_EVIDENCE
  if (evidence) {
    mkdirSync(evidence, { recursive: true })
    await page.getByRole('checkbox', { name: /agree to send audio to Sarvam/ }).uncheck()
    await page.evaluate(() => {
      const label = document.createElement('div')
      label.style.cssText = 'padding: .65rem 1rem; background: #fdf3d8; color: #432b06; font: 600 .875rem system-ui'
      label.textContent = 'OFFLINE UI FIXTURE · No provider connected'
      document.body.prepend(label)
    })
    await page.screenshot({ path: `${evidence}/voice-playground-offline-pilot.png`, fullPage: true })
  }
})

test('sustains twenty simulated turns and switches languages in the browser', async ({ page }) => {
  test.setTimeout(60_000)
  await openPlayground(page)
  await page.getByLabel('Language', { exact: true }).selectOption('auto')
  await page.getByRole('button', { name: 'Start with simulated input' }).click()
  const transcript = page.getByRole('log')
  await expect(transcript.getByText('నమస్కారం', { exact: false })).toBeVisible()
  await expect(page.getByText('Waiting', { exact: true })).toBeVisible()
  const timings: number[] = []
  for (let i = 0; i < 20; i++) {
    const examples = ['Please speak Hindi', 'Please continue in English', 'తెలుగులో మాట్లాడండి.', 'What is the current price?']
    await page.getByLabel('Simulated utterance').fill(examples[i % examples.length])
    await page.getByRole('button', { name: 'Send utterance' }).click()
    await expect(transcript.locator('article.assistant')).toHaveCount(i + 2)
    await expect(page.getByText('Waiting', { exact: true })).toBeVisible()
    const reading = await page.getByText('Estimated playback onset').locator('..').locator('dd').innerText()
    expect(reading).toMatch(/^\d+ ms$/)
    timings.push(Number.parseInt(reading))
  }
  const assistantTurns = transcript.locator('article.assistant')
  await expect(assistantTurns.nth(1).locator('p')).toHaveAttribute('lang', 'hi-IN')
  await expect(assistantTurns.nth(2).locator('p')).toHaveAttribute('lang', 'en-IN')
  await expect(assistantTurns.nth(3).locator('p')).toHaveAttribute('lang', 'te-IN')
  const evidence = process.env.YA_E2E_VOICE_EVIDENCE
  if (evidence) {
    mkdirSync(evidence, { recursive: true })
    writeFileSync(`${evidence}/simulated-turns.json`, JSON.stringify(timings))
    await page.screenshot({ path: `${evidence}/voice-playground-desktop.png`, fullPage: true })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (evidence) await page.screenshot({ path: `${evidence}/voice-playground-mobile.png`, fullPage: true })
  await page.getByRole('button', { name: 'End conversation' }).click()
  await expect(page.getByText('Completed', { exact: true })).toBeVisible()
})

test('runs microphone PCM through the AudioWorklet and stops playback on barge-in', async ({ page }) => {
  test.setTimeout(60_000)
  await page.addInitScript(() => {
    let source: AudioContext | undefined
    navigator.mediaDevices.getUserMedia = async () => {
      source = new AudioContext()
      await source.resume()
      const destination = source.createMediaStreamDestination()
      const tone = source.createOscillator()
      tone.frequency.value = 265
      const gain = source.createGain()
      gain.gain.value = 0
      tone.connect(gain).connect(destination)
      tone.start()
      Object.assign(window, { syntheticSpeech: () => {
        const now = source!.currentTime
        gain.gain.setValueAtTime(.22, now)
        gain.gain.setValueAtTime(0, now + .35)
      } })
      return destination.stream
    }
  })
  await openPlayground(page)
  await page.getByRole('button', { name: 'Start conversation', exact: true }).click()
  await expect(page.getByText('Microphone active', { exact: true })).toBeVisible()
  await expect(page.getByText('Speaking', { exact: true })).toBeVisible()
  await page.evaluate(() => (window as unknown as { syntheticSpeech: () => void }).syntheticSpeech())
  await expect(page.getByRole('log').locator('article.user')).toHaveCount(1)
  const barge = page.getByText('Microphone onset to playback stop').locator('..').locator('dd')
  await expect(barge).toHaveText(/^\d+ ms$/)
  const onset = page.getByText('Estimated playback onset').locator('..').locator('dd')
  await expect(onset).toHaveText(/^\d+ ms$/)
  if (process.env.YA_E2E_VOICE_EVIDENCE) {
    const evidence = process.env.YA_E2E_VOICE_EVIDENCE
    mkdirSync(evidence, { recursive: true })
    writeFileSync(`${evidence}/worklet-turn.json`, JSON.stringify({
      barge_ms: Number.parseInt(await barge.innerText()), response_ms: Number.parseInt(await onset.innerText()),
      stages: await page.getByText('Server STT / LLM / TTS').locator('..').locator('dd').innerText(),
    }))
  }
  await page.getByRole('button', { name: 'Mute', exact: true }).click()
  await expect(page.getByText('Microphone muted', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Unmute', exact: true }).click()
  await expect(page.getByText('Microphone active', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'End conversation' }).click()
  await expect(page.getByText('Completed', { exact: true })).toBeVisible()
})
