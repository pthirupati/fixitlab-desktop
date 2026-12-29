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

## Not fixed

| Technology | Action | Why it stays |
|---|---|---|
| python | a script reads or writes outside the current directory | The script runs in a sandbox holding a copy of the current directory only; it gets the file system's own error, never a silent success |
| python | `requests` in the Python package labs | A stand-in package answers 200; wiring it to the simulated network is not built |
| python, nodejs | `python3 -m http.server`, `node`, `npm` in the lab terminal | No server process or Node runtime in the terminal; they report that they are unsupported or not found |
| nodejs, javascript, java | Java and Node labs | Graded in the code editor as JavaScript functions; no JVM is simulated |
| devsecops-supplychain, devops | test steps inside the pipeline model | Tests are not executed there, only parsed; the lab states that the pipeline is a model |
| devops | `git clone` of any URL in the plain terminal | No remote hosts are modelled for it; the CI/CD labs have a real repository model |
| prometheus, grafana | `mark_fix_applied` action of the older ungraded labs | Not offered by any button; an older lab's check still relies on it |
| mysql, postgresql | the server is SQLite behind a dialect layer | Version strings say "stand-in"; features it cannot translate are rejected with the engine's error |
| ansible | `ansible` in a plain terminal | Not installed there; the Ansible and AWX labs run playbooks |
