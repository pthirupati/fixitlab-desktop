reading: MDN Web Docs on JavaScript (developer.mozilla.org) and the ECMAScript specification (tc39.es).

@@ 1 Syntax, types, and variables
== why
JavaScript was designed so that a web page could react to a click without a round trip to the server, and it grew into a language that also runs servers, command line tools and desktop apps. Everything you build later rests on two questions that sound trivial and are not: what kind of value is this, and what does this name refer to?

JavaScript is dynamically typed. A variable has no type; the value inside it does. The same name can hold a number now and a string later, and nothing checks that before the program runs. That flexibility makes small scripts quick to write, and it is also why a form field containing `"2"` added to a count of `3` produces `"32"` instead of `5`. The language does not stop you. It converts one side and carries on.

There are seven primitive types (number, string, boolean, undefined, null, bigint and symbol) and one other thing, objects, which include arrays and functions. Primitives are immutable and compared by their content. Objects are mutable and compared by identity. If you hold on to that one split, most "why did my data change" bugs stop being mysterious.

Declarations come in three forms. `const` creates a binding that cannot be reassigned. `let` creates one that can. `var` is the old form, scoped to the whole function instead of the nearest block, and there is no good reason to write it in new code.

== inside
Before running a scope, the engine scans it and creates every binding declared there. This is usually called hoisting. A `var` binding is created and set to `undefined` straight away. A `let` or `const` binding is created but left uninitialised until execution reaches its line, and touching it earlier throws. The stretch between entering the block and reaching the declaration is the temporal dead zone.

A binding is a slot that holds either a primitive or a reference to an object. Assignment copies the slot. Copying a number gives you an independent number. Copying a reference gives you a second arrow pointing at the same object, so a change made through one name is visible through the other. Spread syntax copies only the first level: nested arrays and objects are still shared. `structuredClone` copies the whole graph of plain data, but it cannot copy functions.

Coercion follows fixed rules. With `+`, if either operand is a string after being reduced to a primitive, the result is string concatenation. The other arithmetic operators convert both sides to numbers. Loose equality `==` converts types before comparing; strict equality `===` does not.

| Value | `typeof` result | `Number(value)` | Treated as true in `if` |
|---|---|---|---|
| `""` | string | 0 | no |
| `"0"` | string | 0 | yes |
| `null` | object | 0 | no |
| `undefined` | undefined | NaN | no |
| `[]` | object | 0 | yes |
| `NaN` | number | NaN | no |

All numbers except bigint are 64-bit floating point. Integers are exact only up to `Number.MAX_SAFE_INTEGER`, and many decimal fractions have no exact binary form.

> **Key point:** `const` freezes the arrow, not the thing it points at. A `const` array can still be pushed to; what you cannot do is point the name at a different array.

== diagram
type: flow
title: What happens to a declaration as a block runs
- Scan the block: the engine finds every let, const and function declaration before running a line
- Create bindings: let and const slots exist but hold nothing yet
- Dead zone: reading the name here throws a ReferenceError
- Initialise: execution reaches the declaration and stores a primitive or a reference
- Use: assignment copies the slot, so object references are shared
- Leave the block: the binding goes away unless a closure still needs it

== examples
### Asking a value what it is
`typeof` answers most questions, with two famous exceptions you can see in the output: `null` claims to be an object, and so does an array.

```js
console.log(typeof 42, typeof 'hi', typeof true);
console.log(typeof undefined, typeof null, typeof 10n, typeof Symbol('id'));
console.log(typeof {}, typeof [], typeof (() => 1), Array.isArray([]));
```

```output
number string boolean
undefined object bigint symbol
object object function true
```

### Copies that are not copies
The second experiment uses the same variables three ways: a plain assignment, a shallow spread and a deep clone. Watch which pushes leak back into the original.

```js
let a = 1;
let b = a;
b += 1;
console.log(a, b);

const original = { tags: ['a'] };
const alias = original;
alias.tags.push('b');
const shallow = { ...original };
shallow.tags.push('c');
console.log(original.tags.join(','), original === alias, original === shallow);

const deep = structuredClone(original);
deep.tags.push('d');
console.log(original.tags.length, deep.tags.length);
```

```output
1 2
a,b,c true false
3 4
```

### Turning user input into a number safely
Every form value arrives as text. Converting it needs a decision about the empty string, about fractions and about trailing junk, because the built-in conversions disagree with each other.

```js
function parseQty(input) {
  const text = input.trim();
  if (text === '') return { ok: false, reason: 'empty' };
  const n = Number(text);
  if (!Number.isInteger(n) || n < 1) return { ok: false, reason: 'not a positive integer' };
  return { ok: true, qty: n };
}

for (const raw of ['3', ' 12 ', '', '2.5', '4px']) {
  console.log(JSON.stringify(raw), JSON.stringify(parseQty(raw)));
}
console.log(Number(''), parseInt('4px', 10), 0.1 + 0.2 === 0.3);
```

```output
"3" {"ok":true,"qty":3}
" 12 " {"ok":true,"qty":12}
"" {"ok":false,"reason":"empty"}
"2.5" {"ok":false,"reason":"not a positive integer"}
"4px" {"ok":false,"reason":"not a positive integer"}
0 4 false
```

== fail
**1. ReferenceError: Cannot access 'total' before initialization**

Cause: A `let` or `const` name is read above its declaration in the same block, often after code was moved or a variable inside a block shadows an outer one with the same name.

Fix: Declare before first use. If you meant the outer variable, rename the inner one.

**2. TypeError: Assignment to constant variable.**

Cause: A `const` binding is being reassigned, typically a running total inside a loop.

Fix: Use `let` for values that change. Keep `const` when you only mutate the object the name points to.

**3. Totals come out as strings such as "1020"**

Cause: One operand of `+` is a string read from an input, a query parameter or a CSV file, so the numbers are joined.

Fix: Convert at the edge with `Number()`, reject `NaN`, and do arithmetic only on real numbers.

**4. TypeError: Cannot read properties of undefined (reading 'name')**

Cause: A lookup returned `undefined`, for instance `users[3]` on a three item array, and the next property access failed.

Fix: Check the lookup result, or use optional chaining `user?.name` together with a deliberate fallback via `??`. Do not sprinkle `?.` everywhere; it can hide the real fault.

== practice
Write `normaliseRow(row)` that takes `{ id: "7", price: "19.90", active: "false" }` and returns real types: an integer id, the price in whole cents and a boolean. It must not modify its argument. You have succeeded when `active` comes out as `false` (note that `Boolean("false")` is `true`), the price is exactly `1990`, a blank price is rejected, and the input object prints unchanged afterwards.

== real
Production teams reduce the freedom the language gives them. Linters enforce `prefer-const`, `no-var` and `eqeqeq` so that accidental coercion is caught in review. Money is stored as integer minor units or handled by a decimal library. Data crossing a boundary, from an HTTP request, a database or local storage, is validated once and converted to proper types, so that code further in can trust it. Many codebases add TypeScript on top, which checks types before the program runs, but it disappears at runtime: a number that arrives as text from a network is still text. Large identifiers such as database bigints are sent as strings in JSON, because parsing them as numbers would silently round them. Date handling gets the same care, with an explicit time zone at every boundary.

== quiz
? After `const a = { n: 1 }; const b = a; b.n = 2;` what is `a.n`?
+ 2
- 1, because `const` prevents changes to the object
- 1, because assignment copies the object
- It throws a TypeError on the last statement
= Both names hold a reference to one object. `const` only forbids pointing a name somewhere else.
? Which expression reliably tells you that `x` is an array?
+ Array.isArray(x)
- typeof x === 'array'
- x.length !== undefined
- typeof x === 'object'
= `typeof` never returns "array", and strings and other objects can also have a `length`.
? Why does reading a `let` variable above its declaration throw instead of giving `undefined`?
+ The binding exists from the start of the block but stays uninitialised until the declaration runs
- `let` variables are not created until their line executes, so the name is unknown
- The engine deletes `let` declarations during hoisting
- Strict mode turns every `undefined` read into an error
= The slot is reserved up front, which is also why it can shadow an outer variable before its own line.
? What does `'5' - 2 + '1'` evaluate to?
+ "31"
- 4
- "521"
- NaN
= `-` converts to numbers and gives 3, then `+` with a string concatenates.
? You must copy a nested settings object so edits never affect the original. It holds only plain data. What works?
+ structuredClone(settings)
- { ...settings }
- Object.assign({}, settings)
- const copy = settings
= Spread and `Object.assign` copy one level, so nested objects stay shared.

@@ 2 Functions, scope, and closures
== why
A function packages behaviour so it can be named, reused and passed around. In JavaScript a function is also an ordinary value: you can store it in an array, hand it to another function, or return it from one. Event handlers, array methods, promises and every UI framework rely on that.

Passing functions around raises a question. If a function is created in one place and called in another, which variables can it see? JavaScript answers with lexical scope: the variables visible to a function are decided by where its source code sits, not by who calls it. A function keeps access to the surrounding variables even after the outer function has returned. That bundle of function plus remembered variables is a closure.

Closures give you private state without classes, configuration that is set once and reused, and callbacks that remember which item they belong to. They also cause some of the most confusing bugs a beginner meets, where a callback sees the wrong value or an old one.

== inside
Each time a function runs, the engine creates an environment record holding its parameters and local variables. The record has a link to the environment in which the function was defined. Looking up a name walks outward along those links until it is found, or ends in a `ReferenceError`.

