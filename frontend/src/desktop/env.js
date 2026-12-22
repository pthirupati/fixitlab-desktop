// Build-time switch. `vite build --config vite.desktop.config.js` sets VITE_DESKTOP=1;
// the server build leaves it unset, so every desktop branch below is dead-code
// eliminated there and the hosted app behaves exactly as before.
export const IS_DESKTOP = import.meta.env.VITE_DESKTOP === '1'
