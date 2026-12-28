/** The cloud provider's view of a managed cluster (EKS, AKS, GKE). Read only: changes are made with aws, az or gcloud in the terminal. */
function K8sCloudView({ cloud }) {
  const cluster = cloud.cluster
  const table = (title, head, rows, empty) => (
    <section className="bg-white border border-slate-200 rounded p-3">
      <h3 className="text-sm font-semibold mb-2">{title}</h3>
      {rows.length === 0 ? <p className="text-xs text-slate-500">{empty}</p> : (
        <table className="w-full text-xs">
          <thead><tr className="text-left text-slate-500">{head.map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row[0]} className="border-t border-slate-100">
                {row.map((cell, i) => <td key={head[i]} className="py-1 pr-3 break-all">{cell}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
  return (
    <div className="space-y-3 mt-3" data-testid="k8s-cloud">
      <p className="text-xs text-slate-500">
        {cloud.title}, simulated account. Read only: make changes with the provider CLI in the terminal.
      </p>
      {table('Cluster', ['Name', 'Region', 'Version', 'Status'],
        cluster ? [[cluster.name, cluster.region, cluster.version, cluster.status]] : [], 'No cluster yet.')}
      {table('Node pools', ['Name', 'Size', 'Nodes', 'Version', 'Status'],
        (cloud.pools || []).map((p) => [p.name, p.size, p.count, p.version, p.status]), 'No node pools.')}
      {table('Access', ['Identity', 'Level', 'Granted by'],
        (cloud.access || []).map((a) => [a.principal, a.level || 'none', (a.policies || []).join(', ')]), 'No access grants.')}
      {table('Add-ons', ['Name'], (cloud.addons || []).map((a) => [a]), 'No add-ons installed.')}
    </div>
  )
}

export default K8sCloudView
