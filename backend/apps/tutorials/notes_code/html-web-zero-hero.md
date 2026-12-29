reading: The HTML Living Standard (html.spec.whatwg.org), MDN Web Docs and the W3C Web Content Accessibility Guidelines.

@@ 1 Document structure and DOCTYPE
== why
An HTML file is not handed to the screen as text. The browser parses it into a tree of objects, the DOM, and everything you see, style or script afterwards works on that tree. Document structure is the set of rules that decide what tree you get.

Two things at the top of a page matter far more than their size suggests. The first is `<!DOCTYPE html>`. It is not a tag and it does not load anything. Its only job today is to switch the browser into standards mode. Without it the browser assumes the page was written for the browsers of the late 1990s and imitates their layout bugs, which is called quirks mode. A page in quirks mode often looks almost right, so the problem surfaces months later as a height, a table font or a length that behaves differently from every reference you read.

The second is the skeleton: `<html lang="en">`, a `<head>` holding information about the page, and a `<body>` holding the content. `<meta charset="utf-8">` tells the parser how to turn bytes into characters, and `<title>` names the tab, the bookmark and the search result.

The reason to learn the rules, and not just copy a template, is that HTML parsing never fails. Bad markup produces no error. The parser repairs it by fixed rules, and the repaired tree may not be the one you meant to write.

== inside
Parsing has two stages. The tokenizer reads characters and emits tokens: a DOCTYPE, a start tag, an end tag, text, a comment. The tree builder consumes those tokens while keeping a stack of open elements and an "insertion mode" (before head, in head, in body, in table, and so on). The mode decides what each token means.

The DOCTYPE is examined first. If it is missing, or is one of a list of old public identifiers, the document is flagged as quirks. `document.compatMode` reports the result.

| Token the parser meets | What the tree builder does |
|---|---|
| `<title>` before any `<html>` | creates `html` and `head` itself, then adds the title |
| the first ordinary text or `<p>` | closes `head` and opens `body` |
| `<div>` while a `<p>` is open | closes the `p` first, because `p` cannot contain a `div` |
| `</p>` with no open `p` | creates an empty `p` element |
| a second `<body>` tag | copies over new attributes only, creates nothing |
| `<div />` | ignores the slash, so the `div` stays open |

The last row surprises people who know XML or JSX. In HTML only void elements (`br`, `img`, `input`, `meta`, `link` and a few others) have no end tag, and a trailing slash does not close anything else.

> **Note:** View Source shows the bytes the server sent. The Elements panel shows the tree after repair. When they disagree, the parser rewrote your markup, and the Elements panel is what your CSS selectors see.

== diagram
type: flow
title: From bytes to a document tree
- Decode: bytes become characters using the HTTP charset header or the meta charset
- Tokenize: characters become DOCTYPE, tag, text and comment tokens
- Choose mode: the DOCTYPE token selects standards mode or quirks mode
- Build tree: a stack of open elements places each node, repairing bad nesting
- Finish: DOMContentLoaded fires once parsing and deferred scripts are done

== examples
### Standards mode and the skeleton you did not type
This page omits `html`, `head` and `body` tags on purpose. The parser creates all three.

```html
<!DOCTYPE html>
<meta charset="utf-8">
<title>  Release   notes </title>
<p>Version 2 is out.</p>
<script>
console.log(document.compatMode);
console.log(document.doctype.name);
console.log(document.documentElement.tagName);
console.log([...document.head.children].map(e => e.tagName).join(" "));
console.log(document.body.tagName);
console.log(document.title);
</script>
```

The title also shows that `document.title` collapses extra spaces.

```output
CSS1Compat
html
HTML
META TITLE
BODY
Release notes
```

### The same CSS with and without a DOCTYPE
There is no DOCTYPE here, so two old behaviours switch on: a width without a unit is accepted, and a percentage height resolves against the window even though `body` has no height.

```html
<html>
<head>
<style>
html, body { margin: 0; }
#box { width: 200; height: 50%; }
</style>
</head>
<body>
<div id="box"></div>
<script>
const r = document.getElementById("box").getBoundingClientRect();
console.log(document.compatMode, document.doctype);
console.log(r.width, r.height);
</script>
</body>
</html>
```

```output
BackCompat null
200 350
```

Add `<!DOCTYPE html>` and the box becomes 1000 wide and 0 high: `200` is invalid without `px`, and 50% of an automatic height means nothing.

### Watching the parser repair nesting
```html
<!DOCTYPE html>
<body>
<p>Before <div>a block</div> after</p>
<script>
for (const node of document.body.children) {
  console.log(node.tagName, JSON.stringify(node.textContent.trim().slice(0, 20)));
}
</script>
</body>
```

One paragraph in the source became two paragraphs around a `div`, and the word "after" belongs to neither.

```output
P "Before"
DIV "a block"
P ""
SCRIPT "for (const node of d"
```

== fail
**1. Accented letters show as sequences such as `Ã©`**

Cause: The file was saved as UTF-8 but the browser decoded it as Windows-1252, because neither the Content-Type header nor a meta tag declared the encoding.

Fix: Put `<meta charset="utf-8">` first inside `head` (it must be within the first 1024 bytes) and make the server send `Content-Type: text/html; charset=utf-8`.

**2. A CSS selector like `div > p` or `table > tr` matches nothing although the source looks right**

Cause: The parser moved or inserted elements. A `p` was closed early by a block element, or a `tbody` was added inside the table.

Fix: Inspect the Elements panel, not View Source, and write selectors for the repaired tree. Then fix the nesting so both match.

**3. `Uncaught TypeError: Cannot read properties of null (reading 'addEventListener')`**

Cause: A script in `head` ran while the parser had not yet created the element it looks up.

Fix: Add `defer` to the script tag, use `type="module"`, or move the script to the end of `body`.

== practice
Create a page with no DOCTYPE containing a `div` with `height: 50%` and print its height and `document.compatMode` in the console. Add the DOCTYPE and reload. Then write `<ul><p>note</p></ul>` and a stray `</p>` in the body, and predict the tree before opening the Elements panel. You have it when your prediction matches for both and you can explain why the height changed.

== real
Template systems generate the skeleton once in a base layout so that no page can forget the DOCTYPE, charset, viewport or `lang`. Teams run an HTML validator in CI over rendered pages, because browsers will never report nesting mistakes themselves. Server-rendered React and similar frameworks are sensitive here: if the server sends markup the parser has to repair, such as a `div` inside a `p`, the DOM no longer matches what the framework expects and hydration fails with a mismatch warning. When a layout bug appears only on one old internal page, checking `document.compatMode` is a fast first test.

== quiz
? What does `<!DOCTYPE html>` change in a current browser?
+ It selects standards mode for layout and CSS parsing
- It downloads the HTML5 definition used to validate the page
- It makes the parser stop and report an error on bad nesting
- It enables newer elements such as `video` that are otherwise unavailable
= The DOCTYPE is a mode switch only. Nothing is downloaded, nothing is validated, and new elements work in either mode.

? The source is `<p>a<div>b</div></p>`. What is in the tree?
+ A paragraph, then a div, then an empty paragraph
- A paragraph that contains the div
- A div that contains the paragraph
- A paragraph and a div, with the stray end tag discarded
= The `div` start tag closes the open `p`, and the later `</p>` with nothing open creates an empty one.

? Why should `<meta charset="utf-8">` appear at the very start of `head`?
+ The browser looks for it only in the first 1024 bytes while choosing how to decode
- Later meta tags are ignored by search engines
- The DOCTYPE is not applied until an encoding is known
- Scripts cannot run before a charset is declared
= The encoding scan is limited to the start of the file, and a long comment or script before the tag can push it out of range.

? What happens to `<div class="spacer" />` followed by more content?
+ The div stays open and the following content becomes its children
- The div is closed immediately, as in XML
- The element is dropped as invalid
- The browser switches to quirks mode
= HTML ignores the self-closing slash on non-void elements.

? View Source and the Elements panel show different nesting. Which explains it?
+ The parser or a script changed the tree after reading the source
- View Source shows a cached copy of an older release in every case
- The Elements panel sorts elements by their tag name
- CSS with `display: none` removes nodes from the panel
= The Elements panel is a live view of the DOM, which includes parser repairs and script changes. Hidden elements stay in the tree.

@@ 2 Semantic elements and accessibility
== why
Two pages can look identical and be completely different to use. A `div` styled as a button looks like a button, but it cannot be reached with the Tab key, does nothing on Enter, and a screen reader announces it as plain text. A real `button` gets all of that from the browser for free.

Semantic HTML means choosing the element whose meaning matches the content: `nav` for navigation, `main` for the primary content, `h1` to `h6` for headings, `button` for an action, `a` for going somewhere, `label` for the name of a form control. The meaning is read by software that never sees your colours: screen readers, voice control ("click Save"), search engine crawlers, reader mode and automated tests.

