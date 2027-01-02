import { useMemo, useState } from 'react'
import { ChevronRight, Users, User, Folder, UserPlus, Search } from 'lucide-react'
import { useOS } from '../store'
import { useCtxMenu, Dialog, Tabs, NotSimButton, MenuBar } from '../ui'
import { pressable } from '../../../../utils/a11y'

export default function ADUC() {
  const os = useOS()
  const ctx = useCtxMenu()
  const [selOU, setSelOU] = useState('Engineering')
  const [expanded, setExpanded] = useState({ 'lab.local': true, Corp: true })
  const [selUser, setSelUser] = useState(null)
  const [wizard, setWizard] = useState(false)
  const [groupWizard, setGroupWizard] = useState(false)
  const [addToGroup, setAddToGroup] = useState(null)
  const [props, setProps] = useState(null)
  const [reset, setReset] = useState(null)
  const [find, setFind] = useState(false)
  const [toast, setToast] = useState(null)

  const showToast = (m) => { setToast(m); setTimeout(() => setToast(null), 2500) }

  const objects = useMemo(() => {
    if (selOU === 'Users') return os.adUsers.filter((u) => u.ou.startsWith('CN=Users'))
    return os.adUsers.filter((u) => u.dept === selOU)
  }, [selOU, os.adUsers])

  const groupsForOU = selOU && selOU !== 'Users' ? os.adGroups.filter((g) => g.name.startsWith(selOU)) : []

  const renderOU = (node, depth = 1) => {
    const kids = node.children || []
    const id = node.name
    return (
      <div key={id}>
        <div className={`winos-tree-row ${selOU === id ? 'sel' : ''}`} style={{ paddingLeft: 8 + depth * 14 }}
          {...pressable(() => { if (node.type === 'ou' || node.type === 'container') setSelOU(id); if (kids.length) setExpanded((x) => ({ ...x, [id]: !x[id] })) })}>
          {kids.length ? <ChevronRight size={12} style={{ transform: expanded[id] ? 'rotate(90deg)' : '' }} /> : <span style={{ width: 12, display: 'inline-block' }} />}
          <Folder size={13} color={node.type === 'ou' ? '#c98a00' : '#999'} /> {node.name}
        </div>
        {expanded[id] && kids.map((c) => renderOU(c, depth + 1))}
      </div>
    )
  }

  const userCtx = (u) => (e) => {
    e.preventDefault(); setSelUser(u.sam)
    const lab = os.labAction
    ctx.open(e.clientX, e.clientY, [
      { label: 'Copy…' },
      { label: 'Add to a group…', onClick: () => setAddToGroup(u) },
      { label: 'Name Mappings…' },
      {
        label: u.enabled ? 'Disable Account' : 'Enable Account',
        onClick: () => {
          os.modifyADUser(u.sam, { enabled: !u.enabled })
          if (lab) lab(u.enabled ? 'disable_ad_user' : 'enable_ad_user', { user: u.sam })
        },
      },
      { label: 'Reset Password…', onClick: () => setReset(u) },
      { label: 'Move…' }, { label: 'Open Home Page' }, { label: 'Send Mail' }, { sep: true },
      {
        label: 'Delete',
        onClick: () => {
          os.deleteADUser(u.sam)
          if (lab) lab('delete_ad_user', { user: u.sam })
        },
      },
      { label: 'Rename' }, { sep: true },
      { label: 'Properties', onClick: () => setProps(u) },
    ])
  }

  return (
    <div className="winos-app">
      <div className="winos-toolbar">
        <MenuBar menus={['File', 'Action', 'View', 'Help']} />
        <span style={{ width: 1, height: 20, background: '#ddd' }} />
        <button className="winos-btn" onClick={() => setWizard(true)}><UserPlus size={13} /> New User</button>
        <button className="winos-btn" onClick={() => setGroupWizard(true)}><Users size={13} /> New Group</button>
        <button className="winos-btn" onClick={() => setFind(true)}><Search size={13} /> Find</button>
        <span style={{ flex: 1 }} />
        <span style={{ fontSize: '0.75rem', color: '#888' }}>{os.adUsers.length} users in directory</span>
      </div>
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 270 }}>
          <div className="winos-tree-row" style={{ fontWeight: 600 }}><Users size={13} /> Active Directory Users and Computers [SERVER01.lab.local]</div>
          <div className="winos-tree-row" style={{ paddingLeft: 22 }}><Search size={12} /> Saved Queries</div>
          {renderOU(os.ouTree)}
        </div>
        <div className="winos-main">
          <table className="winos-table">
            <thead><tr><th style={{ width: '28%' }}>Name</th><th>Type</th><th>Description</th></tr></thead>
            <tbody>
              {groupsForOU.map((g) => (
                <tr key={g.name}><td><Users size={13} /> {g.name}</td><td>Security Group - {g.scope}</td><td>{g.desc}</td></tr>
              ))}
              {objects.map((u) => (
                <tr key={u.sam} className={selUser === u.sam ? 'sel' : ''} {...pressable(() => setSelUser(u.sam), { onDoubleClick: () => setProps(u), role: null })} onContextMenu={userCtx(u)}>
                  <td><span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, opacity: u.enabled ? 1 : 0.5 }}><User size={13} color={u.locked ? '#c42b1c' : '#0078d4'} /> {u.display}{u.locked ? ' 🔒' : ''}{!u.enabled ? ' (disabled)' : ''}</span></td>
                  <td>User</td><td>{u.title}</td>
                </tr>
              ))}
              {objects.length === 0 && groupsForOU.length === 0 && <tr><td colSpan={3} style={{ color: '#888', padding: 14 }}>There are no items to show in this view.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
      <div className="winos-status"><span>{objects.length + groupsForOU.length} object(s)</span><span>lab.local/Corp/{selOU}</span></div>

      {wizard && <NewUserWizard ou={selOU} onClose={() => setWizard(false)} onDone={(n) => showToast(`User "${n}" created.`)} />}
      {groupWizard && <NewGroupWizard ou={selOU} onClose={() => setGroupWizard(false)} onDone={(n) => showToast(`Group "${n}" created.`)} />}
      {addToGroup && <AddToGroupDialog user={addToGroup} onClose={() => setAddToGroup(null)} onDone={(g) => showToast(`Added ${addToGroup.sam} to ${g}.`)} />}
      {props && <UserProps user={props} onClose={() => setProps(null)} />}
      {reset && <ResetDialog user={reset} onClose={() => setReset(null)} onDone={() => showToast(`The password for ${reset.sam} has been changed.`)} />}
      {find && <FindDialog onClose={() => setFind(false)} onOpen={(u) => { setProps(u); setFind(false) }} />}
      {toast && <div style={{ position: 'absolute', bottom: 30, right: 16, background: '#323130', color: '#fff', padding: '10px 16px', borderRadius: 4, fontSize: 12.5, zIndex: 100 }}>{toast}</div>}
    </div>
  )
}

