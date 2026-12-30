@@ 1 Architecture and app server tiers
== why
PeopleSoft Internet Architecture splits work into tiers: a browser, a web server (Pure Internet Architecture on WebLogic), an application server (Tuxedo domain), a batch server (Process Scheduler) and a database that also holds the application's definitions. Knowing the path of a request tells you where to look.

```mermaid
flowchart LR
  b["browser"] --> web["web server: PIA"] -- "Jolt" --> app["app server: Tuxedo domain"] -- "SQL" --> db[("database")]
  sch["Process Scheduler"] --> db
```
== concepts
- **Tuxedo** — Oracle's transaction middleware that manages the application server's processes, request queues and load distribution.
- **Jolt** — The protocol layer through which the web server's Java code calls Tuxedo services on the application server.
- **PeopleTools** — The development and runtime platform underneath the applications, versioned separately from HCM or Financials.
- **Metadata-driven design** — Pages, records and PeopleCode are definitions stored in PeopleTools tables, which the servers read and cache.
- **Domain** — One configured instance of an application server, web server or scheduler that is started and stopped as a unit.
== example
```bash
$ cd $PS_HOME/appserv
$ ./psadmin -c pslist -d HRDEV
$ ./psadmin -c sstatus -d HRDEV
$ ./psadmin -p status -d HRDEV
```

`-c` acts on application server domains, `-p` on the Process Scheduler and `-w` on web domains; `pslist` shows the booted processes with their operating system process IDs and `sstatus` the server processes. `HRDEV` is an example domain, and in many installations domains live under `PS_CFG_HOME`.
== fail
**1. Sign-in page loads but sign-in fails.**

The web tier is up and the app server is not, or the Jolt port is wrong.

**2. Pages work, reports stay queued.**

The Process Scheduler is down; it is a separate domain.

**3. Everything fails at once.**

Database or its listener. Check from the app server host.
== real
A one-page diagram with host names, domain names and ports for each environment saves the most time in an outage.
== quiz
? Which tier runs PeopleCode for online transactions?
+ Application server
- Browser
- Web server only
- Report printer
= The web server passes requests to it.
? Which psadmin option addresses the Process Scheduler?
+ -p
- -w
- -c
- -x
= -c is the app server and -w the web domain.

@@ 2 Web, app, and process scheduler
== why
The three server processes fail independently. The web server holds user sessions, the app server executes business logic through pools of server processes, and the scheduler picks queued batch requests from a table and runs them.

```mermaid
flowchart TB
  web["PIA"] --> wsl["listener: JSL"] --> q["queues"] --> srv["PSAPPSRV, PSQRYSRV, ..."]
  sch["PSPRCSRV"] --> tbl[("PSPRCSRQST")]
```
== concepts
- **PSAPPSRV** — The server process that runs component processing and PeopleCode for most online requests.
- **PSQRYSRV** — An optional process dedicated to query requests, keeping long queries from occupying the main application servers.
- **PSSAMSRV** — Handles SQL application manager requests, such as some conversational transactions.
- **Listeners** — The workstation listener accepts Windows development tools, while the Jolt listener accepts requests from the web server.
- **Server category and process type** — A scheduler's definition controls which process types it runs and how many may run at once.
== example
```bash
$ ./psadmin -c qstatus -d HRDEV
$ ./psadmin -c cstatus -d HRDEV
$ ./psadmin -c start -d HRDEV
$ ./psadmin -c stop -d HRDEV
```

`qstatus` shows queue lengths and `cstatus` connected clients. A queue that stays long means too few server processes or slow SQL. `start` and `stop` affect users; run them in an agreed window. These are the names in the PeopleTools 8.62 documentation; releases such as 8.56 document them as `boot` and `shutdown` (with `shutdown!` to force).
== fail
**1. Users see long waits at peak.**

Requests queue. Check the slow statements before adding processes.

**2. Boot fails with a port in use.**

A previous process is still listening.

**3. Changes to a page do not appear.**

