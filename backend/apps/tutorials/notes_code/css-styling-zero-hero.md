reading: MDN Web Docs on CSS (developer.mozilla.org) and the W3C CSS specifications.

@@ 1 Selectors and the cascade
== why
A stylesheet is a list of claims: "paragraphs are grey", "warnings are red", "this one heading is large". On a real page many claims apply to the same element and disagree. The cascade is the procedure that picks one winner for every property on every element.

Selectors decide which elements a rule talks about. The cascade decides what happens when rules collide. Most CSS frustration ("my style is crossed out in DevTools") is not a selector failing to match. It matched and lost.

Once you know the order of the contest, you stop adding `!important` and longer selectors by trial and error, and you can predict the result before reloading.

== inside
For each element and property, the browser gathers every declaration that applies and sorts them. The comparison goes in this order, and a later step is used only to break a tie in the earlier one.

First, origin and importance: browser defaults, user styles and your author styles, with `!important` reversing the order. Second, cascade layers declared with `@layer`: among normal declarations a later layer beats an earlier one, and unlayered styles beat all layers. Third, specificity. Fourth, order of appearance: the later declaration wins. (Scoped styles add a proximity step between the last two.)

Specificity is three counters compared from left to right: ids, then classes, attributes and pseudo-classes, then element names and pseudo-elements.

| Selector | Specificity |
|---|---|
| `*` | 0,0,0 |
| `li a` | 0,0,2 |
| `.nav a:hover` | 0,2,1 |
| `#menu a` | 1,0,1 |
| `:where(#menu) a` | 0,0,1 |
| `:is(#menu, p) a` | 1,0,1 |
| a `style` attribute | beats any selector |

`:is()`, `:not()` and `:has()` take the specificity of their most specific argument. `:where()` always counts as zero, which makes it useful for defaults that should be easy to override.

If no declaration applies, inherited properties such as `color` and `font-family` take the parent's computed value, and others such as `border` and `margin` take their initial value.

> **Note:** Specificity is not a single number. One id outranks any quantity of classes.

== diagram
type: flow
title: Choosing one value for one property
- Collect: every declaration whose selector matches the element
- Origin and importance: browser, user and author rules are ranked
- Layers: cascade layer order decides before specificity is looked at
- Specificity: ids, then classes, then element names
- Source order: the later declaration wins a remaining tie
- Fallback: inherit from the parent or use the initial value

== examples
### Specificity beats order
```html
<!DOCTYPE html>
<style>
#box p { color: rgb(200, 0, 0); }
.note.note { color: rgb(0, 128, 0); }
p { color: rgb(0, 0, 255); }
</style>
<div id="box"><p class="note" id="a">inside</p></div>
<p class="note" id="b">outside</p>
<script>
for (const id of ["a", "b"]) console.log(id, getComputedStyle(document.getElementById(id)).color);
</script>
```

The id rule wins inside the box although it comes first. Outside, the doubled class beats the plain `p` that follows it.

```output
a rgb(200, 0, 0)
b rgb(0, 128, 0)
```

### Layers change the contest
The layer order is fixed by the first statement. A very specific selector in an early layer loses to a plain one in a later layer.

```html
<!DOCTYPE html>
<style>
@layer reset, components;
@layer components { a { color: rgb(0, 100, 0); } }
@layer reset { #nav a.link { color: rgb(255, 0, 0); text-decoration-line: none; } }
a { font-weight: 700; }
</style>
<nav id="nav"><a class="link" href="#x">Home</a></nav>
<script>
const s = getComputedStyle(document.querySelector("a"));
console.log(s.color);
console.log(s.textDecorationLine);
console.log(s.fontWeight);
</script>
```

The reset layer still supplies the underline setting, because nothing else claims that property.

```output
rgb(0, 100, 0)
none
700
```

### Inheritance and `:where`
```html
<!DOCTYPE html>
<style>
:where(#card) h2 { color: rgb(128, 0, 128); }
h2 { color: rgb(0, 0, 0); }
#card { color: rgb(90, 90, 90); border: 2px solid; }
</style>
<section id="card"><h2>Title</h2><p>Body</p></section>
<script>
const get = s => getComputedStyle(document.querySelector(s));
console.log(get("h2").color);
console.log(get("p").color);
console.log(get("p").borderTopWidth, get("#card").borderTopColor);
</script>
```

`:where(#card) h2` scores only 0,0,1, ties with `h2`, and loses on order. The paragraph inherits the text colour but not the border.

```output
rgb(0, 0, 0)
rgb(90, 90, 90)
0px rgb(90, 90, 90)
```

== fail
**1. The declaration is struck through in DevTools**

Cause: Another declaration for the same property won on layer, specificity or order.

Fix: Look at the winning rule shown above it. Lower that selector or move the override into a later layer before reaching for `!important`.

**2. A whole rule is ignored**

Cause: One invalid selector in a comma-separated list invalidates the entire list, for example `.a, .b:hovr`.

Fix: Correct the typo, or split the rules. Inside `:is()` and `:where()` the list is forgiving.

**3. An unlayered third-party stylesheet overrides every layered rule**

Cause: Normal unlayered declarations outrank all layers.

Fix: Import it into a layer: `@import url("vendor.css") layer(vendor);` and declare `vendor` early in the layer order.

== practice
Write three rules that colour the same link using an element selector, a class and an id. Predict the winner for every pair, then check in the Styles panel. Rewrite them with `@layer` so the class rule wins without changing any selector. It is correct when your predictions held and there is no `!important`.

== real
Large codebases keep specificity flat: mostly single classes, ids avoided for styling. They declare a layer order such as reset, base, components, utilities, so that conflicts are settled by architecture. Component tools (CSS Modules, scoped styles) make class names unique to prevent accidental matches, and linters such as Stylelint can cap specificity.

== quiz
? Which wins for a paragraph: `#a p` or `.b.c.d.e p`?
+ `#a p`
- `.b.c.d.e p`, because it has more classes
- Whichever comes last
- Neither, the browser default applies
= The id column is compared first, and no number of classes can outweigh it.

? A layered rule with an id selector and an unlayered rule with an element selector set the same property. Which applies?
+ The unlayered element rule
- The layered id rule
- The one written later in the file
- Both are merged
= Layer position is decided before specificity.

? What does `:where(.card) a` count for specificity?
+ Only the `a`
- One class and one element
- One class
- Nothing at all
= `:where` contributes zero while the rest of the selector counts.

? Which property does a child inherit by default?
+ `color`
- `border`
- `margin`
- `width`
= Text properties inherit; box properties do not.

? Why is adding `!important` a poor first fix?
+ The next override then needs `!important` too, and the real conflict stays
- It makes the stylesheet invalid
- It is ignored inside media queries
- It lowers specificity
= It moves the fight to a higher level without resolving it.

@@ 2 Box model and layout flow
== why
Every element is laid out as a rectangular box. How big that box is, and where the next one goes, follows a small set of rules. Without them, "100% wide plus some padding" overflows for no visible reason, and gaps between headings are never the size you set.

Each box has four areas, from the inside out: content, padding, border and margin. Padding is inside the border and takes the background. Margin is transparent space outside it.

Before flexbox or grid, there is normal flow: the default layout used by every page you have not told otherwise. Block boxes stack vertically and fill the available width. Inline boxes run along lines of text and wrap. Understanding flow explains most of what happens on a page, and the layout modes are easier once you know what they replace.

== inside
`width` and `height` refer to one of the boxes, chosen by `box-sizing`. The default, `content-box`, sets the content area, so padding and border are added outside it. `border-box` includes them.

