reading: The TypeScript Handbook and TSConfig reference at typescriptlang.org.

@@ 1 Types and interfaces
== why
JavaScript discovers a misspelled property or a missing field when the line runs, which may be in front of a customer. TypeScript moves a large share of those discoveries to the moment you type. It adds a description of the shape of your data and checks that every use agrees with it.

The description is also documentation that cannot silently go stale. A signature such as `charge(order: Order, currency: Currency): Promise<Receipt>` tells a reader what goes in and what comes out, and the compiler verifies the claim.

It helps to be exact about the limits. TypeScript checks your source code and then removes the types. The program that runs is ordinary JavaScript with no memory of them. A server can send anything, and no annotation will stop it. Types describe what you believe; validation at the edges is what makes the belief true.

== inside
The compiler reads your files, infers a type for each expression and checks each assignment and call for compatibility. You do not need to annotate everything: `const n = 3` is already known to be a number, in fact the literal type `3`.

Compatibility is structural. A value fits a type if it has at least the required members with compatible types. Its declared name is irrelevant, so an object never needs to say it implements an interface. There is one deliberate extra check: a fresh object literal assigned directly to a typed target may not carry unknown properties, because that is nearly always a typo.

`interface` and `type` can both describe objects. The differences are at the edges.

| Feature | `interface` | `type` |
|---|---|---|
| Object shapes | yes | yes |
| Unions such as `A` or `B` | no | yes |
| Extending | `extends` | intersection with `&` |
| Declaring the same name twice | merges the members | error |

Unions say a value is one of several things. Narrowing is how you find out which: after `typeof`, `in`, `instanceof` or a comparison on a shared literal field, the compiler knows the more specific type inside that branch. A union whose members share such a literal field is called a discriminated union, and it models states far better than a bag of optional properties.

> **Key point:** Types are erased before the program runs. You cannot write `value instanceof MyInterface`, because at runtime there is no `MyInterface` to compare with.

== diagram
type: flow
title: What happens to an annotated file
- Parse: the source becomes a syntax tree including the type annotations
- Infer: each expression receives a type from values, annotations and context
- Check: assignments and calls are compared member by member
- Report: mismatches become diagnostics with a file, line and column
- Emit: annotations and interfaces are stripped, leaving plain JavaScript

== examples
### Shapes matter, names do not
`Named` is never mentioned by the objects passed in. Each is accepted because it has a `name` that is a string.

```ts
interface Named {
  name: string;
}

function label(item: Named): string {
  return `item: ${item.name}`;
}

class Printer {
  name = 'laser';
  pages = 0;
}

const bucket = { name: 'blue', litres: 10 };
console.log(label(new Printer()));
console.log(label(bucket));
```

```output
item: laser
item: blue
```

### States as a discriminated union
Each state carries only the fields that make sense for it. Inside a `case`, those fields become available, and nothing else does.

```ts
type Upload =
  | { state: 'idle' }
  | { state: 'sending'; percent: number }
  | { state: 'done'; url: string }
  | { state: 'failed'; reason: string };

function describe(u: Upload): string {
  switch (u.state) {
    case 'idle':
      return 'waiting';
    case 'sending':
      return `${u.percent}%`;
    case 'done':
      return `stored at ${u.url}`;
    case 'failed':
      return `error: ${u.reason}`;
  }
}

const history: Upload[] = [{ state: 'idle' }, { state: 'sending', percent: 40 }, { state: 'done', url: '/f/9' }];
console.log(history.map(describe).join(' | '));
```

```output
waiting | 40% | stored at /f/9
```

### Reading two real diagnostics
This file does not compile. The output is what `tsc` prints: line and column, an error code, then the reason.

```ts
interface Config {
  host: string;
  port: number;
}

const a: Config = { host: 'db', port: 5432, ssl: true };
const b: Config = { host: 'db', port: '5432' };
```

```output
main.ts(6,45): error TS2353: Object literal may only specify known properties, and 'ssl' does not exist in type 'Config'.
main.ts(7,33): error TS2322: Type 'string' is not assignable to type 'number'.
```

== fail
**1. error TS2339: Property 'percent' does not exist on type 'Upload'.**

Cause: The property exists on only some members of the union, and the code has not narrowed to one of them.

Fix: Test the discriminant first, for example `if (u.state === 'sending')`, and read the field inside that block.

**2. error TS2741: Property 'port' is missing in type '{ host: string; }' but required in type 'Config'.**

Cause: An object was built without a required member.

Fix: Supply it, or mark it optional with `port?: number` only if the rest of the code really copes with its absence.

**3. A field typed as number holds "5" at runtime**

Cause: The data came from JSON, a form or `process.env`, and was asserted with `as`. An assertion changes what the compiler believes, not the value.

Fix: Check and convert the value where it enters, and reserve `as` for cases you can prove.

**4. error TS2322: Type 'string' is not assignable to type '"GET" | "POST"'.**

Cause: The value sat in a `let` or an object property first, so it widened to `string`.

Fix: Annotate the variable with the union type, or declare the object with `as const`.

== practice
Model a shopping basket line that is either a physical product with a weight, a download with a URL or a gift card with an amount. Write `shippingCost(line)` with a `switch` on the discriminant. It succeeds when `tsc --strict` passes, reading `line.weight` outside its case is rejected, and you can name the error that appears when a fourth kind is added without updating the function.

== real
Teams let inference work inside functions and annotate the boundaries: parameters and return types of exported functions, and the shapes of requests and responses. Types for external data are often generated from an OpenAPI or database schema so they cannot drift, or derived from a runtime validator so a single definition does both jobs. `any` is banned by lint rule, with `unknown` used when a type truly is not known yet. Reviewers treat a new `as` or a `!` as a claim that needs justification, because each one is a place where the checker has been told to stop looking. Public library types are reviewed as carefully as behaviour, since changing them breaks consumers at build time.

== quiz
? A class has `name: string` but never mentions the interface `Named`. Can it be passed where `Named` is expected?
+ Yes, because its structure has the required members
- No, it must declare implements Named
- Only if it is converted with as Named
- Only when strict mode is off
= TypeScript compares shapes, not declared names.
? What exists at runtime from `interface User { id: number }`?
+ Nothing
- A constructor function named User
- A validator that checks incoming objects
- A frozen prototype object
= Interfaces are erased during emit.
? Which needs a type alias and cannot be written as an interface?
+ A union of two object shapes
- An object with an optional field
- A shape that extends another
- A shape containing a method
= Interfaces describe one object shape, not a choice between shapes.
? Why is a discriminated union safer than `{ loading?: boolean; data?: T; error?: string }`?
+ Impossible combinations cannot be expressed and each branch exposes its own fields
- It uses less memory at runtime
- It removes the need for any checks
- It makes all fields required everywhere
= With optional flags, data and error can both be set.
? `const x = JSON.parse(text) as Order;` What does the `as Order` guarantee?
+ Nothing about the actual value
- That the text is valid JSON
- That all Order fields are present
- That wrong fields are removed
= Assertions are compile time claims only.

@@ 2 Generics and utility types
== why
Suppose you write a function that returns the first element of a list. Typed as taking `number[]`, it is useless for strings. Typed with `any`, it accepts everything and forgets what it was given, so the result has no checking at all. Generics solve this: the function declares a type parameter, a placeholder filled in separately at each call, so the relationship between input and output is preserved.

You meet generics constantly even before writing one. `Array<string>`, `Promise<User>` and `Map<string, number>` are all generic types.

Utility types come from the same idea applied to types themselves. Instead of retyping an interface for every variation, such as the version without an id for creation and the version with everything optional for updates, you derive them. When the original changes, the derived types follow.

== inside
A type parameter is like a function parameter that receives a type. In `function first<T>(items: T[]): T | undefined`, calling it with a `number[]` makes the compiler infer `T` as `number`, and the return type becomes `number | undefined`. You can pass it explicitly as `first<string>(...)`, but inference usually suffices.

Inside the function, nothing is known about `T`, so you can do little with it. A constraint, `T extends { id: number }`, narrows what callers may pass and in exchange lets the body use those members. `K extends keyof T` restricts a parameter to the property names of another type, and `T[K]` then names the type of that property.

Utility types are built from mapped and conditional types. A mapped type walks over keys and produces a new property for each.

| Utility | Result |
|---|---|
| `Partial<T>` | every property optional |
| `Required<T>` | every property required |
| `Pick<T, K>` | only the listed keys |
| `Omit<T, K>` | all keys except the listed ones |
| `Record<K, V>` | keys of K, each holding V |
| `ReturnType<F>` | what a function type returns |

All of them are shallow. `Readonly<T>` stops reassigning a top level property but does not protect a nested object. None of them does anything at runtime: `Omit` does not delete a password field from a value.