When you create an inner function, it stores a reference to the current environment. It does not copy the values. So a closure sees the latest value of a captured variable, and several functions created in the same call share the same variables. An environment stays in memory as long as some reachable function still refers to it.

Block scope matters in loops. A `for` loop with `let` creates a fresh binding for every iteration, so each closure captures its own. With `var` there is one binding for the whole function, and every closure reads its final value.

`this` works differently from variables. It is not found through the scope chain for ordinary functions; it is set by how the call is written. Arrow functions have no `this` of their own and use the one from the enclosing scope.

| Way of calling | What `this` is |
|---|---|
| `obj.method()` | `obj` |
| `fn()` in strict code, modules and classes | `undefined` |
| `new Fn()` | the new object |
| `fn.call(x)` or `fn.bind(x)()` | `x` |
| arrow function | taken from where it was written |

> **Key point:** A closure captures variables, not snapshots. If you need the value as it was at one moment, copy it into a new `const` at that moment.

== diagram
type: layers
title: The scope chain a callback searches
- Callback environment: the parameters and locals of the function that is running now
- Factory environment: variables of the outer call, kept alive because the callback refers to them
- Module scope: top level declarations and imports of this file
- Global scope: built-ins such as console, Math and setTimeout

== examples
### Private state from a factory
Each call to `makeCounter` creates a new environment, so the two counters never interfere and nothing outside can touch `count`.

```js
function makeCounter() {
  let count = 0;
  return {
    next: () => ++count,
    peek: () => count,
  };
}

const a = makeCounter();
const b = makeCounter();
a.next();
console.log(a.next(), b.next(), a.peek(), a.count);
```

```output
2 1 2 undefined
```

### One binding or many
The two loops differ by a single keyword. The stored functions run after their loop has finished, which is exactly when the difference shows.

```js
const withVar = [];
for (var i = 0; i < 3; i++) withVar.push(() => i);

const withLet = [];
for (let j = 0; j < 3; j++) withLet.push(() => j);

console.log(withVar.map((f) => f()).join(' '));
console.log(withLet.map((f) => f()).join(' '));
```

```output
3 3 3
0 1 2
```

### A reusable once wrapper, and losing this
`once` combines closure state with forwarding of `this` and arguments. The last lines show what goes wrong when a method is detached from its object.

```js
function once(fn) {
  let done = false;
  let result;
  return function (...args) {
    if (!done) {
      done = true;
      result = fn.apply(this, args);
    }
    return result;
  };
}

class Account {
  owner = 'Mina';
  opened = 0;
  open = once(function () {
    this.opened += 1;
    return `${this.owner} opened`;
  });
  describe() {
    return `account of ${this.owner}`;
  }
}

const acct = new Account();
console.log(acct.open(), '|', acct.open(), '|', acct.opened);

const detached = acct.describe;
try {
  detached();
} catch (err) {
  console.log(err.constructor.name, err.message);
}
console.log(detached.call(acct));
```

```output
Mina opened | Mina opened | 1
TypeError Cannot read properties of undefined (reading 'owner')
account of Mina
```

== fail
**1. TypeError: Cannot read properties of undefined (reading 'owner') inside a method**

Cause: The method was passed as a callback, as in `button.addEventListener('click', account.describe)` or `setTimeout(account.describe)`, so it was not called through the object.

Fix: Wrap it in an arrow, `() => account.describe()`, or bind it once with `account.describe.bind(account)`.

**2. Every callback in a loop reports the last index**

Cause: The loop variable is declared with `var`, or declared outside the loop, so all closures share one binding.

Fix: Declare it with `let` in the loop header, or use `forEach`, which gives each call its own parameter.

**3. ReferenceError: result is not defined**

Cause: A variable declared inside a block or function is used outside it. Scope lookup goes outward only, never into children.

Fix: Return the value from the function, or declare the variable in the outer scope and assign it inside.

**4. A timer or handler keeps showing an old value**

Cause: The value was copied into a local before the closure was made, for example `const current = state.count`, so later changes to `state.count` are not seen.

Fix: Read the live source inside the callback, or recreate the callback when the value changes.

== practice
Build `makeRateLimiter(max)` returning a function `allow(userId)` that answers `true` for the first `max` calls per user and `false` afterwards, plus a `reset(userId)` method. Keep the counts in a `Map` that nothing outside can reach. It works when two limiters do not share counts, when one user hitting the limit leaves another unaffected, and when `reset` restores only that user.

== real
Closures are how middleware receives configuration (`requireRole('admin')` returns the actual request handler), how debounce and throttle remember their timer, and how React hooks hold on to values between renders. The cost to watch is memory: a long lived listener that closes over a large array keeps that array alive. Remove listeners and clear intervals when their owner goes away. In code review, look for functions that capture mutable module-level variables on a server, because every request shares them; per-request data belongs in parameters or in `AsyncLocalStorage`, never in a variable at the top of the file. Heap snapshots in browser developer tools list what each retained closure is holding when you need to prove a leak.

== quiz
? What decides which outer variables a function can read?
+ Where the function is written in the source
- Which function calls it
- The object it was called on
- The order in which files were loaded
= Scope is lexical. The call site affects `this` and arguments, not variable lookup.
? `let x = 1; const f = () => x; x = 2; f();` returns what?
+ 2
- 1, because closures copy values when created
- undefined, because x changed after creation
- It throws because x was reassigned
= The arrow holds a reference to the variable, so it reads the current value.
? Why does `setTimeout(user.save, 100)` often break a method that uses `this`?
+ The function is passed alone, so it is later called without `user` in front of it
- Timers run in a separate scope that cannot see `user`
- `setTimeout` copies the object before calling
- Methods cannot be called asynchronously
= `this` comes from the form of the call, and the timer does not call it as `user.save()`.
? Two functions are returned from the same factory call and both use a local `total`. What is true?
+ They share one `total`, so a change by one is visible to the other
- Each gets its own copy of `total`
- Only the first function returned keeps access
- `total` is garbage collected when the factory returns
= Both refer to the single environment of that call.
? Which function has no `this` binding of its own?
+ An arrow function
- A class method
- A function declaration
- A function created with `bind`
= Arrows take `this` from the surrounding code, which makes them useful for callbacks inside methods.

@@ 3 Objects, arrays, and prototypes
== why
Programs are mostly about collections of related data: a user with a name and roles, a list of orders, a lookup from id to product. Objects and arrays are the two structures JavaScript gives you for that, and prototypes are how objects share behaviour without each carrying its own copy.

Prototypes matter even if you only ever write `class`. A class is a convenient way of setting up prototype links, not a separate object system. When `[1, 2].map` works although your array has no `map` property of its own, or when a method is "not a function" on data that came from `JSON.parse`, the prototype chain is the explanation.

Arrays are objects with integer-like keys and a `length` that tracks the highest index. Their methods split into two groups that you have to keep straight: those that change the array in place, and those that return a new one. Code that shares data between parts of a program, especially UI state, depends on knowing which is which.

== inside
Every object has a hidden link to another object, its prototype, or to `null`. Reading `obj.key` first looks at the object's own properties. If the key is missing, the engine follows the link and looks there, and so on until it finds the key or reaches `null`, in which case the result is `undefined`. Writing is different: assigning `obj.key = value` normally creates or updates a property on `obj` itself and leaves the prototype alone.

`new User()` creates an empty object, sets its prototype to `User.prototype` and runs the constructor with `this` bound to it. Methods declared in a class body are placed on `User.prototype`, so a thousand users share one function. Class fields, in contrast, are created on each instance. `extends` links one prototype object to another, which is why inherited methods are found by the same lookup.

Arrays inherit from `Array.prototype`, which in turn inherits from `Object.prototype`.

| Changes the array | Returns a new array instead |
|---|---|
| `push`, `pop`, `splice` | `concat`, `slice`, spread |
| `sort` | `toSorted` |
| `reverse` | `toReversed` |
| `arr[i] = x` | `with(i, x)` |

For lookups by arbitrary keys, `Map` is often better than a plain object. It has no inherited keys to collide with, accepts any value as a key, keeps insertion order and reports its `size`. Plain objects order integer-like keys first, numerically, which surprises people who use ids as keys and expect arrival order.

> **Key point:** `key in obj` searches the whole prototype chain, while `Object.hasOwn(obj, key)` looks only at the object. Use the second when the key comes from a user.

== diagram
type: flow
title: Resolving dog.toString()
- Own properties of dog: has name but no toString
- Prototype of dog: the animal object defines speak but no toString
- Object.prototype: toString is found here and called with dog as this
- End of chain: the next link is null, so a key missing everywhere reads as undefined

== examples
### Delegation without any class
`Object.create` makes the link visible. The method lives on `animal`, yet `this` refers to whichever object the call started from.

```js
const animal = {
  speak() {
    return `${this.name} makes a sound`;
  },
};
const dog = Object.create(animal);
dog.name = 'Rex';

console.log(dog.speak());
console.log(Object.hasOwn(dog, 'name'), Object.hasOwn(dog, 'speak'), 'speak' in dog);
console.log(Object.getPrototypeOf(dog) === animal);
```

```output
Rex makes a sound
true false true
true
```

### Summarising a list of records
A common job: total the spend per customer, then rank. `Map` collects the totals, and the sorting step produces a new array.