function NewUserWizard({ ou, onClose, onDone }) {
  const os = useOS()
  const [page, setPage] = useState(1)
  const [first, setFirst] = useState('')
  const [last, setLast] = useState('')
  const [sam, setSam] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [opts, setOpts] = useState({ mustChange: true, cantChange: false, neverExpire: false, disabled: false })
  const display = `${first} ${last}`.trim()

  const finish = () => {
    const account = sam || (`${first[0] || ''}${last}`).toLowerCase()
    const user = {
      sam: account, first, last, display, upn: `${account}@lab.local`,
      email: '', dept: ou, title: '', ou: `OU=${ou},OU=Corp,DC=lab,DC=local`, enabled: !opts.disabled, locked: false,
      phone: '', office: '', company: 'Lab Industries', manager: '', employeeId: '',
      groups: ['Domain Users'], pwLastSet: '2024-01-17', lastLogon: 'Never',
    }
    os.createADUser(user)
    if (os.labAction) {
      os.labAction('create_ad_user', {
        name: account,
        display,
        enabled: !opts.disabled,
        ou: user.ou,
        groups: ['Domain Users'],
        must_change_pw: opts.mustChange,
      })
    }
    onDone(display); onClose()
  }

  return (
    <Dialog title="New Object - User" onClose={onClose} width={460}
      footer={<>
        {page > 1 && <button className="winos-btn" onClick={() => setPage(page - 1)}>&lt; Back</button>}
        {page < 3 ? <button className="winos-btn primary" disabled={page === 1 && (!first || !last)} onClick={() => setPage(page + 1)}>Next &gt;</button>
          : <button className="winos-btn primary" onClick={finish}>Finish</button>}
        <button className="winos-btn" onClick={onClose}>Cancel</button>
      </>}>
      <div style={{ fontSize: 12, color: '#666', marginBottom: 10 }}>Create in: lab.local/Corp/{ou}</div>
      {page === 1 && (
        <div className="winos-grid2">
          <span>First name:</span><input aria-label="First name" className="winos-input" value={first} onChange={(e) => { setFirst(e.target.value); setSam((e.target.value[0] || '' + last).toLowerCase() + last.toLowerCase()) }} />
          <span>Last name:</span><input aria-label="Last name" className="winos-input" value={last} onChange={(e) => { setLast(e.target.value); setSam(((first[0] || '') + e.target.value).toLowerCase()) }} />
          <span>Full name:</span><input aria-label="Full name" className="winos-input" value={display} readOnly />
          <span>User logon name:</span><span><input aria-label="User logon name" className="winos-input" value={sam} onChange={(e) => setSam(e.target.value)} style={{ width: 130 }} /> @lab.local</span>
        </div>
      )}
      {page === 2 && (
        <div>
          <div className="winos-grid2" style={{ marginBottom: 12 }}>
            <span>Password:</span><input aria-label="Password" className="winos-input" type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
            <span>Confirm password:</span><input aria-label="Confirm password" className="winos-input" type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
          </div>
          {pw && pw2 && pw !== pw2 && <div style={{ color: '#c42b1c', fontSize: 12, marginBottom: 8 }}>The passwords do not match.</div>}
          {[['mustChange', 'User must change password at next logon'], ['cantChange', 'User cannot change password'], ['neverExpire', 'Password never expires'], ['disabled', 'Account is disabled']].map(([k, l]) => (
            <label key={k} style={{ display: 'block', marginBottom: 4 }}><input type="checkbox" checked={opts[k]} onChange={(e) => setOpts((o) => ({ ...o, [k]: e.target.checked }))} /> {l}</label>
          ))}
        </div>
      )}
      {page === 3 && (
        <div style={{ fontSize: 12.5 }}>
          <p>When you click Finish, the following object will be created:</p>
          <ul style={{ paddingLeft: 18, lineHeight: 1.7 }}>
            <li>Full name: {display}</li>
            <li>User logon name: {sam}@lab.local</li>
            <li>The user {opts.mustChange ? 'must' : 'need not'} change password at next logon.</li>
            {opts.disabled && <li>The account is disabled.</li>}
          </ul>
        </div>
      )}
    </Dialog>
  )
}

