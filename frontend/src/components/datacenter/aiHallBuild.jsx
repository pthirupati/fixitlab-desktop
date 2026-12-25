// The build-and-grow game: supplier, loading dock, staging bench, your racks and your customers.
const need = (needs) => Object.entries(needs).map(([k, n]) => `${n} ${k}`).join(' + ')

/** The next thing worth doing, so a new player is never staring at an empty room. */
export function nextStep(colo) {
  const items = colo.items
  const has = (item) => items.some((i) => i.item === item)
  if (colo.orders.some((o) => o.arrived)) return 'A delivery is at the loading dock: receive it.'
  if (!Object.keys(colo.racks).length) return has('rack') ? 'Place your rack kit in an empty bay.' : 'Order a rack from the supplier.'
  if (!has('switch')) return 'Order an access switch: servers reach customers through it.'
  if (!items.some((i) => i.kind === 'server')) return 'Order a Wren web node, power cords, patch cables and a fibre uplink.'
  if (items.some((i) => i.state === 'new')) return 'Burn the new server in on the staging bench.'
  if (items.some((i) => i.state === 'ready' && !i.bay && i.kind !== 'rack')) return 'Carry the hardware to a rack (pick it up, then click the rack).'
  const down = items.find((i) => i.bay && i.problem)
  if (down) return `${down.name}: ${down.problem}.`
  if (!colo.contracts.some((c) => c.signed)) return 'Sign a customer you can serve.'
  return 'Earning. Add capacity, cooling and a second power feed, then win bigger customers.'
}

function Machine({ item, colo, send, busy, carrying, setCarrying }) {
  const cable = (kind, extra) => send('cable', { id: item.id, cable: kind, ...extra })
  return (
    <div className="aih-machine" data-testid={`aih-item-${item.id}`}>
      <b>{item.name}</b>{' '}
      <span className={`aih-badge ${item.online ? 'up' : ''}`}>
        {item.bay ? (item.online ? 'serving' : item.kind === 'switch' && !item.problem ? 'up' : 'not serving') : item.state === 'burning' ? 'burning in' : item.state === 'new' ? 'needs burn-in' : 'in store'}
      </span>
      <div className="aih-hint">{item.bay ? `${item.bay} U${item.u} · feeds ${item.feeds.join('+') || 'none'}${item.problem ? ` · ${item.problem}` : ''}` : item.units ? `${item.units}U · ${item.watts} W` : ''}</div>
      <div className="aih-row">
        {!item.bay && item.state === 'new' && <button type="button" disabled={busy} onClick={() => send('burnin', { id: item.id })}>Burn in</button>}
        {!item.bay && item.state === 'ready' && item.kind !== 'rack' && (
          <>
            <button type="button" aria-pressed={carrying === item.id} onClick={() => setCarrying(carrying === item.id ? null : item.id)}>
              {carrying === item.id ? 'Put down' : 'Pick up'}
            </button>
            {Object.keys(colo.racks).map((bay) => (
              <button type="button" key={bay} disabled={busy} onClick={() => send('mount', { id: item.id, bay })}>Rack in {bay}</button>
            ))}
          </>
        )}
        {item.bay && (
          <>
            {['A', 'B'].filter((f) => !item.feeds.includes(f)).map((f) => (
              <button type="button" key={f} disabled={busy} onClick={() => cable('power', { feed: f })}>Cord to feed {f}</button>
            ))}
            {item.kind === 'server' && !item.uplink && <button type="button" disabled={busy} onClick={() => cable('net')}>Patch to switch</button>}
            {item.kind === 'switch' && !item.fibre && <button type="button" disabled={busy} onClick={() => cable('fibre')}>Run fibre uplink</button>}
            <button type="button" disabled={busy} onClick={() => send('power', { id: item.id, on: !item.on })}>{item.on ? 'Switch off' : 'Switch on'}</button>
            {item.failed && <button type="button" disabled={busy} onClick={() => send('repair', { id: item.id })}>Swap the fan ({colo.fankits} kits)</button>}
            {item.uplink > 0 && <button type="button" disabled={busy} onClick={() => send('uncable', { id: item.id, cable: 'net' })}>Pull patch</button>}
            {item.fibre && <button type="button" disabled={busy} onClick={() => send('uncable', { id: item.id, cable: 'fibre' })}>Pull fibre</button>}
            {item.feeds.length > 0 && <button type="button" disabled={busy} onClick={() => send('uncable', { id: item.id, cable: 'power' })}>Pull a cord</button>}
            <button type="button" disabled={busy} onClick={() => send('unmount', { id: item.id })}>Unrack</button>
          </>
        )}
        {!item.bay && <button type="button" disabled={busy} onClick={() => send('sell', { id: item.id })}>Sell</button>}
      </div>
    </div>
  )
}