```js
const orders = [
  { customer: 'ana', cents: 500 },
  { customer: 'bo', cents: 900 },
  { customer: 'ana', cents: 700 },
];

const totals = new Map();
for (const { customer, cents } of orders) {
  totals.set(customer, (totals.get(customer) ?? 0) + cents);
}

const ranked = [...totals].toSorted((a, b) => b[1] - a[1]);
console.log(ranked.map(([name, cents]) => `${name}=${cents}`).join(' '));
console.log(orders.length, totals.size);
```

```output
ana=1200 bo=900
3 2
```

### Classes on top of the same chain
Here the class is inspected with ordinary object tools. The final part shows why data parsed from JSON has no methods until you construct real instances.

```js
class User {
  constructor(name) {
    this.name = name;
  }
  greet() {
    return `hi ${this.name}`;
  }
}

const u = new User('Lee');
console.log(typeof User, Object.hasOwn(u, 'greet'), Object.hasOwn(User.prototype, 'greet'));

const raw = JSON.parse(JSON.stringify(u));
console.log(typeof raw.greet, raw instanceof User);

const revived = new User(raw.name);
console.log(revived.greet(), revived instanceof User);
```

```output
function false true
undefined false
hi Lee true
```

== fail
**1. TypeError: user.greet is not a function**

Cause: The value is a plain object, usually from `JSON.parse`, an API response or local storage. Serialisation keeps own data and drops the prototype.

Fix: Construct an instance from the data, or write functions that accept plain objects.

**2. Sorting numbers gives 1, 10, 2**

Cause: `sort()` without a comparator converts elements to strings.

Fix: Pass `(a, b) => a - b`. Use `toSorted` when the original order must survive.

**3. TypeError: Reduce of empty array with no initial value**

Cause: `reduce` was called on an empty list without a second argument, often after a `filter` removed everything.

Fix: Always pass the starting value, for example `items.reduce((sum, i) => sum + i.cents, 0)`.

**4. Changing one row changes all rows**

Cause: `new Array(3).fill([])` puts the same inner array in every position.

Fix: Create a new one per slot with `Array.from({ length: 3 }, () => [])`.

== practice
Write a `Catalogue` class holding products by id in a private `Map` field (`#items`). Give it `add`, `get`, and `cheapest(n)` which returns the n lowest priced products without changing stored order. It is correct when `get('constructor')` returns `undefined`, calling `cheapest` twice gives the same answer, and mutating the returned array does not affect the catalogue.

== real
UI libraries detect changes by comparing references, so state updates use the copying methods and leave old arrays intact. Servers that merge request bodies into objects must defend against prototype pollution: a payload with a `__proto__` or `constructor` key can, in a careless deep merge, write onto a shared prototype and affect every object in the process. Validate input against a schema, prefer `Map` for user supplied keys, and avoid hand written recursive merges. Modifying built-in prototypes in application code is banned in most teams because it collides with libraries and future language features. For large datasets, index once into a `Map` rather than calling `find` inside a loop, which turns a linear job into a quadratic one.

== quiz
? Where does a method written in a class body live?
+ On the class's prototype object, shared by all instances
- As a separate copy on every instance
- On Object.prototype
- In a hidden table that is not an object
= Instances find it by following their prototype link.
? `const b = a.sort();` where `a` is an array. What is true afterwards?
+ a and b are the same array, now sorted
- a is unchanged and b is a sorted copy
- a is sorted and b is a second sorted copy
- b is undefined because sort returns nothing
= `sort` works in place and returns the array it sorted.
? Which check is safest for "does this settings object define the key the user sent"?
+ Object.hasOwn(settings, key)
- key in settings
- settings[key] !== undefined
- typeof settings[key] === 'string' || settings[key]
= The others also find inherited members such as `toString`.
? Why do objects revived from JSON lack their class methods?
+ JSON carries only data, so the parsed object has the plain Object prototype
- JSON.parse deletes functions from the class
- Methods are lost only when the string is longer than the engine limit
- The class must be declared after parsing
= The link to the class prototype is not part of the serialised text.
? When is a Map a better choice than a plain object?
+ When keys are arbitrary runtime values and you add and remove them often
- When the data must be passed to JSON.stringify unchanged
- When the keys are a fixed set of field names known in advance
- When you want method inheritance
= `JSON.stringify` turns a Map into `{}`, so fixed records stay as objects.

@@ 4 Async: promises and async/await
== why
JavaScript runs your code on a single thread. If reading a file or waiting for an HTTP reply blocked that thread, a browser tab would freeze and a server would handle one request at a time. Instead, slow operations are started and the program carries on; when the result arrives, a piece of your code is queued to handle it.

Early code passed callbacks for this, which nested deeply and made error handling inconsistent. A promise replaces that with a value representing a result that is not ready yet. It is pending, then either fulfilled with a value or rejected with a reason, and once settled it never changes. `async` and `await` are syntax over promises that let asynchronous steps read top to bottom, including `try` and `catch`.

The syntax hides the machinery, which is why people still get ordering wrong, run requests one after another by accident, or lose errors entirely. Knowing what `await` really does fixes all three.

== inside
The runtime keeps a call stack and queues of work. Your current code runs to completion; nothing interrupts it. When the stack is empty, the engine drains the microtask queue, which holds promise reactions, completely. Only then does the event loop take the next task, such as a timer callback or an incoming socket event.

`promise.then(fn)` registers `fn`; once the promise settles, `fn` is placed on the microtask queue. An `async` function runs synchronously up to its first `await`. At that point it suspends and returns a pending promise to its caller. When the awaited value settles, the rest of the function is scheduled as a microtask. A `return` inside it fulfils the returned promise, and an uncaught `throw` rejects it.

Awaiting does not start anything. The operation starts when you call the function that creates the promise. So calling two functions first and awaiting afterwards runs them concurrently, while awaiting the first before calling the second runs them in sequence.

| Combinator | Fulfils when | Rejects when |
|---|---|---|
| `Promise.all` | every input fulfils | the first input rejects |
| `Promise.allSettled` | every input settles | never |
| `Promise.race` | the first input to settle fulfils | the first to settle rejects |
| `Promise.any` | any input fulfils | all reject, with an AggregateError |

> **Key point:** A rejected `Promise.all` does not cancel the other operations. They keep running and their side effects still happen. Cancellation needs an `AbortSignal` that the operation actually listens to.

== diagram
type: flow
title: One turn of the event loop
- Run the current script or task: synchronous code executes until the stack is empty
- Drain microtasks: every promise reaction runs, including ones queued while draining
- Render if in a browser: the page can repaint between tasks
- Take the next task: a timer, a click or network data starts the cycle again

== examples
### Predicting the order
Before reading the output, write down your own guess. The rule is synchronous code first, then microtasks, then timers.

```js
console.log('A');
setTimeout(() => console.log('B timeout'), 0);
Promise.resolve().then(() => console.log('C then'));
(async () => {
  console.log('D inside async');
  await null;
  console.log('E after await');
})();
console.log('F');
```

```output
A
D inside async
F
C then
E after await
B timeout
```

### Sequential against concurrent
The same two loads are run both ways. The logs show that the order of starting changes, while `Promise.all` still returns results in the order you passed them in.

```js
const delay = (ms, value) => new Promise((resolve) => setTimeout(() => resolve(value), ms));

async function load(name, ms) {
  console.log('start', name);
  const value = await delay(ms, name);
  console.log('done', name);
  return value;
}

await load('slow', 60);
await load('fast', 10);
console.log('---');
const results = await Promise.all([load('slow', 60), load('fast', 10)]);
console.log(results.join(','));
```

```output
start slow
done slow
start fast
done fast
---
start slow
start fast
done fast
done slow
slow,fast
```

### Retrying, and keeping partial success
A retry helper wraps a function, not a promise, because a settled promise cannot be run again. `allSettled` then reports each outcome separately.

```js
async function retry(task, attempts) {
  let lastError;
  for (let i = 1; i <= attempts; i++) {
    try {
      return await task(i);
    } catch (err) {
      lastError = err;
      console.log(`attempt ${i} failed: ${err.message}`);
    }
  }
  throw new Error('gave up', { cause: lastError });
}

const flaky = async (i) => {
  if (i < 3) throw new Error('busy');
  return 'ok';
};
const broken = async () => {
  throw new Error('down');
};

const outcomes = await Promise.allSettled([retry(flaky, 3), retry(broken, 1)]);
for (const o of outcomes) {
  console.log(o.status, o.value ?? `${o.reason.message} (${o.reason.cause.message})`);
}
```

```output
attempt 1 failed: busy
attempt 1 failed: down
attempt 2 failed: busy
fulfilled ok
rejected gave up (down)
```

== fail
**1. The log shows Promise { <pending> } instead of data**

Cause: An async function was called without `await`, so you are holding the promise rather than its value.

Fix: `await` it, or return it and let the caller await. Mark the enclosing function `async`.

**2. A try/catch does not catch the error and the process exits**

Cause: The code did `return fetchThing()` or called it without `await` inside `try`. The rejection happens after the block has been left. Node reports the unhandled rejection and terminates by default.

Fix: Write `return await fetchThing()` inside `try`, and never leave a promise without either an `await` or a `.catch`.

**3. SyntaxError: await is only valid in async functions and the top level bodies of modules**

Cause: `await` sits in an ordinary function, frequently the callback given to `forEach` or `map`.

Fix: Make that function `async`, or use a `for...of` loop.

**4. forEach with async callbacks finishes before the work does**

Cause: `forEach` ignores the returned promises.

Fix: Use `for...of` with `await` for sequential work, or `await Promise.all(items.map(fn))` for concurrent work.

