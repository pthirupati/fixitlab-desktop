import { describe, it, expect } from 'vitest'
import reset from './ResetPassword.jsx?raw'
import register from './Register.jsx?raw'

// The server enforces MinimumLengthValidator(min_length=10) (backend/config/settings.py). A form that accepts 8 sends a
// request that is guaranteed to be rejected, with a confusing server-side message.
describe('password length in the auth forms matches the server policy (10)', () => {
  it('ResetPassword enforces 10 in code and in both inputs', () => {
    expect(reset).toMatch(/password\.length < 10/)
    expect((reset.match(/minLength=\{10\}/g) || []).length).toBe(2)
    expect(reset).not.toMatch(/minLength=\{8\}|length < 8/)
  })
  it('Register enforces 10', () => {
    expect(register).toMatch(/password\.length < 10/)
    expect(register).not.toMatch(/password\.length < 8/)
  })
})
