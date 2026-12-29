@@ 1 Types and interfaces
== why
TypeScript adds a static type layer to JavaScript and checks it before the code runs. Types are erased from the output, so they cost nothing at runtime and also verify nothing there. Typing is structural: a value fits a type if it has the required shape, whatever it is called. It also powers editor completion and safe renaming, which is where teams feel the benefit on a daily basis.
== concepts
- **interface** — names an object shape; it can be extended and declarations with the same name merge.
- **type alias** — names any type, including unions, tuples and primitives.
- **Union and narrowing** — `string | number` must be narrowed by a check before type-specific use.
- **Discriminated union** — members share a literal field such as `kind`, which selects the variant.
- **unknown versus any** — `unknown` must be narrowed before use; `any` switches checking off.
== example
A union that models two payment methods.

```ts
type Payment =
  | { kind: 'card'; last4: string }
  | { kind: 'bank'; iban: string };

function label(p: Payment): string {
  return p.kind === 'card' ? `card ${p.last4}` : p.iban;
}
label({ kind: 'cash' });
```

```
error TS2322: Type '"cash"' is not assignable to type '"card" | "bank"'.
```

Inside each branch the compiler knows which fields exist, and the invented variant is rejected.
== fail
**1. `TS2339: Property 'last4' does not exist on type 'Payment'`.**

Only members common to every variant are accessible on a union. Test `p.kind` first so the type narrows.

**2. An API field is `undefined` although the type says `string`.**

A type annotation or `as` cast does not inspect the data. Validate external input at runtime, with a type guard or a schema library.

**3. An extra property is accepted from a variable but rejected in a literal.**

Excess property checking applies to fresh object literals only, because structural typing allows extra members. Annotate the object where it is created to catch typos.
== real
Domain objects and API payloads are described once and imported where needed. Discriminated unions replace bags of optional fields, so impossible combinations cannot be written.
== quiz
? What remains of an interface in the emitted JavaScript?
+ Nothing
- A class
- A runtime check
= Types are erased.
? Which forces a check before use?
+ unknown
- any
- never casting
= `unknown` allows no operations until narrowed.
? What can a type alias express that an interface cannot?
+ A union of types
- An object shape
- An optional property
= Interfaces describe object-like shapes only.

@@ 2 Generics and utility types
== why
A generic takes a type as a parameter, so one function or container works for many types while keeping the link between input and output. Constraints say what the parameter must provide. Built-in utility types derive new shapes from existing ones, so a change to the source flows everywhere. They let a library describe behaviour precisely without falling back to any and losing checks in every caller downstream.
== concepts
- **Type parameter** — `<T>` is filled in at each use, usually by inference.
- **Constraint** — `T extends { id: string }` limits acceptable types and permits access to `id`.
- **keyof** — the union of a type's property names, used to restrict a key argument.
- **Partial, Pick, Omit** — make fields optional, keep some, or drop some.
- **Record and ReturnType** — build a keyed object type, or take the result type of a function.
== example
A typed property getter and a derived update type.

```ts
function pluck<T, K extends keyof T>(rows: T[], key: K): T[K][] {
  return rows.map((r) => r[key]);
}
interface User { id: number; name: string }
const users: User[] = [{ id: 1, name: 'Ana' }];

const names = pluck(users, 'name');          // string[]
const patch: Partial<Omit<User, 'id'>> = {}; // { name?: string }
pluck(users, 'email');
```

```
error TS2345: Argument of type '"email"' is not assignable to parameter of type 'keyof User'.
```

The return type follows the chosen key, and a misspelt key fails at compile time.
== fail
**1. `Property 'length' does not exist on type 'T'`.**

An unconstrained parameter could be anything. Add `T extends { length: number }`.

**2. Results come out as `unknown`.**

No argument gives the compiler a place to infer `T`, as in `parse<T>(text: string)`. Pass a validator or parser whose type carries `T`, rather than letting callers assert it.

**3. `Omit` on a union loses variant-specific fields.**

`Omit` works on the keys common to all members. Use a distributive helper, `type DistOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never`.
== real
Data access layers, result wrappers and form helpers are generic. Deriving create and update types from one entity avoids copies that drift apart.
== quiz
? What does `keyof { a: 1; b: 2 }` give?
+ 'a' | 'b'
- 1 | 2
- string[]
= It is the union of keys.
? What does `Partial<T>` do?
+ Makes every property optional
- Removes half the properties
- Makes properties readonly
= Useful for patches.
? Why add `extends` to a type parameter?
+ To require members the function uses
- To create a subclass
- To speed up runtime
= Constraints are compile-time requirements.