export function BuildPanel({ hall, act, busy, carrying, setCarrying }) {
  const colo = hall.colo
  if (!colo) return <p>The build mode is not available in this session.</p>
  const send = (op, payload = {}) => act(`aihall_build_${op}`, payload)
  const arrived = colo.orders.filter((o) => o.arrived).length
  const freeBay = colo.bays.find((b) => !colo.racks[b])
  const kit = colo.items.some((i) => i.item === 'rack')
  return (
    <div data-testid="aih-build">
      <p className="aih-wallet">
        <b data-testid="aih-coins">● {colo.coins} coins</b> · {colo.per_hour} an hour · reputation {colo.reputation}
      </p>
      <p data-testid="aih-next" className="aih-next">{nextStep(colo)}</p>
      <p className="aih-hint">Heat {(colo.heat_w / 1000).toFixed(1)} kW of {(colo.cooling_w / 1000).toFixed(1)} kW cooling
        {colo.heat_w > colo.cooling_w && <span className="aih-error"> · overheating: customers pay half</span>}</p>
      <p className="aih-hint">In store: {colo.cables.power} power cords · {colo.cables.patch} patch cables · {colo.cables.fibre} fibre · {colo.fankits} fan kits</p>

      <h4>Loading dock</h4>
      {colo.orders.length === 0 && <p className="aih-hint">No deliveries due.</p>}
      {colo.orders.map((o) => <div key={o.id}>{o.name}: {o.arrived ? 'arrived' : `truck in ${o.eta_seconds} s`}</div>)}
      {arrived > 0 && <button type="button" disabled={busy} onClick={() => send('receive')}>Receive {arrived} deliver{arrived > 1 ? 'ies' : 'y'}</button>}

      {kit && freeBay && (
        <div className="aih-row">
          <button type="button" disabled={busy} onClick={() => send('rack', { bay: freeBay })}>Stand a rack in bay {freeBay}</button>
          <span className="aih-hint">or click an empty bay in the hall</span>
        </div>
      )}

      {colo.items.some((i) => i.item !== 'rack') && <h4>Your hardware</h4>}
      {colo.items.filter((i) => i.item !== 'rack').map((i) => (
        <Machine key={i.id} item={i} colo={colo} send={send} busy={busy} carrying={carrying} setCarrying={setCarrying} />
      ))}
      {Object.entries(colo.racks).map(([bay, rack]) => (
        <div key={bay} className="aih-unit">
          <span>Rack {bay}{rack.upgraded ? ' · 10 kW feeds' : ' · 5 kW feeds'}</span>
          {rack.tripped
            ? <button type="button" disabled={busy} onClick={() => send('reset_breaker', { bay })}>Reset {bay} breaker</button>
            : !rack.upgraded && <button type="button" disabled={busy} onClick={() => send('buy', { item: 'pdu', bay })}>Upgrade PDUs</button>}
        </div>
      ))}

      <h4>Supplier</h4>
      {colo.catalog.filter((c) => c.id !== 'pdu').map((c) => (
        <div key={c.id} className="aih-unit">
          <span>{c.name}{c.watts > 0 && <small> · {c.units}U {c.watts} W</small>}</span>
          <button type="button" disabled={busy || colo.coins < c.price} aria-label={`Order ${c.name}`} onClick={() => send('buy', { item: c.id })}>{c.price}</button>
        </div>
      ))}
      <button type="button" disabled={busy} onClick={() => send('sidejob')}>Take a side job (only when broke)</button>

      <h4>Customers</h4>
      {colo.contracts.map((c) => (
        <div key={c.id} className="aih-unit">
          <span>{c.name}<small> · {need(c.needs)} · {c.pay}/h{!c.signed && c.reputation > 0 ? ` · needs reputation ${c.reputation}` : ''}</small></span>
          {c.signed && <span className={c.served ? 'aih-ok' : 'aih-error'}>{c.served ? 'served' : 'waiting'}</span>}
          <button type="button" disabled={busy || (!c.signed && colo.reputation < c.reputation)} aria-label={`${c.signed ? 'Cancel' : 'Sign'} ${c.name}`}
            onClick={() => send(c.signed ? 'drop' : 'accept', { contract: c.id })}>{c.signed ? 'Cancel' : 'Sign'}</button>
        </div>
      ))}

      <h4>Goals</h4>
      <ol className="aih-steps">
        {colo.goals.map((g) => <li key={g.id} className={g.done ? 'done' : ''}>{g.text} (+{g.reward})</li>)}
      </ol>
      {colo.events.length > 0 && <details><summary>Business log</summary>{colo.events.map((e, i) => <div key={`${i}${e}`}>{e}</div>)}</details>}
    </div>
  )
}
