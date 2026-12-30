// /releases (installers) and /changelog (notes), both from the public GitHub releases.
(function () {
  'use strict'
  var cfg = window.FIXITLAB_SITE, list = document.getElementById('list'), notes = list.dataset.mode === 'notes'
  function mb(n) { return n ? (n / 1048576).toFixed(0) + ' MB' : '' }
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function empty(msg) { list.textContent = ''; list.appendChild(el('p', msg, 'fine')) }
  var INSTALLER = /\.(dmg|exe|AppImage|deb)$/i
  // GitHub's own counter for each file. It counts requests for the file, not people.
  function count(a) { return a.download_count || 0 }
  function times(n) { return n.toLocaleString('en-US') + (n === 1 ? ' download' : ' downloads') }
  function installs(r) { return (r.assets || []).filter(function (a) { return INSTALLER.test(a.name) }).reduce(function (t, a) { return t + count(a) }, 0) }
  // Opt-in version reports. Nothing is shown unless the website has storage and can answer.
  function versionReports() {
    fetch('/api/version-report')
      .then(function (r) { return r.ok ? r.json() : null })
      .then(function (data) {
        if (!data || !data.configured) return
        var box = el('div', '', 'rel')
        box.appendChild(el('h2', 'Versions in use (opted-in installs only)'))
        data.months.forEach(function (m, i) {
          var name = new Date(m.month + '-01T00:00:00Z').toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
          box.appendChild(el('small', name + (i === 0 ? ' so far' : '') + ': ' + (m.total ? m.versions.map(function (v) {
            return v.version + ' \u2014 ' + v.count.toLocaleString('en-US')
          }).join(', ') : 'no reports')))
          box.appendChild(el('br'))
        })
        box.appendChild(el('p', 'Counts only people who turned on version sharing in the app, so it is not the number of all users. ' +
          'Each install reports each version once a month; one that updates during a month appears under both versions. ' +
          'Reports carry no identifier, so they cannot be verified.', 'fine'))
        list.insertBefore(box, list.firstChild)
      }).catch(function () {})
  }
  window.FXL_LOAD()
    .then(function (rels) {
      rels = rels.filter(function (r) { return !r.draft && /^v\d/.test(r.tag_name || '') })
      if (!rels.length) return empty('No releases have been published yet. The first one is coming soon.')
      list.textContent = ''
      if (!notes) list.appendChild(el('p', 'Installer downloads across all releases: ' + rels.reduce(function (t, r) { return t + installs(r) }, 0).toLocaleString('en-US') +
        '. Counted by GitHub per file, so repeat downloads, updates and automated checks are included. It is not a count of people.', 'fine'))
      rels.forEach(function (r) {
        var d = el('div', '', 'rel')
        d.appendChild(el('h2', r.name || r.tag_name))
        d.appendChild(el('small', (r.published_at || '').slice(0, 10) + (r.prerelease ? ' · pre-release' : '') + (notes ? '' : ' · ' + times(installs(r)) + ' of installers')))
        if (notes) {
          var body = el('div', '', 'prose')
          if (r.body) window.FXL_MD(body, r.body)
          else body.appendChild(el('p', 'No notes for this release.'))
          d.appendChild(body)
        } else {
          var ul = el('ul')
          ;(r.assets || []).filter(function (a) { return /(\.(dmg|exe|AppImage)|SHA256SUMS\.txt)$/i.test(a.name) }).forEach(function (a) {
            var li = el('li'), l = el('a', a.name)
            l.href = window.FXL.href('', a); l.rel = 'noopener nofollow'
            li.appendChild(l)
            li.appendChild(el('span', mb(a.size) + ' · ' + times(count(a))))
            ul.appendChild(li)
          })
          d.appendChild(ul)
        }
        list.appendChild(d)
      })
      if (!notes) versionReports()
    }).catch(function () { empty('Could not load releases right now. See them on GitHub: https://github.com/' + cfg.repo + '/releases') })
})()