@@ 3 Modules and tooling
== why
`tsconfig.json` tells the compiler what to check, how to resolve imports and what to emit. The settings must match what actually runs the code: Node and a bundler resolve modules differently. Many projects let a fast tool strip types and use `tsc --noEmit` only to check them. Getting these settings wrong produces code that passes the editor and still fails on start, or the reverse.

```mermaid
flowchart LR
  s[".ts source"] --> b["bundler or Node strips types"] --> j["running JS"]
  s --> t["tsc --noEmit: type errors"]
```
== concepts
- **module and moduleResolution** — `nodenext` for code Node runs, `bundler` for bundled applications.
- **import type** — an import used only for types, removed from output.
- **Declaration files** — `.d.ts` files describe JavaScript to the compiler.
- **types option** — since TypeScript 6.0 it defaults to empty, so global packages such as Node's must be listed.
- **paths** — aliases for the type checker; the runtime or bundler needs its own matching setup.
== example
A check-only configuration for a bundled app.

```json
{
  "compilerOptions": {
    "target": "es2022", "module": "esnext", "moduleResolution": "bundler",
    "noEmit": true, "strict": true, "types": []
  },
  "include": ["src"]
}
```

```bash
$ npx tsc -p tsconfig.json
src/cart.ts(3,21): error TS2307: Cannot find module './tax' or its corresponding type declarations.
```

The position is line 3, column 21; a clean run prints nothing and exits 0.
== fail
**1. `Cannot find name 'process'`.**

Node's global types are not loaded. Install `@types/node` and add `"types": ["node"]`.

**2. Aliased imports type-check but crash at runtime.**

`paths` does not rewrite emitted specifiers. Configure the same alias in the bundler, or use the package.json `imports` field.

**3. `TS7016: Could not find a declaration file for module`.**

The library ships no types. Install its `@types` package, or write a small `.d.ts` covering what you use.
== real
The type check is a separate pipeline step, because dev servers that strip types will happily run code with type errors. Shared base configs are extended with `extends`.
== quiz
? What does `tsc --noEmit` produce?
+ Only diagnostics
- Minified bundles
- Source maps only
= It checks without writing JavaScript.
? Which resolution suits a Vite app?
+ bundler
- classic
- node10
= It mirrors how bundlers resolve imports.
? What does `import type` leave in the output?
+ Nothing
- A require call
- An empty object
= It exists only for the checker.

@@ 4 Strict mode and linting
== why
`strict` turns on a family of checks, the most valuable being `strictNullChecks` and `noImplicitAny`. TypeScript 6.0 made it the default, while many existing projects still set it off. A linter with type information adds rules the compiler does not enforce, such as forgotten promises. Tightening these checks early is far cheaper than doing it after thousands of lines have relied on the looser behaviour.
== concepts
- **strictNullChecks** — `null` and `undefined` are separate types that must be handled.
- **noImplicitAny** — a parameter with no inferable type is an error.
- **noUncheckedIndexedAccess** — indexed reads include `undefined`; it is not part of `strict`.
- **ts-expect-error** — suppresses the next line's error and complains once there is none.
- **typescript-eslint** — ESLint support for TypeScript, including type-aware rule sets.
== example
Code that compiles loosely and fails under strict checks.

```ts
function initials(name) { return name[0]; }
const found = ['a', 'b'].find((x) => x === 'z');
console.log(found.toUpperCase());
```

```
error TS7006: Parameter 'name' implicitly has an 'any' type.
error TS18048: 'found' is possibly 'undefined'.
```

The second error is a real crash caught before running: `find` can return nothing. Use `found?.toUpperCase()` or handle the missing case.
== fail
**1. Enabling strict yields hundreds of errors.**

The code never stated which values may be missing. Migrate folder by folder, or enable the individual flags one at a time, and stop new violations first.

**2. `!` is everywhere and crashes continue.**

The non-null assertion silences the checker without testing anything. Replace it with a guard that throws a clear message, and lint against it.

**3. Lint does not report a floating promise.**

Type-aware rules are not configured, so ESLint has no type information. Use the type-checked configuration with `parserOptions.projectService` enabled.
== real
New projects start strict and fail CI on lint errors. Suppressions require a comment explaining why, and their count is tracked downwards.
== quiz
? Is `noUncheckedIndexedAccess` included in `strict`?
+ No
- Yes
- Only in TSX files
= It must be enabled separately.
? Why prefer `@ts-expect-error` to `@ts-ignore`?
+ It reports when the error no longer exists
- It fixes the error
- It applies to the whole file
= Stale suppressions surface.
? What does `x!` do at runtime?
+ Nothing
- Throws if x is null
- Converts x to boolean
= It only affects type checking.