It matters because people use pages in ways you do not test by default. Blind users jump between headings and landmarks instead of reading top to bottom. Keyboard users cannot click. Accessibility is also a legal requirement in many markets, usually measured against the Web Content Accessibility Guidelines (WCAG). The cheapest way to meet most of it is to use the right element in the first place, since repairing a generic `div` later means rebuilding behaviour by hand.

== inside
Next to the DOM, the browser builds a second tree called the accessibility tree. Each entry has a role (what it is), a name (what it is called), states (checked, expanded, disabled) and sometimes a description. The operating system's accessibility API exposes this tree to assistive technology. Screen readers read that tree, not your pixels.

The role usually comes from the element. The name is computed by a fixed priority: `aria-labelledby` wins, then `aria-label`, then the native source (a `label` for inputs, `alt` for images, the text content for buttons and links), and last of all `title`.

| You write | Role exposed | Keyboard behaviour supplied |
|---|---|---|
| `<button>Save</button>` | button | focusable, Enter and Space activate |
| `<a href="/x">Docs</a>` | link | focusable, Enter follows |
| `<a>Docs</a>` without href | generic | none, not focusable |
| `<div onclick>Save</div>` | generic | none |
| `<nav>` | navigation landmark | reachable through landmark shortcuts |
| `<input type="checkbox">` | checkbox | Space toggles, state announced |

ARIA attributes such as `role="button"` change only what is announced. They add no focus, no key handling and no behaviour. `display: none` and `visibility: hidden` remove content from both trees, while moving text off screen visually keeps it in the accessibility tree.

> **Rule:** If a native element does what you need, use it. Add ARIA only to express something HTML cannot, such as `aria-expanded` on a button that opens a menu.

== diagram
type: flow
title: How markup reaches a screen reader user
- DOM: the parser builds elements from your markup
- Style: CSS decides what is rendered, and hidden content is pruned
- Accessibility tree: each remaining node gets a role, a name and states
- Platform API: the browser publishes that tree to the operating system
- Assistive tool: a screen reader or voice control speaks it and sends actions back

== examples
### What a real button gives you
A button and a linked anchor are focusable without any extra work. `tabIndex` alone can mislead: an anchor without `href` reports 0 yet still refuses focus.

```html
<!DOCTYPE html>
<div id="fake" onclick="save()">Save</div>
<button id="real">Save</button>
<a id="nohref">Docs</a>
<a id="href" href="#docs">Docs</a>
<script>
for (const id of ["fake", "real", "nohref", "href"]) {
  const el = document.getElementById(id);
  el.focus();
  console.log(id, el.tabIndex, document.activeElement === el);
}
</script>
```

Each line shows the tab index and whether the element accepted focus.

```output
fake -1 false
real 0 true
nohref 0 false
href 0 true
```

### Connecting a label to its control
A `label` wired by `for` gives the input its accessible name and makes the text part of the click target. A span placed beside the input does neither.

```html
<!DOCTYPE html>
<input type="checkbox" id="terms"> <label for="terms">Accept terms</label>
<input type="checkbox" id="news"> <span id="hint">Send news</span>
<script>
const terms = document.getElementById("terms");
const news = document.getElementById("news");
console.log(terms.labels.length, news.labels.length);
document.querySelector("label").click();
document.getElementById("hint").click();
console.log(terms.checked, news.checked);
</script>
```

```output
1 0
true false
```

### A heading and landmark outline
This is a small version of the list a screen reader offers for jumping around a page.

```html
<!DOCTYPE html>
<header><h1>Orders</h1></header>
<nav aria-label="Account"><a href="#a">Profile</a></nav>
<main>
  <h2>Open</h2>
  <h4>Order 1001</h4>
</main>
<script>
let last = 0;
for (const el of document.querySelectorAll("nav, main, h1, h2, h3, h4")) {
  if (/^H\d$/.test(el.tagName)) {
    const level = Number(el.tagName[1]);
    const note = level > last + 1 ? " (skipped a level)" : "";
    console.log("  ".repeat(level - 1) + el.textContent + note);
    last = level;
  } else {
    console.log("[" + el.tagName.toLowerCase() + "] " + (el.getAttribute("aria-label") || ""));
  }
}
</script>
```

```output
Orders
[nav] Account
[main]
  Open
      Order 1001 (skipped a level)
```

== fail
**1. Audit reports `Buttons must have discernible text`**

Cause: The button holds only an icon (an SVG or a font glyph), so no name can be computed.

Fix: Add `aria-label="Delete item"` to the button, or include visually hidden text, and set `aria-hidden="true"` on the icon.

**2. A custom control is announced as a button but does nothing from the keyboard**

Cause: `role="button"` was added to a `div`. The role changes the announcement only.

Fix: Replace it with `<button type="button">` and remove the role, `tabindex` and key handlers.

**3. Audit reports `Images must have alternative text`, or a screen reader reads a file name**

Cause: The `img` has no `alt` attribute at all, so some screen readers fall back to the URL.

Fix: Describe the purpose of an informative image in `alt`. For decoration use an empty `alt=""`, which removes it from the accessibility tree. Leaving the attribute out is not the same as leaving it empty.

== practice
Take a page you built and use it with the mouse unplugged: Tab through it, activate every control with Enter or Space, and check that you can always see where focus is. Then open the Accessibility pane in DevTools and read the role and name of each control. You are done when every control is reachable, has a visible focus ring and has a name that makes sense on its own.

== real
Teams build a small set of accessible components (button, dialog, menu, form field) once and reuse them, because correct focus management in a dialog or combobox is hard to redo per page. CI commonly runs axe-core against rendered pages; automated rules catch only part of the problems, so releases still get a keyboard pass and a screen reader check of the main journeys. Testing libraries query by role and name, such as `getByRole("button", { name: "Save" })`, which makes a test fail when a button loses its name. For modals, the native `dialog` element with `showModal()` handles inertness of the page behind it and closing with Escape.

== quiz
? What does adding `role="button"` to a `div` provide?
+ A different announcement to assistive technology, and nothing else
- Focus with Tab and activation with Enter and Space
- The default submit behaviour inside a form
- A visible focus outline and pointer cursor
= ARIA describes; it never adds behaviour. Focus and key handling must be written by hand or come from a native element.

? Which `alt` value suits a purely decorative divider image?
+ `alt=""`
- No `alt` attribute
- `alt="decorative divider image"`
- `alt="null"`
= An empty alt removes the image from the accessibility tree. A missing one may cause the URL to be read, and descriptive text adds noise.

? A button has text "Submit" and `aria-label="Send report"`. What is its accessible name?
+ Send report
- Submit
- Submit Send report
- Send report Submit
= `aria-label` outranks text content. This can break voice control if the visible words are not in the name, so keep them consistent.

? Why is `<a>` without `href` a poor choice for a clickable action?
+ It is not focusable and is not exposed as a link or a button
- It reloads the page when clicked
- Browsers refuse to attach click listeners to it
- Its text is hidden from search engines and screen readers
= Without href the element has no link semantics and no keyboard support. Use a button for actions.

? Which CSS hides text visually while keeping it available to screen readers?
+ Positioning a 1px clipped box off the visual flow
- `display: none`
- `visibility: hidden`
- The `hidden` attribute
= The other three remove the content from the accessibility tree as well as from the screen.

@@ 3 Forms, inputs, and validation
== why
Forms are how a page sends data back: sign-in, checkout, search. HTML forms already solve a surprising amount of this. The browser collects the values, encodes them, shows the right keyboard on a phone, offers autofill and password managers, checks simple rules and submits, all without JavaScript.

Developers who skip the platform usually rebuild a worse version: Enter does not submit, password managers cannot find the fields, errors are invisible to screen readers. Learning what the browser does by itself lets you add script only where it helps.

One boundary must be clear from the start. Validation in the browser is a convenience for the honest user. Anyone can remove an attribute in DevTools or send a request with `curl`, so the server has to check everything again.

== inside
A submittable control has a `name` and a value. When a form is submitted, the browser walks `form.elements` in document order and builds a list of name and value pairs. A control is left out if it has no `name`, is `disabled`, or is a checkbox or radio button that is not checked. A checked box with no `value` attribute sends `on`. Only the button that was used to submit contributes its own pair.

With `method="get"` the pairs go into the URL query string. With `post` they go into the body, encoded as `application/x-www-form-urlencoded` unless `enctype="multipart/form-data"` is set, which file uploads require.

Before sending, the browser runs constraint validation. Each control has a `validity` object, and the first failing control receives an `invalid` event and an error bubble.

| Attribute | validity flag set on failure |
|---|---|
| `required` | `valueMissing` |
| `type="email"` or `type="url"` | `typeMismatch` |
| `pattern` | `patternMismatch` |
| `min`, `max`, `step` | `rangeUnderflow`, `rangeOverflow`, `stepMismatch` |
| `minlength` | `tooShort`, only after a user edit |
| `setCustomValidity("...")` | `customError` |

`form.requestSubmit()` behaves like clicking the submit button: validation runs and the `submit` event fires. `form.submit()` does neither.