| Situation | What the browser does |
|---|---|
| block box with `width: auto` | fills the containing block, minus its own margins, border and padding |
| `width: 100%` with padding, content-box | overflows by the padding and border |
| `margin-left: auto; margin-right: auto` with a set width | centres the box |
| adjacent vertical margins | collapse into the larger one |
| `width` on a non-replaced inline element | ignored |
| percentage `padding-top` | computed from the containing block's width |

Margin collapsing applies to vertical margins of block boxes in normal flow: between siblings, and between a parent and its first or last child when no border, padding or content separates them. In the second case the child's margin appears to move outside the parent. Flex and grid items do not collapse margins. Neither do boxes that establish a new block formatting context, which `display: flow-root` does with no side effects.

> **Tip:** `*, *::before, *::after { box-sizing: border-box; }` makes declared sizes match visible sizes, and is a common first line in a stylesheet.

== diagram
type: layers
title: The areas of one box, inside to outside
- Content: text, images and child boxes
- Padding: space inside the border that shows the background
- Border: the drawn edge around the padding
- Margin: transparent space separating this box from others

== examples
### content-box against border-box
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
div { width: 200px; padding: 20px; border: 5px solid; }
#b { box-sizing: border-box; }
</style>
<div id="a"></div>
<div id="b"></div>
<script>
for (const id of ["a", "b"]) {
  const el = document.getElementById(id);
  console.log(id, el.offsetWidth, el.clientWidth);
}
</script>
```

`offsetWidth` includes the border, `clientWidth` stops at the padding edge.

```output
a 250 240
b 200 190
```

### Margins collapse between siblings
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
div { height: 50px; }
#one { margin-bottom: 30px; }
#two { margin-top: 20px; }
</style>
<div id="one"></div>
<div id="two"></div>
<script>
const topOf = id => document.getElementById(id).getBoundingClientRect().top;
console.log(topOf("two"));
document.body.style.display = "flex";
document.body.style.flexDirection = "column";
console.log(topOf("two"));
</script>
```

In flow the gap is 30, the larger margin. As flex items the margins add to 50.

```output
80
100
```

### A child margin escaping its parent
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#child { margin-top: 40px; height: 10px; }
</style>
<div id="parent"><div id="child"></div></div>
<script>
const p = document.getElementById("parent");
const show = () => console.log(p.getBoundingClientRect().top, p.getBoundingClientRect().height);
show();
p.style.display = "flow-root";
show();
</script>
```

First the parent is pushed down and stays 10 high. With `flow-root` the margin is contained.

```output
40 10
0 50
```

== fail
**1. A horizontal scrollbar appears after adding padding to a full-width element**

Cause: `width: 100%` sizes the content box, and padding is added on top.

Fix: Use `box-sizing: border-box`, or drop the width and let `auto` fill the space.

**2. A top margin on a heading moves the whole coloured header down**

Cause: The heading's margin collapsed with its parent's.

Fix: Give the parent `display: flow-root`, or use padding on the parent instead.

**3. `width` and `height` on a `span` do nothing**

Cause: They do not apply to non-replaced inline boxes.

Fix: Use `display: inline-block` to keep it in the line, or `display: block`.

== practice
Build a card with a 320px total width, 16px padding and a 1px border, centred on the page, containing a heading and two paragraphs with 12px between all of them. Verify with the box model diagram in DevTools. It is right when the outer width is exactly 320 and no margin leaks above the card.

== real
Design systems set `border-box` globally and define a spacing scale (4, 8, 12, 16 and so on) used for padding, margin and gap. Spacing between siblings is increasingly owned by the container through `gap`, which avoids collapsing surprises and "last child" overrides. Logical properties such as `margin-inline` and `padding-block` let the same CSS work for right-to-left languages.

== quiz
? With `content-box`, `width: 100px`, `padding: 10px` and `border: 2px`, how wide is the border box?
+ 124px
- 100px
- 122px
- 112px
= 100 plus 10 and 2 on each side.

? Two stacked blocks have `margin-bottom: 24px` and `margin-top: 16px`. What is the gap?
+ 24px
- 40px
- 16px
- 8px
= Adjacent vertical margins collapse to the larger.

? Which stops a child's top margin from passing through its parent?
+ `display: flow-root` on the parent
- `position: relative` on the parent
- `width: 100%` on the parent
- `margin: 0 auto` on the child
= A new block formatting context contains the margin.

? Percentage top padding is measured against what?
+ The width of the containing block
- The height of the containing block
- The font size of the element
- The height of the viewport
= All percentage margins and paddings use the inline size in horizontal writing.

? What centres a block horizontally?
+ A width plus auto left and right margins
- `text-align: center` on the block itself
- `vertical-align: middle`
- Auto top and bottom margins
= `text-align` affects inline content inside, not the box.

@@ 3 Flexbox for components
== why
Toolbars, form rows, card footers, centred dialogs: much of an interface is a row or column of items that must share space sensibly. Normal flow has no good way to say "these sit side by side, this one takes what is left, and they line up in the middle". Flexbox does.

Flexbox is one-dimensional. You choose a direction, and it distributes space along that line and aligns items across it. That makes it a natural fit for components whose size depends on their content. For two-dimensional page layouts, where rows and columns must line up together, grid is usually better.

== inside
`display: flex` on a container turns its children into flex items. `flex-direction` sets the main axis (row or column); the cross axis is perpendicular. `justify-content` positions items along the main axis, `align-items` across it. The default `align-items` behaviour is stretch.

Sizing happens in steps. Each item gets a starting size from `flex-basis` (or its width or content when the basis is `auto`). The browser subtracts the sum of those sizes and the gaps from the container. Positive free space is shared in proportion to `flex-grow`. Negative free space is removed in proportion to `flex-shrink` multiplied by the basis, so large items give up more.

| Shorthand | grow, shrink, basis | Meaning |
|---|---|---|
| `flex: initial` | 0 1 auto | content size, may shrink |
| `flex: auto` | 1 1 auto | grow from content size |
| `flex: none` | 0 0 auto | rigid |
| `flex: 1` | 1 1 0% | equal shares of all space |

Items also have an automatic minimum size: by default `min-width` in a row is the content's minimum width, so a long word or wide child stops the item shrinking.

> **Watch out:** `justify-content` does nothing visible when items already fill the line, because there is no free space left to distribute.

== diagram
type: flow
title: How flexbox sizes a line
- Basis: each item gets a hypothetical size from flex-basis or content
- Free space: container size minus all bases and gaps
- Grow or shrink: the space is shared using the grow or shrink factors
- Clamp: min and max sizes are applied and the remainder redistributed
- Align: justify-content and align-items place the finished boxes

== examples
### Growing
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#row { display: flex; width: 600px; }
#row div { flex-basis: 100px; height: 20px; }
#a { flex-grow: 1; }
#b { flex-grow: 2; }
</style>
<div id="row"><div id="a"></div><div id="b"></div><div id="c"></div></div>
<script>
console.log([...document.querySelectorAll("#row div")].map(d => d.getBoundingClientRect().width).join(" "));
</script>
```

The free space is 300. It is split 1 to 2 between the first two items.

```output
200 300 100
```

