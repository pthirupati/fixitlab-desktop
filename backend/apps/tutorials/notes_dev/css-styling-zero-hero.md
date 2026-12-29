@@ 1 Selectors and the cascade
== why
Selectors say which elements a rule applies to; the cascade decides which declaration wins when several apply. It compares origin and importance, then cascade layers, then specificity, then order of appearance. Most "my CSS is ignored" problems are one of these four, and DevTools shows the losing declaration struck through. Learning the order of those comparisons lets you fix a conflict deliberately instead of adding stronger selectors until something happens to work.

```mermaid
flowchart LR
  a["origin and !important"] --> b["layers"] --> c["specificity"] --> d["source order"]
```
== concepts
- **Specificity** — a three-part count of IDs, then classes, attributes and pseudo-classes, then elements. Compare left to right.
- **:where() and :is()** — `:where()` adds zero specificity; `:is()` takes that of its most specific argument.
- **@layer** — named layers whose order is set up front. For normal declarations a later layer beats an earlier one, whatever the specificity.
- **Inheritance** — text properties such as `color` pass to children; box properties such as `margin` do not.
- **!important** — lifts a declaration above normal ones and reverses layer order among important ones.
== example
Two rules target the same link.

```css
#nav a { color: gray; }          /* specificity 1-0-1 */
.menu a.active { color: blue; }  /* specificity 0-2-1 */
```

```
> getComputedStyle(document.querySelector('#nav .menu a.active')).color
'rgb(128, 128, 128)'
```

Gray wins although the blue rule comes later, because one ID outranks any number of classes.
== fail
**1. A new class rule has no effect.**

A more specific selector already sets the property. Inspect the element, find the winning rule, and lower that rule's specificity instead of stacking IDs or `!important` on the new one.

**2. A third-party stylesheet keeps overriding yours.**

Its selectors are heavier. Import it into an earlier layer, for example `@import url(vendor.css) layer(vendor);` and put your rules in a later or unlayered position.

**3. One typo disables a whole rule.**

An invalid selector in a comma-separated list invalidates the entire list. Split experimental selectors into their own rule, or wrap them in `:is()`, which forgives invalid entries.
== real
Large codebases keep specificity flat with single classes and declare layer order once, such as `@layer reset, base, components, utilities`. Code review flags ID selectors and unexplained `!important`.
== quiz
? Which selector is more specific?
+ `#a p`
- `.x .y .z p`
- `div ul li p`
= The ID column is compared first.
? What specificity does `:where(#main) a` have?
+ 0-0-1
- 1-0-1
- 0-1-1
= `:where()` contributes nothing; only `a` counts.
? Unlayered and layered normal declarations conflict. Which wins?
+ The unlayered one
- The layered one
- The one with the longer selector
= Unlayered styles rank above all layers for normal declarations.

@@ 2 Box model and layout flow
== why
Every element is a box: content, padding, border and margin. By default `width` sizes only the content, so padding and border make the box larger than declared. In normal flow, block boxes stack downwards and inline boxes run along lines, and layout systems such as flex and grid change that behaviour for their children. Knowing how each box is measured turns mysterious overflow and spacing problems into simple arithmetic that you can check in the inspector.
== concepts
- **box-sizing** — `border-box` makes `width` include padding and border.
- **Margin collapsing** — touching vertical margins of blocks merge into one, using the larger when both are positive.
- **Block and inline** — `width`, `height` and vertical margins have no effect on a non-replaced inline element.
- **Containing block** — the rectangle that percentages and absolute positions are measured against.
- **Block formatting context** — a self-contained layout region, created for example by `display: flow-root`, that holds floats and child margins.
== example
The same declaration under both sizing models.

```css
.a { width: 200px; padding: 20px; border: 5px solid; }
.b { width: 200px; padding: 20px; border: 5px solid; box-sizing: border-box; }
```

```
> document.querySelector('.a').offsetWidth
250
> document.querySelector('.b').offsetWidth
200
```

Box `.a` adds 40px of padding and 10px of border to its width; `.b` shrinks its content to 150px instead.
== fail
**1. A `width: 100%` panel spills out of its parent.**