> **Key point:** A type parameter earns its place by appearing at least twice, linking one position to another. A generic used once is just a more confusing way to write `unknown`.

== diagram
type: flow
title: How one call fills in T
- Declaration: first declares a parameter T and uses it for input and result
- Call site: the argument is an array of User objects
- Inference: the compiler matches User array against T array and binds T to User
- Constraint check: User must satisfy whatever follows extends
- Result type: the call expression is now typed as User or undefined

== examples
### A generic groupBy
The key function decides the groups, while `T` keeps the element type, so the grouped items still have their properties.

```ts
function groupBy<T, K>(items: T[], key: (item: T) => K): Map<K, T[]> {
  const out = new Map<K, T[]>();
  for (const item of items) {
    const k = key(item);
    const bucket = out.get(k);
    if (bucket) bucket.push(item);
    else out.set(k, [item]);
  }
  return out;
}

const tickets = [
  { id: 1, status: 'open' as const },
  { id: 2, status: 'closed' as const },
  { id: 3, status: 'open' as const },
];

const groups = groupBy(tickets, (t) => t.status);
console.log(groups.get('open')?.map((t) => t.id).join(','), groups.get('closed')?.length);
```

```output
1,3 1
```

### Deriving shapes from one source
Creation and update payloads come from `User`. The last line shows that `Omit` changed only the type: the password is removed by the destructuring, not by the annotation.

```ts
interface User {
  id: number;
  email: string;
  name: string;
  password: string;
}

type NewUser = Omit<User, 'id'>;
type UserPatch = Partial<Pick<User, 'email' | 'name'>>;
type PublicUser = Omit<User, 'password'>;

function create(input: NewUser): User {
  return { id: 1, ...input };
}

function update(user: User, patch: UserPatch): User {
  return { ...user, ...patch };
}

function toPublic({ password, ...rest }: User): PublicUser {
  return rest;
}

const saved = update(create({ email: 'a@b.c', name: 'Al', password: 'x' }), { name: 'Alma' });
console.log(JSON.stringify(toPublic(saved)));
```

```output
{"id":1,"email":"a@b.c","name":"Alma"}
```

### What the compiler refuses
A constrained lookup returns a value that may be missing, and a read-only view may not be written to. Both mistakes are reported before anything runs.

```ts
function byId<T extends { id: number }>(items: T[], id: number): T | undefined {
  return items.find((i) => i.id === id);
}

const users: Readonly<{ id: number; name: string }>[] = [{ id: 1, name: 'Ola' }];
const found = byId(users, 1);
console.log(found.name);
users[0]!.name = 'Uma';
```

```output
main.ts(7,13): error TS18048: 'found' is possibly 'undefined'.
main.ts(8,11): error TS2540: Cannot assign to 'name' because it is a read-only property.
```

== fail
**1. error TS2339: Property 'id' does not exist on type 'T'.**

Cause: The function reads a member from an unconstrained type parameter.

Fix: Add a constraint such as `<T extends { id: number }>`.

**2. error TS2345: Argument of type 'string' is not assignable to parameter of type 'keyof User'.**

Cause: A key held in an ordinary string variable was passed where only property names are allowed.

Fix: Type the variable as `keyof User`, or check the string against a list of allowed keys and narrow it.

**3. error TS2314: Generic type 'Box<T>' requires 1 type argument(s).**

Cause: A generic interface was used without saying what it contains.

Fix: Write `Box<string>`, or give the parameter a default: `interface Box<T = unknown>`.

**4. A password appears in the API response although the return type omits it**

Cause: The full object was returned. It is structurally compatible with the narrower type, and nothing strips extra fields.

Fix: Build the response explicitly from the fields you intend to expose.

== practice
Write a `Repository<T extends { id: string }>` class with `add`, `get`, `update(id, patch: Partial<Omit<T, 'id'>>)` and `all`. Instantiate it for two different entities. It is correct when patching `id` is a compile error, a product repository rejects a user object, and `get` forces callers to handle `undefined`.

== real
Shared code is where generics pay off: API clients returning `Promise<T>`, repositories, form helpers and table components that accept rows of any shape while keeping column keys checked. Application code mostly consumes generics and derives request and response types with `Pick` and `Omit`. `Pick` is often safer than `Omit` for data leaving a system, because a newly added secret field is excluded by default instead of included. Deeply nested conditional types slow the compiler and produce unreadable errors, so experienced teams prefer a few plain types over clever machinery, and check type heavy code with `tsc --extendedDiagnostics` when builds become slow.

== quiz
? Why prefer `<T>(items: T[]) => T` over `(items: any[]) => any`?
+ The result keeps the element type, so later uses are checked
- The generic version runs faster
- The any version cannot accept numbers
- Generics validate elements at runtime
= `any` disconnects the output from the input.
? What does `T extends { length: number }` allow inside the function?
+ Reading value.length on a T
- Creating a new instance of T
- Treating T as an array with push
- Checking T with instanceof
= Only members promised by the constraint are available.
? A `secretToken` field is later added to User. Which response type stays safe without edits?
+ Pick<User, 'id' | 'name'>
- Omit<User, 'password'>
- Partial<User>
- Readonly<User>
= An allow list does not grow by itself.
? Does `Readonly<{ tags: string[] }>` stop `obj.tags.push('x')`?
+ No, the utility only makes the top level property read-only
- Yes, all nested data is frozen
- Yes, but only at runtime
- No, because arrays ignore all types
= Use `readonly string[]` for the inner array as well.
? When is a type parameter pointless?
+ When it appears in only one place in the signature
- When the function is exported
- When it has a constraint
- When the caller never writes it explicitly
= It relates nothing to anything.

@@ 3 Modules and tooling
== why
Real TypeScript lives in many files and ends up as JavaScript that some engine must load. Between your source and the running program sit a compiler configuration, a module system, type declarations for libraries and often a bundler. A large share of the frustration beginners have with TypeScript is here and not in the type system.

The central idea is that two different things happen to your code. Type checking answers whether it is consistent. Transpiling turns it into JavaScript. `tsc` can do both, while tools such as esbuild, SWC and Vite only do the second, very quickly, without checking anything. A project that relies on them and never runs `tsc --noEmit` can ship code full of type errors.

== inside
`tsconfig.json` tells the compiler which files belong to the project and how to treat them. `target` chooses the JavaScript language level of the output. `module` and `moduleResolution` describe how imports are written and found. For code Node runs directly, `nodenext` follows Node's own rules, including the requirement that relative ESM imports name the output file, so you write `./util.js` even though the source is `util.ts`. For code a bundler processes, `bundler` resolution relaxes this.

Libraries written in JavaScript need declaration files (`.d.ts`) that describe their exports without implementing them. Some packages ship their own; others have them published under the `@types` scope.

| Command | Checks types | Writes JavaScript |
|---|---|---|
| `tsc` | yes | yes |
| `tsc --noEmit` | yes | no |
| `esbuild app.ts` | no | yes |
| Vite dev server | no | yes, per file |

Because single-file transpilers cannot see other files, they cannot always tell whether an import is a type or a value. `import type` states it outright, and the `verbatimModuleSyntax` option makes the compiler require that honesty: what you write is what gets emitted, minus anything marked as a type.

> **Key point:** Path aliases in `tsconfig.json` affect only type checking and resolution by the compiler. `tsc` does not rewrite them in its output, so the runtime or bundler must understand them too.

== diagram
type: flow
title: Two jobs on the same source
- Source files: .ts modules plus declaration files for libraries
- Project selection: tsconfig decides which files and which rules apply
- Check: tsc --noEmit resolves imports and verifies types across files
- Transpile: a fast tool strips types one file at a time
- Run: Node or the browser loads JavaScript and resolves imports by its own rules

== examples
### Type imports vanish, value imports stay
`ParsedPath` is only a type, so its import leaves no trace in the output. `posix` is a real object needed at runtime.

```ts
import { posix } from 'node:path';
import type { ParsedPath } from 'node:path';

const info: ParsedPath = posix.parse('/srv/app/server.test.ts');
console.log(info.base, info.name, info.ext);
console.log(posix.join(info.dir, 'fixtures'));
```

```output
server.test.ts server.test .ts
/srv/app/fixtures
```

### Where types stop
A plugin is loaded from a path chosen at runtime, so the compiler cannot know its shape. Treating it as `unknown` and checking it keeps the rest of the program honest.

```ts
import { writeFileSync } from 'node:fs';

writeFileSync('plugin.mjs', "export const title = 'sales'; export const run = (n) => n * 2;\n");

interface Plugin {
  title: string;
  run(n: number): number;
}

function isPlugin(x: unknown): x is Plugin {
  return (
    typeof x === 'object' && x !== null &&
    'title' in x && typeof x.title === 'string' &&
    'run' in x && typeof x.run === 'function'
  );
}

const path: string = new URL('./plugin.mjs', import.meta.url).href;
const loaded: unknown = await import(path);

if (isPlugin(loaded)) console.log(loaded.title, loaded.run(21));
else console.log('not a plugin');
```

