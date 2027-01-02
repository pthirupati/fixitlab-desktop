// The chosen role and the one lab to do next in it. A role is a learning path (journey); its labs are already
// ordered from easy to hard, so the next lab is the first one not yet solved.
import { journeyApi } from '../api/journeys'

/** The labs of a path in order, each once. */
export function pathLabs(journey) {
  const seen = new Set()
  return (journey?.steps ?? [])
    .flatMap((step) => (step.kind === 'scenarios' ? step.references ?? [] : []))
    .filter((ref) => ref.resolved !== false && !seen.has(ref.slug) && seen.add(ref.slug))
}

/** { path, lab, position, total, solved }; lab is null once every lab of the path is solved. */
export async function loadNextLab(role) {
  const journey = await journeyApi.detail(role)
  const labs = pathLabs(journey)
  const index = labs.findIndex((l) => !l.completed)
  return {
    path: { slug: journey.slug, title: journey.title, role: journey.role_label },
    lab: index < 0 ? null : labs[index],
    position: index + 1,
    total: labs.length,
    solved: labs.filter((l) => l.completed).length,
  }
}

/** Paths a learner can pick as the job they are working toward: those with at least one step of labs. */
export async function loadRoles() {
  const list = await journeyApi.list()
  return (Array.isArray(list) ? list : []).filter((j) => j.steps?.some((s) => s.kind === 'scenarios'))
}