Padding and border are added on top of the full width. Set `box-sizing: border-box`, or simply leave `width` as `auto` on a block element.

**2. A child's top margin moves the parent down.**

The margins collapsed through the parent, which has no padding or border to separate them. Give the parent `display: flow-root` or use padding for the inner space.

**3. An absolutely positioned badge sits in the page corner.**

No ancestor is positioned, so it is placed against the initial containing block. Add `position: relative` to the card that should anchor it.
== real
Most projects set `border-box` globally in the reset. When a layout is off by a few pixels, developers read the box diagram in the Computed panel rather than guessing.
== quiz
? Width 300px, padding 10px, border 1px, content-box. Rendered width?
+ 322px
- 300px
- 311px
= Padding and border are added on both sides.
? Adjacent block margins of 30px and 20px give what gap?
+ 30px
- 50px
- 10px
= Vertical margins collapse to the larger.
? Why is `height` ignored on a `span`?
+ It is a non-replaced inline box
- Spans cannot be styled
- Height requires a border
= Use `inline-block` or `block` to size it.

@@ 3 Flexbox for components
== why
Flexbox lays out items along one axis and shares spare space among them, which suits toolbars, cards and form rows. The container sets direction and alignment; each item says how it may grow or shrink. Alignment that once needed floats or positioning becomes two declarations. It adapts to content of unknown length, which matters for user names, translated labels and other text you cannot measure in advance.
== concepts
- **Main and cross axis** — `flex-direction` sets the main axis; `justify-content` works along it and `align-items` across it.
- **flex shorthand** — grow, shrink and basis. `flex: 1` means `1 1 0%`, while the initial value is `0 1 auto`.
- **Automatic minimum size** — items default to `min-width: auto`, so they will not shrink below their content.
- **gap** — space between items without margin hacks.
- **Auto margins** — `margin-left: auto` absorbs free space and pushes an item to the far end.
== example
A header with a title that truncates and a button that stays put.

```css
.bar   { display: flex; gap: 12px; align-items: center; width: 400px; }
.title { flex: 1; min-width: 0; overflow: hidden;
         white-space: nowrap; text-overflow: ellipsis; }
.bar button { flex: none; width: 88px; }
```

```
> document.querySelector('.title').offsetWidth
300
```

The title receives 400 minus the 88px button and the 12px gap, and long text ends in an ellipsis.
== fail
**1. Long text pushes the button off the card.**

The text item cannot shrink below its content width. Set `min-width: 0` on that item so overflow handling can apply.

**2. `justify-content: center` does not centre vertically.**

In a row, that property acts horizontally. Use `align-items: center` and make sure the container actually has spare height.

**3. Equal columns come out unequal.**

The items use `flex-basis: auto`, so content length decides the starting size. Use `flex: 1` so every item starts from zero.
== real
Component libraries use flexbox inside buttons, navigation bars and dialogs. Testing with translated or very long strings is how teams find the missing `min-width: 0`.
== quiz
? In `flex-direction: column`, which property centres items horizontally?
+ align-items
- justify-content
- flex-wrap
= The cross axis is horizontal in a column.
? What is the default `flex-shrink`?
+ 1
- 0
- auto
= Items may shrink unless told otherwise.
? What lets a flex item with long text shrink?
+ min-width: 0
- display: inline
- flex-wrap: nowrap
= It overrides the automatic content-based minimum.

@@ 4 CSS Grid for pages
== why
Grid places items in rows and columns at once, so a whole page skeleton can be declared in the container. Named areas make the intent readable, and tracks can share leftover space with the `fr` unit. Use it when alignment matters in two directions; flexbox remains simpler for a single line. Source order can stay logical for reading while the grid decides where each region appears on screen at each width.
== concepts
- **fr unit** — a share of the free space after fixed tracks and gaps.
- **grid-template-areas** — an ASCII picture of the layout; items join by `grid-area` name.
- **repeat and minmax** — `repeat(auto-fit, minmax(14rem, 1fr))` makes as many columns as fit.
- **Implicit tracks** — extra rows or columns created for items outside the explicit grid, sized by `grid-auto-rows`.
- **subgrid** — a nested grid that reuses its parent's tracks so inner content lines up.
== example
A sidebar layout 1000px wide.