```output
sales 42
```

### Using a type only import as a value
The import keyword says the name is only for types, so constructing it is rejected.

```ts
import type { EventEmitter } from 'node:events';
const bus = new EventEmitter();
```

```output
main.ts(2,17): error TS1361: 'EventEmitter' cannot be used as a value because it was imported using 'import type'.
```

== fail
**1. error TS2307: Cannot find module './util' or its corresponding type declarations.**

Cause: The path is wrong, or the resolution mode cannot map the specifier to a file.

Fix: Check the file name and letter case, and confirm `moduleResolution` matches how the code is run.

**2. error TS2835: Relative import paths need explicit file extensions in ECMAScript imports when '--moduleResolution' is 'node16' or 'nodenext'.**

Cause: An ESM file imports `./util` without an extension.

Fix: Write `./util.js`, which refers to the file the compiler will produce.

**3. error TS7016: Could not find a declaration file for module**

Cause: The library is JavaScript and no types are installed.

Fix: Install `@types/` for that package if it exists, or add a small `declare module` file describing the functions you use.

**4. The build succeeds but the app crashes with a type mistake**

Cause: The bundler only strips types and the pipeline never runs the checker.

Fix: Add `tsc --noEmit` as a required CI step.

== practice
Create a project with `src/money.ts` exporting a type and two functions, and `src/main.ts` using them, configured with `module: nodenext` and an `outDir`. Build it, open the emitted JavaScript and find what disappeared. It works when `node dist/main.js` runs, a `check` script reports a deliberately introduced type error, and the type-only import is absent from the output.

== real
A typical application uses a fast transpiler for development and tests, and `tsc --noEmit` in CI. Configuration is shared through `extends`, with separate files for browser code and Node scripts since they see different global types. `skipLibCheck` is commonly enabled to avoid checking every dependency's declarations, at the price of missing conflicts between them. Recent Node releases can run many `.ts` files by removing type annotations, which is handy for scripts, but it performs no checking and rejects syntax that needs real transformation, such as `enum`. Source maps are generated so production stack traces name the original lines.

== quiz
? A Vite build passes although the code assigns a string to a number. Why?
+ Vite strips types without checking them
- TypeScript allows that in production builds
- The assignment is converted to a number
- Vite checks only test files
= Checking is a separate step that someone has to run.
? In nodenext ESM, how do you import `util.ts` from a sibling file?
+ from './util.js'
- from './util'
- from './util.d.ts'
- from 'util'
= The specifier must be valid for the emitted program.
? What is the purpose of a `.d.ts` file?
+ Describe the types of code without containing its implementation
- Hold compiled JavaScript
- Configure the compiler
- Store test fixtures
= Declarations let the checker understand JavaScript libraries.
? What happens to `import type { A } from './a'` in the emitted JavaScript?
+ It is removed entirely
- It becomes a require call
- It becomes a dynamic import
- It is kept as a comment that runs at load
= Nothing from it exists at runtime.
? A path alias `@app/*` type checks, but Node fails to find the module. Why?
+ tsc leaves the alias in the output and Node does not know it
- Node disallows the @ symbol
- The alias works only in strict mode
- The compiler deleted the imported file
= The runtime needs its own mapping or a bundler that applies one.

@@ 4 Strict mode and linting
== why
TypeScript can be lenient. With strictness off, `null` and `undefined` slip into every type and unannotated parameters silently become `any`. The compiler then agrees with code that will crash. Setting `"strict": true` turns on a family of checks that close those holes, and it is the difference between decoration and a safety net.

A linter covers what a type checker does not consider an error. A promise that nobody awaits is perfectly typed and almost always a bug. So is a condition that can never be false. `typescript-eslint` rules use type information to find such patterns.

Together they let a team rely on the code: when it compiles and lints cleanly, a whole class of questions no longer needs to be asked in review.

== inside
`strict` is an umbrella. `strictNullChecks` makes `null` and `undefined` separate types that must be handled. The compiler follows your control flow, so after `if (x === undefined) return;` it treats `x` as defined. `noImplicitAny` reports places where no type could be inferred. `strictPropertyInitialization` requires class fields to be assigned by the end of the constructor. `useUnknownInCatchVariables` types a caught value as `unknown`, because JavaScript can throw anything.

Some useful checks are not part of `strict` and are enabled individually.

| Option or rule | Catches |
|---|---|
| `noUncheckedIndexedAccess` | `arr[i]` used as though it always exists |
| `exactOptionalPropertyTypes` | writing `undefined` into an optional property |
| `noImplicitOverride` | accidental overriding in subclasses |
| `no-floating-promises` (lint) | ignored promise rejections |
| `no-explicit-any` (lint) | opting out of checking |

`any` is contagious. A value of type `any` can be passed anywhere and everything derived from it is unchecked. `unknown` is the safe counterpart: it accepts any value but permits no operation until you narrow it.

The non-null assertion `x!` removes `undefined` from a type without any runtime test. If you are wrong, the program fails at the next property access exactly as it would have in JavaScript.

> **Key point:** Turning strictness on in an old codebase is best done in slices: one flag or one folder at a time, with a rule that new files must be strict.

== diagram
type: flow
title: Narrowing along the control flow
- Start: the variable has type User or undefined
- Guard: an if statement returns early when it is undefined
- After the guard: the compiler now types it as User
- Branch on a field: a further check narrows the value again
- Join: where branches meet the types are combined

== examples
### Two errors strict mode reports
A map lookup may find nothing, and a parameter without a type has no usable information.

```ts
const owners = new Map<number, string>([[1, 'ada']]);
const owner = owners.get(2);
console.log(owner.toUpperCase());
function greet(who) { return 'hi ' + who; }
```

```output
main.ts(3,13): error TS18048: 'owner' is possibly 'undefined'.
main.ts(4,16): error TS7006: Parameter 'who' implicitly has an 'any' type.
```

### Handling an unknown thrown value
Anything can be thrown, so the handler narrows before it reads a property.

```ts
function explain(err: unknown): string {
  if (err instanceof Error) return `Error: ${err.message}`;
  if (typeof err === 'string') return `string: ${err}`;
  return 'unrecognised failure';
}

for (const thrower of [
  () => { throw new Error('disk full'); },
  () => { throw 'quota'; },
  () => { throw { code: 7 }; },
]) {
  try {
    thrower();
  } catch (err) {
    console.log(explain(err));
  }
}
```

```output
Error: disk full
string: quota
unrecognised failure
```

### Making a forgotten case a compile error
A third shape was added to the union and `area` was not updated. The `never` assignment turns that omission into a diagnostic naming the missing type.

```ts
interface Circle { kind: 'circle'; r: number }
interface Square { kind: 'square'; side: number }
interface Triangle { kind: 'triangle'; base: number; height: number }
type Shape = Circle | Square | Triangle;

function area(shape: Shape): number {
  switch (shape.kind) {
    case 'circle':
      return Math.PI * shape.r ** 2;
    case 'square':
      return shape.side ** 2;
    default: {
      const unreachable: never = shape;
      return unreachable;
    }
  }
}
```

```output
main.ts(13,13): error TS2322: Type 'Triangle' is not assignable to type 'never'.
```

== fail
**1. error TS2564: Property 'db' has no initializer and is not definitely assigned in the constructor.**

Cause: A class field is declared but set later, for example by an `init` method.

Fix: Assign it in the constructor, make its type include `undefined`, or restructure so an instance cannot exist before it is ready.

**2. error TS18046: 'err' is of type 'unknown'.**

Cause: A `catch` block reads `err.message` directly.

Fix: Narrow with `err instanceof Error` first.

**3. TypeError at runtime right after a line containing !**

Cause: A non-null assertion claimed a value existed and it did not.

Fix: Replace the assertion with a check that throws a descriptive error, so the failure says what was missing.

**4. An async call fails silently and nothing in the types complained**

Cause: A promise was created and neither awaited nor given a `catch`.

Fix: Enable `@typescript-eslint/no-floating-promises` with type-aware linting, then await the call or handle it.

== practice
Take a small file written without types, containing a class, a lookup and a `try` block, and compile it with `--strict`. Fix every diagnostic without using `any`, `!` or `as`. You are done when the compiler is silent and you can trigger each handled case, including the missing record, from a test input.

== real
New projects start with `strict` and usually add `noUncheckedIndexedAccess`. Linting runs in the editor and again in CI, using a flat config that includes the type-checked presets from `typescript-eslint` with `projectService` so rules can consult types. Legacy code is migrated with a checked-in list of files still exempt, which may only shrink. Suppressions use `@ts-expect-error` with a reason, not `@ts-ignore`, because the former complains once the underlying problem is gone. Formatting is left to a formatter so lint results stay about behaviour. Teams measure progress by counting remaining `any` uses over time.

