// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { JobDataComponent } from './PeopleSoftFluidViews'

afterEach(cleanup)

describe('Job Data', () => {
  it('offers only controls that do something: the tabs and Save', () => {
    const onSave = vi.fn()
    render(<JobDataComponent profile={{}} oprid="PS" onSave={onSave} />)
    for (const name of ['Previous employee', 'Next employee', 'Department prompt', 'Add']) {
      expect(screen.queryByRole('button', { name })).toBeNull()
    }
    fireEvent.click(screen.getByRole('button', { name: 'Payroll' }))
    expect(screen.getByText('Pay Group')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Save/ }))
    expect(onSave).toHaveBeenCalled()
  })
})