```css
.page {
  display: grid; width: 1000px; gap: 20px;
  grid-template-columns: 240px 1fr;
  grid-template-areas: "head head" "side main";
}
header { grid-area: head; }  aside { grid-area: side; }  main { grid-area: main; }
```

```
> getComputedStyle(document.querySelector('.page')).gridTemplateColumns
'240px 740px'
```

The `fr` column got 1000 minus the 240px sidebar and one 20px gap.
== fail
**1. A wide `pre` or table stretches the `1fr` column past the screen.**

A `1fr` track has an automatic minimum based on content. Write `minmax(0, 1fr)` and let the inner element scroll.

**2. The whole `grid-template-areas` declaration is ignored.**

The strings have different cell counts or an area is not a rectangle, which makes the value invalid. Redraw it so every row has the same number of names and each name forms one block.

**3. An item appears in an unexpected extra column.**

It was placed at a line that does not exist, or its area name is misspelled, so implicit tracks were created. Turn on the grid overlay in DevTools and correct the line numbers or name.
== real
Application shells with header, navigation and content are commonly one grid that collapses to a single column on small screens. Card galleries use `auto-fit` to avoid writing a breakpoint per column count.
== quiz
? Container 500px, columns `100px 1fr 1fr`, no gap. Width of each `fr` column?
+ 200px
- 250px
- 166px
= The 400px left over is split in two.
? What stops a `1fr` column growing with long content?
+ minmax(0, 1fr)
- justify-items: stretch
- grid-auto-flow: dense
= It sets the track minimum to zero.
? What does `subgrid` provide?
+ Child content aligned to the parent's tracks
- A second scroll bar
- Automatic media queries
= The nested grid inherits track sizing.

@@ 5 Responsive design and media queries
== why
One stylesheet has to work from a phone to a wide monitor. Fluid sizes do most of the work; queries change the layout where the content stops fitting. Media queries look at the viewport and user preferences, while container queries look at the space a component actually has. The goal is not a separate design per device but one layout that stays usable at any width, zoom level or orientation.
== concepts
- **Mobile-first** — base rules serve the narrow case and `min-width` queries add to them.
- **Viewport meta** — without it phones render a wide virtual page and your narrow queries do not match.
- **Container queries** — `container-type: inline-size` on a parent lets `@container` rules respond to its width.
- **Preference queries** — `prefers-color-scheme` and `prefers-reduced-motion` follow operating system settings.
- **Relative units** — `rem` follows the root font size, and `dvh` follows the visible viewport height on mobile.
== example
A card that changes by its own width, not the window's.

```css
.slot { container-type: inline-size; }
.card { display: grid; gap: 1rem; }
@container (min-width: 30rem) {
  .card { grid-template-columns: 10rem 1fr; }
}
```

```
slot 320px wide  ->  .card columns: one (stacked)
slot 640px wide  ->  .card columns: 160px 464px
```

With a 16px root font, 30rem is 480px and the gap leaves 464px for text; the same card works in a sidebar and in the main area.
== fail
**1. Breakpoints work on the desktop but not on a real phone.**

The viewport meta tag is missing. Add `<meta name="viewport" content="width=device-width, initial-scale=1">`.

**2. An `@container` rule never applies.**

No ancestor declares a `container-type`, or you put it on the element you are trying to style. Set it on a wrapper, since a container cannot query itself.

**3. The page scrolls sideways at 320px.**

Something has a fixed width or an unbreakable string. Find it in DevTools device mode, use `max-width: 100%` for media, and allow long words to wrap with `overflow-wrap: anywhere`.
== real
Teams pick breakpoints from where their designs break, not from device model lists. Release checks include 320px width and 200% zoom, which also serve accessibility requirements.
== quiz
? What does a container query measure?
+ The size of a declared ancestor container
- The device's screen diagonal
- The size of the element being styled
= That makes components reusable in any column.
? Which query respects users who dislike motion?
+ prefers-reduced-motion
- prefers-contrast
- orientation
= It mirrors the operating system setting.
? In mobile-first CSS, what do media queries usually use?
+ min-width
- max-device-width
- only print
= Larger screens add on top of the base styles.