== quiz
? What does `unknown` require that `any` does not?
+ Narrowing before the value can be used
- An explicit cast when assigning a value to it
- A runtime library
- Strict mode to be disabled
= Anything can be stored in it, but operations need proof.
? Which statement about `value!` is true?
+ It silences the checker and performs no runtime test
- It throws a clear error if value is missing
- It converts undefined to null
- It freezes the value
= The assertion is erased from the output.
? Why are caught errors typed as unknown under strict settings?
+ JavaScript allows throwing any value, not only Error objects
- Errors lose their type when thrown
- catch blocks run without type information
- Node converts errors to strings
= A library may throw a string or a plain object.
? An exhaustive switch assigns the value to `never` in default. What triggers an error?
+ A new union member that no case handles
- A case listed twice with the same body
- Calling the function with a valid member
- Removing the default branch at runtime
= The leftover type is not assignable to never.
? Which problem needs a linter because the type checker accepts it?
+ A rejected promise that nobody handles
- Assigning a string to a number
- Reading a missing property
- Passing too few arguments
= Ignoring a promise is legal TypeScript.

@@ 5 Async patterns
== why
Asynchronous code is where JavaScript programs most often go wrong, and types can remove a surprising amount of that risk. A function declared to return `Promise<User>` cannot be treated as a `User` by accident, and a result type that lists its failure cases forces the caller to deal with them.

What types cannot do is equally important. A promise type says what a success looks like. It says nothing about how it can fail, how long it takes or whether it can be cancelled. Those are design decisions that you express yourself.

The patterns here (running work concurrently with accurate types, representing expected failures as values, and passing cancellation through layers) are what separate a script that works on a good day from code that behaves when a dependency is slow.

== inside
An `async` function always returns a promise. Returning a `User` from it produces `Promise<User>`, and `await` unwraps it again. The utility type `Awaited<T>` performs the same unwrapping at the type level, including nested promises, which is handy with `ReturnType` when you need the data type of a function you did not write.

`Promise.all` is typed to preserve positions: given a tuple of different promises it returns a tuple of their results in the same order, so destructuring keeps each type. `Promise.allSettled` returns `PromiseSettledResult<T>` entries, a discriminated union on `status`, so you must check before reading `value`.

Rejections are untyped. There is no `throws` clause, and a `catch` receives `unknown`. When a failure is an ordinary part of the domain, such as "card declined", many teams return a union instead.

| Failure | Represent as |
|---|---|
| Expected business outcome | a member of a result union |
| Bug or broken infrastructure | a thrown error |
| Caller gave up | rejection from an `AbortSignal` |
| One of many independent tasks | `allSettled` entry |

Cancellation is cooperative. An `AbortController` sets a flag and fires an event; the operation has to listen. Passing the same signal down to every `fetch` is what makes one timeout stop a whole chain.

> **Key point:** `async` changes a function's return type even if it never awaits anything, and callers must then treat its result and its errors as asynchronous.

== diagram
type: flow
title: A request with a deadline
- Caller creates a signal: a timeout of a fixed number of milliseconds
- Service function: accepts the signal and passes it on
- Operations: each one subscribes to the abort event
- Deadline passes: the signal fires and pending promises reject
- Caller maps the outcome: success, known failure or cancellation

== examples
### Concurrent work that keeps its types
Each position of the tuple keeps its own type, so `total.toFixed` and `user.name` are both checked.

```ts
const fetchUser = async () => ({ id: 1, name: 'Ines' });
const fetchTotal = async () => 42.5;

type User = Awaited<ReturnType<typeof fetchUser>>;

const [user, total]: [User, number] = await Promise.all([fetchUser(), fetchTotal()]);
console.log(user.name, total.toFixed(2));

const settled = await Promise.allSettled([fetchTotal(), Promise.reject(new Error('timeout'))]);
for (const s of settled) {
  console.log(s.status === 'fulfilled' ? `value ${s.value}` : `reason ${s.reason.message}`);
}
```

```output
Ines 42.50
value 42.5
reason timeout
```

### A result type and a cancellable operation
The declined payment is a return value the caller must inspect. The abort is a rejection, because giving up is not a property of the payment.

```ts
type ChargeResult =
  | { ok: true; receipt: string }
  | { ok: false; reason: 'declined' | 'expired' };

function charge(cents: number, signal: AbortSignal): Promise<ChargeResult> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      resolve(cents > 10_000 ? { ok: false, reason: 'declined' } : { ok: true, receipt: `r-${cents}` });
    }, cents > 50_000 ? 500 : 10);
    signal.addEventListener('abort', () => {
      clearTimeout(timer);
      reject(signal.reason);
    }, { once: true });
  });
}

for (const cents of [500, 20_000, 90_000]) {
  try {
    const result = await charge(cents, AbortSignal.timeout(100));
    console.log(result.ok ? result.receipt : result.reason);
  } catch (err) {
    console.log(err instanceof Error ? err.name : err);
  }
}
```

```output
r-500
declined
TimeoutError
```

### The forgotten await
The compiler knows the value is still a promise, so the property access is rejected.

```ts
interface User { name: string }
async function loadUser(): Promise<User> {
  return { name: 'Kai' };
}
const user = loadUser();
console.log(user.name);
```

```output
main.ts(6,18): error TS2339: Property 'name' does not exist on type 'Promise<User>'.
```

== fail
**1. error TS1064: The return type of an async function or method must be the global Promise<T> type.**

Cause: An `async` function is annotated as returning `User` instead of a promise of it.

Fix: Write `Promise<User>`.

**2. A condition on an async check is always true**

Cause: `if (isAllowed(user))` tests the promise object, which is truthy. The compiler reports some cases with TS2801, and the lint rule `no-misused-promises` covers more.

Fix: `if (await isAllowed(user))`.

**3. error TS2339: Property 'value' does not exist on type 'PromiseSettledResult<number>'.**

Cause: A settled entry was read without checking which kind it is.

Fix: Test `status === 'fulfilled'` first.

**4. The caller timed out but the work carried on and wrote to the database**

Cause: The timeout used `Promise.race`, which stops waiting without stopping the operation.

Fix: Pass an `AbortSignal` into the operation and have it check the signal before each side effect.

== practice
Write `loadDashboard(signal)` that fetches three fake sources concurrently, where one is optional. Return a result union: success with the optional part possibly `null`, or failure naming the required source. It passes when a failing optional source still yields success, a failing required one is reported by name, and aborting rejects promptly without leaving timers running.

== real
Services give every inbound request a deadline and propagate its signal to database and HTTP calls so abandoned work stops consuming capacity. Concurrency over lists is bounded by a small pool. Result unions appear at domain boundaries while unexpected errors bubble to one handler that logs them with a request id and returns a generic reply. Background jobs are written to be safe when run twice, because retries and restarts are certain to happen. Type-aware lint rules for floating and misused promises are usually treated as errors and not warnings, since the failures they prevent are intermittent and hard to reproduce.

== quiz
? What is `Awaited<Promise<Promise<string>>>`?
+ string
- Promise<string>
- Promise<Promise<string>>
- unknown
= It unwraps recursively, as await does.
? A function may reject with several error classes. What does its return type say about them?
+ Nothing, rejection types are not tracked
- They appear as a union after the promise type
- They are listed in a throws clause
- The compiler infers them into the catch variable
= That gap is why expected failures are often returned.
? Given `const [a, b] = await Promise.all([getNumber(), getName()])`, what are the types?
+ a is number and b is string
- Both are number or string
- Both are unknown
- a is string and b is number
= Tuple positions are preserved.
? Why does `Promise.race` with a timer not cancel a slow request?
+ It only settles early; the request itself has not been told to stop
- race waits for all inputs before settling
- Timers cannot run alongside requests
- The loser is rejected and therefore restarted
= Cancellation needs a signal the operation observes.
? Which outcome fits a result union best?
+ The requested username is already taken
- The code called a method on undefined
- The process ran out of memory
- A programmer passed the wrong argument type
= It is a normal answer the caller must handle.
@@ 6 Testing with Vitest
== why
The type checker proves that pieces fit together. It cannot prove that a discount is calculated correctly or that a retry stops after three attempts. Tests cover behaviour, types cover shapes, and a healthy TypeScript project needs both.

Vitest is a test runner that understands TypeScript and ESM with almost no setup, because it transforms files with the same pipeline as Vite. Its API resembles Jest's, so `describe`, `it`, `expect` and mocks will look familiar.

There is one point that surprises people. Vitest removes types to run tests and does not check them. A test file with a type error still runs and may pass. Checking is a separate command, and type-level expectations have their own mechanism.

