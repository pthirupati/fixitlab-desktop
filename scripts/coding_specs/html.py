"""HTML coding labs: one distinct task per lab (see scripts/build_coding_labs.py for the entry format)."""

# Small JavaScript helpers, added to a check only when it uses them. Attribute order and quote style do not matter.
# The document tree the element checks read: comments and the text of script, style, textarea and title are not
# markup, elements nest (a <div> inside a <div> ends at its own closing tag), and an omitted </li>, </p>, </tr>,
# </td>, </option>, </dt> or </dd> is closed the way a browser closes it.
_PARSE = (
    r"""const P=h=>{const V=/^(area|base|br|col|embed|hr|img|input|link|meta|source|track|wbr)$/,R=/^(script|style|textarea|title)$/,I=/^(li|p|tr|td|th|option|dt|dd)$/,all=[],open=[];"""
    r"""const re=/<!--[\s\S]*?(?:-->|$)|<(\/?)([a-zA-Z][^\s\/>]*)((?:"[^"]*"|'[^']*'|[^'">])*)>/g;let m;while((m=re.exec(h))){if(!m[2])continue;const n=m[2].toLowerCase();"""
    r"""const at=open.map(o=>o.n).lastIndexOf(n);if(m[1]){if(at>=0)open.splice(at).forEach(o=>o.end=m.index);continue}"""
    r"""if(I.test(n)&&at>=0&&!open.slice(at+1).some(o=>/^(ul|ol|table|select|dl)$/.test(o.n)))open.splice(at).forEach(o=>o.end=m.index);"""
    r"""const el={n,a:m[3],start:re.lastIndex,end:h.length};all.push(el);if(V.test(n))el.end=el.start;"""
    r"""else if(R.test(n)){const c=h.slice(el.start).search(new RegExp('</'+n+'[\\s/>]','i'));if(c>=0)el.end=el.start+c;re.lastIndex=el.end}else open.push(el)}return all};"""
)
_HELPERS = [
    ("A(", r"""const A=s=>Object.fromEntries([...s.matchAll(/([^\s=\/"'<>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g)].map(m=>[m[1].toLowerCase(),m[2]??m[3]??m[4]??'']));"""),
    ("P(", _PARSE),
    ("T(", r"""const T=n=>P(PAGE_HTML).filter(e=>e.n===n).map(e=>A(e.a));"""),
    ("E(", r"""const E=(n,h=PAGE_HTML)=>P(h).filter(e=>e.n===n).map(e=>{const s=h.slice(e.start,e.end);return {a:A(e.a),in:s,text:s.replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim()}});"""),
    ("M(", r"""const M=k=>{const m=T('meta').find(a=>(a.name||a.property||a['http-equiv']||'').toLowerCase()===k);return m?(m.content||''):''};"""),
    ("L(", r"""const L=r=>T('link').filter(a=>(a.rel||'').toLowerCase().split(/\s+/).includes(r));"""),
    ("LD(", r"""const LD=t=>E('script').filter(s=>(s.a.type||'').toLowerCase()==='application/ld+json').flatMap(s=>{try{const d=JSON.parse(s.in);return [].concat(d['@graph']||d)}catch(e){return []}}).find(o=>o['@type']===t)||null;"""),
    ("C(", r"""const C=(s,d,x)=>{const o=[];const w=(t,c)=>{let i=0;while(i<t.length){const b=t.indexOf('{',i);if(b<0)break;let n=1,j=b+1;while(j<t.length&&n){if(t[j]==='{')n++;else if(t[j]==='}')n--;j++}const h=t.slice(i,b).split(';').pop().trim(),y=t.slice(b+1,j-1);if(h[0]==='@'&&y.includes('{'))w(y,(c+' '+h).trim());else o.push({c,h,y});i=j}};w(PAGE_CSS.replace(/\/\*[\s\S]*?\*\//g,''),'');return o.some(r=>s.test(r.h)&&d.test(r.y)&&(x?x.test(r.c):r.c===''))};"""),
]


def _js(cond):
    need, text = set(), cond
    for name, code in reversed(_HELPERS):
        if __import__("re").search(r"(?<![A-Za-z0-9_$])" + name.replace("(", r"\("), text):
            need.add(name)
            text += code
    return "".join(code for name, code in _HELPERS if name in need)


def c(name, cond, message=None):
    return [name, f"{_js(cond)}assert({cond}, {message or name!r});"]


def page(body, head="", title="Lab", lang="en"):
    return (f'<!DOCTYPE html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8" />\n<title>{title}</title>\n'
            f'<link rel="stylesheet" href="styles.css" />\n{head}</head>\n<body>\n{body}\n</body>\n</html>\n')


LABS = []


def lab(group, n, title, task, starter, ref, cases, css=None):
    entry = {"slug": f"academy-html-{group + 10 * (n - 1):03d}-{_GROUPS[group]}-{n}", "title": title, "task": task,
             "starter_html": starter, "ref": ref, "cases": cases}
    if css:
        entry["css"] = css
    LABS.append(entry)


_GROUPS = {1: "learn-semantic-html", 2: "build-forms", 3: "operate-accessibility", 4: "troubleshoot-seo",
           5: "production-performance", 6: "security-responsive", 7: "automation-media", 8: "observability-tables",
           9: "backup-security", 10: "integration-metadata"}


# ---- Learn: semantic HTML ----

_b = """<header>
  <p>Acme Docs</p>
  <nav aria-label="Primary">
    <ul>
      <li><a href="/">Home</a></li>
      <li><a href="/guides">Guides</a></li>
      <li><a href="/contact">Contact</a></li>
    </ul>
  </nav>
</header>
<main><h1>Welcome</h1></main>
<footer><p>&copy; 2026 Acme</p></footer>"""
lab(1, 2, "Semantic HTML: page header, navigation and footer",
    """Add header, nav and footer landmarks to replace the generic div layout.
  - a <header> containing a <nav> with aria-label="Primary"
  - inside the nav, a <ul> with three <li> items linking to /, /guides and /contact
  - keep the <h1> inside a <main>
  - a <footer> that keeps the copyright text "2026 Acme"
  - remove every <div>""",
    """<div class="top">
  <div>Acme Docs</div>
  <div><a href="/">Home</a> <a href="/guides">Guides</a> <a href="/contact">Contact</a></div>
</div>
<div><h1>Welcome</h1></div>
<div class="bottom">&copy; 2026 Acme</div>""",
    page(_b),
    [c("header holds the primary nav", "E('header').some(h=>E('nav',h.in).some(n=>n.a['aria-label']==='Primary'))"),
     c("three links in a list", "(()=>{const n=E('nav')[0];if(!n)return false;const li=E('li',n.in);return E('ul',n.in).length===1&&li.length===3&&['/','/guides','/contact'].every(h=>li.some(i=>E('a',i.in).some(a=>a.a.href===h)))})()"),
     c("main keeps the heading", "E('main').length===1&&E('h1',E('main')[0].in).length===1"),
     c("footer keeps the copyright", "E('footer').some(f=>/2026 Acme/.test(f.text))"),
     c("no divs remain", "T('div').length===0")])

lab(1, 3, "Semantic HTML: blog article with date and author",
    """Add an <article> that marks up the blog post with its header, publication date and author.
  - one <article> containing a <header>
  - in that header, an <h2> with the text "Zero downtime deploys"
  - in that header, a <time> with datetime="2026-03-14"
  - in that header, the author link to /authors/priya carrying rel="author"
  - both body paragraphs stay inside the article, as <p> elements""",
    """<div class="post">
  <div class="big">Zero downtime deploys</div>
  <span>14 March 2026 by <a href="/authors/priya">Priya</a></span>
  <p>Drain connections before you stop a node.</p>
  <p>Health checks decide when traffic returns.</p>
</div>""",
    page("""<article>
  <header>
    <h2>Zero downtime deploys</h2>
    <p><time datetime="2026-03-14">14 March 2026</time> by <a href="/authors/priya" rel="author">Priya</a></p>
  </header>
  <p>Drain connections before you stop a node.</p>
  <p>Health checks decide when traffic returns.</p>
</article>"""),
    [c("article with its own header", "E('article').length===1&&E('header',E('article')[0].in).length===1"),
     c("title is an h2", "E('header').some(h=>E('h2',h.in).some(x=>x.text==='Zero downtime deploys'))"),
     c("machine readable date", "E('header').some(h=>E('time',h.in).some(x=>x.a.datetime==='2026-03-14'))"),
     c("author link", "E('header').some(h=>E('a',h.in).some(x=>x.a.href==='/authors/priya'&&/\\bauthor\\b/.test(x.a.rel||'')))"),
     c("body paragraphs stay in the article", "E('article').some(a=>/Drain connections/.test(E('p',a.in).map(p=>p.text).join())&&/Health checks/.test(E('p',a.in).map(p=>p.text).join()))")])

lab(1, 4, "Semantic HTML: repair the heading outline",
    """Add a correct heading outline to the runbook page: one h1, then h2 sections, then h3 subsections.
  - "Database runbook" is the only <h1>
  - "Backups" and "Restores" are <h2>
  - "Nightly backups" and "Point-in-time restore" are <h3>
  - the headings appear in this order: Database runbook, Backups, Nightly backups, Restores, Point-in-time restore
  - use no <h4>, <h5> or <h6>, and no <b> as a fake heading""",
    """<h3>Database runbook</h3>
<h1>Backups</h1>
<p><b>Nightly backups</b></p>
<p>Run at 02:00.</p>
<h1>Restores</h1>
<h5>Point-in-time restore</h5>
<p>Replay the logs up to the target time.</p>""",
    page("""<h1>Database runbook</h1>
<h2>Backups</h2>
<h3>Nightly backups</h3>
<p>Run at 02:00.</p>
<h2>Restores</h2>
<h3>Point-in-time restore</h3>
<p>Replay the logs up to the target time.</p>"""),
    [c("single h1", "E('h1').length===1&&E('h1')[0].text==='Database runbook'"),
     c("h2 sections", "E('h2').map(h=>h.text).join('|')==='Backups|Restores'"),
     c("h3 subsections", "E('h3').map(h=>h.text).join('|')==='Nightly backups|Point-in-time restore'"),
     c("outline order", "[...PAGE_HTML.matchAll(/<h([1-6])[\\s>]/gi)].map(m=>m[1]).join('')==='12323'"),
     c("no fake headings", "T('b').length===0")])

lab(1, 5, "Semantic HTML: glossary as a description list",
    """Add a description list that holds the glossary of reliability terms.
  - one <dl>
  - three <dt> terms in this order: SLI, SLO, SLA
  - each <dt> is followed by its own <dd> with the definition already on the page
  - the SLO term wraps its name in a <dfn>
  - no <table> and no <br>""",
    """<h1>Glossary</h1>
<p>SLI - a measured indicator of service health<br />
SLO - the target value for an indicator<br />
SLA - the contract promising a level of service</p>""",
    page("""<h1>Glossary</h1>
<dl>
  <dt>SLI</dt>
  <dd>A measured indicator of service health</dd>
  <dt><dfn>SLO</dfn></dt>
  <dd>The target value for an indicator</dd>
  <dt>SLA</dt>
  <dd>The contract promising a level of service</dd>
</dl>"""),
    [c("one description list", "E('dl').length===1"),
     c("terms in order", "E('dt').map(t=>t.text).join()==='SLI,SLO,SLA'"),
     c("term and definition pairs", "/<\\/dt>\\s*<dd[\\s>]/i.test(PAGE_HTML)&&E('dd').length===3&&(PAGE_HTML.match(/<\\/dt>\\s*<dd[\\s>]/gi)||[]).length===3"),
     c("definitions kept", "(()=>{const d=E('dd').map(x=>x.text.toLowerCase());return d.length===3&&/measured indicator/.test(d[0])&&/target value/.test(d[1])&&/contract/.test(d[2])})()"),
     c("defining instance marked", "E('dfn').some(d=>d.text==='SLO')"),
     c("no line break layout", "T('br').length===0&&T('table').length===0")])

lab(1, 6, "Semantic HTML: numbered install steps with code and keys",
    """Add an ordered list of install steps that marks up commands and keyboard input.
  - one <ol> with exactly three <li> steps
  - step 1 contains the command npm ci inside <code>
  - step 2 contains a <pre> block holding a <code> element with both lines: npm run build and npm test
  - step 3 marks the keys as <kbd>Ctrl</kbd> and <kbd>C</kbd>""",
    """<h1>Install</h1>
<p>1. Run npm ci</p>
<p>2. Then run npm run build and npm test</p>
<p>3. Press Ctrl + C to stop the server</p>""",
    page("""<h1>Install</h1>
<ol>
  <li>Run <code>npm ci</code></li>
  <li>Then build and test:
    <pre><code>npm run build
npm test</code></pre>
  </li>
  <li>Press <kbd>Ctrl</kbd> + <kbd>C</kbd> to stop the server</li>
</ol>"""),
    [c("three ordered steps", "E('ol').length===1&&E('li',E('ol')[0].in).length===3"),
     c("install command is code", "(()=>{const li=E('li');return li.length===3&&E('code',li[0].in).some(x=>x.text==='npm ci')})()"),
     c("multi line block", "(()=>{const li=E('li');return li.length===3&&E('pre',li[1].in).some(p=>E('code',p.in).some(x=>/npm run build[ \\t]*\\r?\\n\\s*npm test/.test(x.in)))})()"),
     c("keyboard input", "(()=>{const li=E('li');return li.length===3&&E('kbd',li[2].in).map(k=>k.text).join()==='Ctrl,C'})()")])

lab(1, 7, "Semantic HTML: attributed customer quote",
    """Add a <figure> with a <blockquote> that attributes the customer quote to its source.
  - a <blockquote> with cite="https://example.com/case-study"
  - the quoted sentence sits in a <p> inside the blockquote
  - a <figcaption> after the blockquote, inside the same <figure>, names Dana Ortiz and puts the report title
    "Migration Review" in a <cite> element
  - the attribution is not inside the blockquote""",
    """<h2>What customers say</h2>
<div><i>"We cut our restore time from hours to minutes."</i><br />Dana Ortiz, Migration Review</div>""",
    page("""<h2>What customers say</h2>
<figure>
  <blockquote cite="https://example.com/case-study">
    <p>We cut our restore time from hours to minutes.</p>
  </blockquote>
  <figcaption>Dana Ortiz, <cite>Migration Review</cite></figcaption>
</figure>"""),
    [c("blockquote records its source", "E('blockquote').some(b=>b.a.cite==='https://example.com/case-study')"),
     c("quote is a paragraph", "E('blockquote').some(b=>E('p',b.in).some(p=>/restore time/.test(p.text)))"),
     c("caption follows the quote", "E('figure').some(f=>/<\\/blockquote>\\s*<figcaption/i.test(f.in))"),
     c("work title uses cite", "E('figcaption').some(f=>/Dana Ortiz/.test(f.text)&&E('cite',f.in).some(x=>x.text==='Migration Review'))"),
     c("attribution outside the quote", "E('blockquote').length===1&&!/Dana/.test(E('blockquote')[0].text)")])

lab(1, 8, "Semantic HTML: labelled sections and a related aside",
    """Add two labelled <section> elements and an <aside> to structure the release notes page.
  - inside <main>, a <section aria-labelledby="new-features"> starting with <h2 id="new-features">New features</h2>
  - inside <main>, a <section aria-labelledby="bug-fixes"> starting with <h2 id="bug-fixes">Bug fixes</h2>
  - each section keeps its own <ul>
  - the "Older releases" links move into an <aside> with its own <h2>""",
    """<main>
  <h1>Release 4.2</h1>
  <div><strong>New features</strong><ul><li>Audit log export</li></ul></div>
  <div><strong>Bug fixes</strong><ul><li>Login loop resolved</li></ul></div>
  <div><strong>Older releases</strong> <a href="/4.1">4.1</a> <a href="/4.0">4.0</a></div>
</main>""",
    page("""<main>
  <h1>Release 4.2</h1>
  <section aria-labelledby="new-features">
    <h2 id="new-features">New features</h2>
    <ul><li>Audit log export</li></ul>
  </section>
  <section aria-labelledby="bug-fixes">
    <h2 id="bug-fixes">Bug fixes</h2>
    <ul><li>Login loop resolved</li></ul>
  </section>
</main>
<aside>
  <h2>Older releases</h2>
  <ul><li><a href="/4.1">4.1</a></li><li><a href="/4.0">4.0</a></li></ul>
</aside>"""),
    [c("features section is labelled", "E('section').some(s=>s.a['aria-labelledby']==='new-features'&&E('h2',s.in).some(h=>h.a.id==='new-features'&&h.text==='New features')&&/Audit log export/.test(E('ul',s.in).map(u=>u.text).join()))"),
     c("fixes section is labelled", "E('section').some(s=>s.a['aria-labelledby']==='bug-fixes'&&E('h2',s.in).some(h=>h.a.id==='bug-fixes'&&h.text==='Bug fixes')&&/Login loop/.test(E('ul',s.in).map(u=>u.text).join()))"),
     c("sections are inside main", "E('main').some(m=>E('section',m.in).length===2)"),
     c("related links in an aside", "E('aside').some(a=>E('h2',a.in).length===1&&['/4.1','/4.0'].every(h=>E('a',a.in).some(x=>x.a.href===h)))")])

lab(1, 9, "Semantic HTML: FAQ with details and summary",
    """Add a collapsible FAQ using <details> and <summary>, with no script.
  - exactly three <details> elements, each starting with a <summary> that holds its question
  - the questions, in order: "How do I reset my password?", "Where are the logs?", "Can I export data?"
  - each answer is in a <p> inside its own <details>
  - only the first one is expanded when the page loads (the open attribute)
  - no <script> and no onclick attributes""",
    """<h1>FAQ</h1>
<div onclick="toggle(1)">How do I reset my password?</div>
<div hidden>Use the link on the sign-in page.</div>
<div onclick="toggle(2)">Where are the logs?</div>
<div hidden>Under Settings, Audit.</div>
<div onclick="toggle(3)">Can I export data?</div>
<div hidden>Yes, as CSV.</div>""",
    page("""<h1>FAQ</h1>
<details open>
  <summary>How do I reset my password?</summary>
  <p>Use the link on the sign-in page.</p>
</details>
<details>
  <summary>Where are the logs?</summary>
  <p>Under Settings, Audit.</p>
</details>
<details>
  <summary>Can I export data?</summary>
  <p>Yes, as CSV.</p>
</details>"""),
    [c("three disclosures", "E('details').length===3&&E('details').every(d=>/^\\s*<summary[\\s>]/i.test(d.in))"),
     c("questions in order", "E('summary').map(s=>s.text).join('|')==='How do I reset my password?|Where are the logs?|Can I export data?'"),
     c("answers inside", "E('details').length===3&&E('details').every((d,i)=>E('p',d.in).some(p=>[/sign-in page/,/Audit/,/CSV/][i].test(p.text)))"),
     c("only the first is open", "(()=>{const d=T('details');return d.length===3&&'open' in d[0]&&!('open' in d[1])&&!('open' in d[2])})()"),
     c("no scripting", "T('script').length===0&&!/\\sonclick\\s*=/i.test(PAGE_HTML)")])