@@ 5 Async patterns
== why
`Promise<T>` types a future value, and `await` unwraps it to `T`. The types cannot say which errors may be thrown, and a caught value is `unknown` under strict settings. Making failure part of the return type, and passing cancellation signals, keeps asynchronous code honest. This matters because most application code waits on databases, files or remote services that can fail at any moment.
== concepts
- **Promise of T** — an async function's declared return type is `Promise<T>`, never bare `T`.
- **Awaited** — the utility type that unwraps nested promises.
- **Tuple inference** — `Promise.all` on a fixed array keeps each element's type.
- **Result union** — `{ ok: true; value } | { ok: false; error }` forces callers to handle failure.
- **satisfies** — checks a value against a type without widening what was inferred.
== example
A result type that the caller has to inspect.

```ts
type Result<T> = { ok: true; value: T } | { ok: false; error: string };

async function attempt<T>(work: () => Promise<T>): Promise<Result<T>> {
  try { return { ok: true, value: await work() }; }
  catch (e) { return { ok: false, error: e instanceof Error ? e.message : String(e) }; }
}
const r = await attempt(async () => 42);
console.log(r.value);
```

```
error TS2339: Property 'value' does not exist on type 'Result<number>'.
```

Writing `if (r.ok)` first narrows the union and makes `value` available.
== fail
**1. `TS18046: 'e' is of type 'unknown'`.**

Anything can be thrown in JavaScript. Narrow with `e instanceof Error` before reading `message`.

**2. An `if (isAdmin())` check always passes.**

The function is async, so the condition tests a promise object. Await it; the compiler reports TS2801 for this case under strict null checks.

**3. A rejection escapes the surrounding `try`.**

The code did `return work()` without `await`, so the function left the `try` before failure. Write `return await work()` there.
== real
Service layers convert thrown errors to typed results at their edges, while programming bugs are still allowed to throw. Lint rules catch promises nobody handles.
== quiz
? Return type of an async function returning a number?
+ Promise<number>
- number
- Awaited<number>
= The value is always wrapped.
? Default type of a catch variable under `strict`?
+ unknown
- Error
- any
= `useUnknownInCatchVariables` is part of strict.
? What does `await Promise.all([p1, p2])` give when types differ?
+ A tuple keeping each type
- An array of any
- Only the first type
= Positions are preserved.

@@ 6 Testing with Vitest
== why
Vitest runs TypeScript tests without a separate compile step because it strips types as it loads files. That speed has a consequence: a test run can pass while the types are wrong. Run `tsc` as well, and use typed mocks so tests break when an interface changes. Keeping the two concerns separate, running tests and checking types, explains several results that otherwise look contradictory.
== concepts
- **No type checking at run** — `vitest run` executes code; type errors do not fail it by default.
- **vi.fn with a signature** — `vi.fn<(id: string) => Promise<User>>()` types arguments and results.
- **vi.mock** — replaces a module; the call is hoisted above the imports.
- **expectTypeOf** — asserts on types, checked when type testing is enabled.
- **Environment** — `node` by default; DOM tests need `jsdom` or `happy-dom`.
== example
A typed mock standing in for a repository.

```ts
import { expect, test, vi } from 'vitest';
type Find = (id: string) => Promise<{ name: string } | null>;

const greet = async (find: Find, id: string) => `Hi ${(await find(id))?.name ?? 'guest'}`;

test('falls back to guest', async () => {
  const find = vi.fn<Find>().mockResolvedValue(null);
  await expect(greet(find, 'u1')).resolves.toBe('Hi guest');
  expect(find).toHaveBeenCalledWith('u1');
});
```

```
$ npx vitest run
      Tests  1 passed (1)
```

If `Find` changed to take a number, `tsc` would flag this test even though Vitest would still run it.
== fail
**1. `ReferenceError: Cannot access 'mockSend' before initialization`.**

The hoisted `vi.mock` factory reads a variable declared later. Create it with `vi.hoisted()`.

**2. `document is not defined`.**

The test runs in the Node environment. Set the environment to `jsdom` in config or with a file comment, and install the package.

**3. CI is green but the build fails on types.**

Only tests ran. Add `tsc --noEmit` as its own step and include test files in the checked project.
== real
Pipelines run type check, lint and tests as separate jobs so failures are obvious. Mocks are limited to network, clock and database edges.
== quiz
? Does `vitest run` type-check your code by default?
+ No
- Yes
- Only test files
= Types are stripped, not verified.
? Why pass a type to `vi.fn`?
+ So mock usage is checked against the real signature
- To run tests in parallel
- To skip assertions
= Drift becomes a compile error.
? Where does a hoisted `vi.mock` factory get shared variables?
+ vi.hoisted
- A later const
- process.argv
= It runs before the imports.