### Shrinking is weighted by basis
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#row { display: flex; width: 300px; }
#a { flex: 0 1 300px; }
#b { flex: 0 1 100px; }
#row div { height: 20px; min-width: 0; }
</style>
<div id="row"><div id="a"></div><div id="b"></div></div>
<script>
console.log([...document.querySelectorAll("#row div")].map(d => d.getBoundingClientRect().width).join(" "));
</script>
```

100 pixels must be removed, in the ratio 300 to 100: 75 from the first, 25 from the second.

```output
225 75
```

### A toolbar with one item pushed to the end
An auto margin absorbs free space, and `align-items` centres items of different heights.

```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#bar { display: flex; align-items: center; gap: 10px; width: 500px; height: 60px; }
#bar div { width: 50px; height: 20px; }
#bar #help { margin-left: auto; height: 40px; }
</style>
<div id="bar"><div id="save"></div><div id="undo"></div><div id="help"></div></div>
<script>
for (const el of document.querySelectorAll("#bar div")) {
  const r = el.getBoundingClientRect();
  console.log(el.id, r.left, r.top);
}
</script>
```

```output
save 0 20
undo 60 20
help 450 10
```

== fail
**1. A long URL pushes a flex item past the container**

Cause: The item's automatic minimum width is its longest unbreakable content.

Fix: Set `min-width: 0` on the item, then `overflow-wrap: anywhere` or `overflow: hidden` with `text-overflow: ellipsis` on the text.

**2. Columns with `flex: auto` are unequal**

Cause: With basis `auto`, content width is counted first and only the leftover is shared.

Fix: Use `flex: 1` so each starts from zero.

**3. `align-items: center` does not centre vertically**

Cause: The container is only as tall as its content, or the direction is `column`, which makes the cross axis horizontal.

Fix: Give the container a height or `min-height`, and in a column use `justify-content` for vertical placement.

== practice
Build a media object: a fixed 64px avatar, a text column that takes the rest, and a timestamp that never shrinks. Paste a 200-character word into the text. It passes when the avatar keeps its size, the word wraps inside the column and nothing scrolls sideways.

== real
Component libraries expose flexbox through stack and inline primitives with a `gap` prop, so spacing is consistent. `flex-wrap: wrap` handles narrow containers for tags and button groups. Developers avoid `order` and `row-reverse` for meaningful reordering, because keyboard and screen reader order still follow the DOM.

== quiz
? Three items with `flex: 1` in a 900px row with no gaps are how wide, if their content is small?
+ 300px each
- As wide as their content
- 900px each
- 450, 300 and 150px
= The basis is zero and all space is shared equally.

? Which property aligns items across the main axis?
+ `align-items`
- `justify-content`
- `flex-basis`
- `flex-flow`
= `justify-content` works along the main axis.

? Why does `min-width: 0` often fix overflow?
+ It removes the content-based minimum that blocked shrinking
- It sets the item's width to zero
- It turns off wrapping
- It gives the item a higher grow factor
= The item can then become narrower than its content.

? An item has `flex: none`. What happens when space runs out?
+ It keeps its size and may cause overflow
- It shrinks equally with others
- It moves to a new line even without wrapping
- It is hidden
= Both grow and shrink are zero.

? What does `margin-left: auto` on the last item do in a row?
+ Takes the free space, pushing that item to the end
- Centres all the items
- Removes the gap before it
- Makes it grow to fill the row
= Auto margins consume free space before `justify-content`.

@@ 4 CSS Grid for pages
== why
A page layout is two-dimensional: a header across the top, a sidebar and content side by side, a footer below, with edges that line up. Before grid this was faked with floats or nested flex containers, and the markup grew wrappers that existed only for layout.

CSS Grid lets the container declare columns and rows, then place items into them. The layout lives in one rule on the parent, so it can be rearranged at different screen sizes without touching the HTML.

Use grid when the structure comes first and content fills it. Use flexbox when the content's size should decide the arrangement. They combine well: a grid for the page, flexbox inside its cells.

== inside
`display: grid` creates tracks (columns and rows) separated by lines, numbered from 1; negative numbers count from the end. `grid-template-columns` sizes the columns. The `fr` unit shares the space left after fixed tracks and gaps.

| Sizing | Meaning |
|---|---|
| `200px` | exactly that |
| `1fr` | one share of the leftover space |
| `auto` | fits content, can stretch |
| `minmax(200px, 1fr)` | never below 200px, otherwise a share |
| `repeat(3, 1fr)` | three equal tracks |
| `repeat(auto-fill, minmax(200px, 1fr))` | as many columns as fit |

Items without a position are auto-placed in order, cell by cell. Items can be placed by line (`grid-column: 1 / -1` spans everything) or by named area, where `grid-template-areas` draws the layout as strings.

Rows you did not declare form the implicit grid, sized by `grid-auto-rows`.

`1fr` means `minmax(auto, 1fr)`, so a wide child can enlarge its column. `minmax(0, 1fr)` forces equal columns.

> **Tip:** Turn on the grid overlay from the badge next to the element in DevTools to see line numbers and area names.

== diagram
type: map
title: The parts of a grid
center: Grid container
- Lines: numbered boundaries used to place items
- Tracks: the columns and rows between lines
- Areas: named rectangles of cells for readable layouts
- Gap: space between tracks, not at the outer edge
- Implicit grid: extra rows created when items overflow the template

== examples
### Fixed sidebar and fluid content
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
main { display: grid; width: 820px; grid-template-columns: 200px 1fr 2fr; gap: 10px; }
main div { height: 30px; }
</style>
<main><div></div><div></div><div></div></main>
<script>
for (const d of document.querySelectorAll("main div")) {
  const r = d.getBoundingClientRect();
  console.log(r.left, r.width);
}
</script>
```

820 minus 200 and two gaps leaves 600, split into thirds.

```output
0 200
210 200
420 400
```

### A page described by areas
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
.page { display: grid; width: 900px; height: 400px;
  grid-template-columns: 200px 1fr;
  grid-template-rows: 60px 1fr 40px;
  grid-template-areas: "head head" "side main" "foot foot"; }
header { grid-area: head; } nav { grid-area: side; }
main { grid-area: main; } footer { grid-area: foot; }
</style>
<div class="page"><header></header><nav></nav><main></main><footer></footer></div>
<script>
for (const el of document.querySelector(".page").children) {
  const r = el.getBoundingClientRect();
  console.log(el.tagName, r.left, r.top, r.width, r.height);
}
</script>
```

```output
HEADER 0 0 900 60
NAV 0 60 200 300
MAIN 200 60 700 300
FOOTER 0 360 900 40
```

### Cards that reflow without media queries
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); }
#cards div { height: 20px; }
</style>
<div id="cards"><div></div><div></div><div></div><div></div><div></div></div>
<script>
const box = document.getElementById("cards");
for (const width of [900, 450]) {
  box.style.width = width + "px";
  const tops = new Set([...box.children].map(c => c.offsetTop));
  console.log(width, box.children[0].offsetWidth, tops.size);
}
</script>
```

Each line shows the container width, card width and number of rows.

```output
900 225 2
450 225 3
```

== fail
**1. One column is much wider than its `1fr` siblings**

Cause: A wide child (a long `pre` line or image) raised the column's automatic minimum.

Fix: Use `minmax(0, 1fr)` and let the child scroll or scale.

**2. A `grid-template-areas` layout silently disappears**

Cause: The declaration is invalid: rows have different cell counts or an area is not a rectangle.

Fix: Check DevTools for the invalid property and make every row string the same length in cells. Use `.` for empty cells.

**3. The page scrolls sideways on phones with `minmax(300px, 1fr)`**

Cause: The minimum is wider than the container.

Fix: Use `minmax(min(300px, 100%), 1fr)`.

== practice
Lay out a dashboard with a header, a sidebar and a card area that uses `auto-fill`. Move the sidebar below the content under 600px by changing only `grid-template-areas` and columns. It is done when the HTML is unchanged and no horizontal scrollbar appears at 320px.

