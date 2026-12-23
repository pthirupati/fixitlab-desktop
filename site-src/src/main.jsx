import { createRoot } from 'react-dom/client'
import Home from './pages/Home'
import About from './pages/About'
import FAQ from './pages/FAQ'
import Contact from './pages/Contact'
import './styles/index.css'

const PAGES = { index: Home, about: About, faq: FAQ, contact: Contact }
const Current = PAGES[document.body.dataset.page]
createRoot(document.getElementById('root')).render(<Current />)

// The page is empty until React renders, so the browser cannot scroll to /#section by itself.
if (window.location.hash) {
  setTimeout(() => document.getElementById(window.location.hash.slice(1))?.scrollIntoView(), 300)
}