@@ 6 Typography and color systems
== why
Readable text depends on size, line height, line length and contrast. A system fixes a small scale of sizes and colour roles so every screen matches. Sizing in `rem` respects the reader's chosen font size, and measured contrast keeps text legible for people with low vision. These choices also affect layout stability, because a late web font with different proportions can move every line on the page.
== concepts
- **Type scale** — a few sizes in a fixed ratio, used by name.
- **Unitless line-height** — `line-height: 1.5` is inherited as a multiplier, so it adapts to each element's font size.
- **clamp()** — `clamp(min, preferred, max)` gives fluid sizes with hard limits.
- **Contrast ratio** — WCAG AA asks for 4.5:1 for normal text and 3:1 for large text.
- **oklch()** — a colour notation with lightness, chroma and hue, in which equal lightness steps look more even than in HSL.
== example
Fluid heading, comfortable body text and a web font that does not hide text.

```css
@font-face { font-family: "Body"; src: url(body.woff2) format("woff2"); font-display: swap; }
body { font-family: "Body", system-ui, sans-serif; line-height: 1.5; color: #777; background: #fff; }
h1   { font-size: clamp(1.75rem, 1rem + 3vw, 3rem); }
p    { max-width: 65ch; }
```

```
DevTools colour picker on <p>: Contrast ratio 4.47
AA (4.5) not met
```

`#777` on white looks acceptable yet narrowly fails; `#767676` or darker passes.
== fail
**1. Text is invisible for seconds on slow networks.**

The browser is waiting for the web font. Add `font-display: swap`, preload only the most important font file and name a fallback family.

**2. Lines overlap inside large headings.**

`line-height: 1.5em` on `body` computed to a fixed length that children inherited. Use the unitless `1.5`.

**3. Enlarging the browser font setting changes nothing.**

Sizes are in `px`. Express font sizes in `rem`, and include a `rem` term in any fluid `clamp()` value so zoom still works.
== real
Designers and developers share named text styles and colour roles rather than raw values. Contrast is checked for both themes and for states such as hover and disabled-looking controls that are still active.
== quiz
? Minimum AA contrast for normal-size text?
+ 4.5:1
- 3:1
- 2:1
= 3:1 applies to large text.
? Why use a unitless `line-height`?
+ Children scale it by their own font size
- It disables wrapping
- It is faster to download
= Lengths are inherited as computed values.
? What does `font-display: swap` do?
+ Shows fallback text until the web font arrives
- Replaces the font on every reload
- Blocks rendering until loaded
= Content stays readable while loading.

@@ 7 Animations and transitions
== why
A transition eases a property from one value to another when it changes; an animation plays a `@keyframes` sequence on its own. Motion can show cause and effect, but animating layout properties forces the browser to recalculate geometry each frame. `transform` and `opacity` can usually be handled by the compositor alone. Keep durations short for interface feedback, since an effect that delays the next action quickly becomes an annoyance for daily users.

```mermaid
flowchart LR
  s["style"] --> l["layout"] --> p["paint"] --> c["composite"]
```
== concepts
- **transition** — property, duration, timing function and delay; it needs a change of value to run.
- **@keyframes** — named steps played by `animation`, with iteration count and fill mode.
- **Compositor-friendly properties** — `transform` and `opacity` avoid layout and usually paint.
- **Interpolatable values** — lengths and colours blend smoothly; `display` switches rather than fades unless opted into discrete transitions.
- **Reduced motion** — a user preference you should honour by removing large movement.
== example
A drawer that slides without reflowing the page.

```css
.drawer      { transform: translateX(-100%); transition: transform 200ms ease-out; }
.drawer.open { transform: translateX(0); }
@media (prefers-reduced-motion: reduce) {
  .drawer { transition: none; }
}
```

```
> document.querySelector('.drawer').classList.add('open')
> document.querySelector('.drawer').getAnimations()[0].transitionProperty
'transform'
```

`getAnimations()` confirms a transition is running; with reduced motion on, the array is empty.
== fail
**1. The animation stutters on a modest phone.**

It animates `left`, `width` or `top`, causing layout on each frame. Move and scale with `transform`, and confirm in the Performance panel that layout work disappears.

