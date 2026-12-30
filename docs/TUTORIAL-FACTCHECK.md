# Tutorial fact-check

Record of what has been checked in `backend/apps/tutorials`, against what, and what is left.
Last pass: 30 December 2026. This pass was not exhaustive: the tutorials are about 6 MB of
text and only the parts listed here were looked at. Passing a check below never means the
whole file is verified.

## How something was checked

- **Run**: the code executes in CI and its output is compared (`.github/workflows/lesson-examples.yml`).
- **Parsed**: the subcommand and flag names were compared with the installed client in CI
  (`tools/check_cli_flags.py`). Values, output and the described effect are not proven.
- **Docs** or **Source**: a person or agent compared the text with vendor documentation or with
  the vendor's own source code.

## Run in CI

- Every `notes_code` example that shows output (460 examples, `tools/check_lesson_examples.py`).
  All matched.
- `notes_dev` (`tools/check_notes_dev_examples.py`): the redis-cli sessions that need one server,
  the three self-contained Java classes, the TypeScript error, the CSS grid track widths, the
  form label and validity results, and the wording Chromium uses for a CSP violation.

## Parsed in CI

`govc`, `aws`, `az`, `gcloud` and `kubectl` command lines in all tutorial files (855 in this
pass). Commands quoted only inside prose are not picked up. The AWS tables are from CLI version 1,
so the version 2 commands `sso login` and `logs tail` are listed by hand in the script.
`kubectl argo` is a plugin and is skipped.

Last CI result (run 52718274651 on a temporary branch, since deleted): all example and command
checks passed, and the `apps.tutorials` tests passed (run 52718274801).

## By technology

| Technology | Files | What was done | Changed |
|---|---|---|---|
| PeopleSoft | `notes_dev/peoplesoft-zero-hero.md` | Read in full; psadmin and run status checked in docs | `-c list` does not exist (now `pslist`); `start`/`stop` in 8.62 (`boot`/`shutdown` earlier); `purge` needs `-noarch` or `-arch`; file paths; sample output labelled |
| MongoDB | `notes_dev/mongodb-dba-zero-hero.md` | Read in full | Binary downgrade limits; the restore example does not replay the oplog |
| Redis | `notes_dev/redis-caching-zero-hero.md` | Read in full; part run; hash slots computed; error text from server source | `MISCONF` wording |
| Java and Spring | `notes_dev/java-zero-hero.md` | Read in full; plain classes run | Nothing |
| Frontend | `notes_dev/frontend-web-zero-hero.md` | Read in full; part run | Next.js route parameter type; CSP console message |
| VyOS | both `enrichments/*vyos*` files | Command lines checked against `vyos-1x` 1.4 (sagitta) definitions; prose not reviewed | RPKI cache needs `preference`; `ping ... count N`; configuration-mode prompts |
| Dell Solutions Enabler | `enrichments/infra_dell_emc_track.py` | Command lines reviewed | `-slo` to `-sl` |
| Commvault | `enrichments/infra_commvault_track.py` | Command lines reviewed | `qoperation dataaging` is `qoperation agedata`; `qoperation backup` is deprecated |
| govc | VMware enrichments | Parsed | Nothing |
| AMD SMI | AMD enrichments | Flags checked against `amdsmi_parser.py` | ROCm 7.2 `set --power-cap` syntax noted |
| MAAS | MAAS enrichments | Resource and operation names checked against `maasserver/api`; parameters mostly not | Nothing |
| NVIDIA tools | GPU enrichments | Command lines skimmed; no source or docs comparison | Nothing |
| AWS, Azure, GCP, Kubernetes CLIs | all | Parsed | `gcloud functions describe --v2` |

## Sources

- PeopleTools 8.62 PSADMIN: https://docs.oracle.com/cd/G35125_01/pt862pbr2/eng/pt/tsvt/UsingthePSADMINCommand-LineInterface-c07e70.html
- PeopleTools 8.56 PSADMIN: https://docs.oracle.com/cd/E92519_02/pt856pbr3/eng/pt/tsvt/task_UsingthePSADMINCommand-LineInterface-c07e70.html
- Process status values: https://docs.oracle.com/cd/F82753_01/pt860pbr3/eng/pt/tprs/ViewingtheStatusofProcesses-c07165.html
- MongoDB FCV and downgrades: https://www.mongodb.com/docs/manual/reference/command/setfeaturecompatibilityversion/ and https://www.mongodb.com/docs/manual/release-notes/8.0/
- Redis error strings: https://github.com/redis/redis/blob/7.4/src/server.c
- VyOS definitions: https://github.com/vyos/vyos-1x (branch `sagitta-public-unmaintained`)
- Solutions Enabler service levels (seen as a search excerpt only; dell.com refused the fetch):
  https://www.dell.com/support/manuals/en-us/solutions-enabler/esd_p_se_seam_array_mgmt_cli_user_guide_921/set-service-level-for-a-storage-group
- Commvault: https://documentation.commvault.com/v11/commcell-console/qoperation_agedata.html and
  https://documentation.commvault.com/fujitsu/11.44/commcell-console/command_line_interface_obsolete_commands.html
- AMD SMI: https://github.com/ROCm/amdsmi (`amdsmi_cli/amdsmi_parser.py`, `CHANGELOG.md`)
- MAAS: https://github.com/canonical/maas (`src/maasserver/api`)
- gcloud: https://docs.cloud.google.com/sdk/gcloud/reference/functions/describe

## Not verified

Inside the checked technologies:

- Sample output in `notes_dev` that is not listed under "Run in CI" was written by hand, was not
  captured from a system and is not all labelled as such (MongoDB, Redis cluster, Sentinel,
  replication and monitoring, Spring, Maven, React, Next.js, Playwright, npm).
- MongoDB `notes_dev` sessions are not run. Spring, JUnit, JPA and Maven snippets are not compiled.
- `notes_code` prose and examples without output for MongoDB, Redis, Java and frontend.
- Commvault `cvping`, `qlist storagepolicy` and plain `commvault status`/`restart`: no vendor page
  found that states them in this form.
- Dell `symcfg`, `symdev`, `symaccess` and `symsnapvx` options: reviewed from knowledge only.
- The simulator lessons under `lessons/` still use the older `amd-smi set --power-cap WATTS`.

Not looked at:

- `notes_dev` for every other course, and all of `authored_ops`.
- `enrichments` other than those in the table (Linux, Windows, networking, Cisco, containers,
  Terraform, OpenStack, NetApp, Nmap, Wireshark, AI and data centre tracks), and the prose of the
  GPU and cloud ones.
- `lessons/`, `quiz_bank.py`, `track_tutorials.py`, `deep_dives.py` and the management command data.