== inside
Vitest finds files such as `*.test.ts`, transforms each through Vite, and executes them in worker processes or threads. During collection it registers suites and tests, then runs hooks and bodies. In watch mode it uses the module graph to rerun only the tests affected by a change.

Typed test doubles come from the signature you give them. `vi.fn<(to: string) => Promise<void>>()` creates a mock whose arguments and return value are checked, so a fake that drifts from the real function stops compiling. `vi.mock` replaces a whole module and is hoisted above the imports. Because of that hoisting, its factory cannot use ordinary variables declared in the file; `vi.hoisted` exists for that.

| Need | Tool |
|---|---|
| Record calls to a callback | `vi.fn()` |
| Watch a method on a real object | `vi.spyOn(obj, 'method')` |
| Control timers and dates | `vi.useFakeTimers()` |
| Replace an imported module | `vi.mock(path)` |
| Assert on a type | `expectTypeOf(value)` |
| Check all types | `tsc --noEmit` |

Dependency injection often removes the need for module mocking. If a function receives an object satisfying a small interface, the test passes a plain object, and the compiler confirms the fake is complete.

> **Key point:** A green Vitest run says nothing about type errors. Run the type checker in the same pipeline, over test files too.

== diagram
type: flow
title: What happens on vitest run
- Collect files: patterns pick out the test files
- Transform: types are stripped by the Vite pipeline without being checked
- Register: describe and it record the suites
- Execute: hooks and test bodies run in isolated workers
- Report: failures show expected and received values with source locations

== examples
### A typed Vitest suite
This needs `npm i -D vitest` and is run with `npx vitest run`, so it has no output here. The mock's generic keeps the fake in step with the real signature.

```ts
import { describe, it, expect, vi } from 'vitest';
import { sendReminders, type Mailer } from './reminders.js';

describe('sendReminders', () => {
  it('mails only overdue invoices', async () => {
    const send = vi.fn<Mailer['send']>().mockResolvedValue(undefined);
    const count = await sendReminders(
      [{ email: 'a@x.test', dueDay: 1 }, { email: 'b@x.test', dueDay: 9 }],
      5,
      { send },
    );
    expect(count).toBe(1);
    expect(send).toHaveBeenCalledExactlyOnceWith('a@x.test', 'Your invoice is overdue');
  });

  it('propagates a mail failure', async () => {
    const send = vi.fn<Mailer['send']>().mockRejectedValue(new Error('smtp down'));
    await expect(sendReminders([{ email: 'a@x.test', dueDay: 1 }], 5, { send })).rejects.toThrow('smtp down');
  });
});
```

### The same test with a hand written fake
Without any library, an object that satisfies the interface records what it was asked to do.

```ts
import assert from 'node:assert';

interface Mailer {
  send(to: string, subject: string): Promise<void>;
}
interface Invoice {
  email: string;
  dueDay: number;
}

async function sendReminders(invoices: Invoice[], today: number, mailer: Mailer): Promise<number> {
  const overdue = invoices.filter((i) => i.dueDay < today);
  for (const i of overdue) await mailer.send(i.email, 'Your invoice is overdue');
  return overdue.length;
}

const calls: string[] = [];
const fake: Mailer = { send: async (to) => { calls.push(to); } };

const count = await sendReminders([{ email: 'a@x.test', dueDay: 1 }, { email: 'b@x.test', dueDay: 5 }], 5, fake);
assert.deepStrictEqual(calls, ['a@x.test']);
console.log('passed', count, calls.join());
```

```output
passed 1 a@x.test
```

### Testing a type itself
`@ts-expect-error` asserts that the next line must fail to compile. Here the second directive sits above a line that is valid, so the compiler reports that the expectation was not met.

```ts
type Currency = 'EUR' | 'USD';
function format(cents: number, currency: Currency): string {
  return `${(cents / 100).toFixed(2)} ${currency}`;
}

// @ts-expect-error unsupported currency must not compile
format(100, 'GBP');

// @ts-expect-error this one is wrong: USD is allowed
format(100, 'USD');
```

```output
main.ts(9,1): error TS2578: Unused '@ts-expect-error' directive.
```

== fail
**1. ReferenceError: document is not defined**

Cause: Component or DOM tests run in the default Node environment.

Fix: Install `jsdom` or `happy-dom` and set `test.environment` in the Vitest configuration, or add the environment comment at the top of the file.

**2. Tests pass while tsc reports errors in them**

Cause: Vitest transpiles without type checking.

Fix: Add `tsc --noEmit` to CI with test files included in the project.

**3. ReferenceError: Cannot access 'fakeSend' before initialization**

Cause: A `vi.mock` factory refers to a variable declared below it in the source, and hoisting moved the mock above that declaration.

Fix: Create the value with `vi.hoisted(() => vi.fn())`.

**4. Tests pass alone and fail together**

Cause: Mocks, fake timers or module state leak from one test to the next.

Fix: Reset in `afterEach` with `vi.restoreAllMocks()` and `vi.useRealTimers()`, and build fresh state per test.

== practice
Write a `retry(fn, attempts, delayMs)` function and test it with fake timers and a typed mock that fails twice then succeeds. The suite is good when it runs in milliseconds, asserts the number of calls, covers the case where every attempt fails, and breaks if you change the attempt limit by one.

== real
Projects keep unit tests beside the code and slower integration tests in their own folder or Vitest project, with separate environments for browser and server code. CI runs lint, type check and tests as separate steps so a failure says which contract broke. HTTP dependencies are faked at the network level with tools such as Mock Service Worker, which keeps the client code under test unmodified. Libraries with complicated public types write type tests too, since a change that widens a return type can break consumers while every runtime test still passes. Snapshot tests are used sparingly, because large snapshots get approved without being read.

== quiz
? A test file assigns a string to a number variable. What does `vitest run` do by default?
+ Runs the test, because types are stripped and not checked
- Fails the run with a TS2322 diagnostic
- Skips that file
- Converts the string to a number
= Only the type checker reports it.
? What does `// @ts-expect-error` do on a line that compiles cleanly?
+ Produces an error saying the directive is unused
- Nothing at all
- Disables checking for the rest of the file
- Makes the line throw at runtime
= That is what makes it usable as a type assertion.
? Why give `vi.fn` a function type?
+ The compiler then checks the fake against the real signature
- The mock runs faster
- It makes the mock call the real function
- It is required for the mock to record calls
= Drift between fake and real code becomes visible.
? When is injecting a dependency preferable to `vi.mock`?
+ When you can pass a small interface as a parameter, making the fake explicit
- When the dependency is used by no code
- When you want the real network call
- Never, module mocking is always better
= Nothing needs to be hoisted or restored.
? Which step belongs in CI to catch type errors in tests?
+ tsc --noEmit
- vitest --coverage
- vite build only
- npm ci
= Installing and bundling do not verify types.

@@ 7 Node.js integration
== why
TypeScript on the server means typing things the language did not create: the process environment, the file system, streams, sockets and HTTP requests. Node is written in JavaScript and C++, and its types come from the separately installed `@types/node` package.

That boundary is where server bugs live. Environment variables are strings or missing. Request bodies are whatever the client chose to send. A file may not contain what you expect. Types alone will happily let you assert otherwise, so good Node code in TypeScript checks at the edge and passes well typed values inward.

Getting the module setup right matters as much. A server that type checks and then fails to start with an import error is a common first experience.

== inside
`@types/node` declares globals such as `process` and `Buffer` and modules such as `node:fs`. Its major version should match the Node version you deploy, otherwise the compiler may allow an API your runtime lacks.

Whether a `.ts` file becomes ESM or CommonJS under `module: nodenext` follows Node's rule: the nearest `package.json` `type` field, or the `.mts` and `.cts` extensions. The compiler checks imports accordingly.

`process.env` is typed as a dictionary of `string | undefined`. The sensible pattern is one function that reads it at startup, validates, converts and returns a typed configuration object. If something is wrong, the process exits immediately with a clear message, not hours later inside a request.

| Value at the boundary | Type to start with |
|---|---|
| `process.env.X` | `string` or `undefined` |
| parsed JSON | `unknown` (assign it explicitly) |
| `req.url` | `string` or `undefined` |
| `req.headers['x-id']` | `string`, `string[]` or `undefined` |
| caught error | `unknown` |

For file system errors, Node attaches a `code` such as `ENOENT`. The plain `Error` type does not declare it, so narrow with `'code' in err` before comparing.

> **Key point:** `JSON.parse` returns `any`, which disables checking for everything derived from it. Assign the result to `unknown` to force a real check.

== diagram
type: layers
title: A typed Node service from outside in
- Operating system inputs: environment variables, files and sockets carry text and bytes
- Boundary code: parses and validates into known shapes
- Application logic: works only with checked types
- Outputs: responses and logs are built from explicit fields