@@ 7 Node.js integration
== why
Node runs JavaScript, so TypeScript must either be compiled first or have its types stripped. Recent Node releases can strip erasable type syntax and run `.ts` files directly, without checking them or reading `tsconfig.json`. Production services still need runtime validation for environment variables and requests. Knowing which step removes types tells you where an error will surface and which tool you must run to catch it.
== concepts
- **Type stripping** — Node removes annotations; syntax that generates code, such as `enum`, is not supported by stripping.
- **erasableSyntaxOnly** — makes `tsc` reject that non-erasable syntax.
- **File extensions** — direct execution requires real specifiers such as `./db.ts`.
- **nodenext** — the module setting that follows Node's ESM and CommonJS rules.
- **@types/node** — declarations for built-ins; match its major version to your runtime.
== example
Run a file directly, then type-check it.

```ts
// port.ts
function readPort(raw: string | undefined): number {
  const port = Number(raw ?? '3000');
  if (!Number.isInteger(port)) throw new Error(`bad PORT: ${raw}`);
  return port;
}
console.log(readPort(process.env.PORT));
```

```bash
$ PORT=8080 node port.ts
8080
$ npx tsc --noEmit --module nodenext --types node port.ts
```

Node printed the value after stripping types; the silent second command, run in a folder with no `tsconfig.json`, means the checker found nothing. Older Node versions need a build step or a loader.
== fail
**1. `ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX`.**

The file uses `enum`, a parameter property or a runtime namespace. Replace it with a union or `as const` object, and set `erasableSyntaxOnly`.

**2. `ERR_MODULE_NOT_FOUND` when running `.ts` sources.**

The import omits the extension or says `.js`. Import the `.ts` file and enable `allowImportingTsExtensions` with `noEmit`.

**3. Stack traces point at compiled files.**

Source maps were not emitted or enabled. Set `sourceMap` and start Node with `--enable-source-maps`.
== real
Many teams compile to `dist` for production and run sources directly only in scripts and development. Configuration is parsed once at startup so a bad value stops the deploy immediately.
== quiz
? Does Node type-check a `.ts` file it runs?
+ No
- Yes, fully
- Only imports
= It only removes type syntax.
? Which construct cannot be handled by type stripping?
+ enum
- interface
- type annotation
= An enum needs generated code.
? What type does `process.env.PORT` have?
+ string | undefined
- number
- any
= Environment values are optional strings.

@@ 8 React + TypeScript
== why
TSX files let the compiler check components like functions: props are a typed object, and passing a wrong or missing prop is an error. Hooks infer their types from initial values, and need help when the initial value says too little, such as `null` or an empty array. The same checks cover refactoring, so renaming a prop shows every component that still passes the old name.
== concepts
- **Props type** — an interface or alias for the component's single parameter.
- **ReactNode** — anything renderable; the usual type for `children`.
- **useState generics** — `useState<User | null>(null)` states what may come later.
- **Event types** — `React.ChangeEvent<HTMLInputElement>` types the handler argument.
- **ComponentProps** — borrows the props of an element, as in `React.ComponentProps<'button'>`.
== example
A button that keeps every native attribute.

```tsx
type Props = React.ComponentProps<'button'> & { variant: 'primary' | 'ghost' };

function Button({ variant, ...rest }: Props) {
  return <button className={variant} {...rest} />;
}

export const bad = <Button variant="danger" onClick={() => {}} />;
```

```
error TS2322: Type '"danger"' is not assignable to type '"primary" | "ghost"'.
```

`onClick` is accepted because it comes from the native props, while the variant is restricted to the two declared values.
== fail
**1. `Property 'name' does not exist on type 'never'`.**

`useState(null)` inferred the state as only `null`. Supply the type argument.

**2. `TS2531: Object is possibly 'null'` on a ref.**

`ref.current` is `null` before mount. Type it with `useRef<HTMLInputElement>(null)` and use `ref.current?.focus()`.

**3. `e.target.value` is missing on an event.**

The handler was declared separately as `(e: Event)`, which is the DOM type. Use the React change event type with the element parameter.
== real
Component libraries export their prop types so consumers get completion. Discriminated unions express rules such as "a link variant requires `href`".
== quiz
? Best type for a `children` prop?
+ React.ReactNode
- string
- HTMLElement
= It covers elements, text, arrays and nothing.
? Why write `useState<string[]>([])`?
+ An empty array gives nothing to infer elements from
- Generics are mandatory for hooks
- To make it readonly
= Without it the element type is too narrow.
? Which file extension allows JSX?
+ .tsx
- .ts
- .d.ts
= JSX syntax is parsed only in TSX files.

