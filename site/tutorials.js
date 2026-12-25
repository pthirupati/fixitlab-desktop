// Tutorial library and reader. Built with DOM APIs; data is never parsed as HTML.
// Progress lives in this browser's local storage and is never sent anywhere.
(function () {
  'use strict'
  var $ = function (id) { return document.getElementById(id) }
  var params = new URLSearchParams(location.search)
  var safe = function (s) { return /^[a-z0-9-]+$/.test(s || '') ? s : '' }
  var num = function (n) { return Number(n).toLocaleString('en-US') }
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function link(href, text, cls) { var a = el('a', text, cls); a.href = href; return a }
  function add(parent) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]); return parent }
  function json(path) { return fetch(path).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() }) }
  function fail(node, msg) { node.textContent = ''; node.appendChild(el('p', msg || 'Could not load this content. Please reload the page.', 'fine')) }
  function view(name) { document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.dataset.view !== name }) }

  var LEVELS = ['beginner', 'intermediate', 'advanced', 'expert', 'enterprise']
  var level = function (t) { return t.track || t.level }
  var href = function (course, t) { return '/tutorials?c=' + course.slug + '&t=' + t.slug }
  var title = function (s) { return s.charAt(0).toUpperCase() + s.slice(1) }
  function badge(text) { return el('span', title(text), 'lvl lvl-' + (LEVELS.indexOf(text) > -1 ? text : 'beginner')) }

  var KEY = 'fxl-tutorials-v1'
  function progress() {
    try {
      var p = JSON.parse(localStorage.getItem(KEY) || '{}')
      return { done: p.done || {}, last: p.last || null, sec: p.sec || {}, quiz: p.quiz || {} }
    } catch (e) { return { done: {}, last: null, sec: {}, quiz: {} } }
  }
  function save(p) { try { localStorage.setItem(KEY, JSON.stringify(p)) } catch (e) {} }
  var doneCount = function (course, p) { return course.tutorials.filter(function (t) { return p.done[t.slug] }).length }
  function bar(node, done, total) { node.style.width = (total ? Math.round(done / total * 100) : 0) + '%' }

  json('/data/tutorials/index.json').then(function (courses) {
    var c = safe(params.get('c'))
    if (!c) return library(courses)
    view('read')
    var course = courses.filter(function (x) { return x.slug === c })[0]
    if (!course) return fail($('article'), 'Tutorial not found.')
    return read(course)
  }).catch(function () { fail(document.querySelector('[data-view="read"]').hidden ? $('courses') : $('article')) })

  /* ── Library ─────────────────────────────────────────── */
  function library(courses) {
    var box = $('courses'), search = $('q'), levels = $('f-level'), topics = $('f-topic'), saved = progress()
    var size = {}
    courses.forEach(function (c) { size[c.topic] = (size[c.topic] || 0) + c.tutorials.length })
    Object.keys(size).sort().forEach(function (t) { var o = el('option', t + ' (' + size[t] + ')'); o.value = t; topics.appendChild(o) })
    LEVELS.forEach(function (l) {
      if (!courses.some(function (c) { return c.tutorials.some(function (t) { return level(t) === l }) })) return
      var o = el('option', title(l)); o.value = l; levels.appendChild(o)
    })
    search.value = params.get('q') || ''
    topics.value = size[params.get('topic')] ? params.get('topic') : ''
    levels.value = LEVELS.indexOf(params.get('level')) > -1 ? params.get('level') : ''

    var chips = [''].concat(Object.keys(size).sort(function (a, b) { return size[b] - size[a] }).slice(0, 12))
    chips.forEach(function (t) {
      var b = el('button', t || 'All', 'chip'); b.type = 'button'; b.dataset.topic = t
      b.addEventListener('click', function () { topics.value = t; draw() })
      $('chips').appendChild(b)
    })

    var last = saved.last, lastCourse = last && courses.filter(function (c) { return c.slug === last.c })[0]
    var lastLesson = lastCourse && lastCourse.tutorials.filter(function (t) { return t.slug === last.t })[0]
    if (lastLesson) {
      add($('resume'), el('span', 'Continue where you left off'), link(href(lastCourse, lastLesson), lastLesson.title + ' →'), el('small', lastCourse.title))
      $('resume').hidden = false
    }

    function card(course, items, filtered) {
      var done = doneCount(course, saved), total = course.tutorials.length
      var minutes = course.tutorials.reduce(function (a, t) { return a + t.minutes }, 0)
      var node = el('article', '', 'course')
      var next = items.filter(function (t) { return !saved.done[t.slug] })[0] || items[0]
      add(node, el('p', course.topic, 'topic'), el('h2', course.title),
        el('p', total + (total === 1 ? ' lesson · ' : ' lessons · ') + (minutes < 90 ? minutes + ' min' : (minutes / 60).toFixed(1) + ' hours'), 'fine'))
      var tags = el('p', '', 'tags')
      LEVELS.forEach(function (l) { if (course.tutorials.some(function (t) { return level(t) === l })) tags.appendChild(badge(l)) })
      node.appendChild(tags)
      var fill = el('span'); bar(fill, done, total)
      var track = add(el('div', '', 'bar'), fill); track.setAttribute('role', 'progressbar')
      track.setAttribute('aria-label', 'Lessons completed'); track.setAttribute('aria-valuemin', '0'); track.setAttribute('aria-valuemax', total); track.setAttribute('aria-valuenow', done)
      node.appendChild(track)
      var go = link(href(course, next), (done === total ? 'Review' : done ? 'Continue' : 'Start') + ' →', 'start')
      go.setAttribute('aria-label', go.textContent.replace(' →', '') + ' ' + course.title)
      add(node, add(el('div', '', 'row'), el('span', done + ' of ' + total + ' complete', 'fine'), go))
      var det = el('details'), list = el('ol')
      function fillList() {
        if (list.firstChild) return
        items.forEach(function (t) {
          var a = link(href(course, t), t.title)
          var li = add(el('li', '', saved.done[t.slug] ? 'done' : ''), a, el('small', title(level(t)) + ' · ' + t.minutes + ' min'), el('small', t.summary, 'summary'))
          li.value = course.tutorials.indexOf(t) + 1
          list.appendChild(li)
        })
      }
      det.addEventListener('toggle', function () { if (det.open) fillList() })
      add(det, el('summary', filtered ? items.length + ' matching lesson' + (items.length === 1 ? '' : 's') : 'All lessons'), list)
      node.appendChild(det)
      return { node: node, open: function () { fillList(); det.open = true } }
    }

    function draw() {
      var q = search.value.trim().toLowerCase(), topic = topics.value, lv = levels.value
      var hits = [], lessons = 0
      courses.forEach(function (c) {
        if (topic && c.topic !== topic) return
        var head = (c.topic + ' ' + c.title).toLowerCase().indexOf(q) > -1
        var items = c.tutorials.filter(function (t) {
          return (!lv || level(t) === lv) && (!q || head || (t.title + ' ' + t.summary).toLowerCase().indexOf(q) > -1)
        })
        if (items.length) { hits.push({ course: c, items: items }); lessons += items.length }
      })
      // Full courses first, then the shorter topic guides.
      hits.sort(function (a, b) {
        return /^guides-/.test(a.course.slug) - /^guides-/.test(b.course.slug) || a.course.topic.localeCompare(b.course.topic)
      })
      box.textContent = ''
      var filtered = !!(q || lv)
      hits.forEach(function (h) {
        var c = card(h.course, h.items, filtered)
        box.appendChild(c.node)
        if (q && lessons <= 40) c.open()
      })
      if (!hits.length) box.appendChild(el('p', 'No tutorials match. Try another word or clear the filters.', 'fine'))
      $('count').textContent = num(lessons) + ' lessons in ' + num(hits.length) + ' courses and guides'
      document.querySelectorAll('.chip').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.topic === topic)) })
      var next = new URLSearchParams()
      if (q) next.set('q', search.value.trim())
      if (topic) next.set('topic', topic)
      if (lv) next.set('level', lv)
      history.replaceState(null, '', location.pathname + (next.toString() ? '?' + next : ''))
    }
    search.addEventListener('input', draw)
    levels.addEventListener('change', draw)
    topics.addEventListener('change', draw)
    draw()
  }

  /* ── Reader ──────────────────────────────────────────── */
  var PHASES = [
    ['Learn', ['overview', 'concept', 'theory', 'architecture', 'use case', 'prerequisite']],
    ['Practice', ['walkthrough', 'hands-on', 'lab', 'simulation', 'project', 'worked example', 'playground']],
    ['Operate', ['pitfall', 'troubleshoot', 'best practice', 'security', 'performance', 'monitor', 'incident', 'root cause', 'enterprise', 'production']],
    ['Assess', ['assess', 'takeaway', 'interview', 'scenario question', 'certification', 'quiz', 'summary', 'cheat', 'where to go next']],
  ]
  function phase(heading) {
    var h = (heading || '').toLowerCase()
    var found = [3, 0, 1, 2].filter(function (i) { return PHASES[i][1].some(function (m) { return h.indexOf(m) > -1 }) })[0]
    return found === undefined ? '' : PHASES[found][0]
  }

  function read(course) {
    return json('/data/tutorials/' + course.slug + '.json').then(function (bodies) {
      var slug = safe(params.get('t')) || course.tutorials[0].slug
      var at = course.tutorials.map(function (t) { return t.slug }).indexOf(slug)
      var art = $('article')
      if (at < 0 || !bodies[slug]) return fail(art, 'Tutorial not found.')
      var t = course.tutorials[at], state = progress()
      state.last = { c: course.slug, t: t.slug }; save(state)
      document.title = t.title + ' · FixItLab tutorials'

      var topic = link('/tutorials?topic=' + encodeURIComponent(course.topic), course.topic)
      add($('crumbs'), el('span', '/'), topic, el('span', '/'), el('span', t.title))
      $('course-title').textContent = course.title
      course.tutorials.forEach(function (x, i) {
        var a = link(href(course, x), x.title)
        if (i === at) a.setAttribute('aria-current', 'page')
        var li = add(el('li'), a); li.dataset.slug = x.slug; $('toc').appendChild(li)
      })

      art.textContent = ''
      var meta = add(el('p', '', 'tags'), badge(level(t)), el('span', t.minutes + ' min read', 'fine'),
        el('span', bodies[slug].length + ' sections', 'fine'), el('span', 'Lesson ' + (at + 1) + ' of ' + course.tutorials.length, 'fine'))
      var complete = el('button', '', 'btn ghost'); complete.type = 'button'
      var sectionText = el('p', '', 'fine'); sectionText.id = 'section-progress'; sectionText.setAttribute('role', 'status')
      add(art, el('h1', t.title, 'page'), meta, el('p', t.summary, 'intro'), complete, sectionText)

      var last = ''
      bodies[slug].forEach(function (s, i) {
        var p = phase(s.heading) || last || 'Learn'
        if (p !== last) art.appendChild(el('p', p, 'phase'))
        last = p
        var sec = el('section', '', 'lesson'); sec.id = 'section-' + (i + 1)
        if (s.heading) {
          add(sec, add(el('h2'), el('span', String(i + 1).padStart(2, '0'), 'n'), document.createTextNode(s.heading)))
          var li = add(el('li'), link('#' + sec.id, s.heading)); $('sections').appendChild(li)
        }
        window.FXL_MD(sec, s.body)
        if (s.code) sec.appendChild(window.FXL_CODE(s.code, s.lang, s.caption))
        if (s.quiz) sec.appendChild(quizBox(t.slug, s.quiz))
        sec.appendChild(sectionCheck(i + 1))
        art.appendChild(sec)
      })
      art.querySelectorAll('figure.code').forEach(copyable)
      art.appendChild(add(el('aside', '', 'practise'), el('b', 'Practise it for real'),
        el('p', 'The free desktop app has break-fix labs that check your work.'), link('/download', 'Get the app →')))

      var finish = el('button', '', 'btn'); finish.type = 'button'
      art.appendChild(add(el('p', '', 'finish'), finish))
      var pager = el('p', '', 'pager')
      if (at > 0) pager.appendChild(link(href(course, course.tutorials[at - 1]), '← ' + course.tutorials[at - 1].title))
      if (at < course.tutorials.length - 1) pager.appendChild(link(href(course, course.tutorials[at + 1]), course.tutorials[at + 1].title + ' →', 'next'))
      art.appendChild(pager)

      // Ticking the last open section completes the lesson.
      function sectionCheck(n) {
        var label = el('label', '', 'seccheck'), box = el('input'); box.type = 'checkbox'; box.dataset.section = n
        add(label, box, el('span', 'Section done'))
        box.addEventListener('change', function () {
          var p = progress(), set = p.sec[t.slug] || {}
          if (box.checked) set[n] = 1
          else delete set[n]
          p.sec[t.slug] = set
          if (Object.keys(set).length === bodies[slug].length) p.done[t.slug] = 1
          else if (!box.checked) delete p.done[t.slug]
          save(p); paint()
        })
        return label
      }

      function paint() {
        var ticked = progress().sec[t.slug] || {}
        art.querySelectorAll('input[data-section]').forEach(function (b) { b.checked = !!ticked[b.dataset.section] })
        $('section-progress').textContent = Object.keys(ticked).length + ' of ' + bodies[slug].length + ' sections done'
        var p = progress(), done = !!p.done[t.slug], count = doneCount(course, p)
        complete.textContent = finish.textContent = done ? '✓ Completed (undo)' : 'Mark lesson complete'
        complete.setAttribute('aria-pressed', String(done)); finish.setAttribute('aria-pressed', String(done))
        bar($('course-bar'), count, course.tutorials.length)
        $('course-progress').textContent = count + ' of ' + course.tutorials.length + ' lessons complete'
        $('toc').querySelectorAll('li').forEach(function (li) { li.classList.toggle('done', !!p.done[li.dataset.slug]) })
      }
      function toggle() {
        var p = progress()
        if (p.done[t.slug]) delete p.done[t.slug]
        else p.done[t.slug] = 1
        save(p); paint()
      }
      complete.addEventListener('click', toggle); finish.addEventListener('click', toggle); paint()

      // Side panels start closed on narrow screens so the lesson is what you see first.
      if (window.matchMedia('(max-width: 860px)').matches) { $('lessons').open = false; $('onpage').open = false }
      reading(art)
      diagrams(art)
    })
  }

  // The same end-of-module questions as the app. Only the best score is kept, in this browser.
  function quizBox(slug, quiz) {
    var form = el('form', '', 'quiz'), total = quiz.questions.length, pass = Math.ceil((quiz.pass_score || 0.8) * total)
    add(form, el('h3', 'Quick quiz'))
    var sets = quiz.questions.map(function (q, i) {
      var set = el('fieldset'); add(set, el('legend', (i + 1) + '. ' + q.question))
      q.options.forEach(function (o, j) {
        var label = el('label'), input = el('input'); input.type = 'radio'; input.name = 'q' + i; input.value = j; input.required = true
        add(set, add(label, input, el('span', o)))
      })
      add(form, add(set, el('p', '', 'why')))
      return set
    })
    var send = el('button', 'Check answers', 'btn'); send.type = 'submit'
    var again = el('button', 'Try again', 'btn ghost'); again.type = 'reset'
    var result = el('p', '', 'result'); result.setAttribute('role', 'status')
    var best = progress().quiz[slug]
    if (best !== undefined) result.textContent = 'Your best so far: ' + best + ' of ' + total + '.'
    add(form, add(el('p', '', 'row'), send, again), result)
    form.addEventListener('submit', function (e) {
      e.preventDefault()
      var score = 0
      sets.forEach(function (set, i) {
        var q = quiz.questions[i], picked = set.querySelector('input:checked'), ok = picked && Number(picked.value) === q.answer
        if (ok) score++
        set.className = ok ? 'right' : 'wrong'
        set.querySelector('.why').textContent = (ok ? 'Correct. ' : 'Not quite. ' ) + (q.explanation || '')
      })
      var p = progress(); p.quiz[slug] = Math.max(p.quiz[slug] || 0, score); save(p)
      result.textContent = 'You scored ' + score + ' of ' + total + (score >= pass ? '. Passed.' : '. ' + pass + ' needed to pass.')
    })
    form.addEventListener('reset', function () {
      sets.forEach(function (set) { set.className = ''; set.querySelector('.why').textContent = '' })
      result.textContent = ''
    })
    return form
  }

  function copyable(figure) {
    var head = el('div', '', 'codebar'), b = el('button', 'Copy'); b.type = 'button'
    var code = figure.querySelector('code')
    b.addEventListener('click', function () {
      if (!navigator.clipboard) return
      navigator.clipboard.writeText(code.textContent).then(function () {
        b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy' }, 1500)
      }, function () { b.textContent = 'Select and copy' })
    })
    add(head, el('span', figure.dataset.lang || 'code'), b)
    figure.insertBefore(head, figure.firstChild)
  }

  // Reading progress bar and the highlighted entry in "On this page".
  function reading(art) {
    var links = $('sections').querySelectorAll('a'), secs = art.querySelectorAll('section.lesson'), queued = false
    function update() {
      queued = false
      var doc = document.documentElement, max = Math.max(1, doc.scrollHeight - doc.clientHeight)
      $('readbar').style.width = Math.min(100, doc.scrollTop / max * 100) + '%'
      var current = ''
      secs.forEach(function (s) { if (s.getBoundingClientRect().top < 160) current = '#' + s.id })
      links.forEach(function (a) {
        if (a.getAttribute('href') === current) a.setAttribute('aria-current', 'true')
        else a.removeAttribute('aria-current')
      })
    }
    window.addEventListener('scroll', function () { if (!queued) { queued = true; requestAnimationFrame(update) } }, { passive: true })
    update()
    if (location.hash) { var target = document.getElementById(location.hash.slice(1)); if (target) target.scrollIntoView() }
  }

  // Mermaid is self-hosted and only loaded for lessons that have a diagram. If it
  // cannot parse one, the source stays visible.
  function diagrams(root) {
    var sources = root.querySelectorAll('.mermaid-src')
    if (!sources.length) return
    var script = document.createElement('script')
    script.src = '/vendor/mermaid.min.js'
    script.onload = function () {
      window.mermaid.initialize({ startOnLoad: false, theme: 'dark', securityLevel: 'strict', suppressErrorRendering: true })
      var chain = Promise.resolve()
      sources.forEach(function (pre, i) {
        chain = chain.then(function () {
          return window.mermaid.render('mmd-' + i, pre.textContent).then(function (out) {
            // strict mode output is sanitised by mermaid (DOMPurify)
            var box = el('div', '', 'mermaid-out'); box.innerHTML = out.svg; box.tabIndex = 0
            box.setAttribute('role', 'img'); box.setAttribute('aria-label', 'Diagram: ' + pre.textContent)
            pre.replaceWith(box)
          }).catch(function () { pre.classList.add('failed') })
        })
      })
    }
    document.body.appendChild(script)
  }
})()
