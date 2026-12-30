import K8sConsole from '../components/k8s/K8sConsole'
import { WORKSPACE_ID } from '../api/k8s'
import DirectorySignIn from '../components/k8s/DirectorySignIn'
import PageBreadcrumbs from '../components/PageBreadcrumbs'

const SCENARIO = { slug: '', title: 'Your own cluster (simulated)' }

/** The learner's own simulated cluster: kept between visits, not graded. */
export default function KubernetesWorkspace() {
  return (
    <div className="min-h-[560px] flex flex-col" style={{ height: 'calc(100dvh - 110px)' }} data-testid="k8s-workspace">
      <PageBreadcrumbs
        items={[
          { label: 'Technologies', to: '/technologies' },
          { label: 'Kubernetes', to: '/technologies/kubernetes' },
          { label: 'Your own cluster' },
        ]}
      />
      <DirectorySignIn />
      <div className="flex-1 min-h-0">
        <K8sConsole sessionId={WORKSPACE_ID} scenario={SCENARIO} embedded />
      </div>
    </div>
  )
}