@@ 9 API client patterns
== why
`response.json()` returns `any`, so a typed client is only as true as its checks. Treat the body as `unknown`, validate it where it enters, and derive the static type from the validator so the two cannot disagree. Errors and status codes belong in the client's contract as well. Remote services change independently of your code, so the client is where a broken contract should be detected and reported clearly.

```mermaid
flowchart LR
  r["HTTP response"] --> u["unknown"] --> v["schema parse"] --> t["typed data"]
```
== concepts
- **Trust boundary** — the point where outside data enters and must be checked.
- **Schema validator** — a library such as Zod that checks a value and returns it typed.
- **z.infer** — derives the TypeScript type from a schema.
- **safeParse** — returns a success flag instead of throwing.
- **Generated types** — tools such as openapi-typescript create types from an API description; they do not validate at runtime.
== example
Parse a response before anyone uses it.

```ts
import { z } from 'zod';

const Order = z.object({ id: z.number(), total: z.number() });
type Order = z.infer<typeof Order>;

const body: unknown = { id: 7, total: '19.90' };
const result = Order.safeParse(body);
console.log(result.success, result.error?.issues[0]?.path);
```

```
false [ 'total' ]
```

The server sent the total as a string; the parse failed and named the field instead of letting bad data flow into arithmetic.
== fail
**1. `toFixed is not a function` far from the request.**

The response was cast with `as Order` and the field was really a string. Validate at the boundary and report the failing path.

**2. The app breaks when the server adds nothing but removes a field.**

Client types were handwritten and went stale. Generate them from the API description in CI and fail the build on differences.

**3. A 401 is parsed as if it were data.**

The client skipped the status check. Return a typed error variant for non-2xx responses before parsing the success schema.
== real
One client module per service owns URLs, authentication, schemas and error mapping. Validation failures are logged with the endpoint so contract breaks are reported to the owning team.
== quiz
? What does `res.json()` return to the type system?
+ Promise<any>
- Promise<unknown>
- The declared interface
= Nothing is checked unless you do it.
? Do generated OpenAPI types validate responses?
+ No, they exist only at compile time
- Yes, automatically
- Only for GET
= Runtime validation is separate.
? What is the benefit of `z.infer`?
+ One definition for both check and type
- Faster network requests
- It removes the need for fetch
= The schema is the source of truth.

@@ 10 Enterprise TS monorepos
== why
A monorepo holds applications and shared packages together, so a type change and all its callers land in one commit. As it grows, checking everything on every change becomes slow. Project references split it into units that build in dependency order and are skipped when unchanged. Without boundaries, any package can import any other, and build times and accidental coupling grow together.
== concepts
- **Project references** — a `references` list in `tsconfig.json` declaring what a project depends on.
- **composite** — required in a referenced project; it forces declaration output.
- **tsc -b** — build mode that follows references and rebuilds only what is out of date.
- **Workspace packages** — local packages installed by the package manager and imported by name.
- **exports** — the package.json field that defines a package's public entry points and types.
== example
A root file that only lists projects, then an incremental build.

```json
{ "files": [], "references": [{ "path": "packages/core" }, { "path": "apps/web" }] }
```

```bash
$ npx tsc -b --verbose
$ npx tsc -b --verbose
```

```
first run:  Building project '/repo/packages/core/tsconfig.json'...
second run: Project 'packages/core/tsconfig.json' is up to date
```

Output is abridged and wording differs by version; the point is that unchanged projects are not rebuilt.
== fail
**1. `TS6306: Referenced project must have setting "composite": true`.**

The dependency is not configured for build mode. Enable `composite` in its tsconfig.

**2. The app sees stale types from a shared package.**

It reads old `.d.ts` output and the package was not rebuilt. Declare the reference and run `tsc -b` rather than checking the app alone.

**3. One install has two copies of a library and types clash.**

Packages request different versions. Align them in one place, check with `npm ls <name>` and use overrides or a workspace catalog where your package manager offers it.
== real
Shared tsconfig and lint packages keep standards uniform, and task runners cache results so CI checks only affected projects. Code owners guard the shared packages.
== quiz
? Which command builds referenced projects in order?
+ tsc -b
- tsc --init
- tsc --showConfig
= Build mode follows the reference graph.
? What must a referenced project enable?
+ composite
- allowJs
- isolatedModules
= It lets TypeScript find its outputs.
? What limits deep imports into a package?
+ The exports field
- The files list in git
- The lib option
= Unlisted subpaths do not resolve.
