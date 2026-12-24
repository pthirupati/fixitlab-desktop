import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

/**
 * Scrolls to top on every route change.
 * Place inside <BrowserRouter>.
 */
export default function ScrollToTop() {
  const { pathname } = useLocation()

  useEffect(() => {
    window.scrollTo(0, 0)
    // The app shell is a fixed-height window: pages scroll inside <main>, not the document.
    document.getElementById('main-content')?.scrollTo(0, 0)
  }, [pathname])

  return null
}