lab(1, 10, "Semantic HTML: meaningful inline text",
    """Add inline elements that give the incident notice its meaning.
  - wrap "RTO" in <abbr> with title="Recovery Time Objective"
  - wrap "Do not restart the primary." in <strong>
  - wrap "before" in <em>
  - wrap "replica-2" in <mark>
  - wrap "18:30 UTC" in <time datetime="2026-05-02T18:30Z">
  - use no <b>, <i>, <u> or <font>""",
    """<h1>Incident notice</h1>
<p><b><font color="red">Do not restart the primary.</font></b> Promote <u>replica-2</u> <i>before</i>
18:30 UTC to stay inside the RTO.</p>""",
    page("""<h1>Incident notice</h1>
<p><strong>Do not restart the primary.</strong> Promote <mark>replica-2</mark> <em>before</em>
<time datetime="2026-05-02T18:30Z">18:30 UTC</time> to stay inside the <abbr title="Recovery Time Objective">RTO</abbr>.</p>"""),
    [c("abbreviation expanded", "E('abbr').some(a=>a.text==='RTO'&&a.a.title==='Recovery Time Objective')"),
     c("warning is strong", "E('strong').some(s=>s.text==='Do not restart the primary.')"),
     c("stress and highlight", "E('em').some(s=>s.text==='before')&&E('mark').some(s=>s.text==='replica-2')"),
     c("deadline is a time", "E('time').some(t=>t.a.datetime==='2026-05-02T18:30Z'&&t.text==='18:30 UTC')"),
     c("no presentational tags", "['b','i','u','font'].every(n=>T(n).length===0)")])


# ---- Build: forms ----

lab(2, 2, "Forms: username and password rules for sign-up",
    """Add built-in validation rules to the sign-up form.
  - the <form> uses method="post"
  - the username input: required, minlength="3", maxlength="16", pattern="[a-z0-9_]+" and a title that
    explains the rule
  - the password input: type="password", required, minlength="12", autocomplete="new-password"
  - each input has a <label> whose for matches its id (username, password)
  - the form has a submit button""",
    """<form action="/signup">
  Username <input name="username" id="username" />
  Password <input name="password" id="password" />
  <button type="button">Create account</button>
</form>""",
    page("""<form action="/signup" method="post">
  <label for="username">Username</label>
  <input id="username" name="username" required minlength="3" maxlength="16" pattern="[a-z0-9_]+"
         title="Lowercase letters, digits and underscores only" />
  <label for="password">Password</label>
  <input id="password" name="password" type="password" required minlength="12" autocomplete="new-password" />
  <button type="submit">Create account</button>
</form>"""),
    [c("posts the data", "T('form').some(f=>(f.method||'').toLowerCase()==='post')"),
     c("username rules", "T('input').some(i=>i.id==='username'&&'required' in i&&i.minlength==='3'&&i.maxlength==='16'&&i.pattern==='[a-z0-9_]+'&&(i.title||'').length>5)"),
     c("password rules", "T('input').some(i=>i.id==='password'&&i.type==='password'&&'required' in i&&i.minlength==='12'&&i.autocomplete==='new-password')"),
     c("labels wired", "['username','password'].every(id=>T('label').some(l=>l.for===id))"),
     c("submit button", "T('button').some(b=>(b.type||'submit')==='submit')")])

lab(2, 3, "Forms: shipping address with autofill tokens",
    """Add autocomplete tokens and a fieldset so browsers can autofill the shipping address.
  - wrap the fields in a <fieldset> with <legend>Shipping address</legend>
  - input name="fullname": autocomplete="name"
  - input name="street": autocomplete="street-address"
  - input name="city": autocomplete="address-level2"
  - input name="zip": autocomplete="postal-code"
  - input name="country": autocomplete="country-name"
  - every input is required and has a <label for> matching its id (the id equals the name)""",
    """<form action="/ship" method="post">
  <input name="fullname" id="fullname" placeholder="Full name" />
  <input name="street" id="street" placeholder="Street" />
  <input name="city" id="city" placeholder="City" />
  <input name="zip" id="zip" placeholder="ZIP" />
  <input name="country" id="country" placeholder="Country" />
  <button>Continue</button>
</form>""",
    page("""<form action="/ship" method="post">
  <fieldset>
    <legend>Shipping address</legend>
    <label for="fullname">Full name</label><input name="fullname" id="fullname" autocomplete="name" required />
    <label for="street">Street</label><input name="street" id="street" autocomplete="street-address" required />
    <label for="city">City</label><input name="city" id="city" autocomplete="address-level2" required />
    <label for="zip">ZIP</label><input name="zip" id="zip" autocomplete="postal-code" required />
    <label for="country">Country</label><input name="country" id="country" autocomplete="country-name" required />
  </fieldset>
  <button>Continue</button>
</form>"""),
    [c("grouped with a legend", "E('fieldset').some(f=>E('legend',f.in).some(l=>l.text==='Shipping address')&&(f.in.match(/<input[\\s\\/>]/gi)||[]).length===5)"),
     c("autofill tokens", "Object.entries({fullname:'name',street:'street-address',city:'address-level2',zip:'postal-code',country:'country-name'}).every(([n,v])=>T('input').some(i=>i.name===n&&i.autocomplete===v))"),
     c("all required", "T('input').length===5&&T('input').every(i=>'required' in i)"),
     c("labels wired", "['fullname','street','city','zip','country'].every(n=>T('label').some(l=>l.for===n)&&T('input').some(i=>i.id===n))")])

lab(2, 4, "Forms: grouped server size picker",
    """Add a required <select> with grouped options for choosing a server size.
  - <select id="size" name="size" required> with a <label for="size">
  - the first option is a placeholder with value=""
  - <optgroup label="Shared"> with options valued s-1 and s-2
  - <optgroup label="Dedicated"> with options valued d-4 and d-8
  - put the select in a <form> with a submit button""",
    """<form action="/create" method="post">
  Size: <input name="size" />
  <button>Create</button>
</form>""",
    page("""<form action="/create" method="post">
  <label for="size">Size</label>
  <select id="size" name="size" required>
    <option value="">Choose a size</option>
    <optgroup label="Shared">
      <option value="s-1">1 vCPU</option>
      <option value="s-2">2 vCPU</option>
    </optgroup>
    <optgroup label="Dedicated">
      <option value="d-4">4 vCPU</option>
      <option value="d-8">8 vCPU</option>
    </optgroup>
  </select>
  <button>Create</button>
</form>"""),
    [c("required select with label", "T('select').some(s=>s.id==='size'&&s.name==='size'&&'required' in s)&&T('label').some(l=>l.for==='size')"),
     c("placeholder first", "T('option').length>0&&T('option')[0].value===''"),
     c("shared group", "E('optgroup').some(g=>g.a.label==='Shared'&&[...g.in.matchAll(/value\\s*=\\s*[\"']?([\\w-]+)/gi)].map(m=>m[1]).join()==='s-1,s-2')"),
     c("dedicated group", "E('optgroup').some(g=>g.a.label==='Dedicated'&&[...g.in.matchAll(/value\\s*=\\s*[\"']?([\\w-]+)/gi)].map(m=>m[1]).join()==='d-4,d-8')"),
     c("inside a form with submit", "E('form').some(f=>/<select[\\s>]/i.test(f.in)&&/<button|type\\s*=\\s*[\"']?submit/i.test(f.in))&&!T('input').some(i=>i.name==='size')")])

lab(2, 5, "Forms: maintenance window with date, time and count limits",
    """Add constrained date, time and number inputs to the maintenance window form.
  - input name="day": type="date", min="2026-01-01", max="2026-12-31"
  - input name="start": type="time", min="00:00", max="05:00", step="900" (15 minute steps)
  - input name="nodes": type="number", min="1", max="20", step="1"
  - all three are required, each with a <label for> matching its id (the id equals the name)""",
    """<form action="/schedule" method="post">
  <input name="day" id="day" /> <input name="start" id="start" /> <input name="nodes" id="nodes" />
  <button>Schedule</button>
</form>""",
    page("""<form action="/schedule" method="post">
  <label for="day">Day</label>
  <input type="date" name="day" id="day" min="2026-01-01" max="2026-12-31" required />
  <label for="start">Start time</label>
  <input type="time" name="start" id="start" min="00:00" max="05:00" step="900" required />
  <label for="nodes">Nodes</label>
  <input type="number" name="nodes" id="nodes" min="1" max="20" step="1" required />
  <button>Schedule</button>
</form>"""),
    [c("date range", "T('input').some(i=>i.name==='day'&&i.type==='date'&&i.min==='2026-01-01'&&i.max==='2026-12-31')"),
     c("night time window", "T('input').some(i=>i.name==='start'&&i.type==='time'&&i.min==='00:00'&&i.max==='05:00'&&i.step==='900')"),
     c("node count range", "T('input').some(i=>i.name==='nodes'&&i.type==='number'&&i.min==='1'&&i.max==='20'&&i.step==='1')"),
     c("required and labelled", "['day','start','nodes'].every(n=>T('input').some(i=>i.id===n&&'required' in i)&&T('label').some(l=>l.for===n))")])

lab(2, 6, "Forms: upload screenshots with a support ticket",
    """Add a file upload that actually sends the screenshots with the ticket.
  - the <form> uses method="post" and enctype="multipart/form-data"
  - a file input with id="shots" and name="shots" that allows several files
  - it accepts only image/png and image/jpeg (accept="image/png,image/jpeg")
  - a <label for="shots">
  - a <textarea name="summary" required> with a <label> for its id""",
    """<form action="/tickets">
  <textarea id="summary"></textarea>
  <input type="text" id="shots" />
  <button>Open ticket</button>
</form>""",
    page("""<form action="/tickets" method="post" enctype="multipart/form-data">
  <label for="summary">Summary</label>
  <textarea id="summary" name="summary" required></textarea>
  <label for="shots">Screenshots</label>
  <input type="file" id="shots" name="shots" accept="image/png,image/jpeg" multiple />
  <button>Open ticket</button>
</form>"""),
    [c("multipart post", "T('form').some(f=>(f.method||'').toLowerCase()==='post'&&f.enctype==='multipart/form-data')"),
     c("several files", "T('input').some(i=>i.type==='file'&&i.id==='shots'&&i.name==='shots'&&'multiple' in i)"),
     c("images only", "T('input').some(i=>(i.accept||'').replace(/\\s/g,'').split(',').sort().join()==='image/jpeg,image/png')"),
     c("labels", "T('label').some(l=>l.for==='shots')&&T('textarea').some(t=>t.name==='summary'&&'required' in t&&T('label').some(l=>l.for===t.id))")])

lab(2, 7, "Forms: bookmarkable site search",
    """Add a search form whose results URL can be bookmarked and shared.
  - a <form> with role="search", action="/search" and method="get"
  - an input type="search" with name="q", id="q", required
  - a <label for="q">
  - a submit button with the text "Search"
  - a hidden input name="scope" with value="docs" so the query string is limited to the docs""",
    """<div class="search">
  <input id="box" placeholder="Search..." />
  <span onclick="go()">Search</span>
</div>""",
    page("""<form role="search" action="/search" method="get">
  <label for="q">Search the docs</label>
  <input type="search" id="q" name="q" required />
  <input type="hidden" name="scope" value="docs" />
  <button type="submit">Search</button>
</form>"""),
    [c("search landmark using get", "T('form').some(f=>f.role==='search'&&f.action==='/search'&&(f.method||'get').toLowerCase()==='get'&&'method' in f)"),
     c("query field", "T('input').some(i=>i.type==='search'&&i.name==='q'&&i.id==='q'&&'required' in i)&&T('label').some(l=>l.for==='q')"),
     c("real submit button", "E('button').some(b=>(b.a.type||'submit')==='submit'&&b.text==='Search')"),
     c("scope travels with the query", "T('input').some(i=>i.type==='hidden'&&i.name==='scope'&&i.value==='docs')")])

lab(2, 8, "Forms: mobile friendly contact fields with suggestions",
    """Add suggestions and the right mobile keyboards to the on-call contact form.
  - input name="team" has list="teams", and a <datalist id="teams"> offers options Platform, Network and Data
  - input name="phone": type="tel", autocomplete="tel"
  - input name="ext": inputmode="numeric" (keep it type="text" so leading zeros survive)
  - <textarea name="notes" maxlength="200">""",
    """<form action="/oncall" method="post">
  <label>Team <input name="team" /></label>
  <label>Phone <input name="phone" type="number" /></label>
  <label>Extension <input name="ext" type="number" /></label>
  <label>Notes <input name="notes" /></label>
  <button>Save</button>
</form>""",
    page("""<form action="/oncall" method="post">
  <label>Team <input name="team" list="teams" /></label>
  <datalist id="teams">
    <option value="Platform"></option>
    <option value="Network"></option>
    <option value="Data"></option>
  </datalist>
  <label>Phone <input name="phone" type="tel" autocomplete="tel" /></label>
  <label>Extension <input name="ext" type="text" inputmode="numeric" /></label>
  <label>Notes <textarea name="notes" maxlength="200"></textarea></label>
  <button>Save</button>
</form>"""),
    [c("team suggestions", "T('input').some(i=>i.name==='team'&&i.list==='teams')&&E('datalist').some(d=>d.a.id==='teams'&&['Platform','Network','Data'].every(v=>new RegExp('<option[^>]*'+v,'i').test(d.in)))"),
     c("phone keyboard", "T('input').some(i=>i.name==='phone'&&i.type==='tel'&&i.autocomplete==='tel')"),
     c("numeric keypad keeps zeros", "T('input').some(i=>i.name==='ext'&&i.inputmode==='numeric'&&(i.type||'text')==='text')"),
     c("notes limit", "T('textarea').some(t=>t.name==='notes'&&t.maxlength==='200')")])

lab(2, 9, "Forms: notification preferences and terms consent",
    """Add a checkbox group and a required consent box to the preferences form.
  - a <fieldset> with <legend>Notify me by</legend> containing three checkboxes that all use name="channel",
    with values email, sms and slack
  - only the email box is checked by default
  - outside the fieldset, a checkbox name="terms" that is required and not checked by default
  - every checkbox has an id and a <label for> pointing at it""",
    """<form action="/prefs" method="post">
  <p>Notify me by: email, sms, slack</p>
  <p>I accept the terms</p>
  <button>Save</button>
</form>""",
    page("""<form action="/prefs" method="post">
  <fieldset>
    <legend>Notify me by</legend>
    <input type="checkbox" id="c-email" name="channel" value="email" checked /><label for="c-email">Email</label>
    <input type="checkbox" id="c-sms" name="channel" value="sms" /><label for="c-sms">SMS</label>
    <input type="checkbox" id="c-slack" name="channel" value="slack" /><label for="c-slack">Slack</label>
  </fieldset>
  <input type="checkbox" id="terms" name="terms" required /><label for="terms">I accept the terms</label>
  <button>Save</button>
</form>"""),
    [c("channel group", "E('fieldset').some(f=>E('legend',f.in).some(l=>l.text==='Notify me by')&&(f.in.match(/<input[\\s\\/>]/gi)||[]).length===3)&&T('input').filter(i=>i.type==='checkbox'&&i.name==='channel').map(i=>i.value).sort().join()==='email,slack,sms'"),
     c("email checked by default", "T('input').filter(i=>'checked' in i).map(i=>i.value).join()==='email'"),
     c("terms required and unchecked", "T('input').some(i=>i.type==='checkbox'&&i.name==='terms'&&'required' in i&&!('checked' in i))&&E('fieldset').every(f=>!/terms/.test(f.in))"),
     c("each box labelled", "(()=>{const b=T('input').filter(i=>i.type==='checkbox');return b.length===4&&b.every(i=>i.id&&T('label').some(l=>l.for===i.id))})()")])

lab(2, 10, "Forms: save draft and publish from one form",
    """Add a second submit button that saves a draft without running validation.
  - the form keeps method="post" and action="/publish"
  - the title input is required and the body textarea is required
  - a button type="submit" name="intent" value="publish" with the text "Publish", listed first
  - a button type="submit" name="intent" value="draft" with the text "Save draft" that has
    formaction="/drafts" and formnovalidate
  - no reset button""",
    """<form action="/publish" method="post">
  <label for="title">Title</label><input id="title" name="title" />
  <label for="body">Body</label><textarea id="body" name="body"></textarea>
  <button type="reset">Clear</button>
  <button type="submit">Publish</button>
</form>""",
    page("""<form action="/publish" method="post">
  <label for="title">Title</label><input id="title" name="title" required />
  <label for="body">Body</label><textarea id="body" name="body" required></textarea>
  <button type="submit" name="intent" value="publish">Publish</button>
  <button type="submit" name="intent" value="draft" formaction="/drafts" formnovalidate>Save draft</button>
</form>"""),
    [c("publish button comes first", "(()=>{const b=E('button')[0];return !!b&&b.a.type==='submit'&&b.a.name==='intent'&&b.a.value==='publish'&&b.text==='Publish'})()"),
     c("draft goes elsewhere unvalidated", "E('button').some(b=>b.a.name==='intent'&&b.a.value==='draft'&&b.a.formaction==='/drafts'&&'formnovalidate' in b.a&&b.text==='Save draft')"),
     c("publish still validates", "T('input').some(i=>i.name==='title'&&'required' in i)&&T('textarea').some(t=>t.name==='body'&&'required' in t)&&T('form').some(f=>f.action==='/publish'&&f.method==='post'&&!('novalidate' in f))"),
     c("no reset button", "![...T('button'),...T('input')].some(b=>b.type==='reset')")])


# ---- Build: accessibility ----