function NewGroupWizard({ ou, onClose, onDone }) {
  const os = useOS()
  const [name, setName] = useState('')
  const [scope, setScope] = useState('Global')
  const [category, setCategory] = useState('Security')
  const [desc, setDesc] = useState('')
  const finish = () => {
    const gname = name.trim()
    if (!gname) return
    const group = { name: gname, scope, category, desc }
    os.createADGroup(group)
    if (os.labAction) {
      os.labAction('create_ad_group', { name: gname, scope, category, description: desc, ou })
    }
    onDone(gname)
    onClose()
  }
  return (
    <Dialog title="New Object - Group" onClose={onClose} width={440}
      footer={<><button className="winos-btn primary" disabled={!name.trim()} onClick={finish}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button></>}>
      <div style={{ fontSize: 12, color: '#666', marginBottom: 10 }}>Create in: lab.local/Corp/{ou}</div>
      <div className="winos-grid2" style={{ fontSize: 12.5 }}>
        <span>Group name:</span><input aria-label="Group name" className="winos-input" value={name} onChange={(e) => setName(e.target.value)} />
        <span>Description:</span><input aria-label="Description" className="winos-input" value={desc} onChange={(e) => setDesc(e.target.value)} />
        <span>Group scope:</span>
        <select aria-label="Group scope" className="winos-input" value={scope} onChange={(e) => setScope(e.target.value)}>
          {['DomainLocal', 'Global', 'Universal'].map((o) => <option key={o}>{o}</option>)}
        </select>
        <span>Group type:</span>
        <select aria-label="Group type" className="winos-input" value={category} onChange={(e) => setCategory(e.target.value)}>
          {['Security', 'Distribution'].map((o) => <option key={o}>{o}</option>)}
        </select>
      </div>
    </Dialog>
  )
}

