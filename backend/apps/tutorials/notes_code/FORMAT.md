# Lesson file format

One file per course: `<course_slug>.md`. Every part below is required in every lesson.

    reading: <official documentation for the course, once at the top of the file>
    @@ <module number> <module title>
    == why        what it is, what problem it solves, why it matters (Markdown)
    == inside     how it works internally; must hold one Markdown table and one callout
    == diagram    type / title / (center) lines, then `- Name: detail` steps
    == examples   `### Title`, a sentence or two, a code block, then an `output` block
    == fail       `**1. symptom**`, `Cause: ...`, `Fix: ...` (three or more)
    == practice   a task specific to this lesson, with how to tell it worked
    == real       how it is used in production
    == quiz       `? question` / `+ right` / `- wrong` (x3) / `= explanation`, five questions

Diagram types are `flow`, `layers` and `map`. A detail must not span lines; a name
must not contain a colon.

A code block followed by an `output` block is executed by
`tools/check_lesson_examples.py` in CI, and the output must match exactly. Leave the
`output` block out only when the code cannot run there, and say so in the text.
The language decides the runner:

| Fence | Runs as |
|---|---|
| `python` | `python3 main.py` (django, fastapi, httpx, pydantic, redis, pymongo installed) |
| `js` | `node main.js`, or `main.mjs` when it uses `import` / top-level `await` |
| `jsx` / `tsx` | bundled with esbuild, run with node (react, react-dom, jsdom installed) |
| `ts` | `tsc --strict`; type errors are the output, otherwise what node prints |
| `java` | `java Main.java` (Java 21); the first class holds `main` |
| `bash` | `bash` in an empty directory |
| `sql` | `sqlite3` shell on an in-memory database |
| `psql` | `psql` against an empty PostgreSQL 16 database |
| `redis` | each line fed to `redis-cli --no-raw` against an empty Redis 7 |
| `mongo` | `mongosh --quiet` script against an empty database |
| `html` | loaded in headless Chromium at 1000x700; output is what `console.log` printed |

Output must be the same on every run: no timestamps, random ids, ports, timings or
unordered results.
