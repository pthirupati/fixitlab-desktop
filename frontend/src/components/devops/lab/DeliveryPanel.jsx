import { ChevronRight } from 'lucide-react'
import { Card, Empty, Mono, Pill, toneFor } from './ui'

const Step = ({ label, children }) => (
  <div className="min-w-0 flex-1 rounded-md border bg-slate-50 p-2 text-xs" style={{ borderColor: '#d0d7de' }}>
    <p className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
    {children}
  </div>
)

/** Source -> build -> artifact -> deploy -> monitor of each deployment, as the lab's repository, runs, registry and cluster say it is now. */
export default function DeliveryPanel({ view }) {
  const chains = view.delivery || []
  if (!chains.length) return <Empty>Nothing is deployed yet.</Empty>
  return (
    <div className="space-y-3" data-testid="delivery-panel">
      {chains.map((c) => (
        <Card key={`${c.namespace}/${c.name}`} title={<Mono>{c.namespace}/{c.name}</Mono>}
          right={<Pill tone={toneFor(c.monitor.health)} testId={`health-${c.name}`}>{c.monitor.health}</Pill>}>
          <div className="flex flex-col gap-1 lg:flex-row lg:items-stretch">
            <Step label="Source">
              {c.source ? <><Mono>{c.source.sha}</Mono><p className="truncate" title={c.source.message}>{c.source.message}</p></>
                : <p className="text-slate-500">No commit is recorded for this image.</p>}
            </Step>
            <ChevronRight size={14} className="hidden self-center text-slate-400 lg:block" aria-hidden="true" />
            <Step label="Build">
              {c.build ? <p>{c.build.workflow} #{c.build.number}: {c.build.result}</p> : <p className="text-slate-500">No pipeline run for this commit.</p>}
            </Step>
            <ChevronRight size={14} className="hidden self-center text-slate-400 lg:block" aria-hidden="true" />
            <Step label="Artifact">
              <Mono className="break-all">{c.artifact.image}</Mono>
              <p className={c.artifact.in_registry ? 'text-slate-500' : 'text-red-700'}>{c.artifact.in_registry ? c.artifact.digest : 'Not in this registry'}</p>
            </Step>
            <ChevronRight size={14} className="hidden self-center text-slate-400 lg:block" aria-hidden="true" />
            <Step label="Deploy">
              <p>Revision {c.deploy.revision}</p>
              <p>{c.deploy.ready}/{c.deploy.desired} ready</p>
            </Step>
            <ChevronRight size={14} className="hidden self-center text-slate-400 lg:block" aria-hidden="true" />
            <Step label="Monitor">
              <p>{c.monitor.reason || (c.monitor.errors.length ? '' : 'No errors seen')}</p>
              {c.monitor.errors.map((e) => <p key={e} className="text-red-700">{e}</p>)}
            </Step>
          </div>
        </Card>
      ))}
    </div>
  )
}