Cached definitions. Purge the domain cache during a restart (`./psadmin -c purge -d HRDEV -noarch`, or `-arch <directory>` to keep a copy).
== real
Operations scripts stop in the order web, app, scheduler, and start in reverse dependency order after the database is up.
== quiz
? Where do queued batch requests wait?
+ In the process request table
- In the browser
- In the web server log
- On the printer
= The scheduler polls the database.
? A persistently long request queue suggests?
+ Not enough server processes or slow SQL
- A full mailbox
- A DNS record
- Too much disk
= Requests arrive faster than they finish.

@@ 3 Domain configuration
== why
A domain's behaviour (database, ports, how many server processes) is set in its configuration file, edited through psadmin and then applied to the Tuxedo configuration.

```mermaid
flowchart LR
  cfg["psappsrv.cfg"] --> load["configure / load"] --> tux["binary Tuxedo config"] --> boot["boot domain"]
```
== concepts
- **psappsrv.cfg** — The application server domain's text configuration, organised in sections for database sign-on, listeners and each server type.
- **Template** — A new domain is created from a size template that sets initial processes and features, then adjusted.
- **Feature settings** — psadmin's quick-configure menu switches optional parts such as publish/subscribe or query servers on and off.
- **Min and Max Instances** — The number of a server process started at boot and the ceiling Tuxedo may grow to under load.
- **Connect ID** — A limited database account used for the first connection, before the operator's credentials are checked.
== example
```bash
$ cd $PS_CFG_HOME/appserv
$ cp HRDEV/psappsrv.cfg HRDEV/psappsrv.cfg.before
$ $PS_HOME/appserv/psadmin -c configure -d HRDEV
$ grep -A6 '^\[PSAPPSRV\]' HRDEV/psappsrv.cfg
[PSAPPSRV]
Min Instances=2
Max Instances=5
```

The excerpt is illustrative, not captured from a system: it is abridged and the numbers are examples. Editing the file alone changes nothing until the domain is configured again and restarted.
== fail
**1. An edited value has no effect.**

The configuration was not reloaded.

**2. The domain fails to boot after a change.**

Compare with the saved copy and read the Tuxedo log.

**3. `ORA-01017` or an invalid user at boot.**

The connect ID or operator password in the configuration is wrong.
== real
Keep each environment's configuration in version control with passwords removed, and compare environments when behaviour differs.
== quiz
? After editing psappsrv.cfg you must?
+ Reconfigure and restart the domain
- Do nothing
- Reinstall the database
- Clear the browser
= The running domain uses the loaded configuration.
? Why copy the file before editing?
+ To compare and roll back
- psadmin requires it
- To speed boot
- To add users
= A fast way back.

@@ 4 Integration Broker basics
== why
Integration Broker moves messages between PeopleSoft and other systems. A service operation defines what is exchanged, a routing defines from where to where, and nodes represent systems.

```mermaid
flowchart LR
  ps["publish from PeopleCode"] --> ib["Integration Broker"] --> r["routing"] --> gw["integration gateway"] --> ext["external node"]
```
== concepts
- **Synchronous and asynchronous** — A synchronous operation waits for the reply; an asynchronous one is queued and processed by publish and subscribe services.
- **Integration gateway** — A Java web application that receives and sends messages using connectors for protocols such as HTTP or file.
- **Target connector** — The gateway component chosen for a node or routing that delivers the outbound message.
- **Dispatchers, brokers and handlers** — Application server processes that pick up asynchronous messages, route them and execute them.
- **Transformation** — An Application Engine program on a routing that converts a message between the two sides' formats.
== example
| Object | Meaning | Check when failing |
|---|---|---|
| Node | a system, with authentication | ping the node |
| Service operation | the message and its handler | active flag |
| Routing | sender, receiver, transformations | active flag |
| Queue | ordered processing channel | paused or errored |

```bash
$ grep -i -E 'exception|error' "$GATEWAY_LOG_DIR/errorLog.html" | tail -3
```

`GATEWAY_LOG_DIR` is not a PeopleSoft variable: set it to the log directory named in your gateway's `integrationGateway.properties`, which depends on the installation.
== fail
**1. Messages stay in New or Started status.**

Publish/subscribe server processes are down, or the domain for the queue is not active.

**2. Gateway ping fails.**

Wrong gateway URL, certificate or network.

**3. One failed message blocks the rest.**