function AddToGroupDialog({ user, onClose, onDone }) {
  const os = useOS()
  const candidates = os.adGroups.map((g) => g.name).filter((g) => !(user.groups || []).includes(g))
  const [group, setGroup] = useState(candidates[0] || '')
  const finish = () => {
    if (!group) return
    os.addGroupMember(user.sam, group)
    if (os.labAction) os.labAction('add_user_to_group', { user: user.sam, group })
    onDone(group)
    onClose()
  }
  return (
    <Dialog title="Select Groups" onClose={onClose} width={420}
      footer={<><button className="winos-btn primary" disabled={!group} onClick={finish}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button></>}>
      <div style={{ fontSize: 12.5, marginBottom: 8 }}>Add {user.display || user.sam} to:</div>
      <select aria-label="Groups to add" className="winos-input" value={group} onChange={(e) => setGroup(e.target.value)} style={{ width: '100%' }}>
        {candidates.map((g) => <option key={g}>{g}</option>)}
      </select>
      {!candidates.length && <div style={{ color: '#888', marginTop: 8, fontSize: 12 }}>This user is already a member of all groups.</div>}
    </Dialog>
  )
}

function ResetDialog({ user, onClose, onDone }) {
  const [pw, setPw] = useState(''); const [pw2, setPw2] = useState('')
  const os = useOS()
  return (
    <Dialog title="Reset Password" onClose={onClose} width={420}
      footer={<><button className="winos-btn primary" disabled={!pw || pw !== pw2} onClick={() => {
        os.modifyADUser(user.sam, { locked: false, pwLastSet: '2024-01-17' })
        if (os.labAction) os.labAction('reset_password', { user: user.sam })
        onDone(); onClose()
      }}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button></>}>
      <div className="winos-grid2" style={{ fontSize: 12.5 }}>
        <span>New password:</span><input aria-label="New password" className="winos-input" type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <span>Confirm password:</span><input aria-label="Confirm password" className="winos-input" type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
      </div>
      <label style={{ display: 'block', marginTop: 10, fontSize: 12.5 }}><input type="checkbox" defaultChecked /> User must change password at next logon</label>
      <label style={{ display: 'block', fontSize: 12.5 }}><input type="checkbox" defaultChecked /> Unlock the user's account</label>
    </Dialog>
  )
}

function FindDialog({ onClose, onOpen }) {
  const os = useOS()
  const [q, setQ] = useState('')
  const results = q ? os.adUsers.filter((u) => u.display.toLowerCase().includes(q.toLowerCase()) || u.sam.toLowerCase().includes(q.toLowerCase())) : []
  return (
    <Dialog title="Find Users, Contacts, and Groups" onClose={onClose} width={500}
      footer={<button className="winos-btn" onClick={onClose}>Close</button>}>
      <div style={{ fontSize: 12.5 }}>
        <div style={{ marginBottom: 8 }}>Name: <input aria-label="Name" className="winos-input" style={{ width: 280 }} value={q} onChange={(e) => setQ(e.target.value)} autoFocus /> <span style={{ color: '#888' }}>Results filter as you type</span></div>
        <div style={{ border: '1px solid #ddd', height: 220, overflow: 'auto' }}>
          <table className="winos-table"><thead><tr><th>Name</th><th>Type</th><th>Description</th></tr></thead>
            <tbody>{results.map((u) => (<tr key={u.sam} {...pressable(undefined, { onDoubleClick: () => onOpen(u), role: null })}><td><User size={12} /> {u.display}</td><td>User</td><td>{u.title}</td></tr>))}</tbody>
          </table>
          {q && results.length === 0 && <div style={{ padding: 12, color: '#888' }}>No items found.</div>}
        </div>
      </div>
    </Dialog>
  )
}

const TABS = ['General', 'Address', 'Account', 'Profile', 'Telephones', 'Organization', 'Member Of', 'Dial-in']