== real
Applications define the app shell once with named areas and collapse it in media or container queries. `subgrid` lets a card's internal rows align with those of its neighbours. Visual placement should follow source order where possible, because moving items with grid does not change keyboard order.

== quiz
? What does `1fr` share?
+ The space remaining after fixed tracks and gaps
- A percentage of the full container including gaps
- The width of the viewport
- The content width of the first item
= Fixed sizes and gaps are taken out first.

? What does `grid-column: 1 / -1` do?
+ Spans from the first line to the last explicit line
- Places the item in column minus one only
- Hides the item
- Spans one column backwards
= Negative line numbers count from the end of the explicit grid.

? How do `auto-fill` and `auto-fit` differ?
+ auto-fit collapses empty tracks so items can stretch
- auto-fill works only for rows
- auto-fit ignores `minmax`
- auto-fill creates exactly one row
= With few items, auto-fill keeps the empty columns.

? Which forces three truly equal columns?
+ `repeat(3, minmax(0, 1fr))`
- `repeat(3, auto)`
- `repeat(3, 33%)` with a gap
- `repeat(3, max-content)`
= It removes the content-based minimum. Percentages plus gaps overflow.

? Where do items go when the declared rows are full?
+ Into implicit rows sized by `grid-auto-rows`
- They are not rendered
- On top of the last cell
- Outside the grid container as block boxes
= Grid adds tracks as needed.

@@ 5 Responsive design and media queries
== why
The same page is opened on a narrow phone, a tablet turned sideways, a laptop window dragged to half width and a very large monitor. Responsive design means one set of HTML and CSS that adapts, instead of a separate mobile site.

The technique rests on three habits. Use flexible sizes (percentages, `fr`, `minmax`, `max-width`) so most adaptation needs no conditions. Add media queries where the layout actually breaks. Respect user preferences such as font size, reduced motion and dark colour scheme.

Designing for the narrow screen first works well: the base styles are the simple single column, and wider screens add to it. That also forces a decision about what matters most.

== inside
A media query tests features of the environment, and its rules take part in the cascade only while it matches. A query adds no specificity, so order still decides between equal selectors. That is why `min-width` queries are written from smallest to largest.

| Unit or query | Relative to |
|---|---|
| `rem` | root font size |
| `em` | the element's font size (in media queries, the initial font size) |
| `vw`, `vh` | viewport width and height |
| `dvh` | viewport height as browser bars show and hide |
| `@media (min-width: 40em)` | viewport width |
| `@media (prefers-reduced-motion: reduce)` | a user setting |
| `@container (min-width: 30em)` | width of an ancestor container |

Container queries answer a different question: how much room does this component have? Mark the ancestor with `container-type: inline-size`, then query it. The same card can then be compact in a sidebar and wide in the main column.

`clamp(min, preferred, max)` gives fluid values with limits, for example `clamp(1rem, 2.5vw, 2rem)`.

> **Note:** On phones none of this works without `<meta name="viewport" content="width=device-width, initial-scale=1">`.

== diagram
type: flow
title: How responsive rules are applied
- Viewport: the meta tag sets the layout width to the device width
- Fluid base: flexible tracks and max-widths adapt continuously
- Media queries: blocks switch on when their conditions match
- Container queries: components respond to their own available width
- Cascade: matching rules compete by the normal specificity and order rules

== examples
### Order matters between breakpoints
The window is 1000 pixels wide.

```html
<!DOCTYPE html>
<style>
body { margin: 0; }
nav { display: flex; flex-direction: column; }
@media (min-width: 600px) { nav { flex-direction: row; } }
@media (min-width: 900px) { nav { gap: 24px; } }
@media (min-width: 1200px) { nav { gap: 48px; } }
</style>
<nav></nav>
<script>
const s = getComputedStyle(document.querySelector("nav"));
console.log(s.flexDirection, s.columnGap);
console.log(matchMedia("(min-width: 600px)").matches, matchMedia("(min-width: 1200px)").matches);
console.log(matchMedia("(orientation: landscape)").matches);
</script>
```

```output
row 24px
true false
true
```

### A component that responds to its container
Both cards are identical markup in one viewport.

```html
<!DOCTYPE html>
<style>
body { margin: 0; }
.slot { container-type: inline-size; }
.card { display: block; }
@container (min-width: 400px) { .card { display: flex; } }
</style>
<div class="slot" style="width:250px"><div class="card">a</div></div>
<div class="slot" style="width:600px"><div class="card">b</div></div>
<script>
for (const c of document.querySelectorAll(".card")) console.log(getComputedStyle(c).display);
</script>
```

```output
block
flex
```

### Fluid values with limits
`4vw` of a 1000 pixel window is 40.

```html
<!DOCTYPE html>
<style>
#a { padding-left: clamp(16px, 4vw, 32px); }
#b { padding-left: clamp(16px, 2vw, 32px); }
#c { padding-left: clamp(16px, 1vw, 32px); }
#d { width: min(100%, 60rem); }
body { margin: 0; }
</style>
<div id="a"></div><div id="b"></div><div id="c"></div><div id="d"></div>
<script>
const s = id => getComputedStyle(document.getElementById(id));
console.log(s("a").paddingLeft, s("b").paddingLeft, s("c").paddingLeft);
console.log(s("d").width);
</script>
```

```output
32px 20px 16px
960px
```

== fail
**1. Media queries work in the desktop browser but not on a phone**

Cause: The viewport meta tag is missing.

Fix: Add it to `head`.

**2. A tablet style is overridden by the phone style**

Cause: A later query or unconditional rule of equal specificity wins.

Fix: Put base rules first and `min-width` queries in ascending order.

**3. An element with a container query collapses to zero width**

Cause: `container-type: inline-size` stops the element's width depending on its contents, so a shrink-to-fit container has nothing to size it.

Fix: Give the container a definite width through its layout (a grid track, `width: 100%` or flex growth).

== practice
Take a three-column layout and make it one column at 320px using a mobile-first stylesheet with at most two media queries. Zoom the desktop browser to 400% as well. It passes when there is no horizontal scrolling and no text is clipped in either case.

== real
Teams keep a short list of named breakpoints and choose them from the content, not from device models. Components in a design system increasingly use container queries so they can be placed anywhere. Testing covers zoom and enlarged default fonts, which is why type and breakpoints are commonly expressed in `rem` or `em`.

== quiz
? Two queries, `min-width: 600px` then `min-width: 400px`, set the same property. At 800px which wins?
+ The 400px rule, because it comes later
- The 600px rule, because it is more restrictive
- Both are ignored
- The first one, because queries add specificity
= Media queries add no specificity.

? What does a container query measure?
+ The size of a designated ancestor
- The viewport
- The screen's physical size
- The element's own content
= The ancestor declares `container-type`.

? What does `clamp(1rem, 5vw, 3rem)` give on a very wide window?
+ 3rem
- 5vw
- 1rem
- The average of the three
= The preferred value is limited by the maximum.

? Why prefer `max-width: 40rem` over `width: 40rem` for a text column?
+ It can still shrink on narrow screens
- It makes text larger
- It disables wrapping
- `width` does not accept rem
= A fixed width overflows small viewports.

? Which query respects a user's request for less movement?
+ `(prefers-reduced-motion: reduce)`
- `(hover: none)`
- `(orientation: portrait)`
- `(prefers-color-scheme: dark)`
= Use it to remove or tone down animation.