== examples
### Configuration that fails early
The loader accepts a source object, which also makes it easy to test.

```ts
interface Config {
  port: number;
  databaseUrl: string;
  debug: boolean;
}

function loadConfig(env: Record<string, string | undefined>): Config {
  const port = Number(env.PORT ?? '3000');
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error(`invalid PORT: ${env.PORT}`);
  if (!env.DATABASE_URL) throw new Error('DATABASE_URL is required');
  return { port, databaseUrl: env.DATABASE_URL, debug: env.DEBUG === 'true' };
}

console.log(JSON.stringify(loadConfig({ DATABASE_URL: 'postgres://db/app', DEBUG: 'false' })));
for (const env of [{ PORT: 'abc', DATABASE_URL: 'x' }, {}]) {
  try {
    loadConfig(env);
  } catch (err) {
    if (err instanceof Error) console.log(err.message);
  }
}
```

```output
{"port":3000,"databaseUrl":"postgres://db/app","debug":false}
invalid PORT: abc
DATABASE_URL is required
```

### A small typed HTTP endpoint
The body is collected from the request stream, parsed into `unknown` and checked before use.

```ts
import { createServer, type IncomingMessage } from 'node:http';
import type { AddressInfo } from 'node:net';

async function readJson(req: IncomingMessage): Promise<unknown> {
  let text = '';
  for await (const chunk of req) text += chunk;
  return JSON.parse(text);
}

const isOrder = (x: unknown): x is { qty: number } =>
  typeof x === 'object' && x !== null && 'qty' in x && typeof x.qty === 'number';

const server = createServer(async (req, res) => {
  const body = await readJson(req).catch(() => undefined);
  res.statusCode = isOrder(body) ? 201 : 400;
  res.end(isOrder(body) ? `accepted ${body.qty}` : 'bad order');
});

server.listen(0, async () => {
  const { port } = server.address() as AddressInfo;
  for (const body of ['{"qty":3}', '{"qty":"3"}', 'not json']) {
    const res = await fetch(`http://127.0.0.1:${port}`, { method: 'POST', body });
    console.log(res.status, await res.text());
  }
  server.close();
});
```

```output
201 accepted 3
400 bad order
400 bad order
```

### Environment values are not numbers
Assigning the raw variable to a number is refused, with the reason spelled out on the indented line.

```ts
const port: number = process.env.PORT;
```

```output
main.ts(1,7): error TS2322: Type 'string | undefined' is not assignable to type 'number'.
  Type 'undefined' is not assignable to type 'number'.
```

== fail
**1. error TS2580: Cannot find name 'process'. Do you need to install type definitions for node?**

Cause: `@types/node` is missing or excluded by the `types` setting.

Fix: `npm i -D @types/node` and include `"node"` in `types` if that list is set.

**2. ReferenceError: exports is not defined in ES module scope**

Cause: The compiler emitted CommonJS while `package.json` declares `"type": "module"`, usually because `module` is set to `commonjs`.

Fix: Use `"module": "nodenext"` so output follows the package type.

**3. Error [ERR_MODULE_NOT_FOUND] when starting the built server**

Cause: Relative imports lack `.js`, or path aliases remain in the output.

Fix: Use full relative specifiers and resolve aliases with Node's `imports` field or a bundler.

**4. The server crashes on a malformed request**

Cause: `JSON.parse` threw inside an async handler with no `catch`, producing an unhandled rejection.

Fix: Catch at the boundary and answer 400.

== practice
Write a command line tool that reads a JSON file path from `process.argv`, validates an array of `{ name, minutes }` records and prints the total. It is complete when a missing file, invalid JSON and a wrong field type each print a different one-line message and set a non-zero `process.exitCode`, while a good file prints the sum.

== real
Production services validate configuration on startup with a schema library and log which keys were loaded without printing secrets. Frameworks such as Express, Fastify or NestJS add their own types, but request bodies still need runtime validation. Images are built in stages: compile with development dependencies, then copy the output and production dependencies only. Handlers for `SIGTERM` stop accepting connections and finish in-flight work before exiting. The deployed Node version, `@types/node` and the compiler `target` are kept aligned, and checked in CI on that same version.

== quiz
? What is the declared type of `process.env.API_KEY`?
+ string | undefined
- string
- any
- unknown
= A variable may simply not be set.
? Why annotate the result of `JSON.parse` as unknown?
+ Otherwise it is any and nothing derived from it is checked
- unknown parses faster
- JSON.parse throws without an annotation
- It validates the structure automatically
= `unknown` forces narrowing before use.
? What should happen when a required setting is missing?
+ Fail at startup with a message naming it
- Use an empty string and continue
- Wait for the first request and return 500
- Assert it with ! to satisfy the compiler
= Early failure is visible during deployment.
? Why match the major version of @types/node to the runtime?
+ So the compiler does not approve APIs your Node lacks
- The types are executed by Node
- Otherwise ESM cannot be used
- npm refuses to install mismatches
= Types describe the API surface you are checked against.
? Which check safely finds a missing file error?
+ err instanceof Error && 'code' in err && err.code === 'ENOENT'
- err.code === 'ENOENT' on the unknown value directly
- err === 'ENOENT'
- typeof err === 'ENOENT'
= The caught value must be narrowed before reading `code`.

@@ 8 React + TypeScript
== why
A React component is a function of its props. Without types, a parent can pass the wrong prop, misspell one or forget a required callback, and the result is a blank area of the screen. TypeScript turns the component's inputs into a checked contract that the editor completes as you type.

Types also help with state. A component that loads data is idle, loading, failed or ready, and a union describes that far better than three independent booleans, two of which can contradict each other.

The learning curve is mostly about knowing which React types to reach for and when to let inference do the work.

== inside
JSX such as `<Button label="Save" />` is checked like a function call: the attributes are collected into a props object and compared with the parameter type of `Button`. Extra, missing or mistyped props are compile errors. The `@types/react` package supplies the types, including every HTML attribute for built-in elements.

Files containing JSX use the `.tsx` extension, and `jsx` in `tsconfig.json` is normally `react-jsx`.

| Need | Type |
|---|---|
| Anything renderable as children | `React.ReactNode` |
| All attributes of a native button | `React.ComponentProps<'button'>` |
| Change event of an input | `React.ChangeEvent<HTMLInputElement>` |
| Submit event of a form | `React.FormEvent<HTMLFormElement>` |
| Ref to a DOM input | `useRef<HTMLInputElement>(null)` |
| State that starts empty | `useState<User \| null>(null)` |

Inference covers much of it. `useState(0)` is a number, and an inline `onChange` handler already knows its event type from the element. You supply a type argument when the initial value does not show the full range, as with `null` or an empty array.

Generic components keep relationships between props. A `List<T>` taking `items: T[]` and `render: (item: T) => ReactNode` gives `render` a precisely typed argument.

> **Key point:** Typed props check the code that renders a component. They do not check data arriving from a server, which still needs validation before it becomes a prop.

== diagram
type: flow
title: Checking a JSX element
- Write the element: attributes and children are listed in JSX
- Collect props: the compiler forms an object from them
- Compare: the object is checked against the component's parameter type
- Emit: the types disappear and calls to the JSX runtime remain
- Render: React calls the component with the props object

== examples
These examples are bundled without type checking here, so they show behaviour. Run `tsc --noEmit` in a project to check them.

### Extending a native button
The component accepts every button attribute plus its own `tone`, and passes the rest through.

```tsx
import type { ComponentProps } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

type ButtonProps = ComponentProps<'button'> & { tone?: 'primary' | 'danger' };

function Button({ tone = 'primary', className, ...rest }: ButtonProps) {
  return <button type="button" className={[tone, className].filter(Boolean).join(' ')} {...rest} />;
}

console.log(renderToStaticMarkup(<Button>Save</Button>));
console.log(renderToStaticMarkup(<Button tone="danger" className="wide" disabled>Delete</Button>));
```

```output
<button type="button" class="primary">Save</button>
<button type="button" class="danger wide" disabled="">Delete</button>
```

### A generic list
`T` is inferred from `items`, so inside `render` the compiler knows each book has a `title`.

```tsx
import type { ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

interface ListProps<T> {
  items: T[];
  getKey: (item: T) => string;
  render: (item: T) => ReactNode;
  empty?: ReactNode;
}

function List<T>({ items, getKey, render, empty = <p>Nothing here</p> }: ListProps<T>) {
  if (items.length === 0) return empty;
  return <ul>{items.map((item) => <li key={getKey(item)}>{render(item)}</li>)}</ul>;
}

const books = [{ isbn: '1', title: 'Dune' }, { isbn: '2', title: 'Emma' }];
console.log(renderToStaticMarkup(<List items={books} getKey={(b) => b.isbn} render={(b) => b.title} />));
console.log(renderToStaticMarkup(<List items={[] as typeof books} getKey={(b) => b.isbn} render={(b) => b.title} />));
```

```output
<ul><li>Dune</li><li>Emma</li></ul>
<p>Nothing here</p>
```

### View state as a union
Each branch reads only the data that exists in that state, and there is no way to express "loading with an error".

```tsx
import { renderToStaticMarkup } from 'react-dom/server';

type State =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; users: string[] };