**2. Nothing transitions when a panel is shown.**

It goes from `display: none`, so there is no previous value to ease from. Keep it rendered and toggle `visibility` with `opacity`, or use `@starting-style` with discrete transitions where your browsers support them.

**3. The element snaps back when the animation ends.**

Keyframe values apply only while it runs. Set the final state in the element's own rule, or use `animation-fill-mode: forwards`.
== real
Design systems define a few durations and easing curves and apply them to menus, toasts and dialogs. Motion is reviewed on low-end hardware, not only on developer laptops.
== quiz
? Which is usually cheapest to animate?
+ transform
- margin-left
- height
= It can run without layout or paint.
? Why does a transition not run from `display: none`?
+ There is no rendered starting value
- Transitions only work on hover
- The duration becomes zero
= The element had no computed box to change from.
? What keeps the last keyframe after an animation?
+ animation-fill-mode: forwards
- animation-direction: reverse
- transition-delay
= Fill mode controls styles outside the active period.

@@ 8 CSS variables and theming
== why
Custom properties are values declared with `--name` and read with `var()`. Unlike preprocessor variables they live in the browser: they cascade, inherit and can change at runtime. A theme then becomes a handful of redefined properties instead of a second stylesheet. Because components only refer to names, adding a high-contrast or customer-branded variant does not require touching their rules at all.
== concepts
- **Scope** — a property set on `:root` is global; set on a component it applies to that subtree.
- **Fallback** — `var(--gap, 8px)` uses the second value when the property is not set.
- **Invalid at computed time** — if the substituted value does not fit, the property behaves as `unset`; earlier declarations are not restored.
- **color-scheme** — tells the browser which schemes you support so built-in controls match.
- **@property** — registers a type and initial value, which also allows the variable to be animated.
== example
Light and dark themes from two tokens.

```css
:root { color-scheme: light dark; --bg: #fff; --fg: #111; }
:root[data-theme="dark"] { --bg: #111; --fg: #eee; }
body { background: var(--bg); color: var(--fg); }
```

```
> document.documentElement.dataset.theme = 'dark'
> getComputedStyle(document.body).backgroundColor
'rgb(17, 17, 17)'
```

Changing one attribute re-resolves every `var()` below the root; no rules were rewritten.
== fail
**1. A colour silently disappears.**

The variable holds something unusable, such as `--brand: 12` for a colour, and the earlier fallback declaration is not used. Fix the value, or register the property with `@property` so an invalid value falls back to its initial value.

**2. `var()` in a media query does nothing.**

Custom properties belong to elements, and a media query is not evaluated on one. Write the literal breakpoint or generate it at build time.

**3. Users see a flash of the light theme on load.**

The theme attribute is applied by a script that runs after first paint. Set it from a small script in `head`, or render it on the server from a cookie, and follow `prefers-color-scheme` by default.
== real
Products expose brand and semantic colours as variables so white-label customers override a few values. A theme switch stores the choice and keeps "follow the system" as an option.
== quiz
? What does `var(--x, red)` do when `--x` is unset?
+ Uses red
- Makes the rule invalid
- Uses black
= The second argument is the fallback.
? How do custom properties differ from Sass variables?
+ They exist at runtime and cascade
- They are removed at build time
- They only work on root
= Scripts and selectors can change them live.
? Can `var()` define a media query breakpoint?
+ No
- Yes, from root
- Only with fallbacks
= Media queries cannot read element properties.

@@ 9 Performance and critical CSS
== why
Stylesheets in `head` block rendering: nothing is painted until they arrive and are parsed. Sending less CSS, and inlining the small part needed for the first screen, makes content appear sooner. The rest can load without blocking. Measure before and after, because inlining too much makes every HTML response heavier. The effect is largest on slow mobile connections, where an extra round trip for a stylesheet is clearly visible to the person waiting.
== concepts
- **Render-blocking** — a stylesheet whose media matches delays the first paint.
- **Critical CSS** — the rules needed above the fold, inlined in a `style` element.
- **Unused CSS** — bytes downloaded for rules no element on the page matches; the Coverage panel lists them.
- **content-visibility** — `auto` lets the browser skip rendering offscreen sections; pair it with `contain-intrinsic-size`.
- **@import cost** — imports inside CSS are discovered late and load one after another.
== example
Inline the first screen and let the full file arrive without blocking.