@@ 6 Typography and color systems
== why
Most of a web page is text, and most complaints about a design that are not about layout are about reading it: too small, too tight, too faint, lines too long. Typography and colour are where CSS decides whether people can read comfortably.

A system means choosing a small set of values once (a few sizes, two or three weights, named colour roles) and reusing them, instead of picking new numbers on each screen. That gives visual consistency and makes a redesign a matter of changing values in one place.

Colour also carries an accessibility requirement. WCAG level AA asks for a contrast ratio of at least 4.5 to 1 between normal text and its background, and 3 to 1 for large text and for the parts of controls needed to identify them.

== inside
`font-family` is a list. The browser uses the first family that is installed or downloaded and that contains the character, falling back glyph by glyph. A web font declared with `@font-face` downloads only when text needs it; `font-display` says what to show meanwhile (`swap` shows fallback text immediately).

`line-height` as a unitless number is inherited as that number, so each element multiplies its own font size. A value with a unit or percentage is computed once on the parent and the resulting length is inherited.

| Declaration | Meaning |
|---|---|
| `font-size: 1.25rem` | relative to the root size, respects user settings |
| `line-height: 1.5` | 1.5 times each element's font size |
| `max-width: 65ch` | about 65 zero-widths per line |
| `rgb(0 0 0 / 60%)` | black at 60 percent opacity |
| `hsl(210 80% 40%)` | hue, saturation, lightness |
| `oklch(55% 0.15 250)` | perceptual lightness, chroma, hue |

Contrast is computed from relative luminance: each sRGB channel is converted to linear light and weighted (green counts most, blue least). The ratio is `(lighter + 0.05) / (darker + 0.05)`, from 1 to 21. In `oklch`, equal lightness looks about equally light across hues, which makes generating palettes more predictable than `hsl`.

> **Rule:** Never use colour as the only signal. An invalid field needs an icon or a message as well as a red border.

== diagram
type: layers
title: A type and color system
- Raw palette: named shades with no meaning attached
- Roles: text, surface, accent and danger point at palette shades
- Type scale: a few sizes in rem with matching line heights
- Components: use roles and scale steps, never literal values
- User settings: zoom, base font size and color scheme adjust the result

== examples
### Unitless against percentage line height
```html
<!DOCTYPE html>
<style>
div { font-size: 20px; }
#a { line-height: 1.5; }
#b { line-height: 150%; }
div p { font-size: 40px; }
</style>
<div id="a"><p>Heading</p></div>
<div id="b"><p>Heading</p></div>
<script>
for (const id of ["a", "b"]) {
  console.log(id, getComputedStyle(document.querySelector("#" + id + " p")).lineHeight);
}
</script>
```

In the second case the 30px computed on the parent is inherited by 40px text, so lines would overlap.

```output
a 60px
b 30px
```

### rem follows the root, em compounds
```html
<!DOCTYPE html>
<style>
html { font-size: 20px; }
.em { font-size: 0.8em; }
.rem { font-size: 0.8rem; }
</style>
<div class="em"><div class="em"><span id="x">x</span></div></div>
<div class="rem"><div class="rem"><span id="y">y</span></div></div>
<script>
const size = id => getComputedStyle(document.getElementById(id)).fontSize;
console.log(size("x"), size("y"));
</script>
```

Two nested `em` values multiply: 20 times 0.8 times 0.8.

```output
12.8px 16px
```

### Computing contrast
This is the WCAG formula applied to three text colours on white.

```html
<!DOCTYPE html>
<script>
function luminance([r, g, b]) {
  const lin = c => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
const white = [255, 255, 255];
for (const [label, rgb] of [["black", [0, 0, 0]], ["#767676", [118, 118, 118]], ["#999999", [153, 153, 153]]]) {
  const ratio = contrast(rgb, white);
  console.log(label, ratio.toFixed(2), ratio >= 4.5 ? "passes" : "fails");
}
</script>
```

```output
black 21.00 passes
#767676 4.54 passes
#999999 2.85 fails
```

== fail
**1. Audit reports `Elements must meet minimum color contrast ratio thresholds`**

Cause: Text such as light grey placeholder or caption colour is below 4.5 to 1.

Fix: Darken the role colour in the token file so every use is corrected, and check hover and disabled-looking states too.

**2. Text is invisible for a moment while the page loads**

Cause: The browser is blocking on a web font.

Fix: Use `font-display: swap`, preload the one critical font file and choose a fallback with similar proportions.

**3. Bold text looks smeared**

Cause: No bold face was loaded, so the browser synthesised one from the regular weight.

Fix: Declare an `@font-face` for each weight you use, or load a variable font with the weight range.

== practice
Define four text sizes, two weights and five colour roles, then restyle an article with only those. Check every text and background pair with the DevTools contrast picker. It passes when all meet AA, the measure is between roughly 45 and 80 characters, and doubling the browser's default font size keeps everything readable.

== real
Design teams publish type styles and colour roles as tokens consumed by CSS, iOS and Android. Contrast of every role pair is verified in CI, in light and dark themes. Fonts are self-hosted, subset to the scripts needed and served in WOFF2 with long cache lifetimes.

== quiz
? A parent has `font-size: 10px; line-height: 200%`. A child sets `font-size: 30px`. What is the child's line height?
+ 20px
- 60px
- 30px
- 40px
= The percentage was resolved on the parent and the length inherited.

? What contrast does WCAG AA require for normal-size body text?
+ 4.5 to 1
- 3 to 1
- 7 to 1
- 2 to 1
= 7 to 1 is the stricter AAA level.

? Why size text in `rem`?
+ It scales with the user's chosen base size
- It is always 16 pixels
- It ignores zoom for stable layout
- It compounds through nested elements
= `rem` is relative to the root font size.

? Which channel contributes most to relative luminance?
+ Green
- Red
- Blue
- All three equally
= Its weight is about 0.72.

? What is a colour role?
+ A name for a purpose, such as danger text, mapped to a palette value
- A specific hex code used in one component
- The order of colours in a gradient
- A browser default colour
= Roles let themes swap values without editing components.

@@ 7 Animations and transitions
== why
Movement can explain what happened: a panel slides from the button that opened it, a removed row fades while the others close up. Without it, interfaces can feel as if things teleport. With too much of it, they feel slow, and some people feel physically unwell.

CSS offers two tools. A transition animates between two states when a property value changes. A keyframe animation describes a timeline of steps that can start by itself, loop or reverse.

The engineering concern is smoothness. At 60 frames per second the browser has about 16 milliseconds per frame, and the property you choose decides how much work each frame costs.

== inside
Rendering is a pipeline: style, layout, paint, composite. Changing `width`, `top` or `margin` forces layout again, then paint. Changing `color` or `background` repaints. Changing `transform` or `opacity` can often be handled by the compositor, which moves or fades an already painted layer, frequently on a separate thread.

| Property animated | Work per frame |
|---|---|
| `width`, `height`, `top`, `left` | layout, paint, composite |
| `background-color`, `box-shadow` | paint, composite |
| `transform`, `opacity` | usually composite only |

A transition needs a starting value that was already computed. An element that has just been inserted, or was `display: none`, has no previous style, so nothing animates. `@starting-style` in current browsers supplies that first value.

Timing functions map elapsed time to progress. `linear` is constant speed, `ease-out` starts fast and settles, which suits things entering the screen. After an animation ends, the element returns to its normal styles unless `animation-fill-mode: forwards` keeps the last keyframe.

> **Watch out:** `will-change` creates layers that use memory. Add it only to a measured problem and only while needed.