function Users({ state }: { state: State }) {
  switch (state.status) {
    case 'loading':
      return <p>Loading</p>;
    case 'error':
      return <p role="alert">{state.message}</p>;
    case 'ready':
      return <p>{state.users.join(', ')}</p>;
  }
}

const states: State[] = [
  { status: 'loading' },
  { status: 'error', message: 'Offline' },
  { status: 'ready', users: ['Ann', 'Bob'] },
];
for (const state of states) console.log(renderToStaticMarkup(<Users state={state} />));
```

```output
<p>Loading</p>
<p role="alert">Offline</p>
<p>Ann, Bob</p>
```

== fail
**1. error TS2741: Property 'label' is missing in type '{}' but required in type 'Props'.**

Cause: A required prop was not passed.

Fix: Pass it, or make it optional with a default in the destructuring.

**2. error TS2345: Argument of type 'User' is not assignable to parameter of type 'SetStateAction<null>'.**

Cause: `useState(null)` inferred the state type as only `null`.

Fix: Declare the range: `useState<User | null>(null)`.

**3. error TS18047: 'inputRef.current' is possibly 'null'.**

Cause: A ref is empty until React attaches the element.

Fix: Use `inputRef.current?.focus()`, or check it inside an effect or handler.

**4. error TS17004: Cannot use JSX unless the '--jsx' flag is provided.**

Cause: The compiler configuration does not say how to treat JSX.

Fix: Set `"jsx": "react-jsx"` and use the `.tsx` extension.

== practice
Build a typed `Select<T>` component taking `options: T[]`, `value: T | null`, `getLabel` and `onChange: (next: T) => void`. Use it for countries and for currencies. It is correct when `tsc --noEmit` passes, passing a currency as the value of the country select is an error, and no `any` or `as` is needed in the parent.

== real
Design system components extend `ComponentProps` of the element they wrap so that accessibility and test attributes keep working. Mutually exclusive props, such as a link with `href` or a button with `onClick`, are modelled as a union. Server data is validated with a schema and its inferred type flows into components. Teams usually write components as plain functions with typed parameters instead of `React.FC`, which keeps generics simple. A type check step runs in CI because the development server does not report type errors by itself.

== quiz
? When do you need to write the type argument of useState?
+ When the initial value does not show every type the state will hold
- Every time, inference does not work with hooks
- Only for numbers
- Only in production builds
= `null` and `[]` are the usual cases.
? Which type accepts strings, elements, arrays and null as children?
+ React.ReactNode
- JSX.Element
- string
- HTMLElement
= `ReactNode` covers everything React can render.
? A dev server shows no errors although a required prop is missing. Why?
+ It strips types without checking them
- React makes missing props optional
- TypeScript ignores JSX
- The prop is filled with an empty string
= Run the compiler separately.
? What is gained by `ComponentProps<'input'> & { label: string }`?
+ The component accepts all native input attributes in addition to its own prop
- The input validates its value at runtime
- The label prop becomes optional
- The component can only render an input once
= Native attributes are typed without listing them.
? Why model view state as a union?
+ Contradictory combinations cannot be constructed
- It makes React batch the updates
- It removes the need for useState
- It fetches data automatically
= Each status carries exactly its own fields.

@@ 9 API client patterns
== why
An API call is where your carefully typed program meets data it does not control. Writing `(await res.json()) as User` compiles, and if the backend renames a field, the failure appears far away as `undefined` in some component, with nothing pointing at the request.

A good client layer gives three guarantees. Data that reaches the application has been checked against a description. Every failure arrives in a form the caller can distinguish: the network was down, the server refused, or the reply had the wrong shape. And the knowledge of URLs, headers and timeouts lives in one place.

This is a small amount of code that pays back every time the other side changes.

== inside
`Response.json()` is typed as `Promise<any>`, so TypeScript trusts whatever you say next. The fix is a runtime schema. With the Zod library you declare the shape once as a value, call `safeParse` on the data, and derive the static type from the same declaration with `z.infer`. The validator and the type cannot disagree.

A generic request function takes the schema as a parameter. Its type argument is inferred from the schema, so `request(userSchema, '/users/1')` returns a result whose data is a `User` without any annotation.

| Layer | Responsibility |
|---|---|
| Transport | base URL, headers, timeout, retries |
| Status handling | turn non-2xx replies into typed failures |
| Validation | parse the body against a schema |
| Domain functions | `getUser(id)`, `createOrder(input)` |

Failures are modelled as a discriminated union on `kind`. A caller can then show "try again" for network trouble, a specific message for a 404 and raise an alarm for a shape mismatch, which usually means a deployment went wrong.

By default a Zod object schema drops unknown keys from the parsed result, so a server adding a field does not break older clients.

> **Key point:** A generic such as `get<T>(url)` with no runtime argument is only a type assertion in disguise. `T` must come from something that actually inspects the data.

== diagram
type: flow
title: From URL to trusted data
- Call a domain function: the caller asks for a user by id
- Send: the transport adds headers and a timeout signal
- Check status: a failure reply becomes an http result
- Parse body: the schema accepts or rejects the data
- Return: success carries data whose type comes from the schema

== examples
These examples use the `zod` package.

### One schema, both jobs
`User` is derived from the schema. The second input is rejected, and the issue path names the wrong field.

```ts
import { z } from 'zod';

const userSchema = z.object({ id: z.number(), email: z.string() });
type User = z.infer<typeof userSchema>;

for (const input of [{ id: 1, email: 'a@b.c', admin: true }, { id: '2', email: 'd@e.f' }]) {
  const result = userSchema.safeParse(input);
  if (result.success) {
    const user: User = result.data;
    console.log('ok', JSON.stringify(user));
  } else {
    console.log('bad', result.error.issues.map((i) => i.path.join('.')).join());
  }
}
```

```output
ok {"id":1,"email":"a@b.c"}
bad id
```

### A generic request function
The local server returns a good user, a missing one and a broken one, and each produces a different kind of result.

```ts
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { z } from 'zod';

type ApiResult<T> =
  | { kind: 'ok'; data: T }
  | { kind: 'http'; status: number }
  | { kind: 'network' }
  | { kind: 'shape'; field: string };

async function request<S extends z.ZodTypeAny>(schema: S, url: string): Promise<ApiResult<z.infer<S>>> {
  let body: unknown;
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(2000) });
    if (!res.ok) return { kind: 'http', status: res.status };
    body = await res.json();
  } catch {
    return { kind: 'network' };
  }
  const parsed = schema.safeParse(body);
  return parsed.success
    ? { kind: 'ok', data: parsed.data }
    : { kind: 'shape', field: parsed.error.issues[0]!.path.join('.') };
}

const replies: Record<string, [number, string]> = {
  '/users/1': [200, '{"name":"Noor"}'],
  '/users/2': [404, '{}'],
  '/users/3': [200, '{"fullName":"Sam"}'],
};
const server = createServer((req, res) => {
  const [status, body] = replies[req.url ?? ''] ?? [500, ''];
  res.writeHead(status, { 'content-type': 'application/json' }).end(body);
});

