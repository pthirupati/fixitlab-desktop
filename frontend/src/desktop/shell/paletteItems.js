import { projectApi } from '../../api/projects'
import { tutorialApi } from '../../api/tutorials'
import { certApi } from '../../api/certifications'
import { playgroundApi } from '../../api/playgrounds'
import { scenarioApi } from '../../api/scenarios'

const asList = (data, key) => (Array.isArray(data) ? data : (data?.[key] ?? []))

/** Screens and settings that have no list to fetch: [title, address, extra words]. */
const PAGES = [
  ['Home', '/'], ['Dashboard', '/dashboard'], ['Technologies', '/technologies'], ['Scenarios (all labs)', '/scenarios', 'lab'],
  ['Learning Paths', '/journeys', 'journey'], ['Tutorials', '/tutorials', 'lesson course'], ['Interactive lessons', '/tutorials/learn', 'lesson'], ['Projects', '/projects', 'capstone'], ['Command drills', '/drills', 'repeat practice shell exercises'],
  ['Workspaces', '/workspaces', 'files folder'], ['Playgrounds', '/playgrounds'], ['Real Linux', '/real-linux', 'alpine shell vm emulator'], ['Technologies: Kubernetes cluster', '/kubernetes', 'k8s'],
  ['Lab consoles', '/simulators', 'simulator'], ['Certifications', '/certifications', 'exam'], ['Question banks', '/question-bank', 'quiz pack import editor practice'], ['Interviews', '/interviews', 'mock'],
  ['Achievements and certificates', '/achievements'], ['Bookmarks', '/bookmarks'], ['Ticket Board', '/jira'], ['Team chat', '/team-chat', 'teams channel storage network backup'],
  ['Company CMDB', '/cmdb'], ['Datacenters', '/datacenter-estate'], ['Service Operations', '/service-operations', 'incident alert asset release sla drill'], ['Notes', '/notes'], ['Notifications', '/notifications'], ['Lab History', '/lab-history', 'replay resume paused'], ['Shift mode', '/shift', 'queue pager handover'], ['Skill map', '/skills', 'progress job ready'], ['Incidents handled', '/handled', 'export summary'], ['Profile and name', '/profile', 'account'],
  ['Settings and updates', '/desktop', 'text size accessibility backup restore erase delete data ai model ollama storage downloads diagnostics'],
  ['Support', '/support', 'help problem'], ['FAQ', '/faq', 'help questions'], ['About', '/about', 'version'],
  ['Terms', '/terms'], ['Privacy', '/privacy'],
].map(([title, to, words = '']) => ({ kind: 'Page', title, to, text: `${title} ${words}` }))

const source = (load, map) => Promise.resolve().then(load).then((d) => d.map(map))

/** Everything the palette can jump to except labs, which are searched as you type. */
export async function loadPaletteItems() {
  const lists = await Promise.allSettled([
    source(() => scenarioApi.getTechnologies().then((d) => asList(d, 'technologies')),
      (t) => ({ kind: 'Technology', title: t.name, to: `/technologies/${t.slug}`, text: t.name })),
    source(() => tutorialApi.list().then((d) => asList(d, 'tutorials')),
      (t) => ({ kind: 'Tutorial', title: t.title, to: `/tutorials/${t.slug}`, text: `${t.title} ${t.topic ?? ''}` })),
    source(() => projectApi.list().then((d) => asList(d, 'projects')),
      (p) => ({ kind: 'Project', title: p.title, to: `/projects/${p.slug}`, text: p.title })),
    source(() => certApi.list().then((d) => asList(d, 'tracks')),
      (c) => ({ kind: 'Certification', title: c.name, to: `/certifications/${c.slug}`, text: `${c.name} ${c.code}` })),
    source(() => playgroundApi.list().then((d) => asList(d, 'playgrounds')),
      (p) => ({
        kind: 'Playground',
        title: p.name,
        // Guided-lab playgrounds open their scenario, as on the Playgrounds page.
        to: p.kind === 'lab_link'
          ? (p.scenario_slug ? `/scenarios/${p.scenario_slug}` : '/scenarios')
          : `/playgrounds/${p.slug}`,
        text: `${p.name} playground`,
      })),
  ])
  return [...PAGES, ...lists.flatMap((l) => l.value ?? [])]
}

export function filterItems(items, query, limit = 30) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  return items.filter((i) => words.every((w) => i.text.toLowerCase().includes(w))).slice(0, limit)
}