== diagram
type: flow
title: The rendering pipeline for one frame
- Style: animated values are computed for the current time
- Layout: sizes and positions are recalculated if geometry changed
- Paint: pixels are drawn for the areas that changed
- Composite: layers are combined, applying transform and opacity
- Display: the frame is shown at the next refresh

== examples
### Sampling a transition at an exact time
The Web Animations API lets you pause a running transition and set its clock, so the result does not depend on timing.

```html
<!DOCTYPE html>
<style>
#box { width: 100px; height: 20px; transition: width 1s linear; }
</style>
<div id="box"></div>
<script>
const box = document.getElementById("box");
box.getBoundingClientRect();
box.style.width = "300px";
const [t] = box.getAnimations();
t.pause();
t.currentTime = 250;
console.log(t.transitionProperty, getComputedStyle(box).width);
t.finish();
console.log(getComputedStyle(box).width);
</script>
```

The first `getBoundingClientRect` forces the starting style to be computed.

```output
width 150px
300px
```

### Transform moves pixels without moving layout
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
div { width: 50px; height: 50px; }
#a { transform: translateX(100px) scale(2); }
</style>
<div id="a"></div><div id="b"></div>
<script>
const a = document.getElementById("a");
const r = a.getBoundingClientRect();
console.log(r.left, r.top, r.width);
console.log(a.offsetWidth, document.getElementById("b").offsetTop);
</script>
```

The visual box is larger and shifted, but layout still sees 50 by 50 and the neighbour does not move.

```output
75 -25 100
50 50
```

### Fill mode after a keyframe animation
```html
<!DOCTYPE html>
<style>
@keyframes fade { from { opacity: 0; } to { opacity: 0.2; } }
#a { animation: fade 2s linear; }
#b { animation: fade 2s linear forwards; }
</style>
<div id="a">a</div><div id="b">b</div>
<script>
for (const id of ["a", "b"]) {
  const el = document.getElementById(id);
  const [anim] = el.getAnimations();
  anim.pause();
  anim.currentTime = 1000;
  const half = getComputedStyle(el).opacity;
  anim.finish();
  console.log(id, half, getComputedStyle(el).opacity);
}
</script>
```

```output
a 0.1 1
b 0.1 0.2
```

== fail
**1. The transition does not run when the element is shown**

Cause: It was `display: none`, so there was no computed starting value.

Fix: Use `@starting-style`, or render it first and change the property on a later frame.

**2. Animating to `height: auto` jumps**

Cause: Browsers generally cannot interpolate to the keyword `auto`.

Fix: Transition `grid-template-rows` from `0fr` to `1fr` on a wrapper with a child that has `min-height: 0` and `overflow: hidden`.

**3. A list animation stutters on phones**

Cause: `top` or `margin` is animated, forcing layout on every frame.

Fix: Animate `transform` instead and confirm in the Performance panel that layout no longer appears.

== practice
Make a side drawer that slides with `transform` and a backdrop that fades with `opacity`. Under `prefers-reduced-motion: reduce`, show both without movement. Record a performance profile while opening it. It passes when no layout work occurs during the animation and the reduced setting is honoured.

== real
Products define durations and easing curves as tokens, mostly short (roughly 100 to 300 milliseconds for interface feedback). Every component includes a reduced-motion rule. Scripted sequences use the Web Animations API so they can be cancelled and awaited, and closing animations are completed before an element is removed.

== quiz
? Which pair is usually cheapest to animate?
+ `transform` and `opacity`
- `width` and `height`
- `top` and `left`
- `margin` and `padding`
= They can be composited without layout.

? After `translateX(100px)`, what happens to the next sibling?
+ Nothing, layout is unchanged
- It moves right by 100px
- It moves down
- It is hidden behind the parent
= Transforms are applied after layout.

? What does `animation-fill-mode: forwards` do?
+ Keeps the final keyframe's values after the end
- Plays the animation faster
- Restarts it forever
- Applies the first keyframe during the delay
= Applying the first keyframe during delay is `backwards`.

? Why did a new element not transition?
+ It had no earlier computed style to start from
- Transitions only work on images
- The duration was in seconds
- `ease` cannot be used on insert
= A transition needs a change from one computed value to another.

? A user enables reduced motion. What should happen?
+ Non-essential movement is removed or replaced with a subtle change
- All animation is made faster and larger
- The page is hidden
- Nothing, the setting is only for operating system windows
= The media query exposes the preference for sites to honour.

@@ 8 CSS variables and theming
== why
A colour typed as `#2463eb` in forty places is forty things to edit and forty chances to miss one. Sass variables solve the editing, but they disappear at build time: the browser never knows about them, so nothing can change while the page is running.

CSS custom properties, often called CSS variables, live in the browser. They participate in the cascade, inherit down the tree and can be changed by a class, a media query or script. That makes them the natural mechanism for themes: components refer to names, and a theme is just a different set of values on some ancestor.

== inside
A custom property is any name starting with two dashes. You declare it like a normal property and read it with `var(--name, fallback)`. The names are case sensitive. They inherit by default.

The value is stored almost as raw text. `var()` is substituted at computed-value time on the element that uses it. If the result is not valid for that property, the declaration is "invalid at computed-value time": the property behaves as if unset, taking the inherited or initial value. It does not fall back to an earlier declaration in your stylesheet, because that one was already discarded by the cascade.

| Feature | Sass variable | CSS custom property |
|---|---|---|
| Exists in the browser | no | yes |
| Can change per element | no | yes, by cascade and inheritance |
| Usable in media query conditions | yes | no |
| Changeable from script | no | yes, with `style.setProperty` |

A variable that refers to another is resolved where it is declared. If `:root` says `--border: 1px solid var(--accent)`, descendants inherit the already substituted result, and overriding `--accent` lower down does not change `--border`.

`@property` registers a variable with a type, an initial value and an inheritance flag, which allows type checking and animation.

> **Tip:** `color-scheme: light dark` tells the browser to draw form controls and scrollbars to match your theme.

== diagram
type: flow
title: How a themed value reaches a component
- Declare: a theme selector sets custom properties on an ancestor
- Inherit: every descendant receives the values
- Substitute: var() is replaced on the element that uses it
- Validate: the result is checked against the property's syntax
- Paint: the computed value is applied, or the property behaves as unset

== examples
### Scoping a theme to a subtree
```html
<!DOCTYPE html>
<style>
:root { --bg: rgb(255, 255, 255); --fg: rgb(20, 20, 20); }
[data-theme="dark"] { --bg: rgb(20, 20, 20); --fg: rgb(240, 240, 240); }
.card { background: var(--bg); color: var(--fg); padding: var(--pad, 8px); }
</style>
<div class="card" id="a">light</div>
<section data-theme="dark"><div class="card" id="b">dark</div></section>
<script>
for (const id of ["a", "b"]) {
  const s = getComputedStyle(document.getElementById(id));
  console.log(id, s.backgroundColor, s.color, s.paddingTop);
}
document.getElementById("a").style.setProperty("--fg", "rgb(0, 0, 200)");
console.log(getComputedStyle(document.getElementById("a")).color);
</script>
```

`--pad` is never defined, so the fallback applies.

```output
a rgb(255, 255, 255) rgb(20, 20, 20) 8px
b rgb(20, 20, 20) rgb(240, 240, 240) 8px
rgb(0, 0, 200)
```

### Invalid at computed-value time
```html
<!DOCTYPE html>
<style>
body { color: rgb(10, 10, 10); }
p { color: rgb(255, 0, 0); }
p { --c: 20px; color: var(--c); }
</style>
<p>text</p>
<script>
console.log(getComputedStyle(document.querySelector("p")).color);
</script>
```

