# Realism probes: application technologies

A probe does something through a lab terminal or console and then checks every place a real system would show it. This
page covers the application technologies (CI/CD, GitOps, DevSecOps, mesh, monitoring, telemetry, databases, languages,
data and AI, PeopleSoft, FDE). The probes that are kept as tests are in `backend/tests/test_realism_apps.py`.

## Found and fixed

| Technology | Action | What happened | What happens now |
|---|---|---|---|
| mysql, database | `mysql -e` with any statement | Printed `1` twice and exited 0; nothing was run | Runs on a real database; rows, errors and exit codes are the server's |
| mysql | `mysql` with the server unit failed | SQL "succeeded" while `mysqladmin ping` failed | Every client is refused with `ERROR 2002` |
| mysql | interactive `mysql` | Printed a welcome, then SQL was run as shell commands | A `mysql>` prompt with multi-line statements and transactions |
| postgresql | `psql -c` | Ignored the command and printed the banner | Runs it; `\dt`, `-l`, `-f`, stdin and `createdb`/`dropdb` work |
| mysql, postgresql | `mysqldump`, `pg_dump`, `pg_isready` | `command not found` | Dump the real tables; a dump restores; `pg_isready` follows the unit |
| sqlite | `sqlite3 file.db` | `command not found` | The database is a file that can be listed, copied, removed and reopened |
| python | a script writes, changes or removes a file | Exit 0 and the machine did not change | The change is on the machine |
| python | a script imports a module next to it | `ModuleNotFoundError` | Imports the file as it is now |
| python | `python3 -m unittest` | Not supported | Runs the tests; a failure exits 1 |
| nodejs, python, java | `curl localhost:3000` with only nginx on 80 | Answered with the nginx page | Connection refused unless something listens on the port |
| gitops | `argocd app sync` / `flux reconcile` with nothing deployed | Reported Synced / triggered | NotFound error |
| devops, java | `mvn package` with no `pom.xml`, `jenkins-cli` with no Jenkins | BUILD SUCCESS / build scheduled | The tool's error |
| devsecops-supplychain | `ci run` with code that does not parse | The pytest step passed and the image was published | Collection error; publish is skipped |
| grafana | add or test a data source at a host that does not exist | "Data source is working" | Health check fails with the lookup error |
| prometheus | add a scrape target that does not exist | Stayed `unknown`, a reload turned it `up`, `up` had no series | `down` with the error, `up == 0` |
| prometheus | save a rule whose PromQL does not parse; query a metric nobody exports | Saved as healthy and firing; returned a made-up series | Refused with the parse error; empty result |
| peoplesoft | sign in as a disabled or unknown operator | "Signed in" | Refused |
| data-science | unknown cleaning step or column | "applied" | Refused |
| python | `requests.get` of any address at all | Answered 200 `{"status": "ok"}` | Only hosts the lab serves answer (and `curl` agrees); others raise `ConnectionError` |
| prometheus, grafana | `mark_fix_applied` on an older ungraded lab | Turned every data source and target healthy and passed the check | Refused as unsupported; the lab checks what was really changed |
| html, react | a CSS rule inside a comment | Satisfied the test for that rule | Comments are removed before grading, in Run and in Check |
| prompt-engineering | submit each exercise's own goal text as the prompt | 31 of 150 lessons were completed | Refused: it has to be the learner's prompt |
| ansible | "Create schedule" in a graded AWX lab | Saved a schedule that could never run | A daily schedule that the lab clock fires |
| ansible | cancel a finished job; toggle or delete a missing schedule; attach a credential that does not exist | Reported success | Errors |
| ai-ml | log a run into a missing experiment; register a model from a missing run | Accepted | Refused |

## Not fixed

| Technology | Action | Why it stays |
|---|---|---|
| python | a script reads or writes outside the current directory | The script runs in a sandbox holding a copy of the current directory only; it gets the file system's own error, never a silent success |
| python | `requests` to a server started inside the lab | The program runs in a sandbox with no network; the call raises and says to use `curl` |
| python, nodejs | `python3 -m http.server`, `node`, `npm` in the lab terminal | No server process or Node runtime in the terminal; they report that they are unsupported or not found |
| java | Java labs | Written and graded as JavaScript; no Java compiler or JVM ships (too large, and none runs in the WebAssembly sandbox used on Windows). The labs say so |
| nodejs, react | Code editor labs | Real React and in-memory versions of the Node modules inside the JavaScript sandbox; no browser DOM, real network, real disk or npm packages |
| devsecops-supplychain, devops | test steps inside the pipeline model | Tests are not executed there, only parsed; the lab states that the pipeline is a model |
| devops | `git clone` of any URL in the plain terminal | No remote hosts are modelled for it; the CI/CD labs have a real repository model |
| prometheus, grafana | older ungraded labs for faults with no console repair | No shipped scenario uses them; their check now says they cannot be completed |
| ansible | schedules in the older ungraded AWX labs | No clock there; creating one says it is unsupported |
| prompt-engineering | replies and scoring | Rule-based, no model is called; the console says so |
| mysql, postgresql | the server is SQLite behind a dialect layer | Version strings say "stand-in"; features it cannot translate are rejected with the engine's error |
| ansible | `ansible` in a plain terminal | Not installed there; the Ansible and AWX labs run playbooks |