== practice
Write `mapWithLimit(items, limit, fn)` that runs `fn` on every item with at most `limit` calls in progress and returns results in input order. Test it with delays of different lengths and a counter of active calls. It passes when the counter never exceeds the limit, the output order matches the input, and a rejection from `fn` reaches the caller.

== real
Servers bound concurrency, since starting ten thousand database queries with one `Promise.all` exhausts the connection pool. Every outbound call gets a timeout through `AbortSignal.timeout`. Retries are limited, delayed with exponential backoff and random jitter, and applied only to operations that are safe to repeat. Lint rules flag floating promises. Because the thread is shared, a long synchronous loop or a huge `JSON.parse` stalls every request; CPU heavy work moves to worker threads or a separate service. Monitoring event loop delay reveals this problem, which ordinary request timing only shows indirectly.

== quiz
? What does an async function do when it reaches its first await?
+ Suspends and returns a pending promise to the caller
- Blocks the thread until the value arrives
- Moves the function to a new thread
- Returns undefined to the caller
= The rest of the body resumes later as a microtask.
? Which runs first after the current code finishes, a resolved promise's then callback or a zero millisecond timeout?
+ The then callback
- The timeout, because its delay is zero
- Whichever was registered first
- It is random between runs
= Microtasks are drained before the next task is taken.
? One of five requests in Promise.all rejects. What happens to the other four?
+ They keep running, but their results are not delivered through that promise
- They are cancelled automatically
- They are retried once
- Promise.all waits for them and then rejects
= Promises have no built-in cancellation.
? `const a = getA(); const b = getB(); await a; await b;` compared with `await getA(); await getB();`
+ The first starts both before waiting, so their waiting time overlaps
- They behave identically
- The first is slower because it awaits twice
- The second runs the calls concurrently
= Work begins when the function is called, not when it is awaited.
? You want results from all sources even if some fail. Which fits?
+ Promise.allSettled
- Promise.all
- Promise.race
- Promise.any
= `any` gives only the first success, while `allSettled` reports every outcome.

@@ 5 Modules ESM and bundlers
== why
A program of any size cannot live in one file, and before the language had modules, scripts shared everything through global variables. Load order mattered, two libraries could overwrite each other's names, and nothing said which file depended on which.

ECMAScript modules (ESM) solve this. Each file has its own scope, `export` names what it offers, and `import` names what it needs. Because imports are declared statically at the top of a file, tools can build the whole dependency graph without running anything. That is what lets a bundler combine hundreds of files into a few, drop code nobody uses and split rarely needed parts into separate downloads.

Node also has the older CommonJS system based on `require` and `module.exports`, and much of the ecosystem still ships it. Knowing how the two differ explains most "cannot use import" and "require is not defined" errors.

== inside
ESM loading happens in phases. First the loader parses the entry file, reads its `import` statements, fetches those files and repeats until the graph is complete. Next it links: each imported name is connected to the exporting module's binding. Finally it evaluates, running each module once, dependencies before the modules that import them.

The link is live. An importer does not get a copy of the value; it gets a read-only view of the exporter's variable. If the exporter reassigns it, importers see the new value. They cannot assign to it themselves. The module object is cached by its resolved URL, so ten files importing the same module share one instance and its state.

CommonJS works differently: `require` is a function call that runs the file at that moment and returns whatever `module.exports` holds.

| Question | ESM | CommonJS |
|---|---|---|
| Syntax | `import` / `export` | `require` / `module.exports` |
| Known before running | yes | no, paths can be computed anywhere |
| Importer sees | live binding | the returned value |
| In Node, chosen by | `.mjs`, or `"type": "module"` | `.cjs`, or `"type": "commonjs"` |

A bundler such as Vite (which uses Rollup or Rolldown for production), webpack or esbuild follows the same graph. Tree shaking removes exports that are never imported, but only when it can prove that dropping them changes nothing; code that runs on import, a side effect, has to stay. Dynamic `import()` returns a promise and marks a natural split point.

> **Key point:** In Node ESM, relative imports need the full file name including the extension. `./utils` is resolved by many bundlers but not by Node itself.

== diagram
type: flow
title: From import statements to a running program
- Parse the entry file: find its import and export declarations without executing it
- Fetch the graph: resolve each specifier and repeat until no new files appear
- Link: connect every imported name to the exporting binding and fail if one is missing
- Evaluate: run each module once, dependencies first
- Bundle step: a build tool can instead walk the same graph and write optimised chunks

== examples
### Watching a live binding
The script writes a tiny module to disk and imports it, so everything is visible in one place. The imported name follows the exporter's variable and refuses assignment.

```js
import { writeFileSync } from 'node:fs';

writeFileSync('counter.mjs', `
export let count = 0;
export function increment() { count += 1; }
`);

const counter = await import('./counter.mjs');
console.log(counter.count);
counter.increment();
console.log(counter.count);
try {
  counter.count = 10;
} catch (err) {
  console.log(err.constructor.name);
}
```

```output
0
1
TypeError
```

### Evaluated once, shared by everyone
Two modules import the same store. The message from the store appears a single time, and what one importer adds the other can read.

```js
import { writeFileSync } from 'node:fs';

writeFileSync('store.mjs', `
console.log('store evaluated');
export const items = [];
`);
writeFileSync('writer.mjs', `
import { items } from './store.mjs';
items.push('from writer');
console.log('writer evaluated');
`);
writeFileSync('reader.mjs', `
import { items } from './store.mjs';
console.log('reader sees', items.length);
`);

await import('./writer.mjs');
await import('./reader.mjs');
```

```output
store evaluated
writer evaluated
reader sees 1
```

### Loading code only when needed
A report formatter is imported at the moment it is first used. In a bundled web app this same line would produce a separate file downloaded on demand.

```js
import { writeFileSync } from 'node:fs';

writeFileSync('csv.mjs', `
console.log('csv module loaded');
export default (rows) => rows.map((r) => r.join(',')).join(';');
export const extension = 'csv';
`);

async function exportRows(rows) {
  const { default: format, extension } = await import('./csv.mjs');
  return `report.${extension} -> ${format(rows)}`;
}

console.log('app started');
console.log(await exportRows([[1, 2], [3, 4]]));
```

```output
app started
csv module loaded
report.csv -> 1,2;3,4
```

== fail
**1. SyntaxError: Cannot use import statement outside a module**

Cause: A file using `import` is being treated as CommonJS or as a classic browser script.

Fix: Add `"type": "module"` to `package.json`, rename to `.mjs`, or use `<script type="module">` in HTML.

**2. ReferenceError: require is not defined in ES module scope, you can use import instead**

Cause: CommonJS code sits in a file Node loads as ESM. `__dirname` is missing there for the same reason.

Fix: Use `import`, and `import.meta.dirname` in Node versions that provide it (20.11 and later).

**3. Error [ERR_MODULE_NOT_FOUND]: Cannot find module**

Cause: The relative specifier lacks its extension or points to a directory, which Node ESM does not expand.

Fix: Write the exact file, such as `./utils/index.js`.

**4. SyntaxError: The requested module './math.js' does not provide an export named 'sum'**

Cause: Linking found no such export: a typo, or a default export imported with braces.

Fix: Match the forms. `export default x` pairs with `import x from`, `export function sum` pairs with `import { sum } from`.

== practice
Split a small to-do script into `model.js`, `format.js` and `main.js` with named exports, run it with Node, then create a circular import between `model.js` and `format.js` in which each uses the other's constant at the top level, and read the resulting error. Finally remove the cycle by moving the shared constant into a fourth file. You are done when the program runs under `node main.js` and no file imports something that imports it back.

== real
Teams ship ESM source and let a bundler produce hashed file names for long term caching, with a manifest mapping entries to chunks. Route level `import()` keeps the first download small, and bundle analysers show which dependency is bloating it. Libraries declare an `exports` map in `package.json` to define their public entry points, and `"sideEffects": false` to help tree shaking, which is only safe when importing a file truly does nothing. Barrel files that re-export everything from a folder are convenient but can drag unrelated code into tests and builds, so large projects use them sparingly. Lockfiles are committed so that every machine resolves the same dependency versions.

== quiz
? What does an importer of `export let total` receive?
+ A read-only live view of the exporting module's variable
- A copy of the value at import time
- A writable variable local to the importer
- A promise for the value
= Reassignments in the exporter are visible; assignments by the importer throw.
? Three files import the same module. How many times does its top level code run?
+ Once
- Three times
- Once per named import
- Once at import time and once at first use
= The module record is cached by resolved URL.
? Why can bundlers remove unused ESM exports more reliably than unused CommonJS properties?
+ Static import and export declarations show what is used without running the code
- ESM files are smaller on disk
- CommonJS cannot be parsed by bundlers
- ESM forbids side effects
= `require` paths and property access can be computed at runtime.
? In a web app, what does `await import('./chart.js')` typically give you after bundling?
+ A separate chunk fetched when that line runs
- The chart code copied inline at that line
- A synchronous require in the browser
- A second copy of the whole application
= Dynamic import is the usual code splitting boundary.
? Node runs `import { a } from './lib'` in an ES module and `lib.js` sits beside it. What happens?
+ It fails, because Node ESM does not guess the file extension
- It loads lib.js
- It loads lib.json
- It returns an empty module
= Extension guessing belongs to CommonJS and bundlers.

