import { describe, expect, it } from 'vitest'
import { genderOfCode, pickInterviewerVoice, voiceGate } from './voicePick'

const v = (name, lang) => ({ name, lang, voiceURI: name })
// What a current Mac offers, with the US voice listed first.
const MAC = [v('Samantha', 'en-US'), v('Fred', 'en-US'), v('Daniel', 'en-GB'), v('Rishi', 'en-IN'), v('Lekha', 'hi-IN'), v('Geeta', 'te-IN')]

describe('pickInterviewerVoice', () => {
  it('prefers an Indian English voice of the interviewer\'s gender', () => {
    const picked = pickInterviewerVoice([...MAC, v('Tara', 'en-IN')], { gender: 'f' })
    expect(picked.voice.name).toBe('Tara')
    expect(picked).toMatchObject({ indian: true, sameGender: true })
    expect(pickInterviewerVoice(MAC, { gender: 'm' }).voice.name).toBe('Rishi')
  })

  it('takes an Indian woman of another language before a man or an American', () => {
    expect(pickInterviewerVoice(MAC, { gender: 'f' }).voice.name).toBe('Lekha')
  })

  it('never takes a man for her while any woman\'s voice exists', () => {
    const picked = pickInterviewerVoice([v('Rishi', 'en-IN'), v('Samantha', 'en-US')], { gender: 'f' })
    expect(picked.voice.name).toBe('Samantha')
    expect(picked.indian).toBe(false)
  })

  it('speaks Hindi and Telugu only with a voice of that language', () => {
    expect(pickInterviewerVoice(MAC, { language: 'te', gender: 'f' }).voice.name).toBe('Geeta')
    expect(pickInterviewerVoice([v('Samantha', 'en-US')], { language: 'hi' })).toBeNull()
  })

  it('reads the gender from the persona\'s voice code', () => {
    expect(['indian-female', 'indian-male', 'US_M_DAVID', undefined].map(genderOfCode)).toEqual(['f', 'm', 'm', 'f'])
  })
})

describe('voiceGate (the desktop lobby)', () => {
  const base = { desktop: true, language: 'en', packReady: false, voiceCode: 'indian-female' }

  it('holds Join rather than use a man\'s or an American voice without consent', () => {
    const gate = voiceGate({ ...base, voices: [v('Samantha', 'en-US'), v('Rishi', 'en-IN')] })
    expect(gate).toEqual({ blocked: true, offer: 'Samantha (en-US)', wrong: 'not an Indian accent' })
    expect(voiceGate({ ...base, voices: [v('Rishi', 'en-IN')] }).wrong).toBe('not a woman\'s voice')
    expect(voiceGate({ ...base, voices: [v('Samantha', 'en-US')], accepted: true }).blocked).toBe(false)
  })

  it('lets the candidate in with the Indian voice installed, or a fitting system voice', () => {
    expect(voiceGate({ ...base, packReady: true, voices: [] }).blocked).toBe(false)
    expect(voiceGate({ ...base, voices: MAC }).blocked).toBe(false)
  })

  it('still needs the download for Hindi and Telugu, and never gates the website', () => {
    expect(voiceGate({ ...base, language: 'hi', voices: MAC, accepted: true }).blocked).toBe(true)
    expect(voiceGate({ ...base, desktop: false, voices: [] }).blocked).toBe(false)
  })
})
