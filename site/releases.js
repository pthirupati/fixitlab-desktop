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
  function times(n) { return n.toLocaleString('en-US') + (n === 1 ? ' download request' : ' download requests') }
  function installs(r) { return (r.assets || []).filter(function (a) { return INSTALLER.test(a.name) }).reduce(function (t, a) { return t + count(a) }, 0) }
  // Opt-in version reports. Nothing is shown unless the website has storage and can answer.
  function versionReports(latest) {
    fetch('/api/version-report')
      .then(function (r) { return r.ok ? r.json() : null })
      .then(function (data) {
        if (!data || !data.configured) return
        var box = el('div', '', 'rel')
        var num = function (n) { return n.toLocaleString('en-US') }
        var share = function (n, total) { return ' (' + Math.round(100 * n / total) + '%)' }
        var reports = function (n) { return num(n) + (n === 1 ? ' report' : ' reports') }
        box.appendChild(el('h2', 'Versions in use (opted-in installs only)'))
        var now = data.months[0]
        if (latest && now.total) {
          var on = now.versions.filter(function (v) { return v.version === latest }).reduce(function (t, v) { return t + v.count }, 0)
          box.appendChild(el('p', 'Latest release ' + latest + ': ' + num(on) + ' of ' + reports(now.total) + share(on, now.total) + ' this month.'))
        }
        // Newest first, back to the first month that has any report.
        var last = data.months.reduce(function (at, m, i) { return m.total ? i : at }, 0)
        data.months.slice(0, last + 1).forEach(function (m, i) {
          var name = new Date(m.month + '-01T00:00:00Z').toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
          var line = name + (i === 0 ? ' so far' : '') + ': ' + (m.total ? reports(m.total) + '. ' + m.versions.map(function (v) {
            return v.version + ': ' + num(v.count) + share(v.count, m.total)
          }).join(', ') : 'no reports')
          if (m.upgrades.length) line += '; updates: ' + m.upgrades.map(function (u) { return u.from + ' to ' + u.to + ': ' + num(u.count) }).join(', ')
          box.appendChild(el('p', line, 'fine'))
        })
        box.appendChild(el('p', 'These are reports from people who turned on version sharing in the app, not all installs or active users, ' +
          'and not downloads. Each install reports each version once a month; one that updates during a month appears under both versions. ' +
          'Updates are counted only between versions that were both shared. Reports carry no identifier, so they cannot be verified.', 'fine'))
        list.insertBefore(box, list.firstChild)
      }).catch(function () {})
  }
  window.FXL_LOAD()
    .then(function (rels) {
      rels = rels.filter(function (r) { return !r.draft && /^v\d/.test(r.tag_name || '') })
      if (!rels.length) return empty('No releases have been published yet. The first one is coming soon.')
      list.textContent = ''
      if (!notes) list.appendChild(el('p', 'Installer download requests across all releases: ' + rels.reduce(function (t, r) { return t + installs(r) }, 0).toLocaleString('en-US') +
        '. Counted by GitHub per file, so repeat downloads, updates and automated checks are included. These are requests, not people or installs.', 'fine'))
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
      var stable = rels.filter(function (r) { return !r.prerelease })[0]
      if (!notes) versionReports(stable && stable.tag_name.replace(/^v/, ''))
    }).catch(function () { empty('Could not load releases right now. See them on GitHub: https://github.com/' + cfg.repo + '/releases') })
})()