@@ 6 DOM manipulation and events
== why
HTML arrives as text. The browser turns it into a tree of objects, the Document Object Model, and that tree is what gets drawn. Changing the page means changing the tree, and reacting to the user means listening for events that travel through it.

Frameworks such as React write to the DOM for you, but they do not replace it. Focus management, third party widgets, scroll position, form behaviour and performance problems all surface at this level. A developer who only knows the framework is stuck when the fault is underneath it.

The skills are few and worth learning precisely: finding elements, creating and updating them without opening a security hole, and handling events efficiently, including for elements that do not exist yet.

== inside
The DOM is a tree of nodes. Elements are nodes, and so are pieces of text and comments. `document.querySelector` takes a CSS selector and returns the first match or `null`. `querySelectorAll` returns a static list captured at that moment, while older methods such as `getElementsByClassName` return live collections that change as the document changes.

Writing `textContent` puts a string in as text. Writing `innerHTML` parses a string as markup, which is the difference between displaying a user's name and executing whatever the user typed into the name field.

An event is an object delivered along a path. The browser computes the path from the window down to the target element, then dispatches in three stages: capture on the way down, the target itself, and bubbling on the way back up. Listeners run in the bubbling stage unless registered with `{ capture: true }`. Not every event bubbles; `focus` and `blur` do not, while `focusin` and `focusout` do.

Bubbling enables delegation: attach one listener to a container and inspect `event.target` to learn which child was involved.

| Member | Meaning |
|---|---|
| `event.target` | the node the event was dispatched on |
| `event.currentTarget` | the node whose listener is running now |
| `preventDefault()` | cancel the browser's default action, such as following a link |
| `stopPropagation()` | stop travelling to further nodes |

Reading layout values such as `offsetHeight` right after changing styles forces the browser to recalculate layout immediately. Alternating reads and writes in a loop repeats that work on every pass.

> **Key point:** `preventDefault` and `stopPropagation` are unrelated. One cancels what the browser would do, the other stops other listeners further along the path from hearing about it.

== diagram
type: layers
title: A click on a button inside a list
- Window and document: capture listeners here run first on the way down
- The ul element: a delegated listener waits here for the event to bubble up
- The li element: passed through in both directions
- The button: the target, where its own listeners run before bubbling starts

== examples
The examples use the jsdom library so that they run in Node. In a browser the same DOM calls work on the real `document`.

### Text is not markup
A hostile string is inserted two ways. Counting the resulting elements shows which way created a real `img` node.

```js
const { JSDOM } = require('jsdom');
const { document } = new JSDOM('<div id="a"></div><div id="b"></div>').window;

const name = '<img src=x onerror=alert(1)>';
document.querySelector('#a').textContent = name;
document.querySelector('#b').innerHTML = name;

console.log(document.querySelector('#a').children.length);
console.log(document.querySelector('#b').children.length);
console.log(document.querySelector('#a').innerHTML);
```

```output
0
1
&lt;img src=x onerror=alert(1)&gt;
```

### One listener for a whole list
Rows added after the listener was attached still work, because the event bubbles to the list. `closest` copes with clicks landing on an element nested inside the button.

```js
const { JSDOM } = require('jsdom');
const { document } = new JSDOM('<ul id="todo"></ul>').window;
const list = document.querySelector('#todo');

list.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-id]');
  if (!button) return;
  console.log('remove', button.dataset.id);
  button.closest('li').remove();
});

for (const id of ['7', '8']) {
  const li = document.createElement('li');
  const button = document.createElement('button');
  button.dataset.id = id;
  const label = document.createElement('span');
  label.textContent = `Delete ${id}`;
  button.append(label);
  li.append(button);
  list.append(li);
}

list.querySelector('button[data-id="8"] span').click();
list.click();
console.log(list.children.length);
```

```output
remove 8
1
```

### Seeing the three stages
Listeners on a parent and a child record the order in which they run, then one of them stops the journey.

```js
const { JSDOM } = require('jsdom');
const { window } = new JSDOM('<div id="outer"><button id="inner">go</button></div>');
const outer = window.document.querySelector('#outer');
const inner = window.document.querySelector('#inner');

outer.addEventListener('click', () => console.log('outer capture'), { capture: true });
outer.addEventListener('click', () => console.log('outer bubble'));
inner.addEventListener('click', (e) => console.log('target', e.currentTarget.id));
inner.click();

console.log('--- with stopPropagation');
inner.addEventListener('click', (e) => e.stopPropagation(), { once: true });
inner.click();
```

```output
outer capture
target inner
outer bubble
--- with stopPropagation
outer capture
target inner
```

== fail
**1. TypeError: Cannot read properties of null (reading 'addEventListener')**

Cause: `querySelector` found nothing, either because the selector is wrong or because the script ran before the element was parsed.

Fix: Load the script with `defer` or `type="module"`, and check the selector against the Elements panel.

**2. The page reloads when a form button is clicked**

Cause: The form's default submission is still happening.

Fix: Listen for `submit` on the form and call `event.preventDefault()`. This also covers submission with the Enter key, which a click listener would miss.

**3. removeEventListener does nothing**

Cause: A different function object was passed, typically a new arrow or a new `bind` result.

Fix: Keep a reference to the original function, or register with an `AbortController` signal and call `abort()`.

**4. A handler fires two, then three, then four times**

Cause: A render function adds another listener every time it runs, on an element that survives between renders.

Fix: Attach once during setup, or delegate from a parent that is created once.

== practice
Build a tag editor: an input, an Add button inside a form, and a list where each tag has a remove button. Use one delegated listener on the list and only `textContent` for user text. It works when Enter adds a tag without reloading, an empty tag is refused, typing `<b>x</b>` shows those characters literally, and removing the third tag leaves the others intact.

== real
Production code batches DOM writes, builds fragments off screen before inserting them, and uses `IntersectionObserver` for lazy loading instead of measuring on every scroll event. Scroll and touch listeners are marked `{ passive: true }` so they cannot delay scrolling. Single page applications remove listeners and observers when a view is destroyed, often with one `AbortController` per view. Inside framework projects, direct DOM access is confined to refs and effects so that the framework's own picture of the tree stays correct. Lists with thousands of rows are virtualised, drawing only what is visible. Keyboard users trigger `click` on real buttons for free, which is one reason to avoid clickable `div` elements.

== quiz
? A delegated listener on a `ul` receives a click on a `span` inside an `li` button. What is `event.currentTarget`?
+ The ul
- The span
- The button
- The li
= `currentTarget` is where the listener is attached; `target` is where the event started.
? Which call prevents a link from navigating?
+ event.preventDefault()
- event.stopPropagation()
- event.stopImmediatePropagation()
- return in the middle of the listener
= Only `preventDefault` cancels the browser's default action.
? Why is one listener on a container useful for a list that changes?
+ Events from children added later still bubble up to it
- It runs before the browser creates the event
- It copies itself onto every new child
- It makes events skip the capture stage
= Delegation depends on the path of the event, not on per-child registration.
? `querySelectorAll('.row')` is stored, then a new row is added. What does the stored list contain?
+ Only the rows that matched when the query ran
- All rows including the new one
- Nothing, because the list is invalidated
- A promise for the updated rows
= The result is a static NodeList.
? Which assignment safely shows a comment written by a user?
+ node.textContent = comment
- node.innerHTML = comment
- node.outerHTML = comment
- node.insertAdjacentHTML('beforeend', comment)
= The other three parse the string as HTML.

@@ 7 Fetch API and HTTP clients
== why
Most applications are a conversation with a server. `fetch` is the standard way to hold it, available in browsers and built into Node since version 18. It takes a URL and options and returns a promise for a `Response`.

The design has a trap that catches nearly everyone: a reply with status 404 or 500 is not an error as far as `fetch` is concerned. The request was delivered and answered, so the promise fulfils. It rejects only when no usable response could be obtained. A client that skips the status check will try to parse an error page as data and report something baffling.

A good HTTP client therefore does a handful of things every time: check the status, decode the body according to its type, give up after a limit, and decide carefully whether to try again. Writing those once, in one function, beats repeating half of them at every call site.

== inside
A response arrives in two parts. The `fetch` promise fulfils as soon as the status line and headers are in. The body is still a stream. Calling `response.json()` or `response.text()` reads that stream to the end and returns a second promise, so both steps can fail separately and both take time. A body can be consumed only once.

In a browser, the same-origin policy applies. For a request to another origin, the server has to opt in with CORS headers before your script may read the reply. Some requests, such as a `PUT` or a JSON `Content-Type`, are preceded by an automatic `OPTIONS` preflight asking for permission. Node's `fetch` has no such restriction, which is why a call can work in a script and fail on a web page.

Cancellation goes through `AbortSignal`. `AbortSignal.timeout(ms)` produces a signal that fires by itself, and it covers reading the body as well as waiting for headers.

| Situation | What your code sees |
|---|---|
| 200 with JSON | fulfils, `ok` is true |
| 404 or 500 | fulfils, `ok` is false |
| server unreachable | rejects with `TypeError` |
| timeout signal fires | rejects with `TimeoutError` |
| `controller.abort()` | rejects with `AbortError` |

> **Key point:** `response.ok` means status 200 to 299. Check it before parsing, and include the status in the error you throw, or nobody will know which failure it was.

== diagram
type: flow
title: Life of one request through a careful client
- Build the request: URL, method, headers, body and a timeout signal
- Network exchange: a failure here rejects the fetch promise
- Status check: convert a non ok response into an error carrying the status
- Read the body: parse according to the content type, which can itself fail
- Decide on retry: only for transient failures and operations safe to repeat

