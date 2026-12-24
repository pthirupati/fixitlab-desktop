// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import HeardPanel from './HeardPanel'
import TurnStatus from './TurnStatus'
import VoiceProblemBanner from './VoiceProblemBanner'
import InterviewerTile from './InterviewerTile'
import { CandidateCaption } from './LiveCaptions'
import { createInterimStore, createStore } from '../../../hooks/interview/interimStore'
import { describeVoiceFailure } from '../../../hooks/interview/voiceFailure'

afterEach(cleanup)

describe('HeardPanel', () => {
  it('renders nothing when the backend sends no answer_summary (v1 engine)', () => {
    const { container } = render(<HeardPanel items={[]} />)
    expect(container.innerHTML).toBe('')
    const { container: c2 } = render(<HeardPanel items={[{ id: 'a', summary: '' }]} />)
    expect(c2.innerHTML).toBe('')
  })
  it('shows the latest summary and keeps earlier ones collapsed', () => {
    render(<HeardPanel personaName="Priya Nair" items={[{ id: '1', summary: 'Led the Kafka migration.' }, { id: '2', summary: 'Cut lag by 40 percent.' }]} />)
    expect(screen.getByText('What I heard')).toBeTruthy()
    expect(screen.getByText('Cut lag by 40 percent.')).toBeTruthy()
    expect(screen.getByText(/Earlier answers \(1\)/)).toBeTruthy()
  })
})

describe('TurnStatus', () => {
  const stores = () => ({ countdownStore: createStore(null), interimStore: createInterimStore() })
  it('shows whose turn it is and offers "I\'m still thinking" only on the candidate turn', () => {
    const onHold = vi.fn()
    const { rerender } = render(<TurnStatus phase="interviewer_speaking" personaName="Priya Nair" {...stores()} onHold={onHold} />)
    expect(screen.getByText(/Priya is speaking/)).toBeTruthy()
    expect(screen.queryByText(/still thinking/)).toBeNull()
    rerender(<TurnStatus phase="candidate_turn" personaName="Priya Nair" {...stores()} onHold={onHold} />)
    fireEvent.click(screen.getByText(/still thinking/))
    expect(onHold).toHaveBeenCalled()
  })
  it('reserves space for the thinking state ("writing notes")', () => {
    render(<TurnStatus phase="interviewer_thinking" personaName="Priya Nair" {...stores()} />)
    expect(screen.getByText(/Priya is writing notes/)).toBeTruthy()
  })
  it('shows push-to-talk guidance', () => {
    render(<TurnStatus phase="candidate_turn" mode="push_to_talk" {...stores()} />)
    expect(screen.getByText(/Hold Space/)).toBeTruthy()
  })
  it('after a long silence offers repeat / rephrase / move on, wired to handlers', () => {
    const h = { onRepeat: vi.fn(), onRephrase: vi.fn(), onMoveOn: vi.fn() }
    render(<TurnStatus phase="candidate_turn" silencePrompt="offer" {...stores()} {...h} />)
    fireEvent.click(screen.getByText(/repeated the question/))
    fireEvent.click(screen.getByText(/asked it another way/))
    fireEvent.click(screen.getByText(/moved on/))
    expect(h.onRepeat).toHaveBeenCalled(); expect(h.onRephrase).toHaveBeenCalled(); expect(h.onMoveOn).toHaveBeenCalled()
  })
  it('shows the held state and a way out', () => {
    const onRelease = vi.fn()
    render(<TurnStatus phase="candidate_thinking" held {...stores()} onRelease={onRelease} />)
    fireEvent.click(screen.getByText(/I'm ready/))
    expect(onRelease).toHaveBeenCalled()
  })
})

describe('VoiceProblemBanner', () => {
  it('offers spoken recoveries only, never typing', () => {
    const onRetry = vi.fn(); const onRepeat = vi.fn(); const onDevice = vi.fn()
    const { rerender } = render(<VoiceProblemBanner problem={describeVoiceFailure({ error_code: 'not-allowed' })} onRetry={onRetry} onDevice={onDevice} onDismiss={() => {}} />)
    expect(screen.getByRole('alert').textContent).toMatch(/blocked/i)
    expect(screen.queryByText(/type/i)).toBeNull()
    fireEvent.click(screen.getByText(/Try again/)); fireEvent.click(screen.getByText(/Check microphone/))
    expect(onRetry).toHaveBeenCalled(); expect(onDevice).toHaveBeenCalled()
    rerender(<VoiceProblemBanner problem={describeVoiceFailure({ error_code: 'stt_unavailable' })} onRepeat={onRepeat} onDismiss={() => {}} />)
    fireEvent.click(screen.getByText(/Repeat the question/))
    expect(onRepeat).toHaveBeenCalled()
  })
  it('renders nothing without a problem', () => {
    const { container } = render(<VoiceProblemBanner problem={null} />)
    expect(container.innerHTML).toBe('')
  })
})

describe('InterviewerTile', () => {
  it('shows name, role, round + stage and the notes state', () => {
    render(<InterviewerTile name="Priya Nair" title="Engineering Manager" phase="interviewer_thinking" stage="core" roundKind="system_design" />)
    expect(screen.getByText('Engineering Manager')).toBeTruthy()
    expect(screen.getByTestId('stage-chip').textContent).toBe('System design · Core questions')
    expect(screen.getAllByText(/Priya is writing notes/).length).toBeGreaterThan(0)
  })
  it('adds the interviewer\'s remaining question time when the backend supplies it', () => {
    render(<InterviewerTile name="Priya Nair" phase="idle" stage="core" planMinutesLeft={25} />)
    expect(screen.getByTestId('stage-chip').textContent).toBe('Core questions \u00b7 ~25m of questions left')
  })
  it('falls back to the round title when the backend sends no stage/round_kind', () => {
    render(<InterviewerTile name="Priya Nair" roundTitle="Backend round" phase="idle" />)
    expect(screen.getByTestId('stage-chip').textContent).toBe('Backend round')
  })
})

describe('CandidateCaption', () => {
  it('updates from the store without a parent re-render and is a polite live region', () => {
    const store = createInterimStore()
    render(<CandidateCaption store={store} active />)
    expect(screen.queryByText('hello')).toBeNull()
    act(() => { store.set('hello') })
    const el = screen.getByText('hello')
    expect(el.getAttribute('aria-live')).toBe('polite')
    expect(el.getAttribute('aria-atomic')).toBe('false')
  })
})