> **Watch out:** A `button` inside a form defaults to `type="submit"`. A "Show password" button without `type="button"` will submit the form.

== diagram
type: flow
title: What happens on submit
- Trigger: a submit button, the Enter key or requestSubmit starts it
- Validate: every control is checked and the first invalid one is reported
- Submit event: script may call preventDefault and take over
- Collect: named, enabled, successful controls become name and value pairs
- Encode: pairs become a query string or a request body and are sent

== examples
### What actually gets sent
```html
<!DOCTYPE html>
<form id="f">
  <input name="q" value="red shoes">
  <input value="no name">
  <input name="old" value="x" disabled>
  <input type="checkbox" name="sale" checked>
  <input type="checkbox" name="new">
  <select name="size"><option>S</option><option selected>M</option></select>
</form>
<script>
const data = new FormData(document.getElementById("f"));
console.log(new URLSearchParams(data).toString());
</script>
```

Three controls vanish: no name, disabled, and unchecked.

```output
q=red+shoes&sale=on&size=M
```

### Reading validity flags
The browser's message text depends on the user's language, so test the flags.

```html
<!DOCTYPE html>
<input id="email" type="email" required>
<input id="qty" type="number" min="1" max="10" step="1">
<input id="code" pattern="[A-Z]{3}">
<input id="pw" minlength="8">
<script>
function report(id, value) {
  const el = document.getElementById(id);
  el.value = value;
  const flags = [];
  for (const key in el.validity) if (key !== "valid" && el.validity[key]) flags.push(key);
  console.log(id, JSON.stringify(value), flags.join(",") || "valid");
}
report("email", "");
report("email", "ana@");
report("qty", "12");
report("qty", "2.5");
report("code", "ABCD");
report("pw", "abc");
</script>
```

The last line is valid: a length limit is not applied to a value set by script.

```output
email "" valueMissing
email "ana@" typeMismatch
qty "12" rangeOverflow
qty "2.5" stepMismatch
code "ABCD" patternMismatch
pw "abc" valid
```

### A cross-field rule with a custom message
HTML has no attribute for "these two must match". `setCustomValidity` plugs your rule into the same system.

```html
<!DOCTYPE html>
<form id="f">
  <input name="a" type="email" autocomplete="email" value="ana@shop.example">
  <input name="b" type="email" autocomplete="email" value="ann@shop.example">
</form>
<script>
const f = document.getElementById("f");
const check = () =>
  f.elements.b.setCustomValidity(f.elements.a.value === f.elements.b.value ? "" : "Addresses differ");
f.addEventListener("input", check);
check();
console.log(f.checkValidity(), f.elements.b.validationMessage);
f.elements.b.value = "ana@shop.example";
check();
console.log(f.checkValidity(), JSON.stringify(f.elements.b.validationMessage));
</script>
```

```output
false Addresses differ
true ""
```

== fail
**1. `An invalid form control with name='cvc' is not focusable.` and nothing happens on submit**

Cause: A `required` field is hidden, for example in a collapsed step, so the browser cannot show its error bubble and cancels the submission.

Fix: Disable fields in hidden steps (disabled controls are not validated) and enable them when the step is shown.

**2. `TypeError: form.submit is not a function`**

Cause: A control named `submit` inside the form shadows the method, because named controls appear as properties of the form.

Fix: Rename the control. Avoid names such as `submit`, `action` and `method`.

**3. The server receives nothing for a field that is visibly filled in**

Cause: The control has an `id` but no `name`, or it is `disabled`.

Fix: Add `name`. Use `readonly` when a value must be shown, locked and still sent.

== practice
Build a signup form with email, password, confirmation and a terms checkbox, with a `label` for each, sensible `autocomplete` values (`email`, `new-password`) and the match rule above. Log the encoded data in a `submit` handler after `preventDefault`. It works when Enter submits, invalid fields block submission with a message, and your log contains exactly the fields you expect.

== real
Production forms keep native attributes for immediate feedback and repeat every rule on the server, returning field-level errors that the page links to inputs with `aria-describedby` and `aria-invalid`. `autocomplete` and `inputmode` measurably reduce typing on phones. State-changing posts need CSRF protection, such as a token or `SameSite` cookies. The submit button is commonly disabled while a request is in flight, and the server uses an idempotency key so that a double submission cannot charge twice.

== quiz
? Which control is included in the submitted data?
+ A `readonly` input that has a name
- A `disabled` input that has a name
- An input with an `id` but no `name`
- An unchecked checkbox with a name and a value
= Readonly only blocks editing. The other three are not successful controls.

? A field has `minlength="8"` and script sets its value to `abc`. What does `checkValidity()` report for it?
+ Valid, because the length rule applies to user edits
- Invalid with `tooShort`
- Invalid with `patternMismatch`
- The value is padded to eight characters
= `tooShort` is only raised for values last changed by the user, one more reason to validate on the server.

? How does `form.submit()` differ from `form.requestSubmit()`?
+ It skips validation and does not fire the submit event
- It sends the data with GET regardless of the method
- It only works on forms without required fields
- It submits asynchronously and returns a promise
= `requestSubmit` behaves like a user click; `submit` bypasses the checks and listeners.

? Why must the server validate again if the form already has `required` and `pattern`?
+ Requests can be sent without using your form or its attributes
- Browser validation runs after the data is sent
- Attributes are ignored on POST forms
- Validation flags are reset when the request is encoded
= Client checks can be removed or bypassed entirely, so they protect usability and not data.

? A `<button>Show</button>` inside a form reloads the page. Why?
+ Its default type is submit
- Buttons without a name always reload
- The form lacks an `action` attribute
- Click events on buttons cannot be handled inside forms
= Give non-submitting buttons `type="button"`.

@@ 4 Tables and structured data
== why
Some information has two dimensions: a price per plan per month, a score per student per test. A table says so in the markup. Each data cell belongs to a row and a column, and the headers name both, so a screen reader can announce "Price, Pro plan, 20" when someone lands on a cell.

A grid built from `div` elements looks the same and loses all of that. The relationships exist only in the visual alignment.

The opposite mistake is using tables to arrange a page layout. Web pages should use CSS grid or flexbox for layout, and reserve `table` for data. The one well-known exception is HTML email, covered later in this course.

The parts are few: `table`, an optional `caption` that names it, `thead`, `tbody` and `tfoot` to group rows, `tr` for a row, `th` for a header cell and `td` for a data cell. `colspan` and `rowspan` let a cell cover several columns or rows.

== inside
The parser treats tables specially. Inside `table`, only table parts are allowed. A `tr` written directly inside `table` gets a `tbody` wrapped around it. Text or other elements placed between rows are moved out of the table and inserted before it, an error recovery known as foster parenting.

Layout then works on a grid of slots. Each cell is placed in the next free slot of its row, and a spanning cell occupies several. Column widths are computed by one of two algorithms.

| Feature | `table-layout: auto` | `table-layout: fixed` |
|---|---|---|
| Widths decided by | the content of all cells | the table width and the first row |
| Long unbroken content | widens the column | overflows or is clipped |
| Rendering large tables | must inspect every row | can lay out from the first row |
| Predictability | changes with data | stable |

Headers are associated with cells by position. `scope="col"` or `scope="row"` on a `th` states the direction explicitly. For irregular tables with two header levels, each `td` can list header ids in a `headers` attribute.

Script gets convenient collections: `table.rows`, `row.cells` and `cell.cellIndex`. `cellIndex` counts cells in that row, not grid columns, so after a `colspan` the two differ.

> **Tip:** Give every data table a `caption`. It is the name a screen reader user hears when moving from table to table.

== diagram
type: layers
title: The structure inside a data table
- table: the whole grid, named by its caption
- row groups: thead, tbody and tfoot separate headers, data and totals
- row: each tr is one record across the columns
- cell: th labels a row or column, td holds a value
- slot grid: colspan and rowspan let one cell occupy several slots

== examples
### The tbody you did not write, and the div that moved
```html
<!DOCTYPE html>
<body>
<table id="t"><div>stray</div><tr><td>a</td></tr></table>
<script>
console.log([...document.body.children].map(e => e.tagName).join(" "));
console.log([...document.getElementById("t").children].map(e => e.tagName).join(" "));
console.log(document.querySelectorAll("table > tr").length);
console.log(document.querySelectorAll("table > tbody > tr").length);
</script>
</body>
```

```output
DIV TABLE SCRIPT
TBODY
0
1
```

### Spans and the difference between cell index and column
With a fixed layout of 300 pixels and three columns, each slot is 100 wide.

```html
<!DOCTYPE html>
<style>
table { table-layout: fixed; width: 300px; border-collapse: collapse; }
td { padding: 0; border: 0; }
</style>
<table>
  <tr><td>a</td><td>b</td><td>c</td></tr>
  <tr><td colspan="2" id="wide">total</td><td id="last">9</td></tr>
</table>
<script>
const wide = document.getElementById("wide");
const last = document.getElementById("last");
console.log(wide.getBoundingClientRect().width, last.getBoundingClientRect().width);
console.log(wide.cellIndex, last.cellIndex);
console.log(last.getBoundingClientRect().left - wide.getBoundingClientRect().left);
</script>
```