```html
<style>header{height:64px}.hero{min-height:50vh}</style>
<link rel="preload" href="/app.css" as="style"
      onload="this.onload=null;this.rel='stylesheet'">
<noscript><link rel="stylesheet" href="/app.css"></noscript>
```

```
> performance.getEntriesByName('first-contentful-paint')[0].startTime
612
```

The number is milliseconds and differs per run; compare medians under the same throttling. A strict CSP would block this inline handler, so load the link from a script there.
== fail
**1. The page flashes unstyled content, then jumps.**

Critical CSS misses rules used on the first screen at some widths. Regenerate it from several viewport sizes and reserve space for late content.

**2. Styles load in a slow waterfall.**

`app.css` imports other files, which import more. Bundle them at build time or link them directly in the HTML.

**3. A purge tool removed classes that are still used.**

The class names are built from string fragments, which the scanner cannot see. Write full class names in source or add them to the safelist.
== real
Build tools split and minify CSS per route, and performance budgets fail a build that grows too much. Field data such as Core Web Vitals shows whether the change helped real users.
== quiz
? Why does a stylesheet delay rendering?
+ The browser avoids painting unstyled content
- CSS downloads before HTML
- Selectors must be compiled on the server
= It waits for the matching stylesheets.
? What is critical CSS?
+ The rules needed for the initial viewport
- All rules using !important
- Error page styles
= Those are worth inlining.
? Which tool shows unused rules?
+ The DevTools Coverage panel
- The Network waterfall alone
- The validator
= Coverage marks bytes that were never applied.

@@ 10 Enterprise design tokens
== why
A design token is a named design decision, such as "the colour of primary action text", stored as data and compiled for each platform. Web, mobile and design tools then share one source. Layering raw palette values under purpose-based names means a rebrand changes mappings rather than hundreds of files. Tokens also give designers and developers a shared vocabulary, so a review can discuss intent instead of comparing hex codes.

```mermaid
flowchart LR
  j["token JSON"] --> t["build tool"] --> c["CSS variables"]
  t --> m["iOS and Android values"]
```
== concepts
- **Primitive token** — a raw value with a neutral name, such as `color.blue.600`.
- **Semantic token** — a role that refers to a primitive, such as `color.action.background`.
- **Component token** — a narrower alias for one component, used sparingly.
- **Token build** — a tool such as Style Dictionary transforms the source into platform files.
- **Versioning** — renaming or removing a token breaks consumers and needs a deprecation period.
== example
A source file and the CSS a build would emit from it.

```json
{
  "color": {
    "blue": { "600": { "$type": "color", "$value": "#1a56db" } },
    "action": { "background": { "$type": "color", "$value": "{color.blue.600}" } }
  }
}
```

```css
:root {
  --color-blue-600: #1a56db;
  --color-action-background: var(--color-blue-600);
}
```

The curly-brace reference became a `var()` link; with Style Dictionary this needs its output-references option, otherwise the hex value is copied.
== fail
**1. Dark mode leaves some elements bright.**

Components use primitives such as `--color-blue-600` directly, which themes do not redefine. Point them at semantic tokens and add a lint rule that rejects primitive names and hex codes in component CSS.

**2. The design file and the code show different values.**

Each is edited by hand. Choose one source, generate the other from it and review token changes as pull requests.

**3. A token upgrade leaves elements unstyled.**

A name was removed and `var()` has nothing to resolve. Publish the old name as an alias for one release, announce it and search consumers before deleting.
== real
A design system team owns the token package and releases it with a changelog. Product teams request a new semantic role instead of hardcoding a one-off value.
== quiz
? Which is a semantic token name?
+ color.text.danger
- color.red.500
- spacing-13px
= It names a purpose, not an appearance.
? Why should components avoid primitive tokens?
+ Themes change meaning through semantic mappings
- Primitives load slowly
- Browsers reject them
= A direct primitive bypasses the theme.
? How should a token be removed?
+ Deprecate with an alias, then delete later
- Delete immediately
- Rename without notice
= Consumers need time to migrate.