== examples
Each example starts a small server on the local machine, so no internet access is involved.

### A 404 that does not throw
The first request succeeds and the second gets a 404. Neither one rejects.

```js
const http = require('node:http');

const server = http.createServer((req, res) => {
  const found = req.url === '/users/1';
  res.writeHead(found ? 200 : 404, { 'content-type': 'application/json' });
  res.end(JSON.stringify(found ? { id: 1, name: 'Ada' } : { error: 'no such user' }));
});

server.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const id of [1, 2]) {
    const res = await fetch(`${base}/users/${id}`);
    const body = await res.json();
    console.log(res.status, res.ok, body.name ?? body.error);
  }
  server.close();
});
```

```output
200 true Ada
404 false no such user
```

### A client function that sends and receives JSON
The status check now lives in one place, and the thrown error keeps the server's message.

```js
const http = require('node:http');

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function postJson(url, payload) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(5000),
  });
  const body = await res.json();
  if (!res.ok) throw new HttpError(res.status, body.error);
  return body;
}

const server = http.createServer(async (req, res) => {
  let text = '';
  for await (const chunk of req) text += chunk;
  const { title } = JSON.parse(text);
  res.writeHead(title ? 201 : 422, { 'content-type': 'application/json' });
  res.end(JSON.stringify(title ? { id: 10, title } : { error: 'title is required' }));
});

server.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/notes`;
  console.log(JSON.stringify(await postJson(url, { title: 'milk' })));
  try {
    await postJson(url, {});
  } catch (err) {
    console.log(err.status, err.message);
  }
  server.close();
});
```

```output
{"id":10,"title":"milk"}
422 title is required
```

### Timing out and trying again
The server ignores the first request. The client abandons it after 200 milliseconds and the second attempt succeeds.

```js
const http = require('node:http');
let hits = 0;

const server = http.createServer((req, res) => {
  hits += 1;
  if (hits === 1) return; // never answers
  res.end('ready');
});

async function getWithRetry(url, attempts) {
  for (let i = 1; ; i++) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(200) });
      return await res.text();
    } catch (err) {
      console.log(`attempt ${i}: ${err.name}`);
      if (i === attempts) throw err;
    }
  }
}

server.listen(0, async () => {
  console.log(await getWithRetry(`http://127.0.0.1:${server.address().port}/`, 3));
  server.closeAllConnections();
  server.close();
});
```

```output
attempt 1: TimeoutError
ready
```

== fail
**1. SyntaxError: Unexpected token '<', "<!DOCTYPE "... is not valid JSON**

Cause: The server sent an HTML page, often a 404 or a login screen, and the code called `json()` without looking.

Fix: Check `response.ok` and the `content-type` header first, and verify the URL.

**2. Access to fetch has been blocked by CORS policy: No 'Access-Control-Allow-Origin' header is present on the requested resource**

Cause: The browser withheld a cross-origin reply because the server did not allow your origin.

Fix: Configure the server to send the header for your origin, or serve both through one origin with a proxy. Setting `mode: 'no-cors'` does not help, since the response then cannot be read.

**3. TypeError: fetch failed**

Cause: Node could not get any response. The real reason, such as `ECONNREFUSED` or a certificate problem, is in `error.cause`.

Fix: Log `error.cause`, then correct the host, port or certificate chain.

**4. The server receives [object Object] as the body**

Cause: An object was passed as `body` without serialising it.

Fix: Use `JSON.stringify` and set the `Content-Type` header to `application/json`.

== practice
Write `api(path, options)` that prefixes a base URL, sends and parses JSON, applies a ten second timeout, throws `HttpError` with the status, and returns `null` for a 204 reply. Point it at a local server with routes for 200, 204, 500 with a plain text body, and a route that never answers. It is complete when each produces a distinct, readable outcome and the 500 does not turn into a JSON parse error.

== real
Teams keep one client module that adds authentication, correlation ids and logging. Retries apply to network errors, 429 and 503, honouring `Retry-After`, with exponential delay and jitter. A `POST` is retried only when the API accepts an idempotency key, otherwise a timeout might create two orders, since the first request may have succeeded. Session cookies are sent across origins only with `credentials: 'include'` and matching server headers. Libraries such as TanStack Query add caching and request deduplication above `fetch` in front-end code. Large downloads are read as streams so memory does not grow with file size.

== quiz
? A server answers with status 500. What does fetch's promise do?
+ Fulfils with a response whose ok is false
- Rejects with a TypeError
- Rejects with the status code as the reason
- Stays pending until the server recovers
= Only the failure to obtain a response rejects.
? Why can `await response.json()` still throw after a successful status check?
+ The body is read separately and may be incomplete or not valid JSON
- json() re-sends the request
- The status is checked again inside json()
- json() works only on POST responses
= Headers arriving says nothing about the body's content.
? A request works from a Node script and is blocked on your web page. Likely reason?
+ The browser enforces CORS and the server does not allow the page's origin
- Browsers cannot send JSON
- Node uses a faster network stack
- fetch is not available in browsers
= The same-origin policy is a browser protection.
? Which request is riskiest to retry automatically after a timeout?
+ A POST that creates a payment without an idempotency key
- A GET for a product list
- A HEAD request for a file size
- A PUT that sets a profile to a given value
= The first attempt may have been processed, so repeating creates a duplicate.
? What does AbortSignal.timeout(3000) do when the time passes?
+ Aborts the request so the pending promise rejects with a TimeoutError
- Retries the request once
- Returns an empty 408 response
- Pauses the request until resumed
= The signal cancels both waiting and body reading.

@@ 8 Testing with Vitest/Jest
== why
A test is a program that runs your program with known inputs and complains when the result is wrong. Its value is not the first run. It is the hundredth, when someone changes a pricing rule and learns within seconds that discounts broke.

Vitest and Jest are the two common test runners for JavaScript. They share most of their vocabulary: `describe` groups tests, `it` or `test` declares one, `expect` states what should be true. Vitest reuses the Vite transformation pipeline and handles ESM and TypeScript with little setup; Jest has a longer history and needs a transform for TypeScript.

Writing tests also pressures design. A function that reads the clock, calls the network and writes to the screen is painful to test. Separating the decision from those effects makes both the test and the code simpler.

== inside
A runner finds files by name, such as `*.test.js`, and runs them in isolated workers so that one file's globals do not leak into another. It executes each file in two passes. In the first, collection, calls to `describe` and `it` only register functions. In the second, execution, it runs the hooks and test bodies. A test fails when its function throws or its returned promise rejects. A matcher such as `toBe` is just code that throws a descriptive error when the comparison fails.

That explains the most dangerous mistake: if a test starts asynchronous work and neither awaits nor returns it, the function finishes without throwing and the test passes before the assertion runs.

Test doubles replace a real collaborator. `vi.fn()` (or `jest.fn()`) records its calls and can be told what to return. Fake timers replace `setTimeout` and the clock, so a test can jump forward an hour instantly. Module mocking replaces an import, and the runner hoists `vi.mock` calls above the imports to make that work.

| Matcher | Passes when |
|---|---|
| `toBe` | same primitive or same object reference |
| `toEqual` | structurally equal, ignoring `undefined` properties |
| `toStrictEqual` | structurally equal including types and `undefined` keys |
| `toThrow` | the wrapped function throws |
| `rejects.toThrow` | the promise rejects |

> **Key point:** A test you have never seen fail proves little. Break the code once on purpose and confirm the test turns red with a message that points at the problem.

== diagram
type: flow
title: How a test runner executes one file
- Discover: match file names against the test pattern
- Collect: run the file so describe and it register their callbacks
- Set up: run beforeEach hooks for the next test
- Execute: call the test and wait for any promise it returns
- Tear down: run afterEach, restore mocks and move to the next test

== examples
### A Vitest file for a price rule
This needs Vitest installed (`npm i -D vitest`, then `npx vitest run`), so no output is shown here. Note the boundary value, the error case and the injected clock.

```js
import { describe, it, expect, vi } from 'vitest';
import { priceWithDiscount, createReminder } from './pricing.js';

describe('priceWithDiscount', () => {
  it('gives 10% from exactly 100', () => {
    expect(priceWithDiscount(99)).toBe(99);
    expect(priceWithDiscount(100)).toBe(90);
  });

  it('rejects negative totals', () => {
    expect(() => priceWithDiscount(-1)).toThrow('negative');
  });
});

it('reminds after one minute', () => {
  vi.useFakeTimers();
  const send = vi.fn();
  createReminder(send, 60_000);
  vi.advanceTimersByTime(59_999);
  expect(send).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1);
  expect(send).toHaveBeenCalledTimes(1);
  vi.useRealTimers();
});
```

### What a runner does, in twenty lines
Building a tiny runner removes the magic. Tests are registered, then executed, and a failure is nothing more than a thrown error.

```js
const assert = require('node:assert');
const tests = [];
const test = (name, fn) => tests.push({ name, fn });

const price = (total) => (total > 100 ? total * 0.9 : total);

test('keeps small totals', () => assert.strictEqual(price(50), 50));
test('discounts from 100', () => assert.strictEqual(price(100), 90));
test('loads a rate', async () => assert.strictEqual(await Promise.resolve(2), 2));