The red rule is not restored. The paragraph inherits from `body`.

```output
rgb(10, 10, 10)
```

### Where a reference is resolved
```html
<!DOCTYPE html>
<style>
:root { --accent: blue; --early: 2px solid var(--accent); }
.red { --accent: red; }
#a { border: var(--early); }
#b { --late: 2px solid var(--accent); border: var(--late); }
</style>
<div class="red"><div id="a">a</div><div id="b">b</div></div>
<script>
for (const id of ["a", "b"]) console.log(id, getComputedStyle(document.getElementById(id)).borderTopColor);
</script>
```

```output
a rgb(0, 0, 255)
b rgb(255, 0, 0)
```

== fail
**1. A property silently has no effect although the variable is defined**

Cause: The substituted value is invalid, such as a number without a unit, or the variable is declared on a selector that is not an ancestor.

Fix: Inspect the computed panel for the variable's value on that element. Include units, or multiply with `calc(var(--n) * 1px)`.

**2. Overriding a base variable in a theme does not change derived ones**

Cause: The derived variables were resolved at `:root`.

Fix: Declare derived variables in the same selector as the theme, for example on `:root, [data-theme]`.

**3. The page flashes light before turning dark**

Cause: The theme is applied by script after first paint.

Fix: Use `prefers-color-scheme` in CSS for the default, and set a saved override with a small inline script in `head` before content.

== practice
Theme a small page with light and dark values, following the system setting and offering a toggle that stores the choice. It is correct when form controls match the theme, a reload keeps your choice without a flash, and no component contains a literal colour.

== real
Design systems publish semantic variables such as `--color-text-muted` and switch whole themes with one attribute on the root element. Components expose a few of their own variables as a styling interface, which also works through shadow DOM boundaries because custom properties inherit.

== quiz
? How do custom properties differ from Sass variables?
+ They exist at run time and follow the cascade and inheritance
- They are compiled away before delivery
- They can be used in media query conditions
- They cannot be changed by script
= That run-time behaviour is what makes live theming possible.

? `color: var(--x)` where `--x` is `10px`. What colour results?
+ The inherited colour
- The previous colour declaration in the stylesheet
- Black in every case
- Transparent
= The declaration is invalid at computed-value time and acts as unset.

? When is the fallback in `var(--x, red)` used?
+ When `--x` is not defined (or is the guaranteed-invalid value) for that element
- Whenever `--x` holds any invalid colour
- Only in old browsers
- When a media query does not match
= A defined but wrong value does not trigger the fallback.

? Where is `--b: var(--a)` declared on `:root` resolved?
+ On the root element
- On each element that reads `--b`
- At build time
- On `body`
= Descendants inherit the substituted value.

? What does `@property` add?
+ A type and initial value, allowing validation and interpolation
- A way to make variables global across sites
- Faster selector matching
- Compile-time constants
= Typed properties can be animated.

@@ 9 Performance and critical CSS
== why
The browser will not paint a page until it has the CSS that applies to it, because showing unstyled content and then restyling would be worse. A stylesheet in `head` is therefore render blocking: every byte and every extra request delays the first thing the user sees.

Critical CSS is the technique of putting the rules needed for the first screen directly in the HTML and loading the rest without blocking. It helps when the full stylesheet is large or the network is slow.

CSS also has a run-time cost. Style recalculation and layout happen again whenever script changes the page, and careless code can make them happen hundreds of times in one click.

== inside
The browser parses HTML into the DOM and CSS into the CSSOM, combines them into the render tree, lays it out and paints. A `link rel="stylesheet"` blocks painting until it is loaded. One whose `media` does not match is still downloaded, at low priority, without blocking. Chained `@import` rules are discovered only after the importing file arrives, which adds round trips.

Selector matching runs from right to left: for `.menu li a`, the engine takes each `a` and walks up looking for the rest. Modern engines make this fast, so total rule count and invalidation matter more than shaving single selectors.

| Cost | Typical cause | Remedy |
|---|---|---|
| Blocking time | large or chained stylesheets | split, minify, compress, inline critical rules |
| Unused bytes | whole framework shipped | remove unused rules at build |
| Forced layout | reading sizes right after writing styles | read first, then write |
| Long rendering of off-screen content | very long pages | `content-visibility: auto` |
| Layout shifts | late fonts or images without size | reserve space |

Layout is lazy. After a style change the browser waits, but reading `offsetWidth` or `getBoundingClientRect()` forces it to lay out immediately so that the answer is current.

> **Note:** Inlined CSS cannot be cached separately and is sent with every page, so keep the critical part small.

== diagram
type: flow
title: From bytes to first paint
- HTML: parsing builds the DOM and discovers stylesheets
- CSSOM: blocking stylesheets are downloaded and parsed
- Render tree: visible nodes are matched with computed styles
- Layout: geometry is calculated
- Paint: the first pixels appear and deferred CSS can follow

== examples
### Which rules does the first screen need?
This is the core idea behind critical CSS tools: match rules against elements inside the first viewport.

```html
<!DOCTYPE html>
<style id="all">
body { margin: 0; }
.hero { height: 300px; }
.spacer { height: 900px; }
.footer { color: gray; }
.unused { display: none; }
</style>
<div class="hero"></div><div class="spacer"></div><div class="footer">end</div>
<script>
for (const rule of document.getElementById("all").sheet.cssRules) {
  const found = [...document.querySelectorAll(rule.selectorText)];
  const above = found.some(el => el.getBoundingClientRect().top < innerHeight);
  const verdict = !found.length ? "unused" : above ? "critical" : "defer";
  console.log(rule.selectorText, verdict);
}
</script>
```

The footer starts at 1200 pixels, below the 700 pixel window.

```output
body critical
.hero critical
.spacer critical
.footer defer
.unused unused
```