server.listen(0, async () => {
  const { port } = server.address() as AddressInfo;
  for (const path of Object.keys(replies)) {
    const result = await request(z.object({ name: z.string() }), `http://127.0.0.1:${port}${path}`);
    console.log(path, JSON.stringify(result));
  }
  server.close();
});
```

```output
/users/1 {"kind":"ok","data":{"name":"Noor"}}
/users/2 {"kind":"http","status":404}
/users/3 {"kind":"shape","field":"name"}
```

== fail
**1. TypeError: Cannot read properties of undefined, far from the request**

Cause: The response was asserted with `as` and did not match.

Fix: Validate in the client so the failure is reported at the request, with the field name.

**2. error TS2339: Property 'data' does not exist on type 'ApiResult<User>'.**

Cause: The result was used without checking `kind`.

Fix: Narrow with `if (result.kind === 'ok')`, and handle the other cases.

**3. A date field is a string although the type says Date**

Cause: JSON has no date type, and the interface described a wish.

Fix: Type it as `string`, or convert in the schema with `z.coerce.date()` and confirm invalid input is rejected.

**4. A successful DELETE is reported as a network failure**

Cause: A 204 reply has no body, so `res.json()` throws inside the `try`.

Fix: Handle status 204 before parsing and use a separate function for calls with no content.

== practice
Extend the client with `post(schema, url, payload)` and a `delete` that expects 204. Add one retry for network failures on `GET` only. It is right when a POST is never repeated, a schema mismatch names the nested field such as `items.0.price`, and a `switch` over `kind` with a `never` check compiles.

== real
Teams often generate types and clients from an OpenAPI description, so a backend change surfaces as a compile error in a pull request. Runtime validation is kept for third party services and for critical paths. Shape failures are sent to monitoring with the endpoint and field path, excluding personal values. The transport attaches authentication and a request id, and refreshes an expired token once. In React applications a query library sits above these functions to cache and deduplicate, which keeps fetching logic out of components.

== quiz
? What does `(await res.json()) as Order` verify?
+ Nothing at runtime
- That every Order field exists
- That the status was 200
- That the content type is JSON
= It only changes the compiler's belief.
? Why derive the type from the schema with z.infer?
+ A single definition keeps the runtime check and the static type in agreement
- It makes validation unnecessary
- Interfaces cannot describe objects
- It speeds up parsing
= Two separate definitions drift apart.
? Where should a 404 be turned into a meaningful result?
+ In the client layer, before trying to parse the data
- In each component that uses the data
- Inside the schema
- In the TypeScript configuration
= One place owns status handling.
? Which request is safe to retry automatically by default?
+ A GET that reads a product
- A POST that sends an email
- A POST that charges a card without an idempotency key
- Any request that returned 400
= Reading again changes nothing, and a 400 will fail again.
? A server adds a new field. What does a default Zod object schema do?
+ Parses successfully and leaves the unknown field out of the result
- Rejects the response
- Adds the field to the static type
- Throws during compilation
= Additive changes stay compatible.

@@ 10 Enterprise TS monorepos
== why
An organisation with a web app, an API and a few shared libraries faces a choice. Separate repositories mean publishing a package and upgrading every consumer for each shared change. A monorepo keeps them together, so one pull request can change a type in a shared package and fix every place that uses it, verified in one run.

The price is that naive setups become slow and tangled. Every build rebuilds everything, any package can import any other's internal files, and the editor struggles. The tools exist to prevent that: package manager workspaces, TypeScript project references and task runners that cache.

== inside
Workspaces, offered by npm, pnpm and Yarn, make local packages installable by name. The dependency graph is declared in each `package.json`, so `apps/web` depends on `@acme/money` as it would on any library.

Project references teach the compiler that graph. Each package sets `composite: true` and lists what it references. `tsc --build` then compiles in dependency order, writes declaration files, and records state in `.tsbuildinfo` files so unchanged projects are skipped. Consumers check against the declarations of a dependency rather than re-checking all its source.

The `exports` field in a package's `package.json` defines its public surface. A path not listed there cannot be imported, which turns "please do not reach into internals" into a resolution error.

| Tool | What it contributes |
|---|---|
| Workspaces | local packages resolved by name |
| `exports` field | a public API per package |
| Project references | ordered, incremental type builds |
| Task runner such as Turborepo or Nx | caching and running only what changed |
| Lockfile at the root | one resolved dependency set |

Types shared between a client and a server keep them consistent at build time only. Deployed versions can differ for a while, so changes to a wire format must stay backward compatible.

> **Key point:** A monorepo is not a monolith. Packages still have boundaries, and those boundaries only exist if something mechanical enforces them.

== diagram
type: flow
title: An incremental build across packages
- Change a shared package: a type in the money library is edited
- Compute affected: every package depending on it is found from the graph
- Build in order: dependencies compile before the apps that use them
- Reuse cache: unrelated packages are skipped
- Verify together: one pipeline run covers producer and consumers

== examples
### Configuration for two packages
This is configuration for a real workspace and is not executed here. The root file only points at projects, and `npx tsc --build` builds them in order.

```json
// tsconfig.json (root)
{ "files": [], "references": [{ "path": "packages/money" }, { "path": "apps/api" }] }

// packages/money/tsconfig.json
{
  "compilerOptions": { "composite": true, "strict": true, "module": "nodenext",
                       "rootDir": "src", "outDir": "dist" },
  "include": ["src"]
}

// packages/money/package.json
{
  "name": "@acme/money",
  "type": "module",
  "exports": { ".": { "types": "./dist/index.d.ts", "default": "./dist/index.js" } }
}

// apps/api/tsconfig.json
{
  "compilerOptions": { "composite": true, "strict": true, "module": "nodenext",
                       "rootDir": "src", "outDir": "dist" },
  "include": ["src"],
  "references": [{ "path": "../../packages/money" }]
}
```

### Working out a build order
This is the calculation a build tool performs: visit dependencies first, and refuse a cycle.

```ts
type Graph = Record<string, string[]>;

function buildOrder(graph: Graph): string[] {
  const done = new Set<string>();
  const active = new Set<string>();
  const order: string[] = [];
  const visit = (name: string): void => {
    if (done.has(name)) return;
    if (active.has(name)) throw new Error(`cycle at ${name}`);
    active.add(name);
    for (const dep of graph[name] ?? []) visit(dep);
    active.delete(name);
    done.add(name);
    order.push(name);
  };
  Object.keys(graph).forEach(visit);
  return order;
}

console.log(buildOrder({ web: ['ui', 'money'], api: ['money'], ui: ['money'], money: [] }).join(' > '));
try {
  buildOrder({ orders: ['users'], users: ['orders'] });
} catch (err) {
  console.log((err as Error).message);
}
```

```output
money > ui > web > api
cycle at orders
```

### Finding what a change affects
Reversing the question tells CI which packages need testing after an edit.

```ts
const deps: Record<string, string[]> = {
  money: [],
  logger: [],
  ui: ['money'],
  web: ['ui', 'logger'],
  api: ['money', 'logger'],
};

function affected(changed: string): string[] {
  const hit = new Set([changed]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const [name, list] of Object.entries(deps)) {
      if (!hit.has(name) && list.some((d) => hit.has(d))) {
        hit.add(name);
        grew = true;
      }
    }
  }
  return [...hit].sort();
}

console.log(affected('money').join(', '));
console.log(affected('logger').join(', '));
console.log(affected('web').join(', '));
```

```output
api, money, ui, web
api, logger, web
web
```

== fail
**1. error TS6306: Referenced project '/repo/packages/money' must have setting "composite": true.**

Cause: A project listed under `references` is not configured to be referenced.

Fix: Set `composite` in that package's configuration.

**2. error TS6059: File '/repo/packages/money/src/index.ts' is not under 'rootDir' '/repo/apps/api/src'. 'rootDir' is expected to contain all source files.**

Cause: A package imports another package's source through a relative path.

Fix: Depend on it by package name and add a project reference.

**3. Changes in a shared package do not appear in the app**

Cause: The app reads the built `dist` folder, which is stale.

Fix: Build with `tsc --build`, using watch mode during development or a task runner that knows the dependency.

**4. It runs locally but fails in a clean install**

Cause: A package uses a dependency it never declared, found only because it was hoisted to the root.

Fix: Declare it in that package's `package.json`; pnpm's strict layout surfaces this early.

== practice
Create a workspace with `packages/money` and `apps/cli`, reference one from the other and build from the root. Then try importing an internal file that `exports` does not list. It is successful when the second build reports nothing to do, editing the library rebuilds both, and the internal import fails to resolve.

== real
Large monorepos run only affected tasks on pull requests and everything on the main branch. Remote build caches let one engineer reuse another's results. CODEOWNERS routes changes in shared packages to their maintainers, and dependency rules forbid applications importing each other. Versioning tools such as Changesets handle packages published outside the repository. Teams watch type check time as a metric and split oversized packages when the editor slows.

== quiz
? What does `composite: true` enable?
+ Referencing the project from others and building it incrementally
- Merging all packages into one bundle
- Skipping type checks
- Publishing to a registry
= It guarantees the outputs other projects need.
? How does the `exports` field protect a package?
+ Paths it does not list cannot be imported by package name
- It encrypts internal files
- It prevents anyone installing the package
- It hides types from the editor only
= Resolution fails for unlisted subpaths.
? A shared response type changes and both apps compile. Is deployment automatically safe?
+ No, old clients may still be running against the new server
- Yes, types are checked at runtime
- Yes, because it is a monorepo
- Only if the lockfile is unchanged
= Build time agreement says nothing about versions in production.
? In which order must `web -> ui -> money` be built?
+ money, then ui, then web
- web, then ui, then money
- alphabetically
- any order
= Dependencies come first.
? Why should each package declare the dependencies it imports?
+ Otherwise it works only by accident of where the package manager placed them
- The compiler ignores undeclared imports
- It shortens the lockfile
- It is required to use strict mode
= A different layout or a standalone install would break it.