function UserProps({ user, onClose }) {
  const os = useOS()
  const live = os.adUsers.find((u) => u.sam === user.sam) || user
  const [tab, setTab] = useState('General')
  const [form, setForm] = useState(live)
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const allGroups = os.adGroups.map((g) => g.name)
  const initialGroups = live.groups || []

  const apply = () => {
    os.modifyADUser(user.sam, form)
    const lab = os.labAction
    if (!lab) return
    if (form.enabled !== live.enabled) {
      lab(form.enabled ? 'enable_ad_user' : 'disable_ad_user', { user: user.sam })
    }
    if (live.locked && !form.locked) {
      lab('unlock_ad_user', { user: user.sam })
    }
    const next = form.groups || []
    next.filter((g) => !initialGroups.includes(g)).forEach((g) => lab('add_user_to_group', { user: user.sam, group: g }))
    initialGroups.filter((g) => !next.includes(g)).forEach((g) => lab('remove_user_from_group', { user: user.sam, group: g }))
  }

  const addGroup = () => {
    const v = document.getElementById('grpadd')?.value
    if (!v || form.groups.includes(v)) return
    set('groups', [...form.groups, v])
    os.addGroupMember(user.sam, v)
    if (os.labAction) os.labAction('add_user_to_group', { user: user.sam, group: v })
  }
  const removeGroup = () => {
    if (!form.groups.length) return
    const g = form.groups[form.groups.length - 1]
    set('groups', form.groups.slice(0, -1))
    os.removeGroupMember(user.sam, g)
    if (os.labAction) os.labAction('remove_user_from_group', { user: user.sam, group: g })
  }

  return (
    <Dialog title={`${live.display} Properties`} onClose={onClose} width={520}
      footer={<><button className="winos-btn primary" onClick={() => { apply(); onClose() }}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button><button className="winos-btn" onClick={apply}>Apply</button></>}>
      <Tabs tabs={TABS} active={tab} onChange={setTab} />
      <div style={{ paddingTop: 12, fontSize: 12.5, minHeight: 240 }}>
        {tab === 'General' && (
          <div className="winos-grid2">
            <span>First name:</span><input aria-label="First name" className="winos-input" value={form.first} onChange={(e) => set('first', e.target.value)} />
            <span>Last name:</span><input aria-label="Last name" className="winos-input" value={form.last} onChange={(e) => set('last', e.target.value)} />
            <span>Display name:</span><input aria-label="Display name" className="winos-input" value={form.display} onChange={(e) => set('display', e.target.value)} />
            <span>Description:</span><input aria-label="Description" className="winos-input" value={form.title} onChange={(e) => set('title', e.target.value)} />
            <span>Office:</span><input aria-label="Office" className="winos-input" value={form.office} onChange={(e) => set('office', e.target.value)} />
            <span>Telephone number:</span><input aria-label="Telephone number" className="winos-input" value={form.phone} onChange={(e) => set('phone', e.target.value)} />
            <span>E-mail:</span><input aria-label="E-mail" className="winos-input" value={form.email} onChange={(e) => set('email', e.target.value)} />
          </div>
        )}
        {tab === 'Address' && (
          <div className="winos-grid2">
            <span>Street:</span><textarea aria-label="Street" className="winos-input" rows={2} defaultValue="123 Lab Street" />
            <span>City:</span><input aria-label="City" className="winos-input" defaultValue="Metropolis" />
            <span>State/province:</span><input aria-label="State/province" className="winos-input" defaultValue="NY" />
            <span>Zip/Postal Code:</span><input aria-label="Zip/Postal Code" className="winos-input" defaultValue="10001" />
            <span>Country/region:</span><select aria-label="Country/region" className="winos-input"><option>United States</option></select>
          </div>
        )}
        {tab === 'Account' && (
          <div className="winos-grid2">
            <span>User logon name:</span><span><input aria-label="User logon name" className="winos-input" value={form.sam} readOnly style={{ width: 120 }} /> @lab.local</span>
            <span>Logon Hours:</span><NotSimButton what="Logon Hours" style={{ width: 'fit-content' }}>Logon Hours…</NotSimButton>
            <span>Log On To:</span><NotSimButton what="Log On To" style={{ width: 'fit-content' }}>Log On To…</NotSimButton>
            <span style={{ alignSelf: 'start' }}>Account options:</span>
            <div>
              <label style={{ display: 'block' }}><input type="checkbox" /> User must change password at next logon</label>
              <label style={{ display: 'block' }}><input type="checkbox" /> User cannot change password</label>
              <label style={{ display: 'block' }}><input type="checkbox" /> Password never expires</label>
              <label style={{ display: 'block' }}><input type="checkbox" checked={!form.enabled} onChange={(e) => set('enabled', !e.target.checked)} /> Account is disabled</label>
              <label style={{ display: 'block' }}><input type="checkbox" checked={form.locked} onChange={(e) => set('locked', e.target.checked)} /> Unlock account (currently {form.locked ? 'locked' : 'unlocked'})</label>
            </div>
            <span>Account expires:</span><span><label><input type="radio" name="exp" defaultChecked /> Never</label> <label><input type="radio" name="exp" /> End of:</label></span>
          </div>
        )}
        {tab === 'Profile' && (
          <div className="winos-grid2">
            <span>Profile path:</span><input aria-label="Profile path" className="winos-input" defaultValue={`\\\\server01\\profiles\\${form.sam}`} />
            <span>Logon script:</span><input aria-label="Logon script" className="winos-input" defaultValue="logon.bat" />
            <span>Home folder:</span><span><label><input type="radio" name="hf" defaultChecked /> Connect</label> <select aria-label="Home folder drive letter" className="winos-input"><option>Z:</option></select> to <input aria-label="Home folder path" className="winos-input" defaultValue={`\\\\server01\\home\\${form.sam}`} style={{ width: 150 }} /></span>
          </div>
        )}
        {tab === 'Telephones' && (
          <div className="winos-grid2">
            <span>Home:</span><input aria-label="Home" className="winos-input" />
            <span>Pager:</span><input aria-label="Pager" className="winos-input" />
            <span>Mobile:</span><input aria-label="Mobile" className="winos-input" value={form.phone} onChange={(e) => set('phone', e.target.value)} />
            <span>Fax:</span><input aria-label="Fax" className="winos-input" />
            <span>IP phone:</span><input aria-label="IP phone" className="winos-input" />
            <span style={{ alignSelf: 'start' }}>Notes:</span><textarea aria-label="Notes" className="winos-input" rows={3} />
          </div>
        )}
        {tab === 'Organization' && (
          <div className="winos-grid2">
            <span>Title:</span><input aria-label="Title" className="winos-input" value={form.title} onChange={(e) => set('title', e.target.value)} />
            <span>Department:</span><input aria-label="Department" className="winos-input" value={form.dept} onChange={(e) => set('dept', e.target.value)} />
            <span>Company:</span><input aria-label="Company" className="winos-input" value={form.company} onChange={(e) => set('company', e.target.value)} />
            <span>Manager:</span><span><input aria-label="Manager" className="winos-input" value={form.manager} readOnly style={{ width: 180 }} /> <NotSimButton what="Changing the manager">Change…</NotSimButton></span>
          </div>
        )}
        {tab === 'Member Of' && (
          <div>
            <div style={{ color: '#666', marginBottom: 6 }}>Member of:</div>
            <div style={{ border: '1px solid #ddd', height: 150, overflow: 'auto', marginBottom: 8 }}>
              {form.groups.map((g) => <div key={g} className="winos-tree-row"><Users size={12} /> {g}</div>)}
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <select aria-label="Group to add" className="winos-input" id="grpadd" style={{ flex: 1 }}>{allGroups.filter((g) => !form.groups.includes(g)).map((g) => <option key={g}>{g}</option>)}</select>
              <button className="winos-btn" onClick={addGroup}>Add…</button>
              <button className="winos-btn" onClick={removeGroup}>Remove</button>
            </div>
          </div>
        )}
        {tab === 'Dial-in' && (
          <div>
            <div style={{ color: '#666', marginBottom: 6 }}>Network Access Permission:</div>
            <label style={{ display: 'block' }}><input type="radio" name="dialin" /> Allow access</label>
            <label style={{ display: 'block' }}><input type="radio" name="dialin" /> Deny access</label>
            <label style={{ display: 'block' }}><input type="radio" name="dialin" defaultChecked /> Control access through NPS Network Policy</label>
          </div>
        )}
      </div>
    </Dialog>
  )
}