(async () => {
  for (const { name, fn } of tests) {
    try {
      await fn();
      console.log('pass', name);
    } catch (err) {
      console.log('FAIL', name, `expected ${err.expected}, got ${err.actual}`);
    }
  }
})();
```

```output
pass keeps small totals
FAIL discounts from 100 expected 90, got 100
pass loads a rate
```

The failure is real: the rule said "from 100" and the code uses `>` where it needs `>=`. Only a boundary value finds it.

### Injecting the dependencies you want to fake
Passing the clock and mailer as arguments lets a test control time and inspect messages without any mocking library.

```js
const assert = require('node:assert');

function makeExpiryNotifier({ now, send }) {
  return (sub) => {
    const days = Math.ceil((sub.endsAt - now()) / 86_400_000);
    if (days <= 3) send(sub.email, `expires in ${days} days`);
  };
}

const sent = [];
const notify = makeExpiryNotifier({ now: () => 0, send: (to, text) => sent.push([to, text]) });
notify({ email: 'a@example.com', endsAt: 2 * 86_400_000 });
notify({ email: 'b@example.com', endsAt: 30 * 86_400_000 });

assert.deepStrictEqual(sent, [['a@example.com', 'expires in 2 days']]);
console.log('notifier ok', sent.length);
```

```output
notifier ok 1
```

== fail
**1. ReferenceError: describe is not defined**

Cause: Vitest does not add test functions to the global scope unless configured to.

Fix: Import them from `vitest`, or set `test.globals: true` in the configuration.

**2. A test passes although the function is broken**

Cause: An asynchronous assertion was not awaited, for example `expect(load()).rejects.toThrow()` on its own line.

Fix: Write `await expect(load()).rejects.toThrow()`, and check the test fails when the behaviour is removed.

**3. AssertionError comparing two identical looking objects with toBe**

Cause: `toBe` compares references.

Fix: Use `toEqual` or `toStrictEqual` for objects and arrays.

**4. Test timed out in 5000ms.**

Cause: A promise never settles, often because fake timers are active and nothing advances them.

Fix: Advance the timers, for instance with `await vi.advanceTimersByTimeAsync(ms)`, or restore real timers.

== practice
Write a `slugify(title)` function test first. Start with one failing test, make it pass, then add cases for extra spaces, punctuation, an empty string and accented letters, deciding the behaviour each time. You are finished when deleting any single line of the function makes at least one test fail.

== real
Teams run the suite on every pull request and block merging on failure. Most tests exercise pure logic and run in milliseconds; fewer integration tests use a real database in a container, and a small set of end-to-end tests drive a browser with a tool such as Playwright. Heavy mocking is treated with suspicion, because a test full of mocks can pass while the real pieces disagree. Coverage reports show which code never ran, not whether assertions were meaningful. Flaky tests are fixed or quarantined quickly, since a suite people rerun until green stops protecting anyone.

== quiz
? Why can a test with an un-awaited async assertion pass wrongly?
+ The test function returns before the assertion has had a chance to fail it
- Async assertions are ignored by design
- The runner retries failed promises until they pass
- expect only works synchronously and returns true otherwise
= The runner can only judge what the test throws or returns.
? Which matcher compares the contents of two different arrays?
+ toEqual
- toBe
- toBeTruthy
- toBeDefined
= `toBe` would fail for distinct arrays with the same items.
? What is the main benefit of fake timers?
+ Time based behaviour can be tested instantly and deterministically
- The whole test suite runs in parallel
- Network calls are intercepted
- Failing tests are retried later
= The test controls when scheduled callbacks fire.
? A rule says "free shipping from 50". Which inputs matter most?
+ 49 and 50
- 10 and 1000
- 0 only
- 100 and 200
= Off-by-one mistakes live at the boundary.
? A suite has 95% line coverage. What can you conclude?
+ Most lines executed during tests, though the assertions may still be weak
- 95% of bugs have been caught
- The code is correct for 95% of inputs
- Only 5% of tests can fail
= Coverage measures execution, not verification.

@@ 9 Security (XSS, CORS, CSP)
== why
A web page runs code from your server inside a browser that also holds the user's session. If an attacker can get their own script to run on your page, it acts as that user: it can read what is on screen, call your API with their cookies and change their account. That is cross-site scripting, XSS.

Browsers defend users with the same-origin policy: a script from one origin, meaning the combination of scheme, host and port, cannot read data from another. CORS is a controlled way for a server to relax that rule. Content Security Policy (CSP) is a second line of defence that restricts what a page may load and run, so that an injection you missed has less power.

These three are often confused. XSS is an attack. CORS grants access and protects nothing by itself. CSP limits damage.

== inside
XSS happens when data is interpreted as code. It comes in three shapes. Stored XSS saves the payload on the server and serves it to others. Reflected XSS bounces it from the request straight into the response. DOM based XSS never involves the server: client code moves a string from somewhere such as `location` into a sink that executes it, such as `innerHTML`, `eval` or `document.write`.

The cure is encoding at the point of output, according to where the data lands. Text between tags, an attribute value, a URL and a script block each have different rules. `textContent` and framework templating handle the text case. For a URL you also have to check the scheme, because `javascript:` URLs run code. When users are allowed to write real HTML, run it through a maintained sanitiser such as DOMPurify.

With CORS, the browser sends an `Origin` header and only exposes the response if the server answers with a matching `Access-Control-Allow-Origin`. The request may still reach the server and take effect, which is why CORS does not stop cross-site request forgery. CSRF is countered with `SameSite` cookies and anti-forgery tokens.

| Cookie or header | Effect |
|---|---|
| `HttpOnly` | scripts cannot read the cookie |
| `Secure` | sent over HTTPS only |
| `SameSite=Lax` | withheld on most cross-site subrequests |
| `Content-Security-Policy` | limits which scripts and resources may run or load |

> **Key point:** `HttpOnly` stops a script from stealing the cookie value, not from using it. Injected code can still send requests as the user, so preventing the injection remains the job.

== diagram
type: flow
title: Path of a stored XSS attack and where to stop it
- Attacker submits markup: a comment containing an event handler is saved
- Server stores it: validation may reject obvious junk but cannot be the only defence
- Page renders it: escaping at output turns the markup into harmless text
- Browser enforces CSP: inline handlers are blocked if something slipped through
- Cookie flags: HttpOnly keeps the session value out of script reach

== examples
### Escaping for HTML text and attributes
Five characters carry the meaning in HTML. Replacing them makes a payload display instead of run. Real projects rely on their template engine for this; the function shows what it does.

```js
const escapeHtml = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

const comment = '<img src=x onerror="steal()">';
console.log(`<p>${escapeHtml(comment)}</p>`);
console.log(`<input value="${escapeHtml('" autofocus onfocus="steal()')}">`);
```

```output
<p>&lt;img src=x onerror=&quot;steal()&quot;&gt;</p>
<input value="&quot; autofocus onfocus=&quot;steal()">
```

### Checking a link a user supplied
Escaping does not neutralise a dangerous URL scheme. Parse the value and allow only what you expect.

```js
function safeHref(input) {
  try {
    const url = new URL(input, 'https://app.example');
    return ['http:', 'https:', 'mailto:'].includes(url.protocol) ? url.href : '#';
  } catch {
    return '#';
  }
}

for (const link of ['https://example.org/a', '/profile', 'javascript:steal()', 'JaVaScRiPt:steal()', 'data:text/html,hi']) {
  console.log(link, '->', safeHref(link));
}
```

```output
https://example.org/a -> https://example.org/a
/profile -> https://app.example/profile
javascript:steal() -> #
JaVaScRiPt:steal() -> #
data:text/html,hi -> #
```

### An exact CORS allow list and a strict policy
The server echoes an origin only when it is on the list. A look-alike domain that merely starts with the right text gets nothing.

```js
const http = require('node:http');
const allowed = new Set(['https://app.example.com']);

