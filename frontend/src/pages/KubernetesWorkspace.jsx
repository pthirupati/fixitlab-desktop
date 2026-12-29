import K8sConsole from '../components/k8s/K8sConsole'
import { WORKSPACE_ID } from '../api/k8s'
import DirectorySignIn from '../components/k8s/DirectorySignIn'

const SCENARIO = { slug: '', title: 'Your own cluster (simulated)' }

/** The learner's own simulated cluster: kept between visits, not graded. */
export default function KubernetesWorkspace() {
  return (
    <div className="min-h-[560px]" style={{ height: 'calc(100dvh - 110px)' }} data-testid="k8s-workspace">
      <DirectorySignIn />
      <K8sConsole sessionId={WORKSPACE_ID} scenario={SCENARIO} embedded />
    </div>
  )
}