Ordered queues wait for it. Fix and resubmit, or cancel with the business owner's agreement.
== real
Monitor the asynchronous monitor for errors daily; integration failures are usually reported by the other system first.
== quiz
? What does a routing define?
+ The sending and receiving nodes for a service operation
- The disk layout
- A user's role
- A page's colour
= It connects the operation to systems.
? Why can one error stop later messages?
+ Ordered queues process in sequence
- The database locks forever
- Gateway licences
- Browser cache
= Order is preserved by waiting.

@@ 5 Security roles and sign-on
== why
Access is built in layers: a permission list grants pages and menus, roles collect permission lists, and users receive roles. Row-level security then limits which data rows they see.

```mermaid
flowchart LR
  u["user profile"] --> role["roles"] --> pl["permission lists"] --> pages["menus, components, pages"]
  u --> row["row security permission list"] --> data["visible rows"]
```
== concepts
- **User profile** — The sign-on identity, holding the roles, language and links to data such as an employee ID.
- **Primary permission list** — A single list on the profile that applications use to determine certain data defaults and access.
- **Component access** — A permission list grants a component along with the modes allowed, such as add, update or display only.
- **Process security** — A process group on a process definition must be in one of the user's permission lists before the user can run it.
- **Single sign-on token** — A `PS_TOKEN` cookie lets a trusted PeopleSoft node accept a user already authenticated by another.
== example
Read-only queries show what a user holds (table names are delivered ones):

```bash
$ cat roles.sql
SELECT OPRID, ACCTLOCK FROM PSOPRDEFN WHERE OPRID = 'JSMITH';
SELECT ROLENAME FROM PSROLEUSER WHERE ROLEUSER = 'JSMITH' ORDER BY ROLENAME;
SELECT ROLENAME, CLASSID FROM PSROLECLASS WHERE ROLENAME IN (SELECT ROLENAME FROM PSROLEUSER WHERE ROLEUSER = 'JSMITH');
```

`ACCTLOCK = 1` means locked. Change security through PeopleTools pages, not by updating tables.
== fail
**1. "You are not authorized" for a page.**

No permission list grants that component.

**2. The user sees the page but no employees.**

Row-level security. Check the row permission list and whether the security data was refreshed.

**3. Sign-in fails for one user.**

Locked account or expired password.
== real
Periodic access reviews compare role membership with job function, and remove what accumulated through transfers.
== quiz
? Users receive permissions through?
+ Roles that contain permission lists
- Direct database grants
- Browser settings
- The scheduler
= Role-based assignment.
? Page visible but no rows. Likely cause?
+ Row-level security
- Web server down
- Missing menu
- Wrong language
= Access to the page and to data are separate.

@@ 6 Batch jobs and process monitor
== why
Payroll, reports and interfaces run as scheduled processes. Process Monitor shows each request's status; behind it is a table with a numeric run status.

```mermaid
flowchart LR
  run["run control"] --> q["Queued"] --> i["Initiated"] --> p["Processing"] --> s["Success"]
  p --> e["Error / No Success"]
```
== concepts
- **Run control** — A saved set of parameters for a process, identified per user, so the same job can be run again consistently.
- **Process definition** — Names the program, its type such as Application Engine or SQR, and who may run it and where.
- **Jobs and recurrence** — A job groups processes to run in series or parallel, and a recurrence definition repeats it on a schedule.
- **Application Engine restart** — A program with restart enabled records its progress at commits and can resume instead of starting over.
- **Distribution** — Settings that decide where output goes and which users or roles may view it in Report Manager.
== example
```bash
$ cat stuck.sql
SELECT PRCSINSTANCE, PRCSNAME, OPRID, RUNSTATUS, SERVERNAMERUN
FROM PSPRCSRQST
WHERE RUNSTATUS IN ('5','6','7')
ORDER BY PRCSINSTANCE;
```

The delivered codes include 5 Queued, 6 Initiated, 7 Processing, 3 Error, 9 Success and 10 No Success. For a finished or failed process, open its message log and trace files in Process Monitor.
== fail
**1. Requests stay Queued.**

No scheduler is running for that server name, or it is not accepting that process type.