The last cell is the second cell of its row but sits in the third column.

```output
200 100
0 1
200
```

### Turning a table into records
Because the headers are real `th` elements, extracting structured data takes a few lines.

```html
<!DOCTYPE html>
<table id="plans">
  <caption>Plans</caption>
  <thead><tr><th scope="col">Plan</th><th scope="col">Seats</th></tr></thead>
  <tbody>
    <tr><th scope="row">Basic</th><td>5</td></tr>
    <tr><th scope="row">Pro</th><td>25</td></tr>
  </tbody>
</table>
<script>
const table = document.getElementById("plans");
const keys = [...table.tHead.rows[0].cells].map(c => c.textContent);
const rows = [...table.tBodies[0].rows].map(r =>
  Object.fromEntries([...r.cells].map((c, i) => [keys[i], c.textContent])));
console.log(table.caption.textContent);
console.log(JSON.stringify(rows));
</script>
```

```output
Plans
[{"Plan":"Basic","Seats":"5"},{"Plan":"Pro","Seats":"25"}]
```

== fail
**1. A banner written between two rows appears above the whole table**

Cause: Only table parts may appear there, so the parser foster-parented the element out.

Fix: Put the content in a cell: `<tr><td colspan="3">...</td></tr>`, or place it outside the table on purpose.

**2. A wide table makes the whole page scroll sideways on a phone**

Cause: A table will not shrink below the minimum width of its content.

Fix: Wrap it in a container with `overflow-x: auto`. Make the container focusable with `tabindex="0"` and give it a label, so keyboard users can scroll it.

**3. A screen reader stops announcing rows and columns**

Cause: CSS set `display: block` or `display: flex` on the table parts, and browsers can drop table semantics when the display type changes.

Fix: Keep the table display values and scroll the wrapper. If you must restyle, verify the accessibility tree.

== practice
Mark up a timetable with days as column headers, hours as row headers, one lesson that spans two hours with `rowspan`, and a caption. Then write script that prints every lesson with its day and hour. Success is a correct list, including the correct day for cells that come after the spanning cell in a row (track occupied slots rather than relying on `cellIndex`).

== real
Admin screens and reports use real tables with sticky headers (`position: sticky` on `th`). Sortable columns put a `button` inside the header and set `aria-sort` on it. Very large datasets are paginated on the server or virtualised, since thousands of rows make layout slow; with virtualisation, `aria-rowcount` and `aria-rowindex` tell assistive technology the real position. Exports are generated from the underlying data rather than scraped from the rendered markup, so formatting changes do not corrupt files.

== quiz
? Where does a `tr` written directly inside `table` end up?
+ Inside a `tbody` that the parser creates
- Directly under `table`
- Inside a `thead`
- Outside the table, before it
= The parser inserts the missing row group, which is why `table > tr` matches nothing.

? A row holds `<td colspan="3">` followed by `<td id="x">`. What is the `cellIndex` of `x`?
+ 1
- 3
- 0
- 4
= `cellIndex` counts cells in the row, not columns in the grid.

? What does `scope="row"` on a `th` declare?
+ The header labels the other cells in its row
- The header applies to the row group only when printed
- The cell spans the whole row
- The cell is sticky while the row scrolls
= Scope states which direction the header describes.

? When is `table-layout: fixed` a good choice?
+ When column widths should stay stable whatever the data contains
- When each column must grow to fit its longest value
- When the table is used for page layout on phones
- When header cells should repeat on every printed page
= Fixed layout takes widths from the table and first row, so later data cannot shift columns.

? Why not build a data grid from plain `div` elements?
+ The row and column relationships are not exposed to assistive technology
- A `div` cannot be styled with borders
- Search engines do not index text inside a `div`
- Grid layout cannot align columns of equal width
= The meaning would exist only visually, unless all the table roles were rebuilt with ARIA.

@@ 5 Media, audio, and video
== why
Images, audio and video are usually the heaviest things on a page, and the ones most likely to differ between visitors: screen sizes, pixel densities, connection speeds and supported codecs all vary. HTML lets you offer several candidates and lets the browser choose, instead of sending one large file to everyone.

The elements are `img` with `srcset` and `sizes`, `picture`, `video`, `audio`, `source` and `track`. Used well they also protect two things users feel at once: the page does not jump while media loads, and nothing starts making noise on its own.

Media also carries an accessibility duty. A video without captions excludes deaf viewers and everyone watching with sound off.

== inside
For images, the browser decides before any layout finishes. With `srcset` and width descriptors, `sizes` tells it how wide the image will be shown; it multiplies that by the device pixel ratio and picks a candidate. With `picture`, it takes the first `source` whose `media` and `type` both match, otherwise the `img`. The `img` is always required: it is the element that is actually rendered.

For audio and video, the element is a small state machine. It selects the first `source` it believes it can play, fetches metadata (duration, dimensions), then buffers data. `readyState` climbs from 0 (nothing) to 4 (enough to play through), and events such as `loadedmetadata` and `canplay` report progress. A container (MP4, WebM) holds streams encoded by codecs (H.264, VP9, AV1, AAC, Opus), and both must be supported.

| Attribute | Effect |
|---|---|
| `width` and `height` | reserve the aspect ratio before the file arrives |
| `loading="lazy"` | defer an off-screen image or iframe |
| `preload="metadata"` | fetch duration and size, not the whole video |
| `controls` | show the built-in, keyboard-accessible player |
| `autoplay muted playsinline` | the combination that browsers generally permit to start by itself |
| `poster` | image shown before the video plays |

`video.play()` returns a promise, because the browser may refuse. Always handle the rejection.

> **Watch out:** Do not lazy-load the main image at the top of the page. It is usually the largest contentful element, and deferring it delays the moment the page looks ready.

== diagram
type: flow
title: How a video element gets to playback
- Choose source: the first source with a playable type is selected
- Load metadata: duration, width and height arrive and loadedmetadata fires
- Buffer: data accumulates and readyState rises
- Ready: canplay fires when playback can begin
- Play: play() resolves, or rejects when autoplay policy forbids it

== examples
### Letting the browser pick an image
Tiny SVG images of different widths stand in for real files, so you can see which was chosen.

```html
<!DOCTYPE html>
<picture>
  <source media="(max-width: 600px)"
    srcset="data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20width='40'%20height='40'/%3E">
  <img id="hero" alt="Harbour at dawn" width="160" height="90"
    src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='90'/>">
</picture>
<script>
addEventListener("load", () => {
  const img = document.getElementById("hero");
  console.log(matchMedia("(max-width: 600px)").matches);
  console.log(img.naturalWidth, img.naturalHeight, img.complete);
});
</script>
```

The window is 1000 wide, so the narrow source is skipped and the `img` source is used.

```output
false
160 90 true
```

### Reserving space
`width` and `height` give the browser a ratio, so a fluid image keeps its shape.

```html
<!DOCTYPE html>
<style>
body { margin: 0; }
div { width: 300px; }
img { display: block; width: 100%; height: auto; }
</style>
<div><img id="a" alt="" width="1600" height="900"
  src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='1600' height='900'/>"></div>
<script>
addEventListener("load", () => {
  const r = document.getElementById("a").getBoundingClientRect();
  console.log(r.width, r.height);
});
</script>
```

```output
300 168.75
```

### Asking what can be played, and adding captions
`canPlayType` answers with an empty string, `maybe` or `probably`, never a promise of success. Captions normally come from `<track kind="captions" src="talk.vtt">`; here they are added by script to stay self-contained.

```html
<!DOCTYPE html>
<video id="v"></video>
<script>
const v = document.getElementById("v");
console.log(JSON.stringify(v.canPlayType("video/unknown")));
console.log(v.canPlayType("video/webm"));
console.log(v.canPlayType('video/webm; codecs="vp9"'));
console.log(v.readyState, v.paused);
const track = v.addTextTrack("captions", "English", "en");
track.addCue(new VTTCue(0, 2, "Welcome."));
track.addCue(new VTTCue(2, 5, "Let us begin."));
console.log(track.kind, track.cues.length, track.cues[1].startTime);
</script>
```

A bare container type only earns `maybe`; naming the codec allows `probably`.

```output
""
maybe
probably
0 true
captions 2 2
```

== fail
**1. `NotAllowedError: play() failed because the user didn't interact with the document first.`**

Cause: Script tried to start audible playback without a user action, and the autoplay policy refused.

Fix: Call `play()` from a click handler, or start muted and offer an unmute button. Catch the rejected promise either way.

**2. `NotSupportedError: The element has no supported sources.`**

Cause: No candidate could be used: an unsupported codec, a wrong URL, or a server sending the wrong `Content-Type`.

