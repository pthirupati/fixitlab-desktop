import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import '@testing-library/jest-dom/vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import SqlConsole from './SqlConsole'
import SqlResults from './SqlResults'
import SqlSchemaBrowser from './SqlSchemaBrowser'

const codeRun = vi.fn()
vi.mock('../../api/labs', () => ({ labApi: { codeRun: (...a) => codeRun(...a) } }))

afterEach(() => cleanup())

beforeEach(() => {
  codeRun.mockReset()
  window.HTMLElement.prototype.scrollIntoView = vi.fn()
})

describe('SqlResults', () => {
  it('renders a grid with NULL, the engine error and shell output', () => {
    render(<SqlResults dialect="mysql" view="grid" statements={[
      { n: 1, sql: 'SHOW PROCESSLIST', columns: ['Id', 'User'], rows: [[1, 'root'], [2, null]] },
      { n: 2, sql: 'KILL 99', error: 'ERROR 1094 (HY000): Unknown thread id: 99' },
      { n: 3, sql: '\\! tail', shell: true, output: 'a log line', changes: 0 },
    ]} />)
    expect(screen.getByText('root')).toBeInTheDocument()
    expect(screen.getAllByText('NULL').length).toBe(1)
    expect(screen.getByRole('alert')).toHaveTextContent('ERROR 1094 (HY000): Unknown thread id: 99')
    expect(screen.getByText('a log line')).toBeInTheDocument()
    expect(screen.getByText('2 rows in set')).toBeInTheDocument()
  })
  it('renders the client text layout in text view', () => {
    render(<SqlResults dialect="postgresql" view="text" statements={[{ n: 1, sql: 'SELECT 1', columns: ['x'], rows: [[1]] }]} />)
    expect(screen.getByTestId('sql-results-text').textContent).toContain('(1 row)')
  })
})

describe('SqlConsole', () => {
  it('runs a command through code-run with the session replay and keeps what worked', async () => {
    codeRun.mockResolvedValueOnce({ ok: true, statements: [{ n: 1, sql: 'KILL 7', changes: 0, message: 'Query OK, 0 rows affected' }] })
    codeRun.mockResolvedValueOnce({ ok: true, statements: [{ n: 1, sql: 'SHOW PROCESSLIST', columns: ['Id'], rows: [[1]] }] })
    render(<SqlConsole sessionId="s1" dialect="mysql" files={{ 'solution.sql': 'x' }} entrypoint="solution.sql" />)
    const box = screen.getByLabelText('SQL console input')
    fireEvent.change(box, { target: { value: 'KILL 7;' } })
    fireEvent.click(screen.getByLabelText('Run console command'))
    await waitFor(() => expect(codeRun).toHaveBeenCalledTimes(1))
    expect(codeRun.mock.calls[0][1]).toMatchObject({ language: 'sql', console: 'KILL 7;', console_replay: '', include_solution: false })
    await waitFor(() => expect(screen.getByTestId('sql-results-text')).toBeInTheDocument())
    fireEvent.change(box, { target: { value: 'SHOW PROCESSLIST;' } })
    fireEvent.click(screen.getByLabelText('Run console command'))
    await waitFor(() => expect(codeRun).toHaveBeenCalledTimes(2))
    expect(codeRun.mock.calls[1][1].console_replay).toBe('KILL 7;')
  })
  it('does not replay a command that failed, and shows the request error', async () => {
    codeRun.mockResolvedValueOnce({ ok: false, statements: [{ n: 1, sql: 'NOPE', error: 'ERROR 1064 (42000): syntax' }] })
    codeRun.mockRejectedValueOnce(new Error('network down'))
    render(<SqlConsole sessionId="s1" dialect="mysql" files={{}} entrypoint="solution.sql" />)
    const box = screen.getByLabelText('SQL console input')
    fireEvent.change(box, { target: { value: 'NOPE;' } })
    fireEvent.click(screen.getByLabelText('Run console command'))
    await waitFor(() => expect(codeRun).toHaveBeenCalledTimes(1))
    fireEvent.change(box, { target: { value: 'SELECT 1;' } })
    fireEvent.click(screen.getByLabelText('Run console command'))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('network down'))
    expect(codeRun.mock.calls[1][1].console_replay).toBe('')
  })
})

describe('SqlSchemaBrowser', () => {
  it('lists tables with row counts, expands columns and previews a table', () => {
    const onPreview = vi.fn()
    render(<SqlSchemaBrowser dialect="postgresql" onPreview={onPreview} schema={[
      { name: 'orders', kind: 'table', rows: 3, columns: [{ name: 'id', type: 'integer', pk: true, notnull: true }, { name: 'total', type: 'integer', pk: false, notnull: false }], indexes: [{ name: 'idx_o', unique: false, columns: ['total'] }] },
    ]} />)
    expect(screen.getByText('orders')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Expand orders'))
    expect(screen.getByText('idx_o')).toBeInTheDocument()
    fireEvent.click(screen.getByTitle('Preview orders'))
    expect(onPreview).toHaveBeenCalledWith('orders')
  })
})