**2. Stuck in Processing after a restart.**

The status was not updated. Confirm the OS process is gone before changing it through Process Monitor.

**3. Report succeeds but cannot be viewed.**

The report distribution (posting to the report repository) failed.
== real
Month-end runs are watched against their usual duration; a job running twice as long is raised before the deadline.
== quiz
? RUNSTATUS 9 means?
+ Success
- Queued
- Error
- Cancelled
= 5 is queued and 3 error.
? Requests stay queued. First check?
+ Whether the scheduler domain is up
- The browser version
- The logo
- The mail server
= Nothing is picking them up.

@@ 7 Troubleshooting app server logs
== why
The application server writes a domain log for each day and Tuxedo writes its own log. Errors there explain most failures users report vaguely.

```mermaid
flowchart LR
  sym["user symptom + time"] --> web["web log"] --> app["APPSRV log at that time"] --> tux["TUXLOG"] --> db["database alerts"]
```
== concepts
- **APPSRV log** — A dated log of the domain's server processes, recording sign-ons and errors.
- **TUXLOG** — Tuxedo's own dated log, covering boot, shutdown and process failures or restarts.
- **PeopleCode and SQL trace** — Settings that write each statement or line executed for a session, enabled briefly to reproduce a problem.
- **Core or dump file** — A file written when a server process crashes, which support uses to find the failing call.
- **Automatic restart** — Tuxedo starts a replacement for a crashed server process, so repeated restarts can hide behind an apparently healthy domain.
== example
```bash
$ cd $PS_CFG_HOME/appserv/HRDEV/LOGS
$ ls -t | head
$ grep -n -i -E 'error|ORA-|abend' APPSRV_*.LOG | tail -5
$ tail -f TUXLOG.*
```

`ORA-` codes are Oracle database errors: note the first one in time, not the last, since later errors are often consequences.
== fail
**1. Server process restarts repeatedly.**

A crash on a particular action. Look for dump files and the last request.

**2. `ORA-00942: table or view does not exist`.**

Missing object or grants after a migration.

**3. Disk full from trace files.**

Tracing was left on. Turn it off and clean up.
== real
Record the exact time and user when reporting; it is what lets someone find the line among thousands.
== quiz
? Several errors appear. Which first?
+ The earliest one
- The last one
- The longest one
- Any at random
= Later errors often follow from it.
? Why turn tracing off after use?
+ It costs performance and fills disks
- It deletes logs
- It locks users
- It stops the database
= Trace output is large.

@@ 8 Performance and caching
== why
Slow pages usually come from SQL, then from too few server processes or cold caches. Measure where time goes before changing settings.

```mermaid
flowchart LR
  slow["slow page"] --> mon["Performance Monitor or trace"] --> sql{"SQL dominates?"}
  sql -- yes --> idx["plan, statistics, index"]
  sql -- no --> srv["server queues, PeopleCode, cache"]
```
== concepts
- **Domain cache** — A file copy of PeopleTools definitions kept by the server so they are not reread from the database on each request.
- **Performance Monitor** — The built-in PeopleTools feature that times transactions across tiers and records them for analysis.
- **SQL trace** — Shows each statement with its duration, which pins a slow page to specific queries.
- **Optimizer statistics** — The database's knowledge of table size and data distribution, which must be refreshed after large loads.
- **Temporary tables** — Application Engine programs use dedicated instances of them, and too few for concurrent runs degrades performance.
== example
| Symptom | Likely area | Check |
|---|---|---|
| Slow for everyone | database or queue | `psadmin -c qstatus` |
| Slow first time only | cache being built | second attempt |
| One search page slow | SQL | trace the statement |

```bash
$ cat plan.sql
EXPLAIN PLAN FOR SELECT EMPLID FROM PS_PERSONAL_DATA WHERE LAST_NAME_SRCH = 'SMITH';
SELECT * FROM TABLE(DBMS_XPLAN.DISPLAY);
```

These are Oracle statements.
== fail
**1. Slow after a data load.**

Optimiser statistics are stale.

**2. Slow after a patch.**

Caches were purged and rebuild, or a changed object lost an index.

**3. Adding server processes made it worse.**

