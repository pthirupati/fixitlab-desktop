// Vitest 5 leaves jsdom's storage as getter-only properties of the global object. Tests that put an in-memory
// store in its place (before the modules that read it at import time are loaded) need to be able to assign it.
if (typeof window !== 'undefined') {
  for (const name of ['localStorage', 'sessionStorage']) {
    Object.defineProperty(globalThis, name, { value: window[name], writable: true, configurable: true })
  }
}