Fix: Check the request in the Network panel, serve the correct media type, and add a second `source` in a widely supported format with an accurate `type`.

**3. `The play() request was interrupted by a call to pause().`**

Cause: `pause()` ran while the promise from `play()` was still pending, common with hover previews.

Fix: Keep the promise and pause only after it settles.

== practice
Add a photo with three widths in `srcset` and a `sizes` value matching your layout, then resize the window and watch `img.currentSrc`. Add a video with `controls`, a `poster`, two sources and a hand-written WebVTT captions file. It is right when the image request changes with layout width, nothing shifts while loading, and the captions menu shows your text.

== real
Sites generate image variants at build time or through an image CDN, serving AVIF or WebP with a JPEG fallback in `picture`. Long video is not delivered as one file: it is encoded at several bitrates and streamed adaptively (HLS or MPEG-DASH), usually with a player library where the browser lacks native support. Servers must honour HTTP range requests so that seeking works. Captions are produced as part of publishing, and layout shift is tracked in field metrics, where missing image dimensions are a frequent cause.

== quiz
? Why set `width` and `height` on an `img` that CSS resizes anyway?
+ The browser can reserve space with the right ratio before the file loads
- The attributes limit how many bytes are downloaded
- Without them CSS width is ignored
- They let the browser choose a smaller file from `srcset`
= The attributes provide the aspect ratio, which prevents content jumping.

? In a `picture`, which source is used?
+ The first whose media and type conditions match
- The one with the smallest file
- The last matching one, as in the CSS cascade
- All of them are fetched and the fastest wins
= Order matters, so put the most specific source first.

? What does `canPlayType` returning `maybe` mean?
+ The container looks supported but the browser cannot confirm the codecs
- Half of the file can be played
- The file exists but has not been downloaded
- Playback needs a user click first
= It is a type check only; it never fetches the media.

? Which is most likely to autoplay without a user gesture?
+ A muted video with `autoplay` and `playsinline`
- An `audio` element with `autoplay`
- A script calling `play()` on an unmuted video at load
- A video with `preload="auto"` and `controls`
= Silent autoplay is generally permitted. Preload affects buffering, not permission.

? Where is `loading="lazy"` usually harmful?
+ On the large image visible when the page opens
- On images far down a long article
- On an iframe in the footer
- On thumbnails in an off-screen list
= It postpones the request for the element users are waiting to see.

@@ 6 Meta tags and SEO basics
== why
Much of what decides how your page is found and shared never appears in the page body. It lives in `head`: the title shown as the headline of a search result, the description that may be used as its snippet, the viewport setting that makes a phone render the layout at phone width, the canonical address, and the tags that build the preview card when someone pastes a link into a chat.

Search engine optimisation starts with being readable by a crawler. A crawler fetches the URL, reads the status code and headers, parses the HTML and follows links. A beautifully written page that returns the wrong status, carries a leftover `noindex`, or only exists after script runs may be skipped or delayed.

Metadata does not guarantee ranking. Its job is narrower and entirely in your control: say accurately what each page is, which address is the real one, and whether it should be indexed at all.

== inside
`meta` elements are name and value pairs that different consumers read. The browser acts on some (`charset`, `viewport`), search engines on others (`description`, `robots`), and social networks read Open Graph tags, which use `property` instead of `name`. The old `keywords` tag is ignored by Google.

| Element | Read by | Purpose |
|---|---|---|
| `<title>` | browsers, search | name of this page |
| `<meta name="description">` | search | suggested snippet |
| `<meta name="viewport" content="width=device-width, initial-scale=1">` | mobile browsers | lay out at device width |
| `<link rel="canonical">` | search | preferred URL among duplicates |
| `<meta name="robots" content="noindex">` | search | keep out of the index |
| `<meta property="og:title">` and `og:image` | link previews | card title and picture |

Without the viewport tag, a phone browser lays the page out on a wide virtual window, commonly 980 pixels, and shrinks the result, so your narrow-screen media queries never match.

`robots.txt` and `noindex` do different jobs. `robots.txt` asks crawlers not to fetch. `noindex` asks them not to list. A crawler blocked from fetching a page never sees its `noindex`, so the bare URL can still appear in results through links from elsewhere.

> **Watch out:** A `noindex` copied from a staging template into production silently removes pages from search. Check it in your release checks.

== diagram
type: flow
title: From URL to search result
- Discover: the crawler learns the URL from links or a sitemap
- Fetch: robots.txt is consulted, then the page and its status code are retrieved
- Render: HTML is parsed and scripts may run in a later step
- Index: canonical and robots directives decide what is stored
- Present: title and description candidates form the result shown

== examples
### Reading what a crawler reads
```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>
  Blue   enamel mug
</title>
<meta name="description" content="A 350 ml enamel mug, dishwasher safe.">
<link rel="canonical" href="https://shop.example/mugs/blue">
</head>
<body>
<script>
const meta = n => document.querySelector(`meta[name="${n}"]`)?.content;
console.log(document.title);
console.log(meta("description"));
console.log(meta("robots"));
console.log(document.querySelector('link[rel="canonical"]').href);
console.log(document.characterSet);
</script>
</body>
</html>
```

The missing robots tag means the default: index and follow.

```output
Blue enamel mug
A 350 ml enamel mug, dishwasher safe.
undefined
https://shop.example/mugs/blue
UTF-8
```

### A head audit that can run in CI
The same checks across many templates catch the mistakes people make by copy and paste.

```html
<!DOCTYPE html>
<head>
<title>Home</title>
<meta name="robots" content="noindex, nofollow">
<link rel="canonical" href="https://shop.example/">
<link rel="canonical" href="https://shop.example/home">
</head>
<body>
<script>
const problems = [];
const count = s => document.querySelectorAll(s).length;
if (!document.documentElement.lang) problems.push("html has no lang");
if (document.title.length < 10) problems.push("title too vague: " + document.title);
if (!count('meta[name="viewport"]')) problems.push("no viewport");
if (!count('meta[name="description"]')) problems.push("no description");
if (count('link[rel="canonical"]') > 1) problems.push("more than one canonical");
if (document.querySelector('meta[name="robots"]')?.content.includes("noindex")) problems.push("noindex set");
problems.forEach(p => console.log("-", p));
console.log(problems.length, "problems");
</script>
</body>
```

The limit of ten characters is this team's own rule for the example, not a search engine limit.

```output
- html has no lang
- title too vague: Home
- no viewport
- no description
- more than one canonical
- noindex set
6 problems
```

== fail
**1. The page looks like a tiny desktop site on phones**

Cause: The viewport meta tag is missing, so the phone lays out on a wide virtual viewport.

Fix: Add `<meta name="viewport" content="width=device-width, initial-scale=1">`. Do not add `user-scalable=no`, which blocks zoom for people who need it.

**2. Search Console reports `Excluded by ‘noindex’ tag`**

Cause: A robots meta tag or an `X-Robots-Tag` response header still carries `noindex`.

Fix: Remove it from the template and the server configuration, then ask for reindexing.

**3. A shared link shows no image**

Cause: `og:image` is missing, is a relative path, needs authentication, or the preview service cached an earlier version.

Fix: Use an absolute, publicly reachable HTTPS URL, and use the platform's preview debugging tool to fetch it again.

== practice
Pick three pages of a site you own. View the raw response with `curl -sI` and `curl -s` and record status, title, description, canonical and robots for each. It is complete when every indexable page returns 200, has its own title and description and one absolute canonical, and a made-up URL returns a real 404.

== real
Frameworks generate metadata per route from the same data as the content, so titles cannot drift. Sites publish an XML sitemap, use 301 redirects when an address changes, and block staging with authentication rather than relying on robots rules. Pages that need to rank are server rendered or prebuilt, so their content and tags are present in the first response. Teams watch index coverage in Search Console and treat a sudden drop as an incident.

== quiz
? A page is disallowed in robots.txt and also has `noindex`. What is the risk?
+ The crawler cannot read the noindex, so the bare URL may still be listed
- The two cancel and the page is fully indexed with content
- The server must return 403 for the directive to apply
- Nothing, because robots.txt removes listed pages immediately
= A directive inside a page only works if the page can be fetched.

? What is a canonical link for?
+ Naming the preferred address among duplicate or near-duplicate URLs
- Redirecting visitors to another page
- Preventing other sites from linking to the page
- Declaring the language of the page
= It is a hint to indexers. Visitors are not moved.

? Why might narrow-screen media queries never match on a real phone?
+ The viewport meta tag is missing
- The charset is declared after the title
- The description is too long
- Open Graph tags use `property` rather than `name`
= The phone reports a wide layout viewport unless told to use the device width.

? Which tag controls the image in a chat link preview?
+ `meta property="og:image"`
- `link rel="canonical"`
- `meta name="keywords"`
- `meta name="robots"`
= Preview services read Open Graph properties.