The host or database was already saturated.
== real
Keep a baseline of page response times so "slow" can be compared with a number.
== quiz
? Before tuning, what comes first?
+ Measure where the time goes
- Double all processes
- Reinstall
- Purge cache hourly
= Change what the evidence points at.
? A page is slow only the first time after restart. Cause?
+ Cache is being populated
- Broken index
- Expired password
- Network loop
= Later requests reuse it.

@@ 9 Migration and cloning
== why
Changes move from development to test to production as Application Designer projects. Cloning copies an environment, usually production to test, and must then be made safe so it cannot act like production.

```mermaid
flowchart LR
  dev -- "project copy" --> tst -- "approved" --> prd
  prd -- "clone" --> tst2["copy"] --> scrub["mask data, repoint integrations, disable schedules and email"] --> use
```
== concepts
- **Application Designer project** — A named list of definitions that are compared and copied together between databases.
- **Build** — Copying a record definition does not alter the database; a build creates or alters the physical table or view.
- **Data Mover** — A PeopleTools utility that exports and imports table data with scripts, used for rows a project copy does not carry.
- **Change Assistant** — The tool that applies PeopleSoft updates and change packages to environments in a defined sequence.
- **Masking** — Replacing personal values in a copied database while keeping their format, so testing still works.
== example
Post-clone checklist:

| Item | Risk if missed |
|---|---|
| Integration node URLs | test sends to real partners |
| Scheduled processes | payments or interfaces run again |
| SMTP settings | real employees get mail |
| Personal data | exposure to testers |
| Database name and branding | work done in the wrong system |

```sql
SELECT DBNAME FROM PS.PSDBOWNER;
```

Run it in your Oracle client to confirm which database you are in.
== fail
**1. Objects missing after migration.**

The project did not include them, or records were not built (altered) in the target.

**2. Test emails real users.**

Post-clone steps were skipped.

**3. Changes made directly in production are lost.**

They were overwritten by the next migration.
== real
Automate the post-clone script and run it before anyone can sign in.
== quiz
? After cloning production, what must be done first?
+ Disable or repoint outbound integrations, schedules and email
- Add more users
- Upgrade the browser
- Nothing
= The copy would otherwise act as production.
? How do definition changes move between environments?
+ As Application Designer projects
- By editing tables by hand
- By email
- By copying the web server
= The project lists the objects.

@@ 10 Production operations runbook
== why
A runbook lets the person on call bring the system up, down and back to health in the right order, and know when to stop and escalate.

```mermaid
flowchart LR
  db["1 database + listener"] --> app["2 application server"] --> sch["3 process scheduler"] --> web["4 web server"] --> smoke["5 sign in and run a test process"]
```
== concepts
- **Health check** — A repeatable test of each tier that ends with a real transaction, not only a listening port.
- **Stop order** — Block users and drain batch work before stopping the database, so nothing is cut off mid-transaction.
- **Change window** — An agreed period with a rollback decision time, communicated to users in advance.
- **Escalation criteria** — Stated conditions, such as a payroll run at risk, that tell the person on call to involve others at once.
== example
```bash
$ cat health.sh
#!/usr/bin/env bash
cd "$PS_HOME/appserv" || exit 1
./psadmin -c sstatus -d HRPRD
./psadmin -p status -d HRPRD
curl -s -o /dev/null -w 'web %{http_code}\n' 'https://hr.example.com/psp/ps/?cmd=login'
$ ./health.sh
web 200
```

The output is illustrative; the psadmin lines, which list each server process, are left out. A 200 from the sign-in page proves the web tier only, so finish with a real sign-in.
== fail
**1. Started out of order and domains fail to connect.**

Database first.

**2. A change window overruns.**

Set a time at which you roll back, before starting.

**3. Only one person knows the steps.**

Have another follow the runbook as written.
== real
Daily checks cover scheduler status, failed processes, integration errors, disk space and backups.
== quiz
? Which starts first?
+ Database
- Web server
- Process Scheduler
- Browser
= Every other tier connects to it.
? Why is a 200 from the login page not enough?
+ It does not prove the app server and database work
- 200 means failure
- The page is static only on test
- curl cannot read it
= Only a real transaction tests the path.
