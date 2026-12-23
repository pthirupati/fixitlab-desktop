// OS detection + live GitHub release data. No third-party scripts, no tracking.
(function () {
  'use strict'
  var cfg = window.FIXITLAB_SITE, REPO = 'https://github.com/' + cfg.repo
  var $ = function (id) { return document.getElementById(id) }
  var set = function (id, t) { var e = $(id); if (e) e.textContent = t }
  var LABEL = { 'mac-arm64': 'macOS (Apple Silicon)', 'mac-x64': 'macOS (Intel)', 'win-x64': 'Windows', 'linux-x64': 'Linux (x86_64)' }
  var SHORT = { 'mac-arm64': 'macOS', 'mac-x64': 'macOS', 'win-x64': 'Windows', 'linux-x64': 'Linux' }
  if ($('releases-link')) $('releases-link').href = REPO

  function detect() {
    var ua = navigator.userAgent || '', p = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || ''
    if (/win/i.test(p) || /Windows/i.test(ua)) return 'win-x64'
    if (/mac/i.test(p) || /Macintosh/i.test(ua)) return 'mac-arm64'
    if (/linux/i.test(p + ua) && !/android/i.test(ua)) return 'linux-x64'
    return 'other'
  }
  function refine(p) {
    if (p === 'mac-arm64' && navigator.userAgentData && navigator.userAgentData.getHighEntropyValues)
      return navigator.userAgentData.getHighEntropyValues(['architecture']).then(function (v) { state.archKnown = true; return v.architecture === 'x86' ? 'mac-x64' : 'mac-arm64' }, function () { return p })
    return Promise.resolve(p) // Safari/Firefox cannot tell Intel from Apple Silicon: the user picks below
  }
  function mb(n) { return n ? (n / 1048576).toFixed(0) + ' MB' : '' }
  function pick(rel) {
    var by = {}
    ;(rel.assets || []).forEach(function (a) { Object.keys(cfg.assetPattern).forEach(function (k) { if (cfg.assetPattern[k].test(a.name)) by[k] = a }) })
    return by
  }

  var state = { archKnown: false, platform: 'other', chip: 'mac-arm64', by: {}, version: '' }

  function paint() {
    var by = state.by, v = state.version ? 'v' + state.version : ''
    var mac = by[state.chip], win = by['win-x64']
    if ($('dl-mac')) { $('dl-mac').href = mac ? mac.browser_download_url : REPO + '/releases/latest'; set('mac-ver', 'Version: ' + (v || 'first release coming soon')); set('mac-size', 'Installer: .dmg' + (mac ? ' · ' + mb(mac.size) : '')); set('cnt-mac', mac && mac.download_count ? mac.download_count.toLocaleString() + ' downloads' : '') }
    if ($('dl-win')) { $('dl-win').href = win ? win.browser_download_url : REPO + '/releases/latest'; set('win-ver', 'Version: ' + (v || 'first release coming soon')); set('win-size', 'Installer: .exe' + (win ? ' · ' + mb(win.size) : '')); set('cnt-win', win && win.download_count ? win.download_count.toLocaleString() + ' downloads' : '') }
    var lin = by['linux-x64']
    if ($('dl-linux')) { $('dl-linux').href = lin ? lin.browser_download_url : REPO + '/releases/latest'; set('linux-ver', 'Version: ' + (v || 'first release coming soon')); set('linux-size', 'Installer: .AppImage' + (lin ? ' · ' + mb(lin.size) : '')); set('cnt-linux', lin && lin.download_count ? lin.download_count.toLocaleString() + ' downloads' : '') }
    var p = state.platform, prim = $('dl-primary'), other = $('dl-other'), sub = $('dl-sub')
    var hit = p === 'other' ? null : by[p]
    if (p === 'other') {
      prim.textContent = 'Download for Mac'; prim.href = (by['mac-arm64'] || {}).browser_download_url || '#get'
      other.textContent = 'Download for Windows'; other.href = (win || {}).browser_download_url || '#get'
      sub.textContent = 'FixItLab runs on macOS, Windows and Linux. Open this page on one of them to install.'
    } else {
      var askChip = p.indexOf('mac') === 0 && !state.archKnown
      prim.textContent = 'Download for ' + SHORT[p]; prim.href = hit && !askChip ? hit.browser_download_url : '#get'
      var op = p === 'win-x64' ? 'mac-arm64' : 'win-x64'
      other.textContent = p === 'win-x64' ? 'Download for Mac' : 'Download for Windows'; other.href = (by[op] || {}).browser_download_url || '#get'
      if (p === 'linux-x64') { other.textContent = 'Download for Windows' }
      sub.textContent = askChip ? 'Choose Apple Silicon or Intel below · free' : (v ? v + ' · ' : '') + LABEL[p] + (hit ? ' · ' + mb(hit.size) : '') + ' · free'
      var cardId = p === 'win-x64' ? 'card-win' : p === 'linux-x64' ? 'card-linux' : 'card-mac'
      if ($(cardId)) $(cardId).classList.add('me')
    }
  }

  document.querySelectorAll('.seg button').forEach(function (b) {
    b.addEventListener('click', function () {
      state.chip = b.dataset.chip
      document.querySelectorAll('.seg button').forEach(function (x) { x.setAttribute('aria-selected', String(x === b)) })
      paint()
    })
  })

  var KEY = 'fxl-rel-v2', TTL = 30 * 60 * 1000
  function load() {
    try { var c = JSON.parse(localStorage.getItem(KEY) || 'null'); if (c && Date.now() - c.at < TTL) return Promise.resolve(c.rels) } catch (e) {}
    return fetch('https://api.github.com/repos/' + cfg.repo + '/releases?per_page=30', { headers: { Accept: 'application/vnd.github+json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() })
      .then(function (rels) { try { localStorage.setItem(KEY, JSON.stringify({ at: Date.now(), rels: rels })) } catch (e) {} return rels })
  }
  window.FXL_LOAD = load

  refine(detect()).then(function (p) {
    state.platform = p; if (p === 'mac-x64') { state.chip = 'mac-x64'; document.querySelectorAll('.seg button').forEach(function (x) { x.setAttribute('aria-selected', String(x.dataset.chip === 'mac-x64')) }) }
    paint()
    return load()
  }).then(function (rels) {
    var live = (rels || []).filter(function (r) { return !r.draft && !r.prerelease })
    if (!live.length) return
    state.by = pick(live[0]); state.version = (live[0].tag_name || '').replace(/^v/, '')
    var total = 0; live.forEach(function (r) { (r.assets || []).forEach(function (a) { total += a.download_count || 0 }) })
    if (total > 0) { set('stat-dl', total.toLocaleString()); set('stat-dl-l', 'downloads so far') }
    paint()
  }).catch(function () { /* no release yet or rate-limited: fallback links to the releases page still work */ })
})()
