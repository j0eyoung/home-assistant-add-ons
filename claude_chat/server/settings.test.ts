import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const dir = path.resolve('data', `settings-test-${process.pid}`)
process.env.DATA_DIR = dir
const { updateSettings, getSettings } = await import('./settings.ts')

test.after(() => fs.rmSync(dir, { recursive: true, force: true }))

test('a phone notify service is kept as a plain service name only', () => {
  assert.equal(updateSettings({ notifyService: 'mobile_app_pixel_9' }).notifyService, 'mobile_app_pixel_9')
  for (const bad of ['../../states/sensor.x', 'mobile_app_x?y=1', 'Mobile App', 42 as any, null as any]) {
    assert.equal(updateSettings({ notifyService: bad }).notifyService, '', String(bad))
  }
})

test('settings are cleaned before they are saved', () => {
  const s = updateSettings({ backupBeforeEdits: 'yes' as any, notifyWhen: 'sometimes' as any, health: { schedule: 'hourly', time: '25:99x', weekday: 9, lastRun: '' } as any })
  assert.equal(s.backupBeforeEdits, false)
  assert.equal(s.notifyWhen, 'away')
  assert.equal(s.health.schedule, 'off')
  assert.equal(s.health.time, '08:00')
  assert.equal(s.health.weekday, 6)
  assert.deepEqual(getSettings(), s)
})