lab(3, 2, "Accessibility: skip link to the main content",
    """Add a skip link so keyboard users can jump past the navigation.
  - the first <a> on the page has href="#content", class="skip-link" and the text "Skip to main content"
  - <main id="content" tabindex="-1">
  - in styles.css, a .skip-link rule moves it off screen (position: absolute)
  - in styles.css, a .skip-link:focus or .skip-link:focus-visible rule brings it back by setting top or left
  - do not hide it with display: none or visibility: hidden""",
    """<nav><a href="/">Home</a> <a href="/pricing">Pricing</a> <a href="/docs">Docs</a></nav>
<main><h1>Status</h1></main>""",
    page("""<a href="#content" class="skip-link">Skip to main content</a>
<nav><a href="/">Home</a> <a href="/pricing">Pricing</a> <a href="/docs">Docs</a></nav>
<main id="content" tabindex="-1"><h1>Status</h1></main>"""),
    [c("skip link comes first", "(()=>{const a=E('a')[0];return !!a&&a.a.href==='#content'&&a.a.class==='skip-link'&&a.text==='Skip to main content'})()"),
     c("target can take focus", "T('main').some(m=>m.id==='content'&&m.tabindex==='-1')"),
     c("positioned off screen", "C(/\\.skip-link(?![\\w:-])/,/position\\s*:\\s*absolute/i)"),
     c("revealed on focus", "C(/\\.skip-link:focus(-visible)?(?![\\w-])/,/(^|;)\\s*(top|left)\\s*:/i)"),
     c("stays reachable", "!C(/\\.skip-link/,/display\\s*:\\s*none|visibility\\s*:\\s*hidden/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.skip-link { position: absolute; top: -3rem; left: 0.5rem; }
.skip-link:focus { top: 0.5rem; }
""")

lab(3, 3, "Accessibility: group the severity radio buttons",
    """Add a fieldset, legend and labels so the severity radio buttons are announced as one question.
  - a <fieldset> with <legend>Severity</legend>
  - inside it, three radio inputs with name="severity" and values low, medium, high
  - each radio has an id and a <label for> pointing at it
  - "medium" is checked by default""",
    """<form>
  <p>Severity</p>
  <input type="radio" name="s1" value="low" /> Low
  <input type="radio" name="s2" value="medium" /> Medium
  <input type="radio" name="s3" value="high" /> High
</form>""",
    page("""<form>
  <fieldset>
    <legend>Severity</legend>
    <input type="radio" id="low" name="severity" value="low" /><label for="low">Low</label>
    <input type="radio" id="med" name="severity" value="medium" checked /><label for="med">Medium</label>
    <input type="radio" id="high" name="severity" value="high" /><label for="high">High</label>
  </fieldset>
</form>"""),
    [c("question is the legend", "E('fieldset').some(f=>E('legend',f.in).some(l=>l.text==='Severity')&&(f.in.match(/<input[\\s\\/>]/gi)||[]).length===3)"),
     c("one shared name", "(()=>{const r=T('input').filter(i=>i.type==='radio');return r.length===3&&r.every(i=>i.name==='severity')&&r.map(i=>i.value).join()==='low,medium,high'})()"),
     c("every radio labelled", "(()=>{const r=T('input').filter(i=>i.type==='radio');return r.length===3&&r.every(i=>i.id&&T('label').some(l=>l.for===i.id))})()"),
     c("medium preselected", "T('input').filter(i=>'checked' in i).map(i=>i.value).join()==='medium'")])

lab(3, 4, "Accessibility: announce field errors",
    """Add error messages that screen readers connect to the invalid fields.
The page is shown after a failed submit: both the email and the port are wrong.
  - input id="email" has aria-invalid="true" and aria-describedby="email-error"
  - input id="port" has aria-invalid="true" and aria-describedby="port-error"
  - elements with id="email-error" and id="port-error" keep their messages
  - above the form, a <div role="alert"> summarises with links to #email and #port
  - both inputs keep a <label for>""",
    """<form>
  <label for="email">Email</label> <input id="email" value="ops@" />
  <span style="color:red">Enter a full email address</span>
  <label for="port">Port</label> <input id="port" value="99999" />
  <span style="color:red">Port must be 1-65535</span>
</form>""",
    page("""<div role="alert">
  <p>Fix two fields: <a href="#email">Email</a> and <a href="#port">Port</a></p>
</div>
<form>
  <label for="email">Email</label> <input id="email" value="ops@" aria-invalid="true" aria-describedby="email-error" />
  <span id="email-error">Enter a full email address</span>
  <label for="port">Port</label> <input id="port" value="99999" aria-invalid="true" aria-describedby="port-error" />
  <span id="port-error">Port must be 1-65535</span>
</form>"""),
    [c("fields flagged invalid", "['email','port'].every(n=>T('input').some(i=>i.id===n&&i['aria-invalid']==='true'))"),
     c("messages described", "['email','port'].every(n=>T('input').some(i=>i.id===n&&i['aria-describedby']===n+'-error'))"),
     c("message elements exist", "E('span').concat(E('p')).some(e=>e.a.id==='email-error'&&/full email/.test(e.text))&&E('span').concat(E('p')).some(e=>e.a.id==='port-error'&&/1-65535/.test(e.text))"),
     c("alert summary with links", "E('div').some(d=>d.a.role==='alert'&&['#email','#port'].every(h=>E('a',d.in).some(a=>a.a.href===h)))&&PAGE_HTML.search(/role\\s*=\\s*[\"']?alert/i)<PAGE_HTML.search(/<form/i)"),
     c("labels kept", "['email','port'].every(n=>T('label').some(l=>l.for===n))")])

lab(3, 5, "Accessibility: collapsible menu button state",
    """Add the ARIA state that tells users the account menu is a collapsed disclosure.
  - replace the clickable <span> with a <button type="button">
  - the button has aria-expanded="false" and aria-controls="account-menu"
  - its text is "Account"
  - the <ul> has id="account-menu" and the hidden attribute, so it matches the collapsed state
  - the two menu links (/profile and /logout) stay inside the list
  - do not use role="menu" (this is a list of links, not an application menu)""",
    """<span class="btn" onclick="openMenu()">Account</span>
<ul class="menu">
  <li><a href="/profile">Profile</a></li>
  <li><a href="/logout">Sign out</a></li>
</ul>""",
    page("""<button type="button" aria-expanded="false" aria-controls="account-menu">Account</button>
<ul id="account-menu" hidden>
  <li><a href="/profile">Profile</a></li>
  <li><a href="/logout">Sign out</a></li>
</ul>"""),
    [c("real button", "E('button').some(b=>b.a.type==='button'&&b.text==='Account')&&!E('span').some(s=>s.text==='Account')"),
     c("state and target", "T('button').some(b=>b['aria-expanded']==='false'&&b['aria-controls']==='account-menu')"),
     c("panel hidden", "T('ul').some(u=>u.id==='account-menu'&&'hidden' in u)"),
     c("links inside", "E('ul').some(u=>u.a.id==='account-menu'&&['/profile','/logout'].every(h=>E('a',u.in).some(a=>a.a.href===h)))"),
     c("no menu role", "!/role\\s*=\\s*[\"']?menu/i.test(PAGE_HTML)")])

lab(3, 6, "Accessibility: confirmation dialog that names itself",
    """Add a native <dialog> for confirming a volume deletion.
  - <dialog id="confirm" aria-labelledby="confirm-title" aria-describedby="confirm-text">
  - inside: <h2 id="confirm-title">Delete volume?</h2> and <p id="confirm-text"> saying it cannot be undone
    (include the word "undone")
  - inside: a <form method="dialog"> with a button value="cancel" (text "Cancel") that has autofocus,
    followed by a button value="delete" (text "Delete")
  - do not put the open attribute on the dialog (script opens it with showModal)""",
    """<div class="modal">
  <div class="title">Delete volume?</div>
  <div>This cannot be undone.</div>
  <span>Delete</span> <span>Cancel</span>
</div>""",
    page("""<dialog id="confirm" aria-labelledby="confirm-title" aria-describedby="confirm-text">
  <h2 id="confirm-title">Delete volume?</h2>
  <p id="confirm-text">This cannot be undone.</p>
  <form method="dialog">
    <button value="cancel" autofocus>Cancel</button>
    <button value="delete">Delete</button>
  </form>
</dialog>"""),
    [c("named and described dialog", "T('dialog').some(d=>d.id==='confirm'&&d['aria-labelledby']==='confirm-title'&&d['aria-describedby']==='confirm-text'&&!('open' in d))"),
     c("title and text ids", "E('dialog').some(d=>E('h2',d.in).some(h=>h.a.id==='confirm-title')&&E('p',d.in).some(p=>p.a.id==='confirm-text'&&/undone/.test(p.text)))"),
     c("native close form", "E('dialog').some(d=>E('form',d.in).some(f=>f.a.method==='dialog'&&E('button',f.in).map(b=>b.a.value+':'+b.text).join()==='cancel:Cancel,delete:Delete'))"),
     c("safe action focused", "(()=>{const b=T('button').filter(x=>'autofocus' in x);return b.length===1&&b[0].value==='cancel'})()")])

lab(3, 7, "Accessibility: names for icon-only toolbar buttons",
    """Add accessible names to the icon-only toolbar buttons using visually hidden text.
  - each of the three buttons keeps its <svg>, and the svg gets aria-hidden="true" and focusable="false"
  - each button contains <span class="visually-hidden"> with its action: "Refresh", "Download", "Delete"
    (in that order)
  - in styles.css, .visually-hidden hides the text visually (position: absolute, width: 1px,
    overflow: hidden) without display: none or visibility: hidden""",
    """<div>
  <button><svg viewBox="0 0 8 8"><circle cx="4" cy="4" r="3" /></svg></button>
  <button><svg viewBox="0 0 8 8"><path d="M4 0v6" /></svg></button>
  <button><svg viewBox="0 0 8 8"><path d="M1 1l6 6" /></svg></button>
</div>""",
    page("""<div>
  <button><svg aria-hidden="true" focusable="false" viewBox="0 0 8 8"><circle cx="4" cy="4" r="3" /></svg><span class="visually-hidden">Refresh</span></button>
  <button><svg aria-hidden="true" focusable="false" viewBox="0 0 8 8"><path d="M4 0v6" /></svg><span class="visually-hidden">Download</span></button>
  <button><svg aria-hidden="true" focusable="false" viewBox="0 0 8 8"><path d="M1 1l6 6" /></svg><span class="visually-hidden">Delete</span></button>
</div>"""),
    [c("icons hidden from readers", "(()=>{const s=T('svg');return s.length===3&&s.every(x=>x['aria-hidden']==='true'&&x.focusable==='false')})()"),
     c("button names", "E('button').map(b=>E('span',b.in).filter(s=>s.a.class==='visually-hidden').map(s=>s.text).join()).join('|')==='Refresh|Download|Delete'"),
     c("visually hidden rule", "C(/\\.visually-hidden(?![\\w-])/,/position\\s*:\\s*absolute/i)&&C(/\\.visually-hidden(?![\\w-])/,/(^|;)\\s*width\\s*:\\s*1px/i)&&C(/\\.visually-hidden(?![\\w-])/,/overflow\\s*:\\s*hidden/i)"),
     c("text stays in the tree", "/\\.visually-hidden/.test(PAGE_CSS)&&!C(/\\.visually-hidden/,/display\\s*:\\s*none|visibility\\s*:\\s*hidden/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
""")

lab(3, 8, "Accessibility: announce backup progress",
    """Add a labelled progress bar and a polite live region for the running backup.
  - a <progress id="backup" max="100" value="40">
  - a <label for="backup">Backup progress</label>
  - an element with role="status" containing the text "40% complete"
  - do not use role="alert" or aria-live="assertive" (progress must not interrupt the user)""",
    """<p>Backup progress</p>
<div class="bar"><div style="width:40%"></div></div>
<p>40% complete</p>""",
    page("""<label for="backup">Backup progress</label>
<progress id="backup" max="100" value="40">40%</progress>
<p role="status">40% complete</p>"""),
    [c("native progress", "T('progress').some(p=>p.id==='backup'&&p.max==='100'&&p.value==='40')"),
     c("progress is labelled", "E('label').some(l=>l.a.for==='backup'&&l.text==='Backup progress')"),
     c("polite status region", "['p','div','span','output'].some(n=>E(n).some(e=>e.a.role==='status'&&e.text==='40% complete'))"),
     c("does not interrupt", "/role\\s*=\\s*[\"']?status/i.test(PAGE_HTML)&&!/role\\s*=\\s*[\"']?alert|aria-live\\s*=\\s*[\"']?assertive/i.test(PAGE_HTML)")])

lab(3, 9, "Accessibility: restore keyboard focus and real controls",
    """Add keyboard access back to the toolbar: real buttons and a visible focus ring.
  - replace both clickable <div> elements with <button type="button"> keeping the texts "Start" and "Stop"
  - remove the onclick and tabindex attributes
  - in styles.css, remove every outline: none / outline: 0
  - add a button:focus-visible rule that sets a visible outline""",
    """<div class="tool" tabindex="3" onclick="start()">Start</div>
<div class="tool" tabindex="2" onclick="stop()">Stop</div>""",
    page("""<button type="button" class="tool">Start</button>
<button type="button" class="tool">Stop</button>"""),
    [c("native buttons", "E('button').filter(b=>b.a.type==='button').map(b=>b.text).join()==='Start,Stop'"),
     c("no click divs or tab order hacks", "T('div').length===0&&!/\\s(tabindex|onclick)\\s*=/i.test(PAGE_HTML)"),
     c("outline no longer removed", "/:focus-visible/.test(PAGE_CSS)&&!/outline\\s*:\\s*(none|0)\\b/i.test(PAGE_CSS)"),
     c("visible focus ring", "C(/button:focus-visible/,/outline\\s*:\\s*\\d+px\\s+(solid|dashed|double|auto)/i)||C(/button:focus-visible/,/outline\\s*:\\s*(solid|dashed|double|auto)/i)")],
    css="""body { font-family: system-ui, sans-serif; }
button:focus-visible { outline: 3px solid #1d4ed8; outline-offset: 2px; }
""")

lab(3, 10, "Accessibility: tabs with the ARIA tab pattern",
    """Add the ARIA tab pattern to the Logs / Metrics switcher.
  - a container with role="tablist" and an aria-label
  - two <button role="tab"> elements: id="tab-logs" aria-controls="panel-logs" (selected) and
    id="tab-metrics" aria-controls="panel-metrics"
  - aria-selected="true" on the logs tab and "false" on the metrics tab
  - the unselected tab has tabindex="-1"
  - two elements with role="tabpanel", ids panel-logs and panel-metrics, each aria-labelledby its tab
  - only the metrics panel has the hidden attribute""",
    """<div><button>Logs</button><button>Metrics</button></div>
<div>Log lines</div>
<div>CPU graph</div>""",
    page("""<div role="tablist" aria-label="Service views">
  <button role="tab" id="tab-logs" aria-controls="panel-logs" aria-selected="true">Logs</button>
  <button role="tab" id="tab-metrics" aria-controls="panel-metrics" aria-selected="false" tabindex="-1">Metrics</button>
</div>
<div role="tabpanel" id="panel-logs" aria-labelledby="tab-logs">Log lines</div>
<div role="tabpanel" id="panel-metrics" aria-labelledby="tab-metrics" hidden>CPU graph</div>"""),
    [c("named tab list", "T('div').some(d=>d.role==='tablist'&&(d['aria-label']||'').length>0)"),
     c("tabs control panels", "['logs','metrics'].every(n=>T('button').some(b=>b.role==='tab'&&b.id==='tab-'+n&&b['aria-controls']==='panel-'+n))"),
     c("selection and roving focus", "(()=>{const b=T('button');const l=b.find(x=>x.id==='tab-logs'),m=b.find(x=>x.id==='tab-metrics');return !!l&&!!m&&l['aria-selected']==='true'&&m['aria-selected']==='false'&&m.tabindex==='-1'&&l.tabindex!=='-1'})()"),
     c("panels labelled by tabs", "['logs','metrics'].every(n=>T('div').some(d=>d.role==='tabpanel'&&d.id==='panel-'+n&&d['aria-labelledby']==='tab-'+n))"),
     c("only inactive panel hidden", "(()=>{const p=T('div').filter(d=>d.role==='tabpanel');return p.length===2&&p.filter(d=>'hidden' in d).map(d=>d.id).join()==='panel-metrics'})()")])


# ---- Fix: SEO ----

lab(4, 2, "SEO: declare language and alternate translations",
    """Add the language of the page and hreflang links for its translations.
  - <html lang="en">
  - in the head, <link rel="alternate" hreflang="..." href="..."> for en, de and x-default
  - en points to https://example.com/pricing
  - de points to https://example.com/de/pricing
  - x-default points to https://example.com/pricing
The German teaser paragraph must be marked with lang="de".""",
    """<h1>Pricing</h1>
<p>Jetzt auch auf Deutsch.</p>""",
    page("""<h1>Pricing</h1>
<p lang="de">Jetzt auch auf Deutsch.</p>""",
         """<link rel="alternate" hreflang="en" href="https://example.com/pricing" />
<link rel="alternate" hreflang="de" href="https://example.com/de/pricing" />
<link rel="alternate" hreflang="x-default" href="https://example.com/pricing" />
""", "Pricing"),
    [c("page language", "T('html').some(h=>h.lang==='en')"),
     c("english and german alternates", "L('alternate').some(l=>l.hreflang==='en'&&l.href==='https://example.com/pricing')&&L('alternate').some(l=>l.hreflang==='de'&&l.href==='https://example.com/de/pricing')"),
     c("default alternate", "L('alternate').some(l=>l.hreflang==='x-default'&&l.href==='https://example.com/pricing')"),
     c("foreign passage marked", "E('p').some(p=>p.a.lang==='de'&&/Deutsch/.test(p.text))")])

lab(4, 3, "SEO: remove the staging block on indexing",
    """Add an indexable robots directive in place of the leftover staging tags.
The release page vanished from search results.
  - exactly one <meta name="robots"> with content "index, follow, max-image-preview:large"
  - no noindex, nofollow or nosnippet anywhere on the page
  - no meta refresh that sends visitors elsewhere
  - the link to /changelog must be followable (no rel="nofollow")
  - keep the <h1>""",
    """<meta name="robots" content="noindex, nofollow" />
<meta name="googlebot" content="nosnippet" />
<meta http-equiv="refresh" content="0; url=https://staging.example.com/" />
<h1>Release 5.0</h1>
<a href="/changelog" rel="nofollow">Full changelog</a>""",
    page("""<h1>Release 5.0</h1>
<a href="/changelog">Full changelog</a>""", """<meta name="robots" content="index, follow, max-image-preview:large" />
""", "Release 5.0"),
    [c("one robots directive", "(()=>{const m=T('meta').filter(x=>(x.name||'').toLowerCase()==='robots');return m.length===1&&m[0].content.replace(/\\s/g,'').split(',').sort().join()==='follow,index,max-image-preview:large'})()"),
     c("nothing blocks indexing", "/name\\s*=\\s*[\"']?robots/i.test(PAGE_HTML)&&!/noindex|nosnippet|content\\s*=\\s*[\"'][^\"']*nofollow/i.test(PAGE_HTML)"),
     c("no redirect to staging", "!T('meta').some(x=>(x['http-equiv']||'').toLowerCase()==='refresh')"),
     c("changelog followable", "T('a').some(a=>a.href==='/changelog'&&!/nofollow/i.test(a.rel||''))"),
     c("heading kept", "E('h1').some(h=>h.text==='Release 5.0')")])

lab(4, 4, "SEO: descriptive link text",
    """Add descriptive text to the links that all say "click here" or "read more".
  - the link to /guides/backup has the text "Backup guide"
  - the link to /guides/restore has the text "Restore guide"
  - the link to /status has the text "Service status"
  - no link text is "click here", "here" or "read more"
  - no extra links""",
    """<h1>Help</h1>
<p>For backups <a href="/guides/backup">click here</a>.</p>
<p>For restores <a href="/guides/restore">read more</a>.</p>
<p>Is something down? <a href="/status">here</a></p>""",
    page("""<h1>Help</h1>
<p>Plan your copies with the <a href="/guides/backup">Backup guide</a>.</p>
<p>Get data back with the <a href="/guides/restore">Restore guide</a>.</p>
<p>Is something down? Check <a href="/status">Service status</a></p>"""),
    [c("backup link", "E('a').some(a=>a.a.href==='/guides/backup'&&a.text==='Backup guide')"),
     c("restore link", "E('a').some(a=>a.a.href==='/guides/restore'&&a.text==='Restore guide')"),
     c("status link", "E('a').some(a=>a.a.href==='/status'&&a.text==='Service status')"),
     c("no generic anchors", "E('a').length===3&&!E('a').some(a=>/^(click here|here|read more)\\.?$/i.test(a.text))")])

lab(4, 5, "SEO: image alt text and file references for product photos",
    """Add useful alt text to the product images so they can be found in image search.
  - the image /img/rack-server-1u.jpg has alt="1U rack server, front view"
  - the image /img/rack-server-rear.jpg has alt="1U rack server, rear ports"
  - the image /img/divider.png is decoration: alt="" (present but empty)
  - every image keeps its src, and no alt starts with "image of" or "photo of" """,
    """<h1>Rack server</h1>
<img src="/img/rack-server-1u.jpg" />
<img src="/img/divider.png" alt="divider line graphic" />
<img src="/img/rack-server-rear.jpg" alt="photo of server server server cheap server" />""",
    page("""<h1>Rack server</h1>
<img src="/img/rack-server-1u.jpg" alt="1U rack server, front view" />
<img src="/img/divider.png" alt="" />
<img src="/img/rack-server-rear.jpg" alt="1U rack server, rear ports" />"""),
    [c("front photo described", "T('img').some(i=>i.src==='/img/rack-server-1u.jpg'&&i.alt==='1U rack server, front view')"),
     c("rear photo described", "T('img').some(i=>i.src==='/img/rack-server-rear.jpg'&&i.alt==='1U rack server, rear ports')"),
     c("decoration is silent", "T('img').some(i=>i.src==='/img/divider.png'&&'alt' in i&&i.alt==='')"),
     c("no stuffing", "T('img').length===3&&T('img').every(i=>'alt' in i&&!/^(image|photo) of/i.test(i.alt))")])

lab(4, 6, "SEO: product structured data",
    """Add JSON-LD Product structured data that matches the visible product.
  - a <script type="application/ld+json"> holding valid JSON
  - "@context": "https://schema.org", "@type": "Product"
  - "name": "Edge Cache Pro", "sku": "ECP-100"
  - "offers": {"@type": "Offer", "price": "49.00", "priceCurrency": "USD",
    "availability": "https://schema.org/InStock"}""",
    """<h1>Edge Cache Pro</h1>
<p>SKU ECP-100 - $49.00 - in stock</p>""",
    page("""<h1>Edge Cache Pro</h1>
<p>SKU ECP-100 - $49.00 - in stock</p>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "Product", "name": "Edge Cache Pro", "sku": "ECP-100",
 "offers": {"@type": "Offer", "price": "49.00", "priceCurrency": "USD", "availability": "https://schema.org/InStock"}}
</script>"""),
    [c("valid product block", "!!LD('Product')&&LD('Product')['@context']==='https://schema.org'"),
     c("name and sku", "!!LD('Product')&&LD('Product').name==='Edge Cache Pro'&&LD('Product').sku==='ECP-100'"),
     c("offer price", "!!LD('Product')&&!!LD('Product').offers&&LD('Product').offers['@type']==='Offer'&&String(LD('Product').offers.price)==='49.00'&&LD('Product').offers.priceCurrency==='USD'"),
     c("availability", "!!LD('Product')&&!!LD('Product').offers&&LD('Product').offers.availability==='https://schema.org/InStock'")])

lab(4, 7, "SEO: article structured data for a postmortem",
    """Add JSON-LD BlogPosting data so the postmortem shows its author and dates in search.
  - a <script type="application/ld+json"> holding valid JSON with "@type": "BlogPosting"
  - "headline": "How we lost and recovered a region"
  - "datePublished": "2026-02-10", "dateModified": "2026-02-12"
  - "author": {"@type": "Person", "name": "Sam Lee"}
  - the visible page shows the publish date in <time datetime="2026-02-10">""",
    """<h1>How we lost and recovered a region</h1>
<p>By Sam Lee, 10 February 2026</p>""",
    page("""<h1>How we lost and recovered a region</h1>
<p>By Sam Lee, <time datetime="2026-02-10">10 February 2026</time></p>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "BlogPosting", "headline": "How we lost and recovered a region",
 "datePublished": "2026-02-10", "dateModified": "2026-02-12", "author": {"@type": "Person", "name": "Sam Lee"}}
</script>"""),
    [c("blog posting block", "!!LD('BlogPosting')&&LD('BlogPosting').headline==='How we lost and recovered a region'"),
     c("dates", "!!LD('BlogPosting')&&LD('BlogPosting').datePublished==='2026-02-10'&&LD('BlogPosting').dateModified==='2026-02-12'"),
     c("person author", "!!LD('BlogPosting')&&!!LD('BlogPosting').author&&LD('BlogPosting').author['@type']==='Person'&&LD('BlogPosting').author.name==='Sam Lee'"),
     c("visible date matches", "E('time').some(t=>t.a.datetime==='2026-02-10')")])

lab(4, 8, "SEO: fix truncated and duplicated head tags",
    """Add a single, correctly sized title and description in place of the duplicated ones.
A template bug left several copies.
  - exactly one <title> element, 30 to 60 characters, containing "Object Storage"
  - exactly one <meta name="description">, 70 to 160 characters, containing "Object Storage"
  - no <meta name="keywords">""",
    """<title>Home</title>
<meta name="description" content="Welcome" />
<meta name="description" content="Welcome to our website" />
<meta name="keywords" content="storage,storage,cheap,cloud,storage" />
<h1>Object Storage</h1>""",
    page("""<h1>Object Storage</h1>""", """<meta name="description" content="Object Storage with versioning and lifecycle rules. Keep backups and static files safe at a predictable price." />
""", "Object Storage: durable buckets for backups"),
    [c("one sized title", "(()=>{const t=E('title');return t.length===1&&t[0].text.length>=30&&t[0].text.length<=60&&/Object Storage/.test(t[0].text)})()"),
     c("one sized description", "(()=>{const m=T('meta').filter(x=>(x.name||'').toLowerCase()==='description');return m.length===1&&m[0].content.length>=70&&m[0].content.length<=160&&/Object Storage/.test(m[0].content)})()"),
     c("no keyword stuffing", "/Object Storage/.test(PAGE_HTML)&&!T('meta').some(x=>(x.name||'').toLowerCase()==='keywords')"),
     c("heading kept", "E('h1').length===1&&E('h1')[0].text==='Object Storage'")])

lab(4, 9, "SEO: crawlable pagination links",
    """Add real links to the incident history pager so crawlers can reach the other pages.
This is page 2 of 3.
  - the <title> is "Incident history - page 2 of 3"
  - a <nav aria-label="Pagination"> containing <a href> links to /incidents?page=1, /incidents?page=2 and
    /incidents?page=3
  - the page 2 link has aria-current="page"
  - no onclick attributes, no javascript: URLs and no href="#" """,
    """<h1>Incident history</h1>
<div class="pager">
  <a href="#" onclick="load(1)">1</a>
  <span onclick="load(2)">2</span>
  <a href="javascript:load(3)">3</a>
</div>""",
    page("""<h1>Incident history</h1>
<nav aria-label="Pagination">
  <a href="/incidents?page=1">1</a>
  <a href="/incidents?page=2" aria-current="page">2</a>
  <a href="/incidents?page=3">3</a>
</nav>""", title="Incident history - page 2 of 3"),
    [c("distinct page title", "E('title').length===1&&E('title')[0].text==='Incident history - page 2 of 3'"),
     c("links to every page", "E('nav').some(n=>n.a['aria-label']==='Pagination'&&[1,2,3].every(p=>E('a',n.in).some(a=>a.a.href==='/incidents?page='+p)))"),
     c("current page marked", "(()=>{const x=T('a').filter(a=>a['aria-current']==='page');return x.length===1&&x[0].href==='/incidents?page=2'})()"),
     c("no script navigation", "T('a').length===3&&!/onclick\\s*=|javascript:|href\\s*=\\s*[\"']#[\"']/i.test(PAGE_HTML)")])

lab(4, 10, "SEO: qualify paid and user submitted links",
    """Add the correct rel values to outbound links so the site is not penalised.
  - the advertiser link https://ads.example.net/offer has rel containing sponsored
  - the comment link https://forum.example.org/me has rel containing ugc and nofollow
  - the editorial link https://www.rfc-editor.org/rfc/rfc9110 has no sponsored, ugc or nofollow
  - the internal link /docs has no rel at all
  - all four links keep their href""",
    """<a href="https://ads.example.net/offer">Partner offer</a>
<div class="comment"><a href="https://forum.example.org/me">my homepage</a></div>
<a href="https://www.rfc-editor.org/rfc/rfc9110" rel="nofollow">HTTP semantics</a>
<a href="/docs" rel="nofollow">Docs</a>""",
    page("""<a href="https://ads.example.net/offer" rel="sponsored">Partner offer</a>
<div class="comment"><a href="https://forum.example.org/me" rel="ugc nofollow">my homepage</a></div>
<a href="https://www.rfc-editor.org/rfc/rfc9110">HTTP semantics</a>
<a href="/docs">Docs</a>"""),
    [c("paid link", "T('a').some(a=>a.href==='https://ads.example.net/offer'&&/(^|\\s)sponsored(\\s|$)/.test(a.rel||''))"),
     c("user content link", "T('a').some(a=>a.href==='https://forum.example.org/me'&&['ugc','nofollow'].every(v=>(a.rel||'').split(/\\s+/).includes(v)))"),
     c("editorial link passes credit", "T('a').some(a=>a.href==='https://www.rfc-editor.org/rfc/rfc9110'&&!/sponsored|ugc|nofollow/.test(a.rel||''))"),
     c("internal link clean", "T('a').some(a=>a.href==='/docs'&&!('rel' in a))")])


# ---- Project: performance ----

lab(5, 2, "Performance: prioritise the hero image",
    """Add preload and priority hints so the hero image (the largest paint) loads first.
  - the hero <img src="/img/hero.avif"> has fetchpriority="high", width="1200", height="600"
  - the hero must not have loading="lazy"
  - in the head, <link rel="preload" as="image" href="/img/hero.avif" fetchpriority="high">
  - no other image has fetchpriority="high"; the footer badge keeps loading="lazy" """,
    """<img src="/img/hero.avif" alt="Data centre aisle" loading="lazy" />
<p>Run anywhere.</p>
<img src="/img/badge.png" alt="Certified" />""",
    page("""<img src="/img/hero.avif" alt="Data centre aisle" fetchpriority="high" width="1200" height="600" />
<p>Run anywhere.</p>
<img src="/img/badge.png" alt="Certified" loading="lazy" />""",
         """<link rel="preload" as="image" href="/img/hero.avif" fetchpriority="high" />
"""),
    [c("hero is high priority", "T('img').some(i=>i.src==='/img/hero.avif'&&i.fetchpriority==='high'&&i.width==='1200'&&i.height==='600')"),
     c("hero is not lazy", "T('img').some(i=>i.src==='/img/hero.avif'&&i.loading!=='lazy')"),
     c("hero preloaded", "L('preload').some(l=>l.as==='image'&&l.href==='/img/hero.avif'&&l.fetchpriority==='high')"),
     c("only the hero is prioritised", "T('img').filter(i=>i.fetchpriority==='high').length===1"),
     c("badge deferred", "T('img').some(i=>i.src==='/img/badge.png'&&i.loading==='lazy')")])

lab(5, 3, "Performance: warm up third-party connections",
    """Add resource hints in the head for the third-party origins the page depends on.
  - rel="preconnect" to https://cdn.example.net
  - rel="preconnect" to https://fonts.example.net with the crossorigin attribute (fonts use CORS)
  - rel="dns-prefetch" to https://stats.example.org (used late, so no preconnect for it)
  - exactly two preconnect hints in total""",
    """<script src="https://cdn.example.net/lib.js" defer></script>
<h1>Shop</h1>""",
    page("""<script src="https://cdn.example.net/lib.js" defer></script>
<h1>Shop</h1>""", """<link rel="preconnect" href="https://cdn.example.net" />
<link rel="preconnect" href="https://fonts.example.net" crossorigin />
<link rel="dns-prefetch" href="https://stats.example.org" />
"""),
    [c("cdn preconnect", "L('preconnect').some(l=>/^https:\\/\\/cdn\\.example\\.net\\/?$/.test(l.href))"),
     c("font preconnect with cors", "L('preconnect').some(l=>/^https:\\/\\/fonts\\.example\\.net\\/?$/.test(l.href)&&'crossorigin' in l)"),
     c("stats lookup only", "L('dns-prefetch').some(l=>/stats\\.example\\.org/.test(l.href))&&!L('preconnect').some(l=>/stats/.test(l.href))"),
     c("no hint overuse", "L('preconnect').length===2")])

lab(5, 4, "Performance: serve the right image width",
    """Add srcset and sizes to the product image so phones do not download the desktop file.
  - src="/img/p-800.jpg" stays as the fallback
  - srcset offers /img/p-400.jpg 400w, /img/p-800.jpg 800w and /img/p-1600.jpg 1600w
  - sizes="(max-width: 600px) 100vw, 50vw"
  - width="800" and height="600"
  - keep the alt text""",
    """<img src="/img/p-800.jpg" alt="Blue mechanical keyboard" />""",
    page("""<img src="/img/p-800.jpg" alt="Blue mechanical keyboard" width="800" height="600"
     srcset="/img/p-400.jpg 400w, /img/p-800.jpg 800w, /img/p-1600.jpg 1600w"
     sizes="(max-width: 600px) 100vw, 50vw" />"""),
    [c("three width candidates", "T('img').some(i=>(i.srcset||'').split(',').map(s=>s.trim().replace(/\\s+/g,' ')).join('|')==='/img/p-400.jpg 400w|/img/p-800.jpg 800w|/img/p-1600.jpg 1600w')"),
     c("layout sizes", "T('img').some(i=>(i.sizes||'').replace(/\\s/g,'')==='(max-width:600px)100vw,50vw')"),
     c("fallback and dimensions", "T('img').some(i=>i.src==='/img/p-800.jpg'&&i.width==='800'&&i.height==='600')"),
     c("alt kept", "T('img').some(i=>i.alt==='Blue mechanical keyboard'&&'srcset' in i)")])

lab(5, 5, "Performance: stop layout shift from late media",
    """Add reserved space for every image, ad slot and embed so content stops jumping.
  - the chart image: width="640" height="360"
  - the avatar image: width="48" height="48"
  - the iframe: width="560" height="315"
  - in styles.css, .ad-slot reserves min-height: 250px
  - in styles.css, images keep their ratio when scaled: img { max-width: 100%; height: auto; }""",
    """<div class="ad-slot"></div>
<img src="/chart.png" alt="Traffic chart" />
<img src="/avatar.png" alt="Author" />
<iframe src="/embed/demo" title="Demo"></iframe>""",
    page("""<div class="ad-slot"></div>
<img src="/chart.png" alt="Traffic chart" width="640" height="360" />
<img src="/avatar.png" alt="Author" width="48" height="48" />
<iframe src="/embed/demo" title="Demo" width="560" height="315"></iframe>"""),
    [c("image dimensions", "T('img').some(i=>i.src==='/chart.png'&&i.width==='640'&&i.height==='360')&&T('img').some(i=>i.src==='/avatar.png'&&i.width==='48'&&i.height==='48')"),
     c("embed dimensions", "T('iframe').some(f=>f.width==='560'&&f.height==='315')"),
     c("ad slot reserved", "C(/\\.ad-slot(?![\\w-])/,/min-height\\s*:\\s*250px/i)"),
     c("responsive ratio kept", "C(/(^|,)\\s*img\\s*(,|$)/,/max-width\\s*:\\s*100%/i)&&C(/(^|,)\\s*img\\s*(,|$)/,/(^|;)\\s*height\\s*:\\s*auto/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.ad-slot { min-height: 250px; }
img { max-width: 100%; height: auto; }
""")

lab(5, 6, "Performance: self-hosted font without invisible text",
    """Add a preload and a swap strategy for the self-hosted web font.
  - in the head, <link rel="preload" as="font" type="font/woff2" href="/fonts/inter.woff2" crossorigin>
  - in styles.css, an @font-face with font-family "Inter", src url("/fonts/inter.woff2") format("woff2")
    and font-display: swap
  - body uses font-family Inter with a system-ui fallback
  - remove the <link> to https://fonts.example.net""",
    """<link rel="stylesheet" href="https://fonts.example.net/css?family=Inter" />
<h1>Dashboard</h1>""",
    page("""<h1>Dashboard</h1>""", """<link rel="preload" as="font" type="font/woff2" href="/fonts/inter.woff2" crossorigin />
"""),
    [c("font preloaded", "L('preload').some(l=>l.as==='font'&&l.type==='font/woff2'&&l.href==='/fonts/inter.woff2'&&'crossorigin' in l)"),
     c("font face", "C(/@font-face/,/font-family\\s*:\\s*[\"']?Inter/i)&&C(/@font-face/,/url\\(\\s*[\"']?\\/fonts\\/inter\\.woff2[\"']?\\s*\\)\\s*format\\(\\s*[\"']woff2[\"']\\s*\\)/i)"),
     c("text stays visible", "C(/@font-face/,/font-display\\s*:\\s*swap/i)"),
     c("fallback stack", "C(/(^|,)\\s*body\\s*(,|$)/,/font-family\\s*:\\s*[\"']?Inter[\"']?\\s*,[^;]*system-ui/i)"),
     c("third party sheet removed", "!T('link').some(l=>/fonts\\.example\\.net/.test(l.href||''))")],
    css="""@font-face { font-family: "Inter"; src: url("/fonts/inter.woff2") format("woff2"); font-display: swap; }
body { font-family: "Inter", system-ui, sans-serif; }
""")

lab(5, 7, "Performance: split render-blocking stylesheets by media",
    """Add media attributes so only the stylesheet needed for first paint blocks rendering.
  - styles.css stays a normal stylesheet with no media attribute
  - /css/print.css gets media="print"
  - /css/wide.css gets media="(min-width: 900px)"
  - /css/dark.css gets media="(prefers-color-scheme: dark)"
  - remove every @import from styles.css""",
    """<link rel="stylesheet" href="/css/print.css" />
<link rel="stylesheet" href="/css/wide.css" />
<link rel="stylesheet" href="/css/dark.css" />
<h1>Report</h1>""",
    page("""<h1>Report</h1>""", """<link rel="stylesheet" href="/css/print.css" media="print" />
<link rel="stylesheet" href="/css/wide.css" media="(min-width: 900px)" />
<link rel="stylesheet" href="/css/dark.css" media="(prefers-color-scheme: dark)" />
"""),
    [c("print sheet", "L('stylesheet').some(l=>l.href==='/css/print.css'&&l.media==='print')"),
     c("wide sheet", "L('stylesheet').some(l=>l.href==='/css/wide.css'&&(l.media||'').replace(/\\s/g,'')==='(min-width:900px)')"),
     c("dark sheet", "L('stylesheet').some(l=>l.href==='/css/dark.css'&&(l.media||'').replace(/\\s/g,'')==='(prefers-color-scheme:dark)')"),
     c("critical sheet still blocking", "L('stylesheet').some(l=>l.href==='styles.css'&&!('media' in l))&&L('stylesheet').some(l=>l.media==='print')"),
     c("no import chains", "L('stylesheet').some(l=>l.media==='print')&&!/@import/i.test(PAGE_CSS)")])

lab(5, 8, "Performance: unblock parsing with the right script loading",
    """Add async, defer or type="module" to each script according to what it needs.
  - /js/analytics.js is independent: async
  - /js/vendor.js then /js/app.js depend on order and on the DOM: both defer (not async), vendor first
  - /js/widgets.mjs is an ES module: type="module"
  - no inline document.write""",
    """<script src="/js/analytics.js"></script>
<script src="/js/vendor.js"></script>
<script src="/js/app.js"></script>
<script src="/js/widgets.mjs"></script>
<script>document.write('<p>Loading</p>')</script>
<h1>Console</h1>""",
    page("""<h1>Console</h1>""", """<script src="/js/analytics.js" async></script>
<script src="/js/vendor.js" defer></script>
<script src="/js/app.js" defer></script>
<script src="/js/widgets.mjs" type="module"></script>
"""),
    [c("analytics async", "T('script').some(s=>s.src==='/js/analytics.js'&&'async' in s)"),
     c("ordered scripts deferred", "['/js/vendor.js','/js/app.js'].every(u=>T('script').some(s=>s.src===u&&'defer' in s&&!('async' in s)))"),
     c("dependency order", "(()=>{const s=T('script').map(x=>x.src);return s.indexOf('/js/vendor.js')>=0&&s.indexOf('/js/vendor.js')<s.indexOf('/js/app.js')})()"),
     c("module script", "T('script').some(s=>s.src==='/js/widgets.mjs'&&s.type==='module')"),
     c("no document write", "T('script').length===4&&!/document\\.write/.test(PAGE_HTML)")])

lab(5, 9, "Performance: click-to-load video facade",
    """Add a lightweight facade in place of the heavy video embed.
  - remove the <iframe> and the player <script>
  - add <button type="button" class="video-facade" data-video-id="v42" aria-label="Play product tour">
  - inside it an <img src="/thumbs/v42.jpg" alt="" loading="lazy" width="560" height="315">
  - in styles.css, .video-facade has aspect-ratio: 16 / 9""",
    """<script src="https://video.example.com/player.js"></script>
<iframe src="https://video.example.com/embed/v42" width="560" height="315"></iframe>""",
    page("""<button type="button" class="video-facade" data-video-id="v42" aria-label="Play product tour">
  <img src="/thumbs/v42.jpg" alt="" loading="lazy" width="560" height="315" />
</button>"""),
    [c("no eager player", "T('iframe').length===0&&!T('script').some(s=>/video\\.example\\.com/.test(s.src||''))"),
     c("facade button", "T('button').some(b=>b.type==='button'&&b.class==='video-facade'&&b['data-video-id']==='v42'&&b['aria-label']==='Play product tour')"),
     c("lazy thumbnail", "E('button').some(b=>T('img').length===1&&/<img[\\s]/i.test(b.in))&&T('img').some(i=>i.src==='/thumbs/v42.jpg'&&i.alt===''&&i.loading==='lazy'&&i.width==='560'&&i.height==='315')"),
     c("ratio reserved", "C(/\\.video-facade(?![\\w-])/,/aspect-ratio\\s*:\\s*16\\s*\\/\\s*9/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.video-facade { aspect-ratio: 16 / 9; }
""")

lab(5, 10, "Performance: prepare the next navigation",
    """Add hints in the head so the checkout step and its modules are ready before the user clicks.
  - <link rel="prefetch" href="/checkout/payment" as="document">
  - <link rel="modulepreload" href="/js/cart.mjs"> and another for /js/price.mjs
  - the cart module is still executed by <script type="module" src="/js/cart.mjs">
  - do not preload or prefetch /account (most users never visit it)""",
    """<h1>Cart</h1>
<a href="/checkout/payment">Continue to payment</a>
<a href="/account">Account</a>
<script src="/js/cart.mjs"></script>""",
    page("""<h1>Cart</h1>
<a href="/checkout/payment">Continue to payment</a>
<a href="/account">Account</a>
<script type="module" src="/js/cart.mjs"></script>""", """<link rel="prefetch" href="/checkout/payment" as="document" />
<link rel="modulepreload" href="/js/cart.mjs" />
<link rel="modulepreload" href="/js/price.mjs" />
"""),
    [c("next step prefetched", "L('prefetch').some(l=>l.href==='/checkout/payment'&&l.as==='document')"),
     c("modules preloaded", "['/js/cart.mjs','/js/price.mjs'].every(u=>L('modulepreload').some(l=>l.href===u))"),
     c("cart runs as a module", "T('script').some(s=>s.src==='/js/cart.mjs'&&s.type==='module')"),
     c("nothing speculative for account", "L('prefetch').length===1&&!T('link').some(l=>l.href==='/account')")])


# ---- Harden: responsive ----

lab(6, 2, "Responsive: wrapping card row with flexbox",
    """Add flexbox rules in styles.css so the pricing cards wrap instead of overflowing.
  - .cards: display: flex, flex-wrap: wrap and a gap
  - .card: flex: 1 1 16rem (grow, shrink, 16rem basis)
  - no fixed pixel width on .card, and no float anywhere
  - keep the three .card elements""",
    """
<div class="cards">
  <div class="card">Free</div>
  <div class="card">Team</div>
  <div class="card">Scale</div>
</div>""",
    page("""<div class="cards">
  <div class="card">Free</div>
  <div class="card">Team</div>
  <div class="card">Scale</div>
</div>"""),
    [c("flex container wraps", "C(/\\.cards(?![\\w-])/,/display\\s*:\\s*flex/i)&&C(/\\.cards(?![\\w-])/,/flex-wrap\\s*:\\s*wrap|flex-flow\\s*:[^;]*\\bwrap\\b/i)"),
     c("spacing with gap", "C(/\\.cards(?![\\w-])/,/(^|;)\\s*gap\\s*:/i)"),
     c("flexible cards", "C(/\\.card(?![\\w-])/,/(^|;)\\s*flex\\s*:\\s*1\\s+1\\s+16rem/i)"),
     c("no rigid layout", "/\\.card/.test(PAGE_CSS)&&!C(/\\.card(?![\\w-])/,/(^|;)\\s*width\\s*:\\s*\\d+px/i)&&!/float\\s*:/i.test(PAGE_CSS)"),
     c("cards kept", "T('div').filter(d=>d.class==='card').length===3")],
    css="""body { font-family: system-ui, sans-serif; }
.cards { display: flex; flex-wrap: wrap; gap: 1rem; }
.card { flex: 1 1 16rem; }
""")

lab(6, 3, "Responsive: auto-fitting monitoring grid",
    """Add a CSS grid to .tiles that picks the number of columns from the available width, with no media query.
  - .tiles: display: grid
  - grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr))
  - a gap of 1rem
  - .tiles .wide (the log tile) spans the full row: grid-column: 1 / -1""",
    """<div class="tiles">
  <div>CPU</div><div>Memory</div><div>Disk</div>
  <div class="wide">Logs</div>
</div>""",
    page("""<div class="tiles">
  <div>CPU</div><div>Memory</div><div>Disk</div>
  <div class="wide">Logs</div>
</div>"""),
    [c("grid container", "C(/\\.tiles(?![\\w-])/,/display\\s*:\\s*grid/i)"),
     c("auto fitting columns", "C(/\\.tiles(?![\\w-])/,/grid-template-columns\\s*:\\s*repeat\\(\\s*auto-fit\\s*,\\s*minmax\\(\\s*min\\(\\s*100%\\s*,\\s*14rem\\s*\\)\\s*,\\s*1fr\\s*\\)\\s*\\)/i)"),
     c("gap", "C(/\\.tiles(?![\\w-])/,/(^|;)\\s*gap\\s*:\\s*1rem/i)"),
     c("log tile spans the row", "C(/\\.wide(?![\\w-])/,/grid-column\\s*:\\s*1\\s*\\/\\s*-1/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr)); gap: 1rem; }
.tiles .wide { grid-column: 1 / -1; }
""")

lab(6, 4, "Responsive: mobile-first documentation layout",
    """Add mobile-first breakpoints: one column on phones, then a sidebar, then a table of contents.
  - outside any media query: .layout is display: grid with grid-template-columns: 1fr
  - @media (min-width: 768px): .layout has grid-template-columns: 15rem 1fr
  - @media (min-width: 1024px): .layout has grid-template-columns: 15rem 1fr 12rem
  - use no max-width media queries""",
    """<div class="layout">
  <nav>Sections</nav>
  <main>Article</main>
  <aside>On this page</aside>
</div>""",
    page("""<div class="layout">
  <nav>Sections</nav>
  <main>Article</main>
  <aside>On this page</aside>
</div>"""),
    [c("single column base", "C(/\\.layout(?![\\w-])/,/display\\s*:\\s*grid/i)&&C(/\\.layout(?![\\w-])/,/grid-template-columns\\s*:\\s*1fr\\s*(;|$)/i)"),
     c("sidebar at 768", "C(/\\.layout(?![\\w-])/,/grid-template-columns\\s*:\\s*15rem\\s+1fr\\s*(;|$)/i,/min-width\\s*:\\s*768px/)"),
     c("contents column at 1024", "C(/\\.layout(?![\\w-])/,/grid-template-columns\\s*:\\s*15rem\\s+1fr\\s+12rem/i,/min-width\\s*:\\s*1024px/)"),
     c("mobile first only", "/min-width\\s*:/.test(PAGE_CSS)&&!/@media[^{]*max-width/i.test(PAGE_CSS)")],
    css="""body { font-family: system-ui, sans-serif; }
.layout { display: grid; grid-template-columns: 1fr; }
@media (min-width: 768px) { .layout { grid-template-columns: 15rem 1fr; } }
@media (min-width: 1024px) { .layout { grid-template-columns: 15rem 1fr 12rem; } }
""")

lab(6, 5, "Responsive: allow zoom and scale text fluidly",
    """Add an accessible viewport and fluid type in place of the settings that block zoom.
  - exactly one viewport meta with width=device-width and initial-scale=1
  - remove user-scalable=no and maximum-scale
  - in styles.css, h1 uses font-size: clamp(1.5rem, 4vw + 1rem, 3rem)
  - in styles.css, p uses a font-size in rem
  - no font-size in px anywhere""",
    """<meta name="viewport" content="width=1024, maximum-scale=1, user-scalable=no" />
<h1>Release notes</h1>
<p>Readers must be able to zoom.</p>""",
    page("""<h1>Release notes</h1>
<p>Readers must be able to zoom.</p>""", """<meta name="viewport" content="width=device-width, initial-scale=1" />
"""),
    [c("device width viewport", "(()=>{const m=T('meta').filter(x=>x.name==='viewport');return m.length===1&&/width\\s*=\\s*device-width/.test(m[0].content)&&/initial-scale\\s*=\\s*1/.test(m[0].content)})()"),
     c("zoom allowed", "/device-width/.test(PAGE_HTML)&&!/user-scalable\\s*=\\s*(no|0)|maximum-scale/i.test(PAGE_HTML)"),
     c("fluid heading", "C(/(^|,)\\s*h1\\s*(,|$)/,/font-size\\s*:\\s*clamp\\(\\s*1\\.5rem\\s*,\\s*4vw\\s*\\+\\s*1rem\\s*,\\s*3rem\\s*\\)/i)"),
     c("relative body text", "C(/(^|,)\\s*p\\s*(,|$)/,/font-size\\s*:\\s*[\\d.]+rem/i)"),
     c("no pixel text", "/font-size/.test(PAGE_CSS)&&!/font-size\\s*:[^;}]*\\d+px/i.test(PAGE_CSS)")],
    css="""body { font-family: system-ui, sans-serif; }
h1 { font-size: clamp(1.5rem, 4vw + 1rem, 3rem); }
p { font-size: 1.0625rem; }
""")

lab(6, 6, "Responsive: stop media and long strings overflowing",
    """Add CSS so wide images, embeds, code and long hashes never cause horizontal scrolling.
  - img, video: max-width: 100% and height: auto
  - iframe: width: 100% and aspect-ratio: 16 / 9
  - pre: overflow-x: auto
  - .hash: overflow-wrap: anywhere
  - do not hide the problem with overflow: hidden on body or html""",
    """<img src="/diagram.png" alt="Topology" width="1600" height="900" />
<iframe src="/demo" title="Demo" width="960"></iframe>
<pre>kubectl get pods --all-namespaces -o wide --show-labels</pre>
<p class="hash">sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08</p>""",
    page("""<img src="/diagram.png" alt="Topology" width="1600" height="900" />
<iframe src="/demo" title="Demo" width="960"></iframe>
<pre>kubectl get pods --all-namespaces -o wide --show-labels</pre>
<p class="hash">sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08</p>"""),
    [c("fluid images and video", "['img','video'].every(n=>C(new RegExp('(^|,)\\\\s*'+n+'\\\\s*(,|$)'),/max-width\\s*:\\s*100%/i)&&C(new RegExp('(^|,)\\\\s*'+n+'\\\\s*(,|$)'),/(^|;)\\s*height\\s*:\\s*auto/i))"),
     c("fluid embed", "C(/(^|,)\\s*iframe\\s*(,|$)/,/(^|;)\\s*width\\s*:\\s*100%/i)&&C(/(^|,)\\s*iframe\\s*(,|$)/,/aspect-ratio\\s*:\\s*16\\s*\\/\\s*9/i)"),
     c("code scrolls inside", "C(/(^|,)\\s*pre\\s*(,|$)/,/overflow(-x)?\\s*:\\s*auto/i)"),
     c("long strings wrap", "C(/\\.hash(?![\\w-])/,/overflow-wrap\\s*:\\s*anywhere|word-break\\s*:\\s*break-all/i)"),
     c("page not clipped", "/max-width/.test(PAGE_CSS)&&!C(/(^|,)\\s*(body|html)\\s*(,|$)/,/overflow(-x)?\\s*:\\s*hidden/i)")],
    css="""body { font-family: system-ui, sans-serif; }
img, video { max-width: 100%; height: auto; }
iframe { width: 100%; aspect-ratio: 16 / 9; }
pre { overflow-x: auto; }
.hash { overflow-wrap: anywhere; }
""")

lab(6, 7, "Responsive: dark mode with custom properties",
    """Add a dark colour scheme that follows the user's system setting.
  - in the head, <meta name="color-scheme" content="light dark">
  - :root defines --bg: #ffffff and --fg: #111111
  - body uses background: var(--bg) and color: var(--fg)
  - @media (prefers-color-scheme: dark) redefines --bg: #111111 and --fg: #eeeeee on :root""",
    """<h1>Night shift dashboard</h1>""",
    page("""<h1>Night shift dashboard</h1>""", """<meta name="color-scheme" content="light dark" />
"""),
    [c("schemes declared", "M('color-scheme').trim()==='light dark'"),
     c("light tokens", "C(/:root/,/--bg\\s*:\\s*#(fff|ffffff)\\b/i)&&C(/:root/,/--fg\\s*:\\s*#(111|111111)\\b/i)"),
     c("body uses tokens", "C(/(^|,)\\s*body\\s*(,|$)/,/background(-color)?\\s*:\\s*var\\(\\s*--bg\\s*\\)/i)&&C(/(^|,)\\s*body\\s*(,|$)/,/(^|;)\\s*color\\s*:\\s*var\\(\\s*--fg\\s*\\)/i)"),
     c("dark tokens", "C(/:root/,/--bg\\s*:\\s*#(111|111111)\\b/i,/prefers-color-scheme\\s*:\\s*dark/)&&C(/:root/,/--fg\\s*:\\s*#(eee|eeeeee)\\b/i,/prefers-color-scheme\\s*:\\s*dark/)")],
    css="""body { font-family: system-ui, sans-serif; background: var(--bg); color: var(--fg); }
:root { --bg: #ffffff; --fg: #111111; }
@media (prefers-color-scheme: dark) { :root { --bg: #111111; --fg: #eeeeee; } }
""")

lab(6, 8, "Responsive: respect reduced motion",
    """Add a reduced-motion rule that switches off the sliding banner and smooth scrolling.
  - outside any media query: html has scroll-behavior: smooth and .banner has an animation named slide
  - an @keyframes slide block exists
  - @media (prefers-reduced-motion: reduce): .banner has animation: none and html has scroll-behavior: auto""",
    """<div class="banner">Maintenance tonight at 22:00</div>""",
    page("""<div class="banner">Maintenance tonight at 22:00</div>"""),
    [c("motion by default", "C(/(^|,)\\s*html\\s*(,|$)/,/scroll-behavior\\s*:\\s*smooth/i)&&C(/\\.banner(?![\\w-])/,/animation(-name)?\\s*:[^;]*\\bslide\\b/i)"),
     c("keyframes defined", "/@keyframes\\s+slide\\s*\\{/.test(PAGE_CSS)"),
     c("animation off when asked", "C(/\\.banner(?![\\w-])/,/animation\\s*:\\s*none/i,/prefers-reduced-motion\\s*:\\s*reduce/)"),
     c("instant scroll when asked", "C(/(^|,)\\s*html\\s*(,|$)/,/scroll-behavior\\s*:\\s*auto/i,/prefers-reduced-motion\\s*:\\s*reduce/)")],
    css="""body { font-family: system-ui, sans-serif; }
html { scroll-behavior: smooth; }
.banner { animation: slide 1s ease-out; }
@keyframes slide { from { transform: translateX(-100%); } to { transform: none; } }
@media (prefers-reduced-motion: reduce) {
  .banner { animation: none; }
  html { scroll-behavior: auto; }
}
""")

lab(6, 9, "Responsive: component layout with container queries",
    """Add a container query so the alert card lays out by the width of its column, not of the window.
  - wrap each .alert in an element with class="slot" (two slots: one in <main>, one in <aside>)
  - .slot has container-type: inline-size
  - by default .alert is display: grid with grid-template-columns: 1fr
  - @container (min-width: 30rem): .alert has grid-template-columns: auto 1fr""",
    """<main><div class="alert"><strong>SEV2</strong><p>Latency is high.</p></div></main>
<aside><div class="alert"><strong>SEV3</strong><p>Disk at 80%.</p></div></aside>""",
    page("""<main><div class="slot"><div class="alert"><strong>SEV2</strong><p>Latency is high.</p></div></div></main>
<aside><div class="slot"><div class="alert"><strong>SEV3</strong><p>Disk at 80%.</p></div></div></aside>"""),
    [c("two slots", "E('main').some(m=>/class\\s*=\\s*[\"']?slot/.test(m.in))&&E('aside').some(m=>/class\\s*=\\s*[\"']?slot/.test(m.in))&&T('div').filter(d=>d.class==='slot').length===2"),
     c("query container", "C(/\\.slot(?![\\w-])/,/container-type\\s*:\\s*inline-size|(^|;)\\s*container\\s*:[^;]*\\/\\s*inline-size/i)"),
     c("stacked by default", "C(/\\.alert(?![\\w-])/,/grid-template-columns\\s*:\\s*1fr\\s*(;|$)/i)&&C(/\\.alert(?![\\w-])/,/display\\s*:\\s*grid/i)"),
     c("side by side in wide columns", "C(/\\.alert(?![\\w-])/,/grid-template-columns\\s*:\\s*auto\\s+1fr/i,/@container[^@]*min-width\\s*:\\s*30rem/)")],
    css="""body { font-family: system-ui, sans-serif; }
.slot { container-type: inline-size; }
.alert { display: grid; grid-template-columns: 1fr; }
@container (min-width: 30rem) { .alert { grid-template-columns: auto 1fr; } }
""")

lab(6, 10, "Responsive: touch targets and phone safe areas",
    """Add touch friendly sizing and safe area padding to the bottom action bar.
  - the viewport meta includes viewport-fit=cover as well as width=device-width
  - .bar is position: fixed with bottom: 0
  - .bar has padding-bottom: env(safe-area-inset-bottom)
  - @media (pointer: coarse): .bar button has min-height: 44px and min-width: 44px""",
    """<div class="bar"><button>Ack</button><button>Escalate</button></div>""",
    page("""<div class="bar"><button>Ack</button><button>Escalate</button></div>""",
         """<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
"""),
    [c("edge to edge viewport", "/width\\s*=\\s*device-width/.test(M('viewport'))&&/viewport-fit\\s*=\\s*cover/.test(M('viewport'))"),
     c("bar pinned to the bottom", "C(/\\.bar(?![\\w-])(?!\\s+button)/,/position\\s*:\\s*fixed/i)&&C(/\\.bar(?![\\w-])(?!\\s+button)/,/(^|;)\\s*bottom\\s*:\\s*0/i)"),
     c("home indicator padding", "C(/\\.bar(?![\\w-])/,/padding-bottom\\s*:[^;]*env\\(\\s*safe-area-inset-bottom/i)"),
     c("44px targets on touch", "C(/\\.bar\\s+button/,/min-height\\s*:\\s*44px/i,/pointer\\s*:\\s*coarse/)&&C(/\\.bar\\s+button/,/min-width\\s*:\\s*44px/i,/pointer\\s*:\\s*coarse/)")],
    css="""body { font-family: system-ui, sans-serif; }
.bar { position: fixed; bottom: 0; left: 0; right: 0; padding-bottom: env(safe-area-inset-bottom); }
@media (pointer: coarse) { .bar button { min-height: 44px; min-width: 44px; } }
""")


# ---- Optimize: media ----

lab(7, 2, "Media: modern image formats with fallback",
    """Add a <picture> that offers AVIF, then WebP, then a JPEG fallback.
  - <picture> containing two <source> elements and one <img>, in that order
  - first source: srcset="/img/hall.avif" type="image/avif"
  - second source: srcset="/img/hall.webp" type="image/webp"
  - img: src="/img/hall.jpg", keeping its alt, width="1200" and height="800" """,
    """<img src="/img/hall.jpg" alt="Server hall with blue lighting" />""",
    page("""<picture>
  <source srcset="/img/hall.avif" type="image/avif" />
  <source srcset="/img/hall.webp" type="image/webp" />
  <img src="/img/hall.jpg" alt="Server hall with blue lighting" width="1200" height="800" />
</picture>"""),
    [c("sources best first", "T('source').map(s=>s.type+' '+s.srcset).join('|')==='image/avif /img/hall.avif|image/webp /img/hall.webp'"),
     c("inside one picture", "E('picture').length===1&&(E('picture')[0].in.match(/<source[\\s\\/>]/gi)||[]).length===2"),
     c("fallback comes last", "E('picture').some(p=>p.in.lastIndexOf('<source')<p.in.indexOf('<img')&&p.in.indexOf('<source')>=0)"),
     c("fallback image", "T('img').length===1&&T('img')[0].src==='/img/hall.jpg'&&T('img')[0].alt==='Server hall with blue lighting'&&T('img')[0].width==='1200'&&T('img')[0].height==='800'")])

lab(7, 3, "Media: different crop for wide screens",
    """Add art direction: a wide banner on large screens and a square crop on phones.
  - a <picture> with <source media="(min-width: 900px)" srcset="/img/team-wide.jpg">
  - a second <source media="(min-width: 600px)" srcset="/img/team-medium.jpg"> after it
  - the fallback <img src="/img/team-square.jpg" alt="Operations team at the desk">
  - do not use CSS display tricks or a second <img>""",
    """<img class="desktop" src="/img/team-wide.jpg" alt="Operations team at the desk" />
<img class="phone" src="/img/team-square.jpg" alt="Operations team at the desk" />""",
    page("""<picture>
  <source media="(min-width: 900px)" srcset="/img/team-wide.jpg" />
  <source media="(min-width: 600px)" srcset="/img/team-medium.jpg" />
  <img src="/img/team-square.jpg" alt="Operations team at the desk" />
</picture>"""),
    [c("wide crop", "T('source').some(s=>(s.media||'').replace(/\\s/g,'')==='(min-width:900px)'&&s.srcset==='/img/team-wide.jpg')"),
     c("largest breakpoint first", "T('source').map(s=>s.srcset).join()==='/img/team-wide.jpg,/img/team-medium.jpg'&&(T('source')[1].media||'').replace(/\\s/g,'')==='(min-width:600px)'"),
     c("one fallback image", "T('img').length===1&&T('img')[0].src==='/img/team-square.jpg'&&T('img')[0].alt==='Operations team at the desk'"),
     c("wrapped in picture", "E('picture').some(p=>/<source/i.test(p.in)&&/<img/i.test(p.in))")])

lab(7, 4, "Media: embed a demo video efficiently",
    """Add a <video> player that loads little data until the user presses play.
  - <video> with controls, preload="metadata", poster="/video/demo.jpg", width="640" and height="360"
  - no autoplay
  - two <source> children: /video/demo.webm (type video/webm) first, then /video/demo.mp4 (type video/mp4)
  - a fallback link to /video/demo.mp4 inside the video element""",
    """<a href="/video/demo.mp4">Watch the demo</a>""",
    page("""<video controls preload="metadata" poster="/video/demo.jpg" width="640" height="360">
  <source src="/video/demo.webm" type="video/webm" />
  <source src="/video/demo.mp4" type="video/mp4" />
  <a href="/video/demo.mp4">Download the demo video</a>
</video>"""),
    [c("player with controls", "T('video').some(v=>'controls' in v&&v.width==='640'&&v.height==='360')"),
     c("light until played", "T('video').some(v=>v.preload==='metadata'&&v.poster==='/video/demo.jpg'&&!('autoplay' in v))"),
     c("sources in order", "T('source').map(s=>s.src+' '+s.type).join('|')==='/video/demo.webm video/webm|/video/demo.mp4 video/mp4'"),
     c("fallback link inside", "E('video').some(v=>E('a',v.in).some(a=>a.a.href==='/video/demo.mp4'))")])

lab(7, 5, "Media: captions and translated subtitles",
    """Add text tracks to the training video.
  - <track kind="captions" src="/video/intro.en.vtt" srclang="en" label="English" default>
  - <track kind="subtitles" src="/video/intro.es.vtt" srclang="es" label="Spanish">
  - both tracks are inside the <video>, after its <source>
  - only the English track is default
  - keep controls on the video""",
    """<video controls>
  <source src="/video/intro.mp4" type="video/mp4" />
</video>""",
    page("""<video controls>
  <source src="/video/intro.mp4" type="video/mp4" />
  <track kind="captions" src="/video/intro.en.vtt" srclang="en" label="English" default />
  <track kind="subtitles" src="/video/intro.es.vtt" srclang="es" label="Spanish" />
</video>"""),
    [c("english captions", "T('track').some(t=>t.kind==='captions'&&t.src==='/video/intro.en.vtt'&&t.srclang==='en'&&t.label==='English'&&'default' in t)"),
     c("spanish subtitles", "T('track').some(t=>t.kind==='subtitles'&&t.src==='/video/intro.es.vtt'&&t.srclang==='es'&&t.label==='Spanish'&&!('default' in t))"),
     c("tracks inside the video", "E('video').some(v=>(v.in.match(/<track[\\s\\/>]/gi)||[]).length===2&&v.in.indexOf('<source')>=0&&v.in.indexOf('<source')<v.in.indexOf('<track'))"),
     c("controls kept", "T('video').some(v=>'controls' in v)&&T('track').length===2")])

lab(7, 6, "Media: incident call recording with transcript",
    """Add an <audio> player for the recorded incident call, plus a transcript link.
  - <audio controls preload="none">
  - sources: /audio/call.ogg (type audio/ogg) then /audio/call.mp3 (type audio/mpeg)
  - no autoplay
  - after the player, a link to /audio/call-transcript.html with the text "Read the transcript" """,
    """<p><a href="/audio/call.mp3">Incident call recording</a></p>""",
    page("""<p>Incident call recording</p>
<audio controls preload="none">
  <source src="/audio/call.ogg" type="audio/ogg" />
  <source src="/audio/call.mp3" type="audio/mpeg" />
</audio>
<p><a href="/audio/call-transcript.html">Read the transcript</a></p>"""),
    [c("player", "T('audio').some(a=>'controls' in a&&a.preload==='none'&&!('autoplay' in a))"),
     c("two formats", "E('audio').some(a=>(a.in.match(/<source[\\s\\/>]/gi)||[]).length===2)&&T('source').map(s=>s.src+' '+s.type).join('|')==='/audio/call.ogg audio/ogg|/audio/call.mp3 audio/mpeg'"),
     c("transcript link", "E('a').some(a=>a.a.href==='/audio/call-transcript.html'&&a.text==='Read the transcript')"),
     c("transcript follows the player", "PAGE_HTML.indexOf('</audio>')>=0&&PAGE_HTML.indexOf('</audio>')<PAGE_HTML.indexOf('call-transcript.html')")])

lab(7, 7, "Media: accessible inline SVG status chart",
    """Add an accessible inline <svg> bar chart for the uptime of three regions.
  - <svg> with role="img", viewBox="0 0 300 100" and aria-labelledby="chart-title chart-desc"
  - first children: <title id="chart-title">Uptime by region</title> and
    <desc id="chart-desc"> mentioning NYC, AMS and SGP
  - exactly three <rect> bars
  - no <img> and no width/height in pixels larger than the viewBox (the chart must scale)""",
    """<img src="/chart-screenshot.png" />""",
    page("""<svg role="img" viewBox="0 0 300 100" aria-labelledby="chart-title chart-desc">
  <title id="chart-title">Uptime by region</title>
  <desc id="chart-desc">NYC 99.99 percent, AMS 99.95 percent, SGP 99.90 percent.</desc>
  <rect x="20" y="5" width="60" height="95" />
  <rect x="120" y="10" width="60" height="90" />
  <rect x="220" y="18" width="60" height="82" />
</svg>"""),
    [c("vector chart", "T('svg').some(s=>s.role==='img'&&s.viewbox==='0 0 300 100')&&T('img').length===0"),
     c("labelled by title and description", "T('svg').some(s=>s['aria-labelledby']==='chart-title chart-desc'&&!('width' in s&&parseInt(s.width)>300))"),
     c("title and desc", "E('svg').some(s=>/^\\s*<title[\\s>]/i.test(s.in)&&E('title',s.in).some(t=>t.a.id==='chart-title'&&t.text==='Uptime by region')&&E('desc',s.in).some(d=>d.a.id==='chart-desc'&&['NYC','AMS','SGP'].every(r=>d.text.includes(r))))"),
     c("three bars", "E('svg').some(s=>(s.in.match(/<rect[\\s\\/>]/gi)||[]).length===3)")])

lab(7, 8, "Media: thumbnail gallery linking to full size",
    """Add a thumbnail gallery that loads small images and links to the originals.
  - a <ul class="gallery"> with three <li> items
  - each item is a link to /photos/1.jpg, /photos/2.jpg, /photos/3.jpg
  - each link contains an <img> with src /thumbs/1.jpg, /thumbs/2.jpg, /thumbs/3.jpg
  - alts: "Rack A cabling", "Rack B cabling", "Cooling unit"
  - each thumbnail has width="200", height="150" and loading="lazy" """,
    """<img src="/photos/1.jpg" width="200" />
<img src="/photos/2.jpg" width="200" />
<img src="/photos/3.jpg" width="200" />""",
    page("""<ul class="gallery">
  <li><a href="/photos/1.jpg"><img src="/thumbs/1.jpg" alt="Rack A cabling" width="200" height="150" loading="lazy" /></a></li>
  <li><a href="/photos/2.jpg"><img src="/thumbs/2.jpg" alt="Rack B cabling" width="200" height="150" loading="lazy" /></a></li>
  <li><a href="/photos/3.jpg"><img src="/thumbs/3.jpg" alt="Cooling unit" width="200" height="150" loading="lazy" /></a></li>
</ul>"""),
    [c("list of three", "E('ul').some(u=>u.a.class==='gallery'&&E('li',u.in).length===3)"),
     c("thumbnails link to originals", "[1,2,3].every(n=>E('a').some(a=>a.a.href==='/photos/'+n+'.jpg'&&a.in.includes('/thumbs/'+n+'.jpg')))"),
     c("distinct descriptions", "T('img').map(i=>i.alt).join('|')==='Rack A cabling|Rack B cabling|Cooling unit'"),
     c("small lazy images", "T('img').length===3&&T('img').every(i=>i.src.startsWith('/thumbs/')&&i.width==='200'&&i.height==='150'&&i.loading==='lazy')")])

lab(7, 9, "Media: decorative background video done right",
    """Add a silent looping background video that users can pause and that respects reduced motion.
  - <video class="bg" autoplay muted loop playsinline aria-hidden="true" poster="/bg.jpg">
  - a <source src="/bg.mp4" type="video/mp4">
  - a <button type="button" aria-pressed="false">Pause background video</button>
  - in styles.css, @media (prefers-reduced-motion: reduce): .bg has display: none
  - no controls on the video""",
    """<video class="bg" autoplay src="/bg.mp4"></video>
<h1>Uptime you can trust</h1>""",
    page("""<video class="bg" autoplay muted loop playsinline aria-hidden="true" poster="/bg.jpg">
  <source src="/bg.mp4" type="video/mp4" />
</video>
<button type="button" aria-pressed="false">Pause background video</button>
<h1>Uptime you can trust</h1>"""),
    [c("silent inline loop", "T('video').some(v=>['autoplay','muted','loop','playsinline'].every(k=>k in v)&&!('controls' in v))"),
     c("decorative with poster", "T('video').some(v=>v.class==='bg'&&v['aria-hidden']==='true'&&v.poster==='/bg.jpg')&&T('source').some(s=>s.src==='/bg.mp4'&&s.type==='video/mp4')"),
     c("pause control", "E('button').some(b=>b.a.type==='button'&&b.a['aria-pressed']==='false'&&b.text==='Pause background video')"),
     c("hidden for reduced motion", "C(/\\.bg(?![\\w-])/,/display\\s*:\\s*none/i,/prefers-reduced-motion\\s*:\\s*reduce/)")],
    css="""body { font-family: system-ui, sans-serif; }
@media (prefers-reduced-motion: reduce) { .bg { display: none; } }
""")

lab(7, 10, "Media: sharp logo on high density screens",
    """Add density candidates so the logo stays sharp on retina screens without wasting bytes.
  - <img src="/logo.png"> with srcset offering /logo.png 1x, /logo@2x.png 2x and /logo@3x.png 3x
  - width="120" height="32"
  - alt="Acme Cloud" (the logo is the home link's only content)
  - the image sits inside <a href="/">
  - use x descriptors, not w descriptors, and no sizes attribute""",
    """<a href="/"><img src="/logo@3x.png" /></a>""",
    page("""<a href="/"><img src="/logo.png" srcset="/logo.png 1x, /logo@2x.png 2x, /logo@3x.png 3x"
     width="120" height="32" alt="Acme Cloud" /></a>"""),
    [c("three densities", "T('img').some(i=>(i.srcset||'').split(',').map(s=>s.trim().replace(/\\s+/g,' ')).join('|')==='/logo.png 1x|/logo@2x.png 2x|/logo@3x.png 3x')"),
     c("small default", "T('img').some(i=>i.src==='/logo.png'&&i.width==='120'&&i.height==='32'&&!('sizes' in i))"),
     c("named for the link", "T('img').some(i=>i.alt==='Acme Cloud')"),
     c("home link", "E('a').some(a=>a.a.href==='/'&&/<img[\\s]/i.test(a.in)&&/srcset/i.test(a.in))")])


# ---- Optimize: tables ----

lab(8, 2, "Tables: caption and header scope for a latency report",
    """Add a caption and scoped headers to the latency table.
  - a <caption> with the text "p95 latency by region (ms)", as the first child of the table
  - the header cells Region, API and Database are <th scope="col">
  - the region names NYC and AMS are <th scope="row">
  - the numbers stay in <td>""",
    """<table>
  <tr><td>Region</td><td>API</td><td>Database</td></tr>
  <tr><td>NYC</td><td>120</td><td>18</td></tr>
  <tr><td>AMS</td><td>140</td><td>22</td></tr>
</table>""",
    page("""<table>
  <caption>p95 latency by region (ms)</caption>
  <thead><tr><th scope="col">Region</th><th scope="col">API</th><th scope="col">Database</th></tr></thead>
  <tbody>
    <tr><th scope="row">NYC</th><td>120</td><td>18</td></tr>
    <tr><th scope="row">AMS</th><td>140</td><td>22</td></tr>
  </tbody>
</table>"""),
    [c("caption first", "E('table').some(t=>/^\\s*<caption[\\s>]/i.test(t.in))&&E('caption').some(x=>x.text==='p95 latency by region (ms)')"),
     c("column headers", "E('th').filter(h=>h.a.scope==='col').map(h=>h.text).join()==='Region,API,Database'"),
     c("row headers", "E('th').filter(h=>h.a.scope==='row').map(h=>h.text).join()==='NYC,AMS'"),
     c("data cells", "E('td').map(d=>d.text).join()==='120,18,140,22'")])

lab(8, 3, "Tables: two level headers for error budgets",
    """Add grouped column headers for the two quarters.
  - first header row: <th rowspan="2" scope="col">Service</th>, then <th colspan="2" scope="colgroup">Q1</th>
    and <th colspan="2" scope="colgroup">Q2</th>
  - second header row: four <th scope="col"> cells: Errors, Budget, Errors, Budget
  - both rows are inside <thead>
  - define three column groups: a <colgroup> for Service, then two <colgroup span="2">""",
    """<table>
  <thead>
    <tr><th>Service</th><th>Q1 Errors</th><th>Q1 Budget</th><th>Q2 Errors</th><th>Q2 Budget</th></tr>
  </thead>
  <tbody><tr><th>api</th><td>40</td><td>100</td><td>70</td><td>100</td></tr></tbody>
</table>""",
    page("""<table>
  <colgroup></colgroup><colgroup span="2"></colgroup><colgroup span="2"></colgroup>
  <thead>
    <tr><th rowspan="2" scope="col">Service</th><th colspan="2" scope="colgroup">Q1</th><th colspan="2" scope="colgroup">Q2</th></tr>
    <tr><th scope="col">Errors</th><th scope="col">Budget</th><th scope="col">Errors</th><th scope="col">Budget</th></tr>
  </thead>
  <tbody><tr><th scope="row">api</th><td>40</td><td>100</td><td>70</td><td>100</td></tr></tbody>
</table>"""),
    [c("service spans both rows", "E('th').some(h=>h.a.rowspan==='2'&&h.a.scope==='col'&&h.text==='Service')"),
     c("quarter groups", "['Q1','Q2'].every(q=>E('th').some(h=>h.a.colspan==='2'&&h.a.scope==='colgroup'&&h.text===q))"),
     c("second header row", "E('thead').some(t=>{const r=E('tr',t.in);return r.length===2&&E('th',r[1].in).map(h=>h.a.scope+':'+h.text).join()==='col:Errors,col:Budget,col:Errors,col:Budget'})"),
     c("column groups", "T('colgroup').length===3&&T('colgroup').map(g=>g.span||'1').join()==='1,2,2'")])

lab(8, 4, "Tables: monthly cost totals in a footer",
    """Add a <tfoot> with the total of the monthly cloud cost table.
  - the table has <thead>, <tbody> (the three service rows) and <tfoot>, in that order
  - the footer row starts with <th scope="row">Total</th>
  - followed by <td>690</td> (the sum of the Cost column)
  - the Cost header and every cost cell, including the total, have class="num"
  - in styles.css, .num is right aligned""",
    """<table>
  <tr><th>Service</th><th>Cost</th></tr>
  <tr><td>Droplets</td><td>420</td></tr>
  <tr><td>Storage</td><td>180</td></tr>
  <tr><td>Bandwidth</td><td>90</td></tr>
</table>""",
    page("""<table>
  <thead><tr><th scope="col">Service</th><th scope="col" class="num">Cost</th></tr></thead>
  <tbody>
    <tr><th scope="row">Droplets</th><td class="num">420</td></tr>
    <tr><th scope="row">Storage</th><td class="num">180</td></tr>
    <tr><th scope="row">Bandwidth</th><td class="num">90</td></tr>
  </tbody>
  <tfoot><tr><th scope="row">Total</th><td class="num">690</td></tr></tfoot>
</table>"""),
    [c("sections in order", "E('table').some(t=>{const a=t.in.indexOf('<thead'),b=t.in.indexOf('<tbody'),f=t.in.indexOf('<tfoot');return a>=0&&a<b&&b<f})"),
     c("three data rows", "E('tbody').some(b=>E('tr',b.in).length===3)"),
     c("total row", "E('tfoot').some(f=>E('th',f.in).some(h=>h.a.scope==='row'&&h.text==='Total')&&E('td',f.in).some(d=>d.text==='690'))"),
     c("numeric cells marked", "E('th').some(h=>h.a.class==='num'&&h.text==='Cost')&&E('td').filter(d=>d.a.class==='num').map(d=>d.text).join()==='420,180,90,690'"),
     c("right aligned", "C(/\\.num(?![\\w-])/,/text-align\\s*:\\s*(right|end)/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.num { text-align: right; }
""")

lab(8, 5, "Tables: announce which column is sorted",
    """Add sortable column headers that expose the current sort order.
  - each of the three headers (Host, CPU, Memory) is a <th scope="col"> containing a <button type="button">
    with the column name
  - the table is sorted by CPU, highest first: only the CPU <th> has aria-sort="descending"
  - the body rows are ordered web-2 (91), web-1 (64), web-3 (12)""",
    """<table>
  <thead><tr><th onclick="sort(0)">Host</th><th onclick="sort(1)">CPU</th><th onclick="sort(2)">Memory</th></tr></thead>
  <tbody>
    <tr><td>web-1</td><td>64</td><td>40</td></tr>
    <tr><td>web-2</td><td>91</td><td>55</td></tr>
    <tr><td>web-3</td><td>12</td><td>30</td></tr>
  </tbody>
</table>""",
    page("""<table>
  <thead><tr>
    <th scope="col"><button type="button">Host</button></th>
    <th scope="col" aria-sort="descending"><button type="button">CPU</button></th>
    <th scope="col"><button type="button">Memory</button></th>
  </tr></thead>
  <tbody>
    <tr><td>web-2</td><td>91</td><td>55</td></tr>
    <tr><td>web-1</td><td>64</td><td>40</td></tr>
    <tr><td>web-3</td><td>12</td><td>30</td></tr>
  </tbody>
</table>"""),
    [c("buttons in headers", "(()=>{const h=E('th');return h.length===3&&h.map(x=>E('button',x.in).filter(b=>b.a.type==='button').map(b=>b.text).join()).join()==='Host,CPU,Memory'})()"),
     c("one sorted column", "(()=>{const s=E('th').filter(h=>'aria-sort' in h.a);return s.length===1&&s[0].a['aria-sort']==='descending'&&/CPU/.test(s[0].text)})()"),
     c("column scope", "E('th').length===3&&E('th').every(h=>h.a.scope==='col'&&!('onclick' in h.a))"),
     c("rows match the order", "E('tbody').some(b=>E('tr',b.in).map(r=>E('td',r.in).map(d=>d.text).join(' ')).join('|')==='web-2 91 55|web-1 64 40|web-3 12 30')")])

lab(8, 6, "Tables: scrollable wide table with sticky header",
    """Add a keyboard scrollable wrapper and a sticky header to the wide audit log table.
  - wrap the table in <div class="table-wrap" role="region" aria-labelledby="audit-title" tabindex="0">
  - the table has <caption id="audit-title">Audit log</caption>
  - .table-wrap has overflow: auto and a max-height
  - thead th is position: sticky with top: 0 and a background colour""",
    """<table>
  <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Resource</th><th>Source IP</th></tr></thead>
  <tbody><tr><td>10:02</td><td>priya</td><td>delete</td><td>volume/77</td><td>203.0.113.9</td></tr></tbody>
</table>""",
    page("""<div class="table-wrap" role="region" aria-labelledby="audit-title" tabindex="0">
  <table>
    <caption id="audit-title">Audit log</caption>
    <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Resource</th><th>Source IP</th></tr></thead>
    <tbody><tr><td>10:02</td><td>priya</td><td>delete</td><td>volume/77</td><td>203.0.113.9</td></tr></tbody>
  </table>
</div>"""),
    [c("focusable named region", "T('div').some(d=>d.class==='table-wrap'&&d.role==='region'&&d['aria-labelledby']==='audit-title'&&d.tabindex==='0')"),
     c("caption names it", "E('div').some(d=>E('caption',d.in).some(x=>x.a.id==='audit-title'&&x.text==='Audit log'))"),
     c("wrapper scrolls", "C(/\\.table-wrap(?![\\w-])/,/overflow(-x)?\\s*:\\s*(auto|scroll)/i)&&C(/\\.table-wrap(?![\\w-])/,/max-height\\s*:/i)"),
     c("sticky header", "C(/thead\\s+th/,/position\\s*:\\s*sticky/i)&&C(/thead\\s+th/,/(^|;)\\s*top\\s*:\\s*0/i)&&C(/thead\\s+th/,/background(-color)?\\s*:/i)")],
    css="""body { font-family: system-ui, sans-serif; }
.table-wrap { overflow: auto; max-height: 20rem; }
thead th { position: sticky; top: 0; background: #fff; }
""")

lab(8, 7, "Tables: stack rows on narrow screens",
    """Add data-label attributes and CSS so each row reads as a card on phones.
  - every body <td> has data-label equal to its column header: Alert, Severity or Owner
  - outside media queries the table stays a normal table
  - @media (max-width: 40rem): td is display: block
  - in the same media query, td::before shows the label with content: attr(data-label)
  - keep <thead> in the markup""",
    """<table>
  <thead><tr><th>Alert</th><th>Severity</th><th>Owner</th></tr></thead>
  <tbody>
    <tr><td>Disk full</td><td>high</td><td>storage</td></tr>
    <tr><td>Cert expiry</td><td>low</td><td>platform</td></tr>
  </tbody>
</table>""",
    page("""<table>
  <thead><tr><th>Alert</th><th>Severity</th><th>Owner</th></tr></thead>
  <tbody>
    <tr><td data-label="Alert">Disk full</td><td data-label="Severity">high</td><td data-label="Owner">storage</td></tr>
    <tr><td data-label="Alert">Cert expiry</td><td data-label="Severity">low</td><td data-label="Owner">platform</td></tr>
  </tbody>
</table>"""),
    [c("cells labelled", "E('td').map(d=>d.a['data-label']).join()==='Alert,Severity,Owner,Alert,Severity,Owner'"),
     c("cells stack when narrow", "C(/(^|,|\\s)td\\s*(,|$)/,/display\\s*:\\s*block/i,/max-width\\s*:\\s*40rem/)&&!C(/(^|,|\\s)td\\s*(,|$)/,/display\\s*:\\s*block/i)"),
     c("label printed", "C(/td::?before/,/content\\s*:\\s*attr\\(\\s*data-label\\s*\\)/i,/max-width\\s*:\\s*40rem/)"),
     c("headers kept", "E('thead').some(t=>E('th',t.in).length===3)")],
    css="""body { font-family: system-ui, sans-serif; }
@media (max-width: 40rem) {
  td { display: block; }
  td::before { content: attr(data-label); font-weight: 600; margin-right: 0.5rem; }
}
""")

lab(8, 8, "Tables: associate cells in an irregular on-call matrix",
    """Add id and headers attributes so each cell of the irregular on-call table names its headers.
  - header ids: "primary" (Primary), "backup" (Backup), "eu" (Europe), "us" (Americas)
  - the region rows "Europe" and "Americas" are <th colspan="2"> cells on their own row
  - every name cell has headers="<region id> <column id>", for example headers="eu primary"
  - the names are Ana (Europe primary), Bo (Europe backup), Cy (Americas primary), Di (Americas backup)""",
    """<table>
  <tr><td>Primary</td><td>Backup</td></tr>
  <tr><td colspan="2">Europe</td></tr>
  <tr><td>Ana</td><td>Bo</td></tr>
  <tr><td colspan="2">Americas</td></tr>
  <tr><td>Cy</td><td>Di</td></tr>
</table>""",
    page("""<table>
  <tr><th id="primary">Primary</th><th id="backup">Backup</th></tr>
  <tr><th id="eu" colspan="2">Europe</th></tr>
  <tr><td headers="eu primary">Ana</td><td headers="eu backup">Bo</td></tr>
  <tr><th id="us" colspan="2">Americas</th></tr>
  <tr><td headers="us primary">Cy</td><td headers="us backup">Di</td></tr>
</table>"""),
    [c("column header ids", "E('th').some(h=>h.a.id==='primary'&&h.text==='Primary')&&E('th').some(h=>h.a.id==='backup'&&h.text==='Backup')"),
     c("region headers", "[['eu','Europe'],['us','Americas']].every(([i,t])=>E('th').some(h=>h.a.id===i&&h.a.colspan==='2'&&h.text===t))"),
     c("europe cells", "E('td').some(d=>d.text==='Ana'&&d.a.headers==='eu primary')&&E('td').some(d=>d.text==='Bo'&&d.a.headers==='eu backup')"),
     c("americas cells", "E('td').some(d=>d.text==='Cy'&&d.a.headers==='us primary')&&E('td').some(d=>d.text==='Di'&&d.a.headers==='us backup')")])

lab(8, 9, "Tables: status that does not rely on colour",
    """Add readable status text and timestamps to the health check table.
  - each status cell has data-status "ok" or "fail" and the visible text "OK" or "Failing"
  - rows: db is ok, checked 2026-06-01T08:00Z; cache is fail, checked 2026-06-01T08:05Z
  - each checked time is a <time datetime="..."> inside its cell
  - in styles.css, td[data-status="fail"] is font-weight: bold, and the table uses
    font-variant-numeric: tabular-nums
  - no style attributes""",
    """<table>
  <tr><th>Check</th><th>Status</th><th>Checked</th></tr>
  <tr><td>db</td><td style="background:green"></td><td>08:00</td></tr>
  <tr><td>cache</td><td style="background:red"></td><td>08:05</td></tr>
</table>""",
    page("""<table>
  <tr><th>Check</th><th>Status</th><th>Checked</th></tr>
  <tr><td>db</td><td data-status="ok">OK</td><td><time datetime="2026-06-01T08:00Z">08:00</time></td></tr>
  <tr><td>cache</td><td data-status="fail">Failing</td><td><time datetime="2026-06-01T08:05Z">08:05</time></td></tr>
</table>"""),
    [c("status in words", "E('td').filter(d=>'data-status' in d.a).map(d=>d.a['data-status']+':'+d.text).join()==='ok:OK,fail:Failing'"),
     c("machine readable times", "E('td').flatMap(d=>E('time',d.in)).map(t=>t.a.datetime).join()==='2026-06-01T08:00Z,2026-06-01T08:05Z'"),
     c("failures emphasised", "C(/td\\[data-status=[\"']?fail[\"']?\\]/,/font-weight\\s*:\\s*(bold|[6-9]00)/i)"),
     c("aligned digits", "C(/(^|,)\\s*table\\s*(,|$)/,/font-variant-numeric\\s*:\\s*tabular-nums/i)"),
     c("no inline colour", "/data-status/.test(PAGE_HTML)&&!/\\sstyle\\s*=/i.test(PAGE_HTML)")],
    css="""body { font-family: system-ui, sans-serif; }
table { font-variant-numeric: tabular-nums; }
td[data-status="fail"] { font-weight: bold; }
""")

lab(8, 10, "Tables: meaningful empty state for an incident table",
    """Add an empty state row and a live summary to the incident table that currently has no data.
  - keep the four header cells: ID, Title, Severity, Opened, each <th scope="col">
  - <tbody id="incidents"> has exactly one row with a single <td colspan="4">
  - that cell reads "No open incidents"
  - before the table, a <p role="status" id="count">0 incidents</p>
  - the table has aria-describedby="count" """,
    """<table>
  <tr><th>ID</th><th>Title</th><th>Severity</th><th>Opened</th></tr>
</table>""",
    page("""<p role="status" id="count">0 incidents</p>
<table aria-describedby="count">
  <thead><tr><th scope="col">ID</th><th scope="col">Title</th><th scope="col">Severity</th><th scope="col">Opened</th></tr></thead>
  <tbody id="incidents"><tr><td colspan="4">No open incidents</td></tr></tbody>
</table>"""),
    [c("headers kept", "E('th').filter(h=>h.a.scope==='col').map(h=>h.text).join()==='ID,Title,Severity,Opened'"),
     c("empty state row", "E('tbody').some(b=>b.a.id==='incidents'&&E('tr',b.in).length===1&&E('td',b.in).length===1&&E('td',b.in)[0].a.colspan==='4'&&E('td',b.in)[0].text==='No open incidents')"),
     c("live count", "E('p').some(p=>p.a.role==='status'&&p.a.id==='count'&&p.text==='0 incidents')&&PAGE_HTML.indexOf('id=\"count\"')<PAGE_HTML.indexOf('<table')"),
     c("table described by count", "T('table').some(t=>t['aria-describedby']==='count')")])


# ---- Harden: security ----

lab(9, 2, "Security: isolate links that open a new tab",
    """Add rel protection to every link that opens in a new tab.
  - the two external links (https://status.example.net and https://forum.example.org) keep target="_blank"
    and get rel containing both noopener and noreferrer
  - the internal link /runbooks opens in the same tab (no target)
  - no link with target="_blank" is left without noopener""",
    """<a href="https://status.example.net" target="_blank">Vendor status</a>
<a href="https://forum.example.org" target="_blank" rel="opener">Forum</a>
<a href="/runbooks" target="_blank">Runbooks</a>""",
    page("""<a href="https://status.example.net" target="_blank" rel="noopener noreferrer">Vendor status</a>
<a href="https://forum.example.org" target="_blank" rel="noopener noreferrer">Forum</a>
<a href="/runbooks">Runbooks</a>"""),
    [c("status link protected", "T('a').some(a=>a.href==='https://status.example.net'&&a.target==='_blank'&&['noopener','noreferrer'].every(v=>(a.rel||'').split(/\\s+/).includes(v)))"),
     c("forum link protected", "T('a').some(a=>a.href==='https://forum.example.org'&&a.target==='_blank'&&['noopener','noreferrer'].every(v=>(a.rel||'').split(/\\s+/).includes(v))&&!(a.rel||'').split(/\\s+/).includes('opener'))"),
     c("internal link same tab", "T('a').some(a=>a.href==='/runbooks'&&!('target' in a))"),
     c("nothing unprotected", "T('a').length===3&&T('a').filter(a=>a.target==='_blank').every(a=>/\\bnoopener\\b/.test(a.rel||''))")])

lab(9, 3, "Security: subresource integrity for CDN assets",
    """Add integrity and crossorigin attributes so a tampered CDN file is rejected.
  - https://cdn.example.net/ui@2.1.0/ui.min.js has integrity="sha384-Qk7yT3" and crossorigin="anonymous"
  - https://cdn.example.net/ui@2.1.0/ui.min.css has integrity="sha384-Lm2pX9" and crossorigin="anonymous"
  - both URLs pin the exact version 2.1.0 (replace @latest)""",
    """<link rel="stylesheet" href="https://cdn.example.net/ui@latest/ui.min.css" />
<script src="https://cdn.example.net/ui@latest/ui.min.js"></script>""",
    page("""<link rel="stylesheet" href="https://cdn.example.net/ui@2.1.0/ui.min.css" integrity="sha384-Lm2pX9" crossorigin="anonymous" />
<script src="https://cdn.example.net/ui@2.1.0/ui.min.js" integrity="sha384-Qk7yT3" crossorigin="anonymous"></script>"""),
    [c("script integrity", "T('script').some(s=>s.src==='https://cdn.example.net/ui@2.1.0/ui.min.js'&&s.integrity==='sha384-Qk7yT3')"),
     c("stylesheet integrity", "L('stylesheet').some(l=>l.href==='https://cdn.example.net/ui@2.1.0/ui.min.css'&&l.integrity==='sha384-Lm2pX9')"),
     c("anonymous cors", "T('script').some(s=>s.integrity&&s.crossorigin==='anonymous')&&L('stylesheet').some(l=>l.integrity&&l.crossorigin==='anonymous')"),
     c("version pinned", "/ui@2\\.1\\.0/.test(PAGE_HTML)&&!/@latest/.test(PAGE_HTML)")])

lab(9, 4, "Security: sandbox a third-party widget",
    """Add a restrictive sandbox to the embedded third-party widget.
  - the iframe has a sandbox attribute with exactly allow-scripts and allow-forms
  - it must not include allow-same-origin or allow-top-navigation
  - referrerpolicy="no-referrer"
  - allow="" (grant no camera, microphone or geolocation)
  - title="Support chat" and the src is unchanged""",
    """<iframe src="https://widget.example.org/chat" allow="camera; microphone; geolocation"></iframe>""",
    page("""<iframe src="https://widget.example.org/chat" title="Support chat" sandbox="allow-scripts allow-forms"
        referrerpolicy="no-referrer" allow=""></iframe>"""),
    [c("minimal sandbox", "T('iframe').some(f=>(f.sandbox||'').trim().split(/\\s+/).sort().join()==='allow-forms,allow-scripts')"),
     c("no origin escape", "T('iframe').some(f=>'sandbox' in f)&&!/allow-same-origin|allow-top-navigation/.test(PAGE_HTML)"),
     c("no referrer leak", "T('iframe').some(f=>f.referrerpolicy==='no-referrer')"),
     c("no device permissions", "T('iframe').some(f=>f.allow==='')"),
     c("titled and same source", "T('iframe').some(f=>f.title==='Support chat'&&f.src==='https://widget.example.org/chat')")])

lab(9, 5, "Security: send login credentials safely",
    """Add the correct method and field types so credentials never end up in a URL.
  - the form uses method="post" and action="/session"
  - username input: name="username", autocomplete="username", required
  - password input: name="password", type="password", autocomplete="current-password", required
  - no input has a pre-filled password value""",
    """<form action="http://example.com/session" method="get">
  <input name="username" />
  <input name="password" type="text" value="admin123" />
  <button>Sign in</button>
</form>""",
    page("""<form action="/session" method="post">
  <label>Username <input name="username" autocomplete="username" required /></label>
  <label>Password <input name="password" type="password" autocomplete="current-password" required /></label>
  <button>Sign in</button>
</form>"""),
    [c("posts to the session endpoint", "T('form').some(f=>(f.method||'').toLowerCase()==='post'&&f.action==='/session')"),
     c("username field", "T('input').some(i=>i.name==='username'&&i.autocomplete==='username'&&'required' in i)"),
     c("masked password", "T('input').some(i=>i.name==='password'&&i.type==='password'&&i.autocomplete==='current-password'&&'required' in i)"),
     c("no hardcoded secret", "T('input').filter(i=>i.name==='password').every(i=>i.type==='password'&&!i.value)")])

lab(9, 6, "Security: stop leaking tokens through the referrer",
    """Add a referrer policy so reset tokens in the URL are not sent to other sites.
  - in the head, <meta name="referrer" content="strict-origin-when-cross-origin">
  - the external help link https://help.example.org has referrerpolicy="no-referrer"
  - the analytics pixel https://stats.example.org/p.gif has referrerpolicy="no-referrer" and alt=""
  - no referrerpolicy="unsafe-url" anywhere""",
    """<a href="https://help.example.org" referrerpolicy="unsafe-url">Help</a>
<img src="https://stats.example.org/p.gif" referrerpolicy="unsafe-url" />""",
    page("""<a href="https://help.example.org" referrerpolicy="no-referrer">Help</a>
<img src="https://stats.example.org/p.gif" alt="" referrerpolicy="no-referrer" />""",
         """<meta name="referrer" content="strict-origin-when-cross-origin" />
"""),
    [c("page policy", "M('referrer')==='strict-origin-when-cross-origin'"),
     c("help link sends nothing", "T('a').some(a=>a.href==='https://help.example.org'&&a.referrerpolicy==='no-referrer')"),
     c("pixel sends nothing", "T('img').some(i=>i.src==='https://stats.example.org/p.gif'&&i.referrerpolicy==='no-referrer'&&i.alt==='')"),
     c("unsafe policy gone", "/referrer/.test(PAGE_HTML)&&!/unsafe-url/.test(PAGE_HTML)")])

lab(9, 7, "Security: remove inline script for a strict CSP",
    """Add a script-src policy and move all inline JavaScript out of the markup.
  - CSP meta (http-equiv="Content-Security-Policy") containing script-src 'self', object-src 'none' and
    base-uri 'none'
  - the policy must not contain 'unsafe-inline' or 'unsafe-eval'
  - no inline <script> content, no on* attributes and no javascript: URLs
  - the behaviour is loaded with <script src="/js/console.js" defer>
  - the button keeps id="restart" """,
    """<button id="restart" onclick="restart()">Restart</button>
<a href="javascript:void(help())">Help</a>
<script>function restart() { fetch('/restart') }</script>""",
    page("""<button id="restart">Restart</button>
<a href="/help">Help</a>""", """<meta http-equiv="Content-Security-Policy" content="script-src 'self'; object-src 'none'; base-uri 'none'" />
<script src="/js/console.js" defer></script>
"""),
    [c("strict policy", "[\"script-src 'self'\",\"object-src 'none'\",\"base-uri 'none'\"].every(d=>M('content-security-policy').split(';').map(x=>x.trim()).includes(d))"),
     c("no unsafe keywords", "M('content-security-policy').length>0&&!/unsafe-(inline|eval)/.test(M('content-security-policy'))"),
     c("no inline code", "E('script').every(s=>s.in.trim()==='')&&!/\\son[a-z]+\\s*=|javascript:/i.test(PAGE_HTML)"),
     c("external deferred script", "T('script').some(s=>s.src==='/js/console.js'&&'defer' in s)&&T('button').some(b=>b.id==='restart')")])

lab(9, 8, "Security: eliminate mixed content",
    """Add upgrade-insecure-requests and switch every http:// URL to https://.
  - in the head, a CSP meta containing upgrade-insecure-requests
  - the image, script and stylesheet from assets.example.net use https://
  - the form posts to https://api.example.net/feedback
  - no http:// URL remains anywhere""",
    """<link rel="stylesheet" href="http://assets.example.net/a.css" />
<img src="http://assets.example.net/logo.png" alt="Logo" />
<form action="http://api.example.net/feedback" method="post"><input name="msg" /><button>Send</button></form>
<script src="http://assets.example.net/a.js"></script>""",
    page("""<link rel="stylesheet" href="https://assets.example.net/a.css" />
<img src="https://assets.example.net/logo.png" alt="Logo" />
<form action="https://api.example.net/feedback" method="post"><input name="msg" /><button>Send</button></form>
<script src="https://assets.example.net/a.js"></script>""",
         """<meta http-equiv="Content-Security-Policy" content="upgrade-insecure-requests" />
"""),
    [c("upgrade directive", "/upgrade-insecure-requests/.test(M('content-security-policy'))"),
     c("secure assets", "L('stylesheet').some(l=>l.href==='https://assets.example.net/a.css')&&T('img').some(i=>i.src==='https://assets.example.net/logo.png')&&T('script').some(s=>s.src==='https://assets.example.net/a.js')"),
     c("secure form target", "T('form').some(f=>f.action==='https://api.example.net/feedback'&&f.method==='post')"),
     c("no plain http", "/https:\\/\\//.test(PAGE_HTML)&&!/http:\\/\\//i.test(PAGE_HTML)")])

lab(9, 9, "Security: protect state-changing actions from forgery",
    """Add POST forms with a CSRF token for the actions that change data.
  - sign out: <form method="post" action="/logout"> with a submit button "Sign out"
  - delete key: <form method="post" action="/keys/42/delete"> with a submit button "Delete key"
  - each form has a hidden input name="csrf_token" with value="{{ csrf_token }}"
  - no <a> may point at /logout or /keys/42/delete""",
    """<a href="/logout">Sign out</a>
<a href="/keys/42/delete">Delete key</a>""",
    page("""<form method="post" action="/logout">
  <input type="hidden" name="csrf_token" value="{{ csrf_token }}" />
  <button type="submit">Sign out</button>
</form>
<form method="post" action="/keys/42/delete">
  <input type="hidden" name="csrf_token" value="{{ csrf_token }}" />
  <button type="submit">Delete key</button>
</form>"""),
    [c("sign out posts", "E('form').some(f=>f.a.method==='post'&&f.a.action==='/logout'&&E('button',f.in).some(b=>b.text==='Sign out'&&(b.a.type||'submit')==='submit'))"),
     c("delete posts", "E('form').some(f=>f.a.method==='post'&&f.a.action==='/keys/42/delete'&&E('button',f.in).some(b=>b.text==='Delete key'&&(b.a.type||'submit')==='submit'))"),
     c("token in each form", "E('form').length===2&&E('form').every(f=>/<input(?=[^>]*name\\s*=\\s*[\"']csrf_token[\"'])(?=[^>]*type\\s*=\\s*[\"']hidden[\"'])[^>]*value\\s*=\\s*[\"']\\{\\{ csrf_token \\}\\}[\"']/i.test(f.in))"),
     c("no destructive links", "E('form').length===2&&!T('a').some(a=>/\\/logout|\\/delete/.test(a.href||''))")])

lab(9, 10, "Security: harden the change password form",
    """Add password manager and one-time code support to the change password form.
  - method="post"
  - name="current": type password, autocomplete="current-password", required
  - name="new": type password, autocomplete="new-password", required, minlength="12" and no maxlength below 64
  - name="otp": autocomplete="one-time-code", inputmode="numeric", pattern="[0-9]{6}", required
  - no onpaste attribute (pasting from a password manager must work)""",
    """<form action="/password">
  <input name="current" type="password" />
  <input name="new" type="password" maxlength="12" onpaste="return false" />
  <input name="otp" />
  <button>Change</button>
</form>""",
    page("""<form action="/password" method="post">
  <label>Current <input name="current" type="password" autocomplete="current-password" required /></label>
  <label>New <input name="new" type="password" autocomplete="new-password" required minlength="12" /></label>
  <label>Code <input name="otp" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" required /></label>
  <button>Change</button>
</form>"""),
    [c("posted", "T('form').some(f=>(f.method||'').toLowerCase()==='post')"),
     c("current password", "T('input').some(i=>i.name==='current'&&i.type==='password'&&i.autocomplete==='current-password'&&'required' in i)"),
     c("strong new password", "T('input').some(i=>i.name==='new'&&i.type==='password'&&i.autocomplete==='new-password'&&'required' in i&&i.minlength==='12'&&(!('maxlength' in i)||Number(i.maxlength)>=64))"),
     c("one time code", "T('input').some(i=>i.name==='otp'&&i.autocomplete==='one-time-code'&&i.inputmode==='numeric'&&i.pattern==='[0-9]{6}'&&'required' in i)"),
     c("paste allowed", "/autocomplete/.test(PAGE_HTML)&&!/onpaste/i.test(PAGE_HTML)")])


# ---- Project: metadata ----

lab(10, 2, "Metadata: Twitter card for the launch page",
    """Add Twitter card meta tags in the head of the launch page.
  - twitter:card = summary_large_image
  - twitter:site = @acmecloud
  - twitter:title = "Managed Queues are live"
  - twitter:image = https://example.com/social/queues.png
  - twitter:image:alt = "Diagram of a managed queue"
Use name="..." and content="..." on each.""",
    """<h1>Managed Queues are live</h1>""",
    page("""<h1>Managed Queues are live</h1>""", """<meta name="twitter:card" content="summary_large_image" />
<meta name="twitter:site" content="@acmecloud" />
<meta name="twitter:title" content="Managed Queues are live" />
<meta name="twitter:image" content="https://example.com/social/queues.png" />
<meta name="twitter:image:alt" content="Diagram of a managed queue" />
"""),
    [c("card type", "M('twitter:card')==='summary_large_image'"),
     c("account and title", "M('twitter:site')==='@acmecloud'&&M('twitter:title')==='Managed Queues are live'"),
     c("absolute image", "M('twitter:image')==='https://example.com/social/queues.png'"),
     c("image alt", "M('twitter:image:alt')==='Diagram of a managed queue'")])

lab(10, 3, "Metadata: complete Open Graph preview image",
    """Add the full Open Graph image and URL data so chat apps render a preview.
  - og:url = https://example.com/pricing
  - og:description = "Simple pricing for every team"
  - og:image = https://example.com/og/pricing.png (absolute URL)
  - og:image:width = 1200, og:image:height = 630
  - og:image:alt = "Pricing table"
  - og:site_name = "Acme Cloud"
Use property="..." on each.""",
    """<h1>Pricing</h1>""",
    page("""<h1>Pricing</h1>""", """<meta property="og:url" content="https://example.com/pricing" />
<meta property="og:description" content="Simple pricing for every team" />
<meta property="og:image" content="https://example.com/og/pricing.png" />
<meta property="og:image:width" content="1200" />
<meta property="og:image:height" content="630" />
<meta property="og:image:alt" content="Pricing table" />
<meta property="og:site_name" content="Acme Cloud" />
"""),
    [c("url and description", "M('og:url')==='https://example.com/pricing'&&M('og:description')==='Simple pricing for every team'"),
     c("absolute image", "M('og:image')==='https://example.com/og/pricing.png'"),
     c("image size", "M('og:image:width')==='1200'&&M('og:image:height')==='630'"),
     c("alt and site name", "M('og:image:alt')==='Pricing table'&&M('og:site_name')==='Acme Cloud'"),
     c("property attribute used", "T('meta').filter(m=>/^og:/.test(m.property||'')).length===7")])

lab(10, 4, "Metadata: installable web app manifest and theme colour",
    """Add the head tags that make the status dashboard installable.
  - <link rel="manifest" href="/manifest.webmanifest">
  - <meta name="theme-color" content="#0b5fff" media="(prefers-color-scheme: light)">
  - <meta name="theme-color" content="#0a1a33" media="(prefers-color-scheme: dark)">
  - <meta name="application-name" content="Status">
  - <meta name="viewport" content="width=device-width, initial-scale=1">""",
    """<h1>Status</h1>""",
    page("""<h1>Status</h1>""", """<link rel="manifest" href="/manifest.webmanifest" />
<meta name="theme-color" content="#0b5fff" media="(prefers-color-scheme: light)" />
<meta name="theme-color" content="#0a1a33" media="(prefers-color-scheme: dark)" />
<meta name="application-name" content="Status" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
"""),
    [c("manifest", "L('manifest').some(l=>l.href==='/manifest.webmanifest')"),
     c("light theme colour", "T('meta').some(m=>m.name==='theme-color'&&m.content==='#0b5fff'&&/prefers-color-scheme\\s*:\\s*light/.test(m.media||''))"),
     c("dark theme colour", "T('meta').some(m=>m.name==='theme-color'&&m.content==='#0a1a33'&&/prefers-color-scheme\\s*:\\s*dark/.test(m.media||''))"),
     c("app name and viewport", "M('application-name')==='Status'&&/device-width/.test(M('viewport'))")])

lab(10, 5, "Metadata: favicons for every surface",
    """Add the favicon set in the head.
  - <link rel="icon" href="/favicon.ico" sizes="32x32">
  - <link rel="icon" href="/icon.svg" type="image/svg+xml">
  - <link rel="apple-touch-icon" href="/apple-touch-icon.png"> with sizes="180x180"
  - <link rel="mask-icon" href="/pinned.svg" color="#0b5fff">
  - remove the obsolete rel="shortcut icon" """,
    """<link rel="shortcut icon" href="/favicon.ico" />
<h1>Console</h1>""",
    page("""<h1>Console</h1>""", """<link rel="icon" href="/favicon.ico" sizes="32x32" />
<link rel="icon" href="/icon.svg" type="image/svg+xml" />
<link rel="apple-touch-icon" href="/apple-touch-icon.png" sizes="180x180" />
<link rel="mask-icon" href="/pinned.svg" color="#0b5fff" />
"""),
    [c("ico and svg", "L('icon').some(l=>l.href==='/favicon.ico'&&l.sizes==='32x32')&&L('icon').some(l=>l.href==='/icon.svg'&&l.type==='image/svg+xml')"),
     c("apple touch icon", "L('apple-touch-icon').some(l=>l.href==='/apple-touch-icon.png'&&l.sizes==='180x180')"),
     c("pinned tab icon", "L('mask-icon').some(l=>l.href==='/pinned.svg'&&l.color==='#0b5fff')"),
     c("legacy rel removed", "L('icon').length===2&&!T('link').some(l=>/shortcut/i.test(l.rel||''))")])

lab(10, 6, "Metadata: advertise release feeds",
    """Add feed discovery links so readers can subscribe to release notes.
  - in the head, <link rel="alternate" type="application/rss+xml" title="Releases (RSS)" href="/releases.rss">
  - <link rel="alternate" type="application/atom+xml" title="Releases (Atom)" href="/releases.atom">
  - <link rel="alternate" type="application/feed+json" title="Releases (JSON)" href="/releases.json">
  - in the body, a visible link to /releases.rss with the text "Subscribe" """,
    """<h1>Releases</h1>""",
    page("""<h1>Releases</h1>
<a href="/releases.rss">Subscribe</a>""", """<link rel="alternate" type="application/rss+xml" title="Releases (RSS)" href="/releases.rss" />
<link rel="alternate" type="application/atom+xml" title="Releases (Atom)" href="/releases.atom" />
<link rel="alternate" type="application/feed+json" title="Releases (JSON)" href="/releases.json" />
"""),
    [c("rss", "L('alternate').some(l=>l.type==='application/rss+xml'&&l.href==='/releases.rss'&&l.title==='Releases (RSS)')"),
     c("atom", "L('alternate').some(l=>l.type==='application/atom+xml'&&l.href==='/releases.atom'&&l.title==='Releases (Atom)')"),
     c("json feed", "L('alternate').some(l=>l.type==='application/feed+json'&&l.href==='/releases.json'&&l.title==='Releases (JSON)')"),
     c("visible subscribe link", "E('a').some(a=>a.a.href==='/releases.rss'&&a.text==='Subscribe')")])

lab(10, 7, "Metadata: organisation structured data",
    """Add JSON-LD describing the company on its about page.
  - a <script type="application/ld+json"> with "@context": "https://schema.org" and "@type": "Organization"
  - "name": "Acme Cloud", "url": "https://example.com", "logo": "https://example.com/logo.png"
  - "sameAs": an array with https://github.com/acme-example and https://www.linkedin.com/company/acme-example
  - "contactPoint": {"@type": "ContactPoint", "contactType": "customer support",
    "email": "support@example.com"}""",
    """<h1>About Acme Cloud</h1>""",
    page("""<h1>About Acme Cloud</h1>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "Organization", "name": "Acme Cloud", "url": "https://example.com",
 "logo": "https://example.com/logo.png",
 "sameAs": ["https://github.com/acme-example", "https://www.linkedin.com/company/acme-example"],
 "contactPoint": {"@type": "ContactPoint", "contactType": "customer support", "email": "support@example.com"}}
</script>"""),
    [c("organisation block", "!!LD('Organization')&&LD('Organization')['@context']==='https://schema.org'&&LD('Organization').name==='Acme Cloud'"),
     c("url and logo", "!!LD('Organization')&&LD('Organization').url==='https://example.com'&&LD('Organization').logo==='https://example.com/logo.png'"),
     c("profiles", "!!LD('Organization')&&Array.isArray(LD('Organization').sameAs)&&['https://github.com/acme-example','https://www.linkedin.com/company/acme-example'].every(u=>LD('Organization').sameAs.includes(u))"),
     c("support contact", "!!LD('Organization')&&!!LD('Organization').contactPoint&&LD('Organization').contactPoint['@type']==='ContactPoint'&&LD('Organization').contactPoint.contactType==='customer support'&&LD('Organization').contactPoint.email==='support@example.com'")])

lab(10, 8, "Metadata: breadcrumbs with matching structured data",
    """Add a visible breadcrumb trail and the matching BreadcrumbList data.
  - <nav aria-label="Breadcrumb"> with an <ol> of three items: Home (/), Docs (/docs), Volumes
  - Home and Docs are links; "Volumes" is the current page: a link to /docs/volumes with aria-current="page"
  - JSON-LD "@type": "BreadcrumbList" whose itemListElement has three ListItem objects with position 1, 2, 3,
    name Home, Docs, Volumes and item https://example.com/, https://example.com/docs,
    https://example.com/docs/volumes""",
    """<p>Home &gt; Docs &gt; Volumes</p>
<h1>Volumes</h1>""",
    page("""<nav aria-label="Breadcrumb">
  <ol>
    <li><a href="/">Home</a></li>
    <li><a href="/docs">Docs</a></li>
    <li><a href="/docs/volumes" aria-current="page">Volumes</a></li>
  </ol>
</nav>
<h1>Volumes</h1>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
 {"@type": "ListItem", "position": 1, "name": "Home", "item": "https://example.com/"},
 {"@type": "ListItem", "position": 2, "name": "Docs", "item": "https://example.com/docs"},
 {"@type": "ListItem", "position": 3, "name": "Volumes", "item": "https://example.com/docs/volumes"}]}
</script>"""),
    [c("visible trail", "E('nav').some(n=>n.a['aria-label']==='Breadcrumb'&&E('ol',n.in).length===1&&E('a',n.in).map(a=>a.a.href+' '+a.text).join('|')==='/ Home|/docs Docs|/docs/volumes Volumes')"),
     c("current page marked", "(()=>{const a=T('a').filter(x=>x['aria-current']==='page');return a.length===1&&a[0].href==='/docs/volumes'})()"),
     c("breadcrumb data", "!!LD('BreadcrumbList')&&(LD('BreadcrumbList').itemListElement||[]).map(i=>i['@type']+':'+i.position+':'+i.name).join()==='ListItem:1:Home,ListItem:2:Docs,ListItem:3:Volumes'"),
     c("item urls", "!!LD('BreadcrumbList')&&(LD('BreadcrumbList').itemListElement||[]).map(i=>i.item).join()==='https://example.com/,https://example.com/docs,https://example.com/docs/volumes'")])

lab(10, 9, "Metadata: article sharing properties",
    """Add Open Graph article metadata to the engineering blog post.
  - og:type = article
  - article:published_time = 2026-04-09T09:00:00Z
  - article:modified_time = 2026-04-11T15:30:00Z
  - article:author = https://example.com/authors/noor
  - article:section = Engineering
  - two separate article:tag entries: kubernetes and networking
  - <meta name="author" content="Noor Haddad">""",
    """<h1>Debugging pod DNS</h1>""",
    page("""<h1>Debugging pod DNS</h1>""", """<meta property="og:type" content="article" />
<meta property="article:published_time" content="2026-04-09T09:00:00Z" />
<meta property="article:modified_time" content="2026-04-11T15:30:00Z" />
<meta property="article:author" content="https://example.com/authors/noor" />
<meta property="article:section" content="Engineering" />
<meta property="article:tag" content="kubernetes" />
<meta property="article:tag" content="networking" />
<meta name="author" content="Noor Haddad" />
"""),
    [c("article type", "M('og:type')==='article'"),
     c("timestamps", "M('article:published_time')==='2026-04-09T09:00:00Z'&&M('article:modified_time')==='2026-04-11T15:30:00Z'"),
     c("author and section", "M('article:author')==='https://example.com/authors/noor'&&M('article:section')==='Engineering'&&M('author')==='Noor Haddad'"),
     c("one tag per meta", "T('meta').filter(m=>m.property==='article:tag').map(m=>m.content).join()==='kubernetes,networking'")])

lab(10, 10, "Metadata: rich embeds with oEmbed and video tags",
    """Add embed discovery to the recorded webinar page.
  - <link rel="alternate" type="application/json+oembed" title="Webinar" href="https://example.com/oembed?url=https%3A%2F%2Fexample.com%2Fwebinar">
  - og:video = https://example.com/webinar.mp4
  - og:video:type = video/mp4
  - og:video:width = 1280 and og:video:height = 720
  - og:type = video.other""",
    """<h1>Capacity planning webinar</h1>""",
    page("""<h1>Capacity planning webinar</h1>""", """<link rel="alternate" type="application/json+oembed" title="Webinar" href="https://example.com/oembed?url=https%3A%2F%2Fexample.com%2Fwebinar" />
<meta property="og:type" content="video.other" />
<meta property="og:video" content="https://example.com/webinar.mp4" />
<meta property="og:video:type" content="video/mp4" />
<meta property="og:video:width" content="1280" />
<meta property="og:video:height" content="720" />
"""),
    [c("oembed discovery", "L('alternate').some(l=>l.type==='application/json+oembed'&&l.title==='Webinar'&&l.href==='https://example.com/oembed?url=https%3A%2F%2Fexample.com%2Fwebinar')"),
     c("video file", "M('og:video')==='https://example.com/webinar.mp4'&&M('og:video:type')==='video/mp4'"),
     c("video size", "M('og:video:width')==='1280'&&M('og:video:height')==='720'"),
     c("video object type", "M('og:type')==='video.other'")])
