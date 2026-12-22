// Tiny external store for live (interim) caption text.
//
// Interim STT results arrive roughly per recognised word. Holding them in React
// state at the room level re-rendered a ~2.8k-line component (and its whole
// transcript list) several times a second. Subscribers here are leaf
// components only; the room never re-renders because of an interim result.
import { useSyncExternalStore } from 'react'

export function createStore(initial = null, equals = Object.is) {
  let value = initial
  const subs = new Set()
  return {
    get: () => value,
    set(next) {
      if (equals(next, value)) return
      value = next
      subs.forEach((fn) => fn())
    },
    subscribe(fn) { subs.add(fn); return () => subs.delete(fn) },
  }
}

export const createInterimStore = () => createStore('', (a, b) => (a || '') === (b || ''))

/** Subscribe a leaf component to a store; the parent never re-renders for it. */
export function useStoreValue(store, serverValue = null) {
  return useSyncExternalStore(store.subscribe, store.get, () => serverValue)
}

export function useInterimText(store) {
  return useStoreValue(store, '') || ''
}