? What does the meta description do?
+ Suggests text a search engine may show as the snippet
- Guarantees a higher ranking for the words it contains
- Replaces the title in browser tabs
- Tells crawlers which links to follow
= Engines may write their own snippet from the page instead.

@@ 7 Microdata and schema.org
== why
A person reading "4.6, 128 reviews, 19.00 EUR" knows that these are a rating, a count and a price. A program sees three strings. Structured data states the meaning explicitly, using a shared vocabulary, so that software does not have to guess.

Schema.org is that vocabulary. It defines types such as `Product`, `Article`, `Event` and `Organization`, each with named properties. Search engines can use it to show richer results, such as price and availability under a product, and other consumers can import it.

You can express it three ways. Microdata puts attributes on the visible HTML. RDFa does the same with a different set of attributes. JSON-LD places a separate JSON block in a `script` element. Google accepts all three and recommends JSON-LD because it is easier to maintain. Markup never guarantees a rich result, and it must describe what visitors can actually see.

== inside
Microdata has three core attributes. `itemscope` starts an item. `itemtype` gives its type as a URL. `itemprop` names a property of the nearest enclosing item. An element with both `itemprop` and `itemscope` makes the property value a nested item.

The value of a property depends on the element that carries it, which is the detail that causes most mistakes.

| Element with `itemprop` | Value taken from |
|---|---|
| `meta` | `content` |
| `a`, `link`, `area` | `href`, as an absolute URL |
| `img`, `video`, `audio` | `src` |
| `time` | `datetime`, otherwise the text |
| `data`, `meter` | `value` |
| anything else | text content |

So `<a itemprop="name" href="/mug">Mug</a>` gives the name as a URL, not "Mug".

JSON-LD states the same graph in JSON with `@context` set to `https://schema.org` and `@type` naming the type. The browser does not execute it, because `application/ld+json` is not a script type; consumers parse it as data.

> **Note:** Browsers once offered a `document.getItems()` API for microdata. It has been removed, so code that needs the items must walk the DOM itself.

== diagram
type: map
title: One product as linked items
center: Product
- name: a text property read from a heading
- image: a URL property read from the src of an img
- offers: a nested Offer item with price and priceCurrency
- aggregateRating: a nested item with ratingValue and reviewCount
- brand: a nested Brand or Organization item with its own name

== examples
### Extracting microdata
This small reader follows the value rules in the table, including nested items.

```html
<!DOCTYPE html>
<div itemscope itemtype="https://schema.org/Product">
  <h1 itemprop="name">Enamel mug</h1>
  <a itemprop="url" href="https://shop.example/mug">Permalink</a>
  <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <meta itemprop="priceCurrency" content="EUR">
    <data itemprop="price" value="19.00">19 euros</data>
  </div>
</div>
<script>
function value(el) {
  if (el.hasAttribute("itemscope")) return read(el);
  if (el.matches("meta")) return el.content;
  if (el.matches("a, link")) return el.href;
  if (el.matches("data")) return el.value;
  return el.textContent.trim();
}
function read(item) {
  const out = { "@type": item.getAttribute("itemtype").split("/").pop() };
  for (const el of item.querySelectorAll("[itemprop]")) {
    if (el.parentElement.closest("[itemscope]") === item) out[el.getAttribute("itemprop")] = value(el);
  }
  return out;
}
console.log(JSON.stringify(read(document.querySelector("[itemscope]"))));
</script>
```

```output
{"@type":"Product","name":"Enamel mug","url":"https://shop.example/mug","offers":{"@type":"Offer","priceCurrency":"EUR","price":"19.00"}}
```

### The same facts as JSON-LD, checked against the page
Keeping two copies invites them to disagree, so test that they match.

```html
<!DOCTYPE html>
<h1>Enamel mug</h1>
<p>Price: <span id="price">17.00</span> EUR</p>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "Product", "name": "Enamel mug",
 "offers": {"@type": "Offer", "price": "19.00", "priceCurrency": "EUR"}}
</script>
<script>
const ld = JSON.parse(document.querySelector('script[type="application/ld+json"]').textContent);
console.log(ld["@type"], ld.offers.price);
console.log("name matches:", ld.name === document.querySelector("h1").textContent);
console.log("price matches:", ld.offers.price === document.getElementById("price").textContent);
</script>
```

A stale price like this one violates search engine guidelines even though the syntax is valid.

```output
Product 19.00
name matches: true
price matches: false
```

== fail
**1. A property comes out as a URL instead of the visible text**

Cause: `itemprop` sits on an `a` or `img`, whose value is its address.

Fix: Put the `itemprop` on a `span` inside the link for text, and keep a separate `url` property on the link.

**2. Rich Results Test reports `Either "offers", "review", or "aggregateRating" should be specified`**

Cause: A `Product` has none of the properties Google needs for a product snippet. Valid schema.org is not the same as eligible.

Fix: Add at least one of them with real data, following the documented requirements for that result type.

**3. A JSON-LD block is ignored entirely**

Cause: The JSON is invalid, usually a trailing comma or an unescaped quote from template output.

Fix: Build the object in code and serialise it with a JSON library. When inlining it into HTML, also escape `<` as `\u003c` so that data cannot close the script element.

== practice
Mark up an event page with name, start date (using `time datetime`), location with an address, and organiser. Write it once as microdata and once as JSON-LD. Run both through the schema.org validator. You are done when both report the same items and properties with no errors.

== real
Product catalogues generate JSON-LD from the same database record that renders the page, which avoids drift. A contract test parses the block and compares key fields with the visible values. After release, teams watch the structured data reports in Search Console. Marking up reviews that do not exist or content that is hidden can lead to a manual action that removes rich results for the site.

== quiz
? What is the value of `itemprop="name"` on `<a href="/p/1">Lamp</a>`?
+ The absolute URL of the link
- Lamp
- The relative string exactly as written, with the text appended
- The item type of the parent
= For links the value is the resolved href.

? What does `itemscope` together with `itemprop` create?
+ A property whose value is a nested item
- Two copies of the same property
- A property that search engines must hide
- A new top-level vocabulary
= The element both names a property of its parent and starts a new item.

? Why is JSON-LD often easier to maintain than microdata?
+ It is one block that does not depend on the page's element structure
- Browsers validate it and report errors in the console
- It guarantees a rich result
- It may describe content that is not on the page
= Redesigns do not break it, though it must still match what is visible.

? A block passes the schema.org validator but no rich result appears. What is a sound explanation?
+ Eligibility rules are stricter than validity and display is never guaranteed
- The validator only checks microdata
- JSON-LD must be in `head` to count
- The page must be reloaded twice by the crawler
= Each search feature has its own required properties and quality rules.

? How should a price be given when the visible text is "19 euros"?
+ As a machine-readable number with a separate currency property
- As the text "19 euros" in the price property
- As a URL to a price list
- As an image of the price
= Consumers need the number and the currency code separately.

@@ 8 Email HTML constraints
== why
Email looks like the web and is not. The same message is opened in Gmail, Apple Mail, Outlook on Windows, phone apps and many others, and each one decides which parts of your HTML and CSS survive. There is no script, many stylesheets are partly removed, and layout tools you take for granted may not work.

Classic Outlook for Windows renders messages with Microsoft Word's engine, which ignores flexbox and grid and handles padding and widths on `div` elements poorly. That is why email developers still build layouts from nested tables, a technique that would be wrong on a web page.

Transactional mail such as password resets, receipts and alerts is often the message a user most needs to read. The goal is not a pixel-identical design. It is a message that is legible and actionable everywhere, including with images blocked.

== inside
A mail client receives your HTML and rewrites it before display. It removes scripts, forms or embedded content it considers unsafe, may strip or rewrite `style` blocks and class names, and places the result inside its own page. Inline `style` attributes survive most reliably, so build tools copy stylesheet rules into them ("inlining").

The message itself is normally sent as MIME `multipart/alternative`, holding a plain text part and an HTML part. The client picks the best one it can show.

| Web habit | Email-safe replacement |
|---|---|
| flexbox or grid | tables with `role="presentation"` |
| external stylesheet | inline styles, plus a small `style` block for media queries |
| CSS width only | `width` attribute and inline width |
| JavaScript | nothing; link to a web page |
| background image carrying meaning | real text and a background colour |
| relative URLs | absolute HTTPS URLs |

`role="presentation"` tells assistive technology that the table is layout, not data. Conditional comments such as `<!--[if mso]> ... <![endif]-->` are comments to every other client, but are read by Word-based Outlook.

> **Watch out:** Gmail clips messages whose HTML is larger than about 102 KB and shows a "View entire message" link. Unsubscribe links and footers are what get cut.

== diagram
type: flow
title: What happens to your HTML before a reader sees it
- Template: you write tables, content and a small stylesheet
- Inline: a build step copies rules into style attributes
- Send: the message carries a text part and an HTML part
- Sanitize: the client removes scripts and unsupported or unsafe markup
- Render: the client's own engine lays out what remains

== examples
### A two-column layout that does not need flexbox
Widths are stated as attributes, so the layout survives even if all CSS is removed.