const server = http.createServer((req, res) => {
  const { origin } = req.headers;
  res.setHeader('Vary', 'Origin');
  if (allowed.has(origin)) res.setHeader('Access-Control-Allow-Origin', origin);
  res.setHeader('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'none'");
  res.end('ok');
});

server.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/`;
  for (const origin of ['https://app.example.com', 'https://app.example.com.evil.test']) {
    const res = await fetch(url, { headers: { origin } });
    console.log(res.headers.get('access-control-allow-origin'));
  }
  const res = await fetch(url);
  console.log(res.headers.get('content-security-policy'));
  server.close();
});
```

```output
https://app.example.com
null
default-src 'self'; object-src 'none'; base-uri 'none'
```

== fail
**1. Refused to execute inline script because it violates the following Content Security Policy directive**

Cause: The policy disallows inline scripts and the page still has a `<script>` body or an `onclick` attribute. Newer browsers word this as "Executing inline script violates the following Content Security Policy directive".

Fix: Move code to files and use `addEventListener`, or allow specific scripts with a per-response nonce. Adding `'unsafe-inline'` removes most of the protection.

**2. The value of the 'Access-Control-Allow-Origin' header must not be the wildcard '*' when the request's credentials mode is 'include'**

Cause: Cookies were requested together with a wildcard allow header.

Fix: Return the specific trusted origin, `Access-Control-Allow-Credentials: true` and `Vary: Origin`.

**3. A sanitised profile link still runs code**

Cause: The value was HTML escaped but its `javascript:` scheme was not checked.

Fix: Validate the protocol against an allow list before using it in `href` or `src`.

**4. CORS is configured, yet another site can still trigger actions**

Cause: CORS controls reading responses; simple form posts are sent regardless.

Fix: Set `SameSite` on session cookies, require anti-forgery tokens and never change state on `GET`.

== practice
Build a guestbook page with a tiny Node server. First render entries with string concatenation and confirm that an `onerror` payload runs in your own browser. Then fix it with escaping, add a CSP header and repeat. It is done when the payload appears as visible text, and when temporarily removing the escaping still produces a CSP violation in the console instead of an alert.

== real
Organisations start CSP in `Content-Security-Policy-Report-Only` mode, collect violation reports, then enforce. Strict policies use nonces or hashes instead of long host lists. Dependency risk gets equal attention, since any package in your bundle runs with full page privileges: lockfiles, audit tooling and review of new dependencies are routine, and third party scripts carry Subresource Integrity hashes where the file is stable. Secrets never ship in client code. Every authorisation decision is repeated on the server, because anything the browser enforces can be bypassed with a hand written request. Code review treats each use of `innerHTML` or `eval` as something to justify.

== quiz
? What does CORS actually control?
+ Whether a browser lets a script read a cross-origin response
- Whether a server accepts requests from command line tools
- Whether scripts on your page may execute
- Whether data is encrypted in transit
= Tools outside a browser ignore CORS entirely.
? A user's display name contains a script tag. What is the primary defence?
+ Encode it as text when it is rendered
- Set the session cookie to Secure
- Enable CORS for your own origin only
- Minify the client code
= Output encoding stops data from being parsed as markup.
? Why is `'unsafe-inline'` in script-src a weak setting?
+ It permits the injected inline scripts and handlers that CSP should block
- It disables all external scripts
- It blocks your own event listeners
- It only affects stylesheets
= Most injections are inline code.
? An HttpOnly session cookie and an XSS flaw exist together. What can the injected script do?
+ Make authenticated requests from the page, but not read the cookie value
- Nothing at all
- Read the cookie and send it elsewhere
- Only change styling
= The browser still attaches the cookie to requests.
? Which two URLs share an origin?
+ https://a.com/x and https://a.com:443/y
- http://a.com and https://a.com
- https://a.com and https://api.a.com
- https://a.com:8443 and https://a.com
= Scheme, host and port must match, and 443 is the HTTPS default.

@@ 10 Enterprise JS codebases
== why
A script that one person wrote last week can survive any structure. A codebase that thirty people change daily for five years cannot. The difficulty shifts from making code work to making it safe to change: knowing what depends on what, what a function promises, and how you would notice if you broke it.

"Enterprise" here means those conditions: many contributors, long life, several teams and real consequences for outages. The answers are unglamorous. Draw boundaries between modules and enforce them mechanically. Validate data where it enters. Make errors carry context. Automate every rule that would otherwise be repeated in code review.

None of this needs a special framework. It needs decisions written down in configuration, so they hold after the people who made them leave.

== inside
The structure that survives is usually organised by business feature, with each feature exposing a small public file and keeping the rest private. Dependencies point inward: the domain rules know nothing about HTTP or the database, while the adapters that do know import the rules. When a rule needs to save something, it receives a function or object that does so, a technique called dependency injection. The rules can then be tested without infrastructure.

Cycles are the enemy of this shape. Two modules that import each other cannot be understood or reused separately, and at runtime one of them may observe the other before it has initialised.

Machines enforce the agreement. A formatter settles layout. A linter rejects risky patterns and, with rules such as `no-restricted-imports`, forbidden dependencies. A type check, either TypeScript or JSDoc annotations verified with `tsc --checkJs`, catches mismatched shapes. CI runs all of it on every change from a locked dependency tree using `npm ci`, which installs exactly what the lockfile says and fails if it disagrees with `package.json`.

| Concern | Enforced by |
|---|---|
| Layout | formatter |
| Risky constructs, banned imports | linter |
| Shapes and missing cases | type checker |
| Behaviour | tests |
| Reproducible installs | lockfile and `npm ci` |

> **Key point:** A convention that lives only in a wiki page decays. If breaking it matters, make the build fail.

== diagram
type: layers
title: Dependency direction in a feature
- Entry points: HTTP routes, queue consumers and command line scripts
- Application services: coordinate one use case and manage transactions
- Domain rules: pure functions and types with no input or output
- Adapters passed in: database, mailer and clock implementations supplied from outside

== examples
### A use case that receives its dependencies
The service knows the steps and the rules. It does not know whether the repository is a database or an array, and the entry point decides.

```js
function makeCancelOrder({ orders, events, now }) {
  return async function cancelOrder(id) {
    const order = await orders.find(id);
    if (!order) return { ok: false, reason: 'not_found' };
    if (order.status === 'shipped') return { ok: false, reason: 'already_shipped' };
    await orders.save({ ...order, status: 'cancelled', cancelledAt: now() });
    events.push(`order.cancelled:${id}`);
    return { ok: true };
  };
}

const rows = new Map([[1, { id: 1, status: 'paid' }], [2, { id: 2, status: 'shipped' }]]);
const events = [];
const cancelOrder = makeCancelOrder({
  orders: { find: async (id) => rows.get(id), save: async (o) => rows.set(o.id, o) },
  events,
  now: () => '2030-01-01',
});

(async () => {
  for (const id of [1, 2, 3]) console.log(id, JSON.stringify(await cancelOrder(id)));
  console.log(rows.get(1).status, events.join());
})();
```

```output
1 {"ok":true}
2 {"ok":false,"reason":"already_shipped"}
3 {"ok":false,"reason":"not_found"}
cancelled order.cancelled:1
```

### Errors that keep their cause
Expected outcomes above were returned as values. Unexpected failures are thrown, wrapped with context at each boundary, without discarding the original.

```js
function readConfig(text) {
  try {
    return JSON.parse(text);
  } catch (cause) {
    throw new Error('config is not valid JSON', { cause });
  }
}

function startService(name, text) {
  try {
    return readConfig(text);
  } catch (cause) {
    throw new Error(`cannot start ${name}`, { cause });
  }
}

try {
  startService('billing', '{oops');
} catch (err) {
  for (let e = err; e; e = e.cause) console.log(e.name, '-', e.message.split(' in JSON')[0]);
}
```

```output
Error - cannot start billing
Error - config is not valid JSON
SyntaxError - Expected property name or '}'
```

### Turning an architecture rule into lint
This ESLint flat configuration needs `eslint` installed and is not executed here. It forbids domain code from importing adapters.

```js
// eslint.config.js
export default [
  {
    files: ['src/domain/**/*.js'],
    rules: {
      'no-restricted-imports': ['error', {
        patterns: [{ group: ['**/adapters/**', '**/http/**'], message: 'Domain code must stay free of I/O.' }],
      }],
    },
  },
];
```

== fail
**1. ReferenceError: Cannot access 'UserService' before initialization**

Cause: Two modules import each other, and one reads the other's export while the cycle is still evaluating.

Fix: Extract the shared part into a third module, or inject the dependency. A lint rule such as `import/no-cycle` prevents the return.

**2. npm ci fails saying package.json and package-lock.json are not in sync**

Cause: Someone edited a dependency without updating the lockfile.

Fix: Run `npm install` locally and commit both files together.

**3. Works on one laptop, fails in CI**

Cause: Different Node versions, or a file name whose letter case matches only on a case-insensitive disk.

Fix: Pin the version in `engines` and a version file, and make import paths match the file names exactly.

**4. A production error says only "Error: failed"**

Cause: A `catch` block threw a new error and dropped the original.

Fix: Pass `{ cause }`, add identifiers to the log entry and log once at the boundary.

== practice
Take a single file that handles an HTTP request, applies a business rule and writes to a data store, and split it into route, service, rule and repository. Test the rule and the service with in-memory fakes. You have succeeded when the rule file has no imports of I/O libraries and its tests run without any server or database.

== real
Large repositories use workspaces to hold several packages, CODEOWNERS files to route reviews, and architecture decision records to explain choices. Risky changes ship behind feature flags so code can be merged before it is switched on, then the flag is removed. Migrations from old patterns happen gradually: a lint rule blocks new uses while existing ones are listed and whittled down. Logs are structured JSON carrying a request id, and errors are aggregated by a monitoring service with source maps so stack traces point at source lines. Dependency updates arrive as small automated pull requests, which are far easier to diagnose than a yearly leap.

== quiz
? Why pass the repository into a service instead of importing it inside?
+ The service can be tested and reused with a different implementation
- It makes the code run faster
- Imports are not allowed in services
- It lets the service ignore failures from storage
= The dependency direction then points from infrastructure to rules.
? What does `npm ci` do that makes it suitable for pipelines?
+ Installs exactly the lockfile contents and fails on disagreement with package.json
- Upgrades all packages to the newest versions
- Installs without any lockfile
- Skips dependency installation when node_modules exists
= Builds become reproducible.
? Which belongs in the domain layer?
+ The rule deciding whether a shipped order may be cancelled
- The SQL statement that updates the order
- The route parsing the request body
- The SMTP connection settings
= Domain code holds business decisions free of I/O.
? What is the value of `new Error(msg, { cause })`?
+ It adds context while keeping the original error reachable
- It suppresses the original stack
- It retries the failed operation
- It converts errors into warnings
= Each boundary can explain what it was doing without losing why it failed.
? A team wants to stop new uses of a deprecated helper. What holds best?
+ A lint rule that fails the build, with existing uses listed as temporary exceptions
- A note in the team wiki
- A comment at the top of the helper
- Asking reviewers to remember it
= Automation applies on every change without relying on memory.