### Off-screen rendering can be skipped
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
section { content-visibility: auto; contain-intrinsic-size: auto 500px; }
.tall { height: 100px; }
#gap { height: 5000px; }
</style>
<div id="gap"></div>
<section id="s"><div class="tall"></div></section>
<script>
const s = document.getElementById("s");
const nextFrame = () => new Promise(done => requestAnimationFrame(done));
addEventListener("load", async () => {
  await nextFrame();
  await nextFrame();
  console.log(s.getBoundingClientRect().height);
  s.style.contentVisibility = "visible";
  console.log(s.getBoundingClientRect().height);
});
</script>
```

While skipped, the section uses the placeholder height; once rendered, its real height.

```output
500
100
```

Loading the non-critical file without blocking is commonly written like this:

```text
<link rel="preload" href="/rest.css" as="style" onload="this.rel='stylesheet'">
<noscript><link rel="stylesheet" href="/rest.css"></noscript>
```

A strict Content Security Policy refuses the inline `onload`, so attach that handler from an approved script instead.

== fail
**1. Lighthouse reports `Eliminate render-blocking resources`**

Cause: Stylesheets and fonts in `head` delay first paint (newer versions word the insight differently).

Fix: Remove unused CSS, split by route or media, and inline only what the first screen needs.

**2. The page flashes unstyled, then jumps**

Cause: The critical set misses rules for elements visible at some screen size.

Fix: Generate critical CSS at several viewport sizes and regenerate it on each build.

**3. The console shows `[Violation] Forced reflow while executing JavaScript took` some milliseconds**

Cause: A loop alternates style writes with layout reads.

Fix: Collect all measurements first, then apply all changes, or use `ResizeObserver`.

== practice
Open the Coverage panel on a real page and record the share of unused CSS at load. Extract the first-screen rules into an inline block and defer the rest. Compare first contentful paint with network throttling over several runs. It is successful when the median improves and there is no visible shift.

== real
Build tools split CSS by route, minify it and strip unused utility classes; servers compress it with Brotli or gzip and cache hashed file names for a year. Teams set a byte budget enforced in CI and watch field data for paint and layout shift, since lab results on fast machines hide problems.

== quiz
? Why does a stylesheet block rendering?
+ To avoid painting content that would immediately be restyled
- Because CSS must run before HTML can be downloaded
- Because selectors modify the server response
- To give fonts time to install permanently
= Painting waits for the CSSOM.

? What does a `print` media stylesheet do on screen?
+ Downloads without blocking the first paint
- Blocks like any other
- Is never requested
- Applies to the screen at low priority
= Non-matching media are fetched at low priority.

? What forces synchronous layout?
+ Reading `offsetHeight` after changing a style
- Setting a custom property and nothing else
- Declaring a media query
- Adding a comment to a stylesheet
= The browser must compute layout to answer.

? What is a drawback of inlining all CSS?
+ It is resent with every page and cannot be cached on its own
- It makes selectors less specific
- It stops media queries working
- It blocks images
= Inline only a small critical part.

? In which direction are descendant selectors matched?
+ From the rightmost part toward ancestors
- From the leftmost part down the whole tree
- Alphabetically by class
- In order of specificity only
= The engine starts at the candidate element.

@@ 10 Enterprise design tokens
== why
A large company ships the same brand to a web app, a marketing site, iOS and Android, often with several themes or sub-brands. If each codebase keeps its own colours and spacing, they drift, and a rebrand becomes months of search and replace.

Design tokens are those decisions stored as data: a name, a value and a type, in a neutral file. Build tools turn the file into CSS custom properties, Swift constants, Android resources and design tool styles. There is one source of truth, and every platform is generated from it.

The hard part is not the file format. It is naming, deciding what may vary by theme, and changing tokens without breaking the teams that use them.

== inside
Tokens are usually arranged in tiers. Primitive tokens name raw values (`blue.600`). Semantic tokens name a purpose and refer to a primitive (`color.action.background`). Component tokens, used sparingly, name one part of one component. A theme replaces the semantic layer and leaves the others alone.

| Tier | Example name | Changes when |
|---|---|---|
| primitive | `blue.600` | the palette is redrawn |
| semantic | `color.text.link` | a theme or brand differs |
| component | `button.primary.radius` | one component needs an exception |

The Design Tokens Community Group has a draft format that writes each token as an object with `$value` and `$type`, and references another token as `{group.name}`. A build step (Style Dictionary is a common tool) resolves references, converts units per platform and writes the outputs.

Renaming or removing a token is a breaking change, like changing a public API. Version the package, keep the old name as an alias for a period and report who still uses it.

> **Rule:** Product code consumes semantic tokens. A component that reads `blue.600` directly will stay blue in every theme.

== diagram
type: flow
title: From token source to every platform
- Source: versioned token files hold names, types and values
- Validate: a check rejects missing references and failing contrast
- Resolve: aliases are followed to concrete values per theme
- Transform: units and names are converted for each platform
- Publish: CSS, mobile resources and documentation are released together

== examples
### Resolving references and emitting CSS
```js
const tokens = {
  "blue.600": "#2463eb",
  "space.2": "8px",
  "color.action": "{blue.600}",
  "button.background": "{color.action}",
  "button.gap": "{space.2}",
};

function resolve(name, seen = []) {
  if (!(name in tokens)) throw new Error("unknown token " + name);
  if (seen.includes(name)) throw new Error("cycle " + [...seen, name].join(" -> "));
  const ref = tokens[name].match(/^\{(.+)\}$/);
  return ref ? resolve(ref[1], [...seen, name]) : tokens[name];
}

for (const name of Object.keys(tokens)) {
  console.log(`--${name.replaceAll(".", "-")}: ${resolve(name)};`);
}
```

```output
--blue-600: #2463eb;
--space-2: 8px;
--color-action: #2463eb;
--button-background: #2463eb;
--button-gap: 8px;
```

### Validating themes before release
Every theme must define the same semantic names.

```js
const themes = {
  light: { "color.text": "#111111", "color.surface": "#ffffff", "color.link": "#1d4ed8" },
  dark: { "color.text": "#eeeeee", "color.surface": "#111111" },
};

const all = new Set(Object.values(themes).flatMap(t => Object.keys(t)));
for (const [theme, values] of Object.entries(themes)) {
  const missing = [...all].filter(name => !(name in values));
  console.log(theme, missing.length ? "missing " + missing.join(", ") : "complete");
}
```

```output
light complete
dark missing color.link
```

### Generated variables in the browser
Keeping references as `var()` preserves the tiers, so a theme only overrides the semantic layer.

```html
<!DOCTYPE html>
<style>
:root { --blue-300: rgb(147, 197, 253); --blue-700: rgb(29, 78, 216); }
:root, [data-theme] { --button-bg: var(--color-action); }
:root { --color-action: var(--blue-700); }
[data-theme="dark"] { --color-action: var(--blue-300); }
button { background: var(--button-bg); }
</style>
<button id="a">Light</button>
<div data-theme="dark"><button id="b">Dark</button></div>
<script>
for (const id of ["a", "b"]) console.log(id, getComputedStyle(document.getElementById(id)).backgroundColor);
</script>
```

The component token is re-declared wherever a theme starts, so it resolves against that theme.

```output
a rgb(29, 78, 216)
b rgb(147, 197, 253)
```

== fail
**1. A dark theme leaves some components with light colours**

Cause: Those components use primitive tokens or literals.

Fix: Replace them with semantic tokens and add a lint rule that forbids primitives and raw colour values in component styles.

**2. The build fails with a reference that cannot be resolved, or silently emits `{color.acton}`**

Cause: A misspelled or removed token name.

Fix: Treat unresolved references as errors in validation and review token diffs.

**3. Upgrading the token package breaks a product page**

Cause: A token was renamed in a minor release.

Fix: Release renames as major versions, keep deprecated aliases with a removal date and publish a mapping for automated updates.

== practice
Write a token file with primitives and semantic names for two themes, plus a script that resolves it to CSS. Make it fail on unknown references, cycles and theme names that do not match. It works when breaking any one of these on purpose produces a clear error naming the token.

== real
Design and engineering own the token repository together, changes go through review with visual diffs, and releases are versioned packages consumed by all platforms. Usage reports find literals that should be tokens. The set is kept deliberately small, because hundreds of near-identical tokens recreate the inconsistency they were meant to remove.

== quiz
? Which token should a link's colour come from?
+ A semantic token such as `color.text.link`
- A primitive such as `blue.600`
- A hex literal
- A token named after the page
= Semantic names can be re-pointed per theme.

? What does a theme normally override?
+ The mapping of semantic tokens to primitives
- Every component's CSS
- The token build tool
- The HTML structure
= Components stay unchanged.

? Why store tokens in a neutral format?
+ So outputs for several platforms can be generated from one source
- Because browsers read the JSON file directly as CSS
- To make them impossible to change
- To avoid version control
= A build step transforms them.

? What is renaming a published token?
+ A breaking change for its consumers
- A safe refactor
- A documentation-only change
- Something CSS handles by fallback automatically
= Consumers refer to it by name.

? Why include cycle detection in the resolver?
+ Aliases that refer to each other have no value and would recurse forever
- CSS forbids two tokens with equal values
- Cycles make files too large to compress
- Themes cannot contain aliases
= A clear error beats a stack overflow.
