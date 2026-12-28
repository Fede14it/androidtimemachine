import { expect, test } from 'vitest'
import { permissionBadge } from './labels'

test('a missing permission is a warning only when the chosen contents need it', () => {
  expect(permissionBadge('sms', false, ['messages'])[0]).toBe('Non concesso')
  expect(permissionBadge('sms', false, ['dcim'])[0]).toBe('Non serve')
  expect(permissionBadge('sms', true, [])[0]).toBe('Concesso')
  expect(permissionBadge('all_files', false, [])[0]).toBe('Non concesso')
})
