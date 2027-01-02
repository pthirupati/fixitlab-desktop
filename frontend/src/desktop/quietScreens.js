// Where a floating card may appear. Lessons, labs, consoles and interviews are left alone: a card in a corner
// covers their controls.
const WORK = /^\/(lab|vmware|session-replay|playgrounds|projects|tutorials)\/|^\/(vmware-sim|kubernetes|real-linux)\b|^\/interviews\/(room|round)\//

export const isWorkScreen = (pathname) => WORK.test(pathname)

/** The update card has its own, shorter list: Home and Settings. */
export const takesUpdateCard = (pathname) => pathname === '/' || pathname === '/desktop'