```html
<!DOCTYPE html>
<body style="margin:0">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0">
  <tr>
    <td id="side" width="200" valign="top">Order</td>
    <td id="main" width="400" valign="top">Shipped today.</td>
  </tr>
</table>
<script>
for (const id of ["side", "main"]) {
  const r = document.getElementById(id).getBoundingClientRect();
  console.log(id, r.left, r.width);
}
</script>
</body>
```

The script is only the measuring tool. It would be stripped from a real message.

```output
side 0 200
main 200 400
```

### A tiny style inliner
Real projects use a maintained inliner. This shows the idea, including that existing inline styles must win.

```html
<!DOCTYPE html>
<table><tr><td class="cta" style="color: white">Reset password</td></tr></table>
<script>
const rules = { ".cta": "background: #0a5; color: black; padding: 12px" };
for (const [selector, css] of Object.entries(rules)) {
  for (const el of document.querySelectorAll(selector)) {
    el.setAttribute("style", css + "; " + (el.getAttribute("style") || ""));
    el.removeAttribute("class");
  }
}
const cell = document.querySelector("td");
console.log(cell.style.color, cell.style.paddingTop, cell.className === "");
</script>
```

Later declarations override earlier ones, so the original inline colour is preserved.

```output
white 12px true
```

### Watching the size budget
Measure bytes, not characters, because non-ASCII characters take more than one byte.

```html
<!DOCTYPE html>
<script>
const row = '<tr><td style="font-family:Arial;padding:8px">Item café</td></tr>';
const html = "<table>" + row.repeat(1500) + "</table>";
const bytes = new TextEncoder().encode(html).length;
console.log(html.length, bytes);
console.log(bytes > 102 * 1024 ? "will be clipped" : "fits");
</script>
```

```output
97515 99015
fits
```

== fail
**1. Gmail shows `[Message clipped]` and a "View entire message" link**

Cause: The HTML exceeds Gmail's size limit, often because of repeated inline styles.

Fix: Remove unused rules and comments, shorten long lists and link to the web for the rest. Check the size in your build.

**2. The layout collapses or spreads in classic Outlook for Windows**

Cause: The design relies on `max-width`, flexbox or padding on `div`, which the Word engine handles poorly.

Fix: Use presentation tables with explicit `width` attributes, padding on cells, and a conditional-comment fallback table for fluid designs.

**3. The message is blank apart from empty boxes**

Cause: The content is inside images and the client blocks remote images until the reader allows them.

Fix: Put headings, amounts and the call to action in live text. Give every meaningful image `alt` text.

== practice
Build a password-reset message 600 pixels wide with a heading, one sentence, a button made from a table cell, the raw link below it, and a plain text version. Send it to at least two different clients. It passes when it is readable with images off and in dark mode, the link works, and the HTML is well under 102 KB.

== real
Teams rarely write raw tables by hand for every message. They use an email framework such as MJML that compiles to the tables, inline styles and Outlook fallbacks, keep templates in version control, and preview them in a rendering test service across clients. Deliverability is handled beside the markup with SPF, DKIM and DMARC records, and bulk senders must offer easy unsubscribe.

== quiz
? Why are tables still used for email layout?
+ Some widely used clients do not support modern CSS layout
- Tables are required by the SMTP protocol
- Flexbox cannot be written in an inline style
- Spam filters reject any message containing a `div`
= Word-based Outlook in particular needs table layout.

? What is the point of inlining CSS?
+ Style attributes survive clients that remove or rewrite stylesheets
- It makes the message smaller in every case
- It lets scripts read the styles
- It is needed for images to load
= Inlining usually makes the file larger, but the styles survive.

? What should `role="presentation"` be used on?
+ Tables that exist only for layout
- Tables listing order items with headers
- The plain text MIME part
- Every link in the message
= It removes table semantics, so do not use it on real data.

? Which works for interactive behaviour in email?
+ Linking to a web page that does the work
- Inline `onclick` handlers
- A script tag at the end of the body
- An external script over HTTPS
= Mail clients do not run scripts.

? Why include a plain text part?
+ Some readers and tools show or prefer text, and it is a reliable fallback
- It doubles the size limit for the HTML part
- The HTML part cannot contain links without it
- Outlook renders the text part using the HTML styles
= multipart/alternative lets the client choose.

@@ 9 Security (CSP, sanitization)
== why
A browser cannot tell the HTML you meant to write from HTML that arrived inside a username. If untrusted text is pasted into a page as markup, it can contain elements and event handlers that run as your site, with the visitor's session. This is cross-site scripting, XSS, and it has been among the most common web vulnerabilities for two decades.

The primary defence is to keep data as data: escape it for the place it is going, or insert it with APIs that never parse HTML. When users must supply some formatting, such as bold text and links in a comment, the HTML has to be sanitized against an allowlist.

Content Security Policy (CSP) is a second layer. It is a response header that tells the browser which scripts, styles and other resources may load or run, so that an injection you missed is much harder to exploit. It does not replace fixing the injection.

== inside
The meaning of a character depends on context. `<` starts a tag in element content, a quote ends an attribute value, and `javascript:` in an `href` is code even though it contains no angle bracket. Escaping must match the context.

| Sink or context | Risk | Safe choice |
|---|---|---|
| `innerHTML`, `insertAdjacentHTML` | parses markup and handlers | `textContent`, or sanitize |
| `document.write` | writes into the parser | do not use |
| `href` or `src` from data | `javascript:` URLs | allow only `http`, `https`, `mailto` |
| `eval`, `setTimeout` with a string | runs text as code | pass functions, parse with `JSON.parse` |
| server template | unescaped output | keep auto-escaping on |

A script element inserted with `innerHTML` does not run, which misleads people into thinking `innerHTML` is safe. Event handler attributes on inserted elements do run.

A strong CSP avoids lists of hosts and uses a per-response nonce, for example `script-src 'nonce-R4nd0m' 'strict-dynamic'; object-src 'none'; base-uri 'none'`. Inline handlers and unmarked scripts are then refused. `Content-Security-Policy-Report-Only` reports violations without blocking.

> **Rule:** Sanitize with a maintained library such as DOMPurify. Hand-written filters based on regular expressions are bypassed routinely.

== diagram
type: layers
title: Defences against injected script
- Input checks: reject values that cannot be valid for the field
- Output encoding: escape for the exact context when building HTML
- Safe DOM APIs: textContent and setAttribute keep data out of the parser
- Sanitizer: an allowlist filters markup that users are allowed to write
- CSP: the browser refuses scripts that the policy does not approve
- Cookie flags: HttpOnly stops page script from reading the session cookie

== examples
### Which insertion runs code
The payload needs no script tag. `click()` stands in for a visitor's click.

```html
<!DOCTYPE html>
<div id="a"></div><div id="b"></div>
<script>
const comment = `Nice <button onclick="console.log('injected code ran')">more</button>`;
document.getElementById("a").textContent = comment;
document.getElementById("b").innerHTML = comment;
console.log("buttons:", document.querySelectorAll("#a button").length,
            document.querySelectorAll("#b button").length);
document.querySelector("#b button").click();
</script>
```

With `textContent` the markup is shown as characters. With `innerHTML` it became a live element.

```output
buttons: 0 1
injected code ran
```

### Checking the scheme of a user-supplied link
Parse the URL as the browser would, rather than searching the string.

```html
<!DOCTYPE html>
<script>
const allowed = ["http:", "https:", "mailto:"];
for (const href of ["https://example.com/a", "/docs", "  JaVaScRiPt:alert(1)", "data:text/html,hi"]) {
  const scheme = new URL(href, "https://site.example/").protocol;
  console.log(JSON.stringify(href), scheme, allowed.includes(scheme));
}
</script>
```

Mixed case and leading spaces do not fool the parser.

```output
"https://example.com/a" https: true
"/docs" https: true
"  JaVaScRiPt:alert(1)" javascript: false
"data:text/html,hi" data: false
```

### How an allowlist sanitizer works
`DOMParser` builds an inert document where nothing runs. This teaching version rebuilds only what it recognises; use a real library in products.

```html
<!DOCTYPE html>
<script>
function clean(dirty) {
  const inert = new DOMParser().parseFromString(dirty, "text/html");
  function copy(node, into) {
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) into.append(child.textContent);
      else if (["B", "I", "P"].includes(child.nodeName)) {
        const el = document.createElement(child.nodeName);
        into.append(el);
        copy(child, el);
      }
    }
    return into;
  }
  return copy(inert.body, document.createElement("div")).innerHTML;
}
console.log(clean('<p onclick="x()">Hi <b>there</b><img src=x onerror="x()"></p>'));
console.log(clean('1 < 2 <script>x()<\/script>'));
</script>
```

Attributes are never copied, and unknown elements are dropped with their contents.

```output
<p>Hi <b>there</b></p>
1 &lt; 2
```

A CSP is set by the server, so it is shown here without output:

```text
Content-Security-Policy: script-src 'nonce-R4nd0m' 'strict-dynamic'; object-src 'none'; base-uri 'none'
```

== fail
**1. `Refused to execute inline script because it violates the following Content Security Policy directive`**

Cause: The policy does not allow that inline script or handler (browser versions word the message slightly differently).

Fix: Move handlers to `addEventListener` and give legitimate script tags the response nonce. Do not add `'unsafe-inline'` to silence it.

**2. `This document requires 'TrustedHTML' assignment.`**

Cause: The policy includes `require-trusted-types-for 'script'` and a plain string reached `innerHTML`.

Fix: Use `textContent`, or create the value through a Trusted Types policy that sanitizes it.

**3. Scripts still run although the policy is in the page**

Cause: The policy was sent as report-only, or it allows `'unsafe-inline'` or very broad sources such as `https:`.

Fix: Enforce with `Content-Security-Policy`, use nonces or hashes, and test that an injected handler is refused.

== practice
Make a local page that displays a `?name=` parameter with `innerHTML` and prove the flaw with a harmless button payload. Fix it with `textContent`. Then serve it with a nonce-based report-only policy and read the reports. You are done when the payload shows as text and the console is free of violations for your own scripts.

== real
Frameworks escape interpolated values by default, so reviews concentrate on the escape hatches: `dangerouslySetInnerHTML`, `v-html`, template "safe" filters and direct DOM writes. Lint rules flag them. CSP is rolled out report-only first, reports are triaged, then enforced. Session cookies are `HttpOnly`, `Secure` and `SameSite`, which limits damage, although injected script can still act as the user while the page is open.

== quiz
? Why is a `script` tag test not enough to show `innerHTML` is safe?
+ Inserted scripts do not run but inserted event handlers do
- Scripts run only after a page reload
- `innerHTML` escapes angle brackets automatically
- Browsers block all handlers added after load
= Attackers use handler attributes and other vectors.

? Which insertion is safe for a plain display name?
+ Assigning it to `textContent`
- Assigning it to `innerHTML` after removing the word script
- Passing it to `document.write`
- Using it as an `href` directly
= textContent never parses markup.

? What is the role of CSP?
+ A second layer that limits what an injection can execute
- A replacement for escaping output
- Encryption of the page in transit
- A server filter that strips tags from requests
= It reduces impact and does not remove the bug.

? Why parse a URL before checking its scheme?
+ The parser normalises case and spacing that fool string matching
- Parsing downloads the target to inspect it
- Relative URLs cannot be read from an attribute without it
- It encrypts the query string
= Compare the protocol the browser would really use.

? Which policy source list defeats most of the protection?
+ `script-src 'unsafe-inline' https:`
- `script-src 'nonce-abc123' 'strict-dynamic'`
- `object-src 'none'`
- `base-uri 'none'`
= It permits injected inline code and scripts from any HTTPS host.

@@ 10 Enterprise content standards
== why
One developer can keep a site consistent by memory. Two hundred authors, several teams and a content management system cannot. Without written and enforced standards, each page invents its own heading levels, link wording, image descriptions and embed code, and the accessibility and search problems multiply faster than anyone fixes them.

A content standard is a short, testable agreement about what a publishable page looks like: which elements authors may use, how headings are ordered, what every image needs, how links are worded, which languages are declared and which third-party content is allowed.

The important word is testable. A forty-page style document that nothing checks is soon ignored. A rule that fails a build, or blocks a publish button with a clear message, is followed.

== inside
Standards are enforced at several points, each catching different things. The editor is the earliest and cheapest: if the component simply has a required alt text field, authors cannot forget it. The validator checks the HTML specification. Linters check house rules. Accessibility engines check the rendered page. People review what machines cannot judge.

| Rule | Automatic check | Needs a person |
|---|---|---|
| images have `alt` | attribute present | whether the text is meaningful |
| heading order | no skipped levels | whether headings describe sections |
| link text | banned phrases such as "click here" | whether the destination is clear |
| unique ids | duplicates found | nothing |
| page language | `lang` present | whether it is the right one |

Duplicate ids are a good example of why this matters. `getElementById` returns only the first match, so a `label for`, an `aria-labelledby` or an in-page link silently points at the wrong element when a component is used twice.

> **Tip:** Introduce a new rule as a warning, report the current count, and make it an error only for changed pages at first. A rule that breaks every build on day one gets switched off.

== diagram
type: flow
title: Where content standards are enforced
- Editor: constrained components stop invalid structure at the source
- Preview: the author sees warnings next to the content
- CI: validator, lint rules and accessibility tests run on rendered pages
- Review: people judge wording, alternative text and task flow
- Monitoring: scheduled crawls find drift in published pages

== examples
### A house linter for rendered content
```html
<!DOCTYPE html>
<article>
  <h2>Returns</h2>
  <h4>Deadlines</h4>
  <img src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>">
  <a href="#a">Click here</a>
  <p id="note">One</p>
  <p id="note">Two</p>
</article>
<script>
const out = [];
if (!document.documentElement.lang) out.push("lang: missing");
let prev = 1;
for (const h of document.querySelectorAll("article :is(h1,h2,h3,h4,h5,h6)")) {
  const level = +h.tagName[1];
  if (level > prev + 1) out.push(`heading: h${prev} to h${level}`);
  prev = level;
}
for (const img of document.images) if (!img.hasAttribute("alt")) out.push("img: no alt");
for (const a of document.links)
  if (["click here", "read more"].includes(a.textContent.trim().toLowerCase())) out.push("link: vague text");
const seen = new Set();
for (const el of document.querySelectorAll("[id]")) {
  if (seen.has(el.id)) out.push("id: duplicate " + el.id);
  seen.add(el.id);
}
out.forEach(x => console.log(x));
</script>
```

```output
lang: missing
heading: h2 to h4
img: no alt
link: vague text
id: duplicate note
```

### Restricting what authors may paste
An allowlist applied on publish keeps pasted word-processor markup out of the site.

```html
<!DOCTYPE html>
<template id="draft"><h3 style="color:red">Title</h3><font>Old</font><p class="MsoNormal">Body</p></template>
<script>
const allowed = new Set(["H2", "H3", "P", "UL", "OL", "LI", "A"]);
const draft = document.getElementById("draft").content;
for (const el of draft.querySelectorAll("*")) {
  if (!allowed.has(el.tagName)) console.log("remove element", el.tagName);
  for (const attr of el.attributes) {
    if (attr.name !== "href") console.log("strip", attr.name, "from", el.tagName);
  }
}
</script>
```

Content inside `template` is inert, which makes it a convenient place to inspect a draft.

```output
strip style from H3
remove element FONT
strip class from P
```

== fail
**1. Validator reports `Duplicate ID note.`**

Cause: A reusable component hard-codes an id and appears twice on a page.

Fix: Generate ids per instance, or wire elements by nesting (a label around its input) where possible.

**2. Validator reports `Element “div” not allowed as child of element “ul” in this context.`**

Cause: A list component wraps items in a styling `div`.

Fix: Only `li` (and script-supporting elements) may be direct children of `ul`; move the wrapper inside the `li` or outside the list.

**3. Every image has alt text, yet the audit still fails users**

Cause: The check only required an attribute, so authors typed "image" or the file name.

Fix: Add lint rules for those values, give guidance in the editor field, and sample alternative text in human review.

== practice
Write five rules for a site you know, each with a one-line reason and a way to check it. Implement three in script and run them over two real pages. It works when each failure message names the element and says what to do, so an author could fix it without asking you.

== real
Organisations publish standards with their design system, so the compliant component is also the easiest one to use. Targets are usually stated as WCAG 2.2 level AA. Pipelines run the Nu HTML Checker and axe on representative pages, and track violation counts over time. Exceptions are recorded with an owner and an expiry date rather than silenced permanently.

== quiz
? Which enforcement point prevents a problem at the lowest cost?
+ Constraints in the authoring component
- A yearly external audit
- A crawler run after publishing
- A support ticket from a user
= Problems that cannot be created never need finding.

? Which check cannot be fully automated?
+ Whether alternative text conveys the purpose of the image
- Whether an `alt` attribute exists
- Whether two elements share an id
- Whether the `html` element has `lang`
= Meaning requires human judgement.

? Why are duplicate ids harmful?
+ References such as `label for` resolve to the first element only
- The browser refuses to render the page
- CSS id selectors stop matching both elements
- The second element is removed from the DOM
= CSS matches both, but id lookups return just one.

? What is a sound way to add a strict rule to a large existing site?
+ Warn first, then fail builds for new or changed content
- Fail every build immediately
- Run it only on the developer's machine
- Delete pages that violate it
= A gradual ratchet keeps the rule alive.

? Why is "click here" poor link text?
+ Links are often read out of context, where it says nothing about the destination
- Browsers ignore links with fewer than three words
- It cannot be translated
- Keyboard users cannot activate it
= Screen reader users browse lists of links.
