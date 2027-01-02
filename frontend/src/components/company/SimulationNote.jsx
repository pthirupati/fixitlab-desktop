/** Said on every company screen: nothing shown or done here touches a real system. */
export default function SimulationNote() {
  return (
    <p className="text-xs text-accent-amber" data-testid="simulation-note">
      Modelled environment: an invented company. Nothing here runs on real infrastructure.
    </p>
  )
}
