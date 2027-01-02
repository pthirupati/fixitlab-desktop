import { labApi } from '../../api/labs'
import { retentionApi } from '../../api/retention'

const idOf = (path) => /\/lab\/([^/?#]+)/.exec(path)?.[1]

/**
 * Open a ticket's lab. Starting a lab stops any other that is not paused, so work in progress is paused first:
 * both the shift's other tickets and the lab on screen.
 */
export async function takeTicket(item, navigate, pathname = '') {
  const { shift } = await retentionApi.shift()
  const busy = new Set((shift?.items || []).filter((i) => i.status === 'working' && i.key !== item.key).map((i) => i.session_id))
  const current = idOf(pathname)
  if (current && current !== item.session_id) busy.add(current)
  for (const id of busy) await labApi.pauseLab(id)
  const id = item.session_id && (item.status === 'working' || item.status === 'paused')
    ? item.session_id
    : (await labApi.startLab(item.scenario_id)).id
  navigate(`/lab/${id}`)
}
