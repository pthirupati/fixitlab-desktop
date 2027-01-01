"""Ten more stages across the five engagements: the work that follows the first delivery."""
from fde_common import add

# ══ Northwind Freight ════════════════════════════════════════════════════════════════════════════════════════════════

add(
    slug="fde-chunking-northwind", engagement="Northwind Freight", stage="Retrieval", language="python",
    title="Northwind's assistant quotes half a procedure",
    difficulty="medium", minutes=35, xp=240,
    summary="Split documents by section, keep the heading with every chunk and overlap long sections so no step is lost.",
    ticket="The pilot answers 'how do I release a held pallet' with steps 1 and 2 and nothing else: documents are cut every "
           "N characters, across headings. Chunk them by structure.",
    objectives=["Never mix two sections in one chunk", "Keep the section heading on each chunk",
                "Overlap consecutive chunks of a long section and lose no line"],
    edit="solution.py",
    files={"solution.py": '''
        def chunk(text, max_lines=4, overlap=1):
            """Sections start at lines beginning "## ". Each chunk is {"heading": str, "lines": [body lines]}.

            A chunk holds at most max_lines non-empty body lines of one section; the next chunk of the same section repeats
            the last `overlap` lines. A section with no body lines gives no chunk. Text before the first heading has
            heading "". overlap must be smaller than max_lines (raise ValueError).
            """
            lines = [l for l in text.splitlines() if l.strip()]
            return [{"heading": "", "lines": lines[i:i + max_lines]} for i in range(0, len(lines), max_lines)]
    '''},
    visible=[("a short section keeps its heading", """
        out = chunk("## Release a pallet\\nOpen the hold.\\nPrint the label.")
        assert out == [{"heading": "Release a pallet", "lines": ["Open the hold.", "Print the label."]}], out
    """)],
    hidden=[
        ("sections are never mixed", """
            out = chunk("intro\\n## A\\na1\\n\\n## Empty\\n## B\\nb1")
            assert out == [{"heading": "", "lines": ["intro"]}, {"heading": "A", "lines": ["a1"]},
                           {"heading": "B", "lines": ["b1"]}], out
        """),
        ("long sections overlap and lose nothing", """
            out = chunk("## S\\n" + "\\n".join(f"s{i}" for i in range(1, 8)), max_lines=3, overlap=1)
            assert [c["lines"] for c in out] == [["s1", "s2", "s3"], ["s3", "s4", "s5"], ["s5", "s6", "s7"]], out
            assert all(c["heading"] == "S" for c in out)
        """),
        ("no chunk that only repeats the overlap", """
            out = chunk("## S\\n1\\n2\\n3\\n4", max_lines=4, overlap=2)
            assert [c["lines"] for c in out] == [["1", "2", "3", "4"]], out
        """),
        ("an overlap that cannot advance is rejected", """
            try:
                chunk("## S\\na", max_lines=2, overlap=2)
            except ValueError:
                pass
            else:
                raise AssertionError("overlap >= max_lines must raise ValueError")
        """),
    ],
    hints=[
        (0, "solution.py cuts by line count only. First group the lines into (heading, body) sections."),
        (10, "A line starting '## ' opens a new section; its heading is the rest of the line."),
        (25, "Within a section step forward by max_lines - overlap, not by max_lines."),
        (40, "Stop as soon as a chunk reaches the last line, or the tail is emitted twice."),
        (60, "Loop: take body[start:start+max_lines]; break when start+max_lines >= len(body); else start += max_lines - overlap."),
    ],
    solution='''
        def chunk(text, max_lines=4, overlap=1):
            if not 0 <= overlap < max_lines:
                raise ValueError("overlap must be smaller than max_lines")
            sections = [("", [])]
            for line in text.splitlines():
                if line.startswith("## "):
                    sections.append((line[3:].strip(), []))
                elif line.strip():
                    sections[-1][1].append(line)
            out = []
            for heading, body in sections:
                start = 0
                while body:
                    out.append({"heading": heading, "lines": body[start:start + max_lines]})
                    if start + max_lines >= len(body):
                        break
                    start += max_lines - overlap
            return out
    ''',
    explanation="Retrieval can only return what a chunk holds; structure-aware chunks keep a procedure and its title together.",
    learn=["Structure aware chunking", "Overlap", "Edge cases that duplicate content"],
    limits=["Chunks are counted in lines; a production pipeline counts model tokens."],
    shortcuts=[("one-chunk-per-section", '''
        def chunk(text, max_lines=4, overlap=1):
            out, head, body = [], "", []
            for line in text.splitlines() + ["## "]:
                if line.startswith("## "):
                    if body:
                        out.append({"heading": head, "lines": body})
                    head, body = line[3:].strip(), []
                elif line.strip():
                    body.append(line)
            return out
    ''')],
)

add(
    slug="fde-ticket-redaction-northwind", engagement="Northwind Freight", stage="Data protection", language="python",
    title="Customer details are being indexed with the support tickets",
    difficulty="medium", minutes=35, xp=240,
    summary="Redact e-mail addresses, phone numbers and card numbers before indexing, without destroying order numbers.",
    ticket="Northwind's privacy officer found phone and card numbers in the search index. Redact them before indexing. Order "
           "numbers look similar and must survive, or support cannot find anything.",
    objectives=["Replace e-mail addresses, international phone numbers and valid card numbers with tags",
                "Leave order numbers and other digits alone", "Report how many of each were removed"],
    edit="solution.py",
    files={"solution.py": '''
        import re


        def redact(text):
            """Return (clean_text, {"email": n, "phone": n, "card": n}).

            email  name@host.tld                                    -> [email]
            phone  starts with + and has 8 to 15 digits, spaces or hyphens allowed between them -> [phone]
            card   13 to 19 digits (spaces or hyphens allowed) that pass the Luhn check          -> [card]
            Anything else, order numbers included, stays as it is.
            """
            clean = re.sub(r"[0-9]", "#", text)
            return clean, {"email": 0, "phone": 0, "card": 0}
    '''},
    visible=[("an address is replaced", """
        clean, n = redact("mail jo.k@acme.example about order NW-20261188")
        assert clean == "mail [email] about order NW-20261188" and n == {"email": 1, "phone": 0, "card": 0}, (clean, n)
    """)],
    hidden=[
        ("phones with and without separators", """
            clean, n = redact("call +49 30 1234-5678 or +14155550123.")
            assert clean == "call [phone] or [phone]." and n["phone"] == 2, clean
        """),
        ("only numbers that pass Luhn are cards", """
            clean, n = redact("card 4111 1111 1111 1111, reference 4111111111111112, order 20261226000917")
            assert clean == "card [card], reference 4111111111111112, order 20261226000917", clean
            assert n["card"] == 1
        """),
        ("short and unprefixed digits stay", """
            text = "bay 12, 3 pallets, ticket 5550123, +12 boxes"
            assert redact(text)[0] == text
        """),
        ("redacting twice changes nothing", """
            once = redact("a@b.example, +442079460000, 4111-1111-1111-1111")[0]
            assert once == "[email], [phone], [card]" and redact(once) == (once, {"email": 0, "phone": 0, "card": 0})
        """),
    ],
    hints=[
        (0, "solution.py blanks every digit. Write one substitution per kind, each with a replacement function that counts."),
        (10, "re.subn returns the new text and the number of replacements."),
        (25, "For phones require a leading + and count digits inside the replacement function before replacing."),
        (40, "Luhn: from the right, double every second digit, subtract 9 if it exceeds 9, the total must divide by 10."),
        (60, "Match cards with r'(?<![\\w+])\\d(?:[ -]?\\d){12,18}(?!\\w)' and return the match unchanged when Luhn fails."),
    ],
    solution='''
        import re


        def _luhn(digits):
            total = 0
            for i, ch in enumerate(reversed(digits)):
                value = int(ch) * (2 if i % 2 else 1)
                total += value - 9 if value > 9 else value
            return total % 10 == 0


        def redact(text):
            counts = {"email": 0, "phone": 0, "card": 0}

            def tag(kind, ok):
                def swap(match):
                    if not ok(re.sub(r"\\D", "", match.group(0))):
                        return match.group(0)
                    counts[kind] += 1
                    return f"[{kind}]"
                return swap

            text = re.sub(r"[\\w.+-]+@[\\w-]+(?:\\.[\\w-]+)+", tag("email", lambda d: True), text)
            text = re.sub(r"\\+\\d(?:[ -]?\\d)*", tag("phone", lambda d: 8 <= len(d) <= 15), text)
            text = re.sub(r"(?<![\\w+])\\d(?:[ -]?\\d){12,18}(?!\\w)", tag("card", _luhn), text)
            return text, counts
    ''',
    explanation="Redaction has to be precise in both directions: what leaks is a breach, what is over-removed breaks the product.",
    learn=["Data minimisation", "Luhn validation", "Counting what was changed"],
    limits=["Pattern matching misses personal data written in words; real deployments add review and sampling."],
)

# ══ Meridian Bank ════════════════════════════════════════════════════════════════════════════════════════════════════

add(
    slug="fde-role-mapping-bank", engagement="Meridian Bank", stage="Integration", language="python",
    title="Everyone from the bank's directory arrives as an administrator",
    difficulty="medium", minutes=35, xp=240,
    summary="Map directory groups to product roles with deny by default and a separation of duties rule.",
    ticket="The single sign-on pilot gives any user with a group containing 'admin' full rights, and users with no group get "
           "editor. The bank will not sign off until mapping is explicit and payment makers cannot also approve.",
    objectives=["Grant roles only for exactly mapped groups", "Give no role when nothing matches",
                "Refuse the combination maker and approver"],
    edit="solution.py",
    files={"solution.py": '''
        MAPPING = {
            "CN=Pay-Makers,OU=Groups,DC=meridian": "payment_maker",
            "CN=Pay-Approvers,OU=Groups,DC=meridian": "payment_approver",
            "CN=Audit,OU=Groups,DC=meridian": "auditor",
            "CN=Platform-Admins,OU=Groups,DC=meridian": "admin",
        }


        def roles_for(groups):
            """Return {"roles": sorted list, "denied": reason or ""}.

            Group names are compared without regard to case. Only exact names in MAPPING grant a role.
            payment_maker together with payment_approver is refused: roles [] and denied "segregation_of_duties".
            auditor must stay read only: with any other role it is refused the same way.
            No mapped group: roles [] and denied "no_role".
            """
            if any("admin" in g.lower() for g in groups):
                return {"roles": ["admin"], "denied": ""}
            return {"roles": [MAPPING.get(g, "editor") for g in groups] or ["editor"], "denied": ""}
    '''},
    visible=[("a mapped maker gets one role", """
        out = roles_for(["CN=Pay-Makers,OU=Groups,DC=meridian"])
        assert out == {"roles": ["payment_maker"], "denied": ""}, out
    """)],
    hidden=[
        ("look-alike groups grant nothing", """
            for groups in ([], ["CN=Coffee-Admins,OU=Groups,DC=meridian"], ["CN=Pay-Makers,OU=Old,DC=meridian"]):
                assert roles_for(groups) == {"roles": [], "denied": "no_role"}, (groups, roles_for(groups))
        """),
        ("case is ignored and duplicates collapse", """
            out = roles_for(["cn=platform-admins,ou=groups,dc=meridian", "CN=Platform-Admins,OU=Groups,DC=meridian", "CN=x"])
            assert out == {"roles": ["admin"], "denied": ""}, out
        """),
        ("conflicting duties are refused", """
            both = ["CN=Pay-Makers,OU=Groups,DC=meridian", "CN=Pay-Approvers,OU=Groups,DC=meridian"]
            assert roles_for(both) == {"roles": [], "denied": "segregation_of_duties"}, roles_for(both)
            audit = ["CN=Audit,OU=Groups,DC=meridian", "CN=Platform-Admins,OU=Groups,DC=meridian"]
            assert roles_for(audit) == {"roles": [], "denied": "segregation_of_duties"}, roles_for(audit)
        """),
        ("an auditor alone is fine", """
            assert roles_for(["CN=Audit,OU=Groups,DC=meridian"]) == {"roles": ["auditor"], "denied": ""}
        """),
    ],
    hints=[
        (0, "solution.py guesses roles from substrings. Look each group up in MAPPING and nothing else."),
        (10, "Build a lower case copy of MAPPING and lower each incoming group."),
        (25, "Collect roles in a set so repeated groups count once."),
        (40, "Check the two conflicts after collecting: maker with approver, and auditor with anything else."),
        (60, "found = {table[g.lower()] for g in groups if g.lower() in table}; then the three outcomes: no_role, segregation_of_duties, sorted(found)."),
    ],
    solution='''
        MAPPING = {
            "CN=Pay-Makers,OU=Groups,DC=meridian": "payment_maker",
            "CN=Pay-Approvers,OU=Groups,DC=meridian": "payment_approver",
            "CN=Audit,OU=Groups,DC=meridian": "auditor",
            "CN=Platform-Admins,OU=Groups,DC=meridian": "admin",
        }


        def roles_for(groups):
            table = {name.lower(): role for name, role in MAPPING.items()}
            found = {table[g.lower()] for g in groups if g.lower() in table}
            if not found:
                return {"roles": [], "denied": "no_role"}
            if {"payment_maker", "payment_approver"} <= found or ("auditor" in found and len(found) > 1):
                return {"roles": [], "denied": "segregation_of_duties"}
            return {"roles": sorted(found), "denied": ""}
    ''',
    explanation="Identity integrations fail open when they infer; a regulated customer needs an explicit table and a default of nothing.",
    learn=["Deny by default", "Explicit claim mapping", "Segregation of duties"],
    limits=["Groups arrive as a list; token validation is a separate stage of this engagement."],
)

add(
    slug="fde-access-recertification-bank", engagement="Meridian Bank", stage="Data and audit", language="sql",
    title="The bank's quarterly access report misses the accounts that matter",
    difficulty="hard", minutes=40, xp=300,
    summary="Write the query that finds privileged access to revoke: dormant, departed or expired, counting only live grants.",
    ticket="The auditors found a departed employee with admin rights that the report never listed, and revoked grants that it "
           "did list. Write the recertification view.",
    objectives=["Consider only privileged grants that are not revoked", "Flag departed, expired and 90 day dormant users",
                "Give one row per user and role with the first reason that applies"],
    edit="solution.sql",
    files={
        "schema.sql": """
            CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, left_on TEXT, last_login TEXT);
            CREATE TABLE grants (user_id INTEGER NOT NULL, role TEXT NOT NULL, privileged INTEGER NOT NULL,
                                 expires_on TEXT, revoked_on TEXT);
            INSERT INTO users VALUES (1,'ines',NULL,'2026-12-20'), (2,'jon','2026-11-02','2026-11-01'), (3,'kim',NULL,'2026-06-01'),
              (4,'lee',NULL,NULL), (5,'mo',NULL,'2026-12-24'), (6,'nia','2026-10-01','2026-09-01');
            INSERT INTO grants VALUES (1,'db_admin',1,'2026-12-01',NULL), (1,'viewer',0,'2026-01-01',NULL),
              (2,'db_admin',1,NULL,NULL), (3,'payments_approver',1,'2027-03-01',NULL), (4,'db_admin',1,NULL,NULL),
              (5,'db_admin',1,'2027-01-31',NULL), (6,'db_admin',1,NULL,'2026-10-02'), (2,'viewer',0,NULL,NULL);
        """,
        "solution.sql": """
            -- Create the view recertify(name, role, reason). Today is 2026-12-28.
            -- Only privileged grants with no revoked_on. reason is the first that applies:
            --   'departed'  the user has a left_on date
            --   'expired'   expires_on is before today
            --   'dormant'   never logged in, or not since 90 days before today
            -- Grants with no reason are not listed.
            CREATE VIEW recertify AS
            SELECT u.name, g.role, 'dormant' AS reason FROM users u JOIN grants g ON g.user_id = u.id
            WHERE u.last_login < '2026-09-29';
        """,
    },
    visible=[("a departed admin is listed", """
        assert ("jon", "db_admin", "departed") in rows("SELECT name, role, reason FROM recertify")
    """)],
    hidden=[
        ("exactly the privileged live grants with their first reason", """
            got = rows("SELECT name, role, reason FROM recertify ORDER BY name, role")
            assert got == [("ines", "db_admin", "expired"), ("jon", "db_admin", "departed"),
                           ("kim", "payments_approver", "dormant"), ("lee", "db_admin", "dormant")], got
        """),
        ("the view follows the data", """
            rows("UPDATE grants SET revoked_on = '2026-12-28' WHERE user_id = 2")
            rows("UPDATE users SET left_on = '2026-12-27' WHERE id = 5")
            got = rows("SELECT name, reason FROM recertify ORDER BY name")
            assert got == [("ines", "expired"), ("kim", "dormant"), ("lee", "dormant"), ("mo", "departed")], got
        """),
    ],
    hints=[
        (0, "solution.sql tests only last_login and ignores privileged, revoked_on, left_on and expires_on."),
        (10, "Filter first: g.privileged = 1 AND g.revoked_on IS NULL."),
        (25, "A CASE expression returns the first matching branch, which gives the order of reasons."),
        (40, "NULL < '2026-09-29' is not true: test last_login IS NULL explicitly."),
        (60, "Wrap the CASE query in a sub-select and keep the rows where reason IS NOT NULL. date('2026-12-28','-90 days') is the cut-off."),
    ],
    solution="""
        CREATE VIEW recertify AS
        SELECT name, role, reason FROM (
          SELECT u.name, g.role,
                 CASE WHEN u.left_on IS NOT NULL THEN 'departed'
                      WHEN g.expires_on < '2026-12-28' THEN 'expired'
                      WHEN u.last_login IS NULL OR u.last_login < date('2026-12-28', '-90 days') THEN 'dormant'
                 END AS reason
          FROM users u JOIN grants g ON g.user_id = u.id
          WHERE g.privileged = 1 AND g.revoked_on IS NULL
        ) WHERE reason IS NOT NULL;
    """,
    explanation="An access report is evidence: it has to include what is risky, exclude what is already revoked and say why.",
    learn=["Access recertification", "NULL in predicates", "Ordered CASE reasons"],
    limits=["SQLite stands in for the bank's warehouse; dates are ISO text."],
)

# ══ Cascade Clinics ══════════════════════════════════════════════════════════════════════════════════════════════════

add(
    slug="fde-gpu-admission-clinic", engagement="Cascade Clinics", stage="Production readiness", language="python",
    title="The clinic's inference server runs out of GPU memory at nine in the morning",
    difficulty="hard", minutes=40, xp=300,
    summary="Admit requests by the memory they will need, queue the rest in order and release memory when they finish.",
    ticket="Every Monday the on-premises model server crashes: it accepts every request and each one reserves a key value cache. "
           "Add admission control from the capacity numbers.",
    objectives=["Charge each request its worst case cache", "Queue in arrival order without overtaking",
                "Reject what can never fit and free memory on completion"],
    edit="solution.py",
    files={"solution.py": '''
        class Admission:
            """kv_bytes_per_token bytes of cache per token; memory_bytes is what remains after the weights.

            submit(rid, prompt_tokens, max_new_tokens) -> "running", "queued" or "rejected"
                need = (prompt_tokens + max_new_tokens) * kv_bytes_per_token.
                rejected: need can never fit. queued: it does not fit now, or somebody is already waiting.
            finish(rid) -> list of ids that started because of it, in arrival order (KeyError if rid is not running).
            used() -> bytes reserved now.
            """

            def __init__(self, memory_bytes, kv_bytes_per_token):
                self.memory, self.per_token, self.running = memory_bytes, kv_bytes_per_token, {}

            def submit(self, rid, prompt_tokens, max_new_tokens):
                self.running[rid] = prompt_tokens * self.per_token
                return "running"

            def finish(self, rid):
                self.running.pop(rid, None)
                return []

            def used(self):
                return sum(self.running.values())
    '''},
    visible=[("a request reserves prompt and answer", """
        a = Admission(1000, 2)
        assert a.submit("r1", 100, 50) == "running" and a.used() == 300, a.used()
    """)],
    hidden=[
        ("too large is rejected, a full server queues", """
            a = Admission(1000, 2)
            assert a.submit("big", 400, 101) == "rejected" and a.used() == 0
            assert a.submit("r1", 300, 100) == "running"
            assert a.submit("r2", 100, 50) == "queued" and a.used() == 800
        """),
        ("nobody overtakes the head of the queue", """
            a = Admission(1000, 1)
            a.submit("r1", 800, 0)
            assert a.submit("r2", 500, 0) == "queued"
            assert a.submit("small", 10, 0) == "queued"
            assert a.finish("r1") == ["r2", "small"] and a.used() == 510
        """),
        ("release starts only what fits", """
            a = Admission(100, 1)
            a.submit("a", 60, 0); a.submit("b", 40, 0); a.submit("c", 50, 0); a.submit("d", 40, 0)
            assert a.finish("b") == [] and a.used() == 60
            assert a.finish("a") == ["c", "d"] and a.used() == 90
        """),
        ("finishing an unknown request is an error", """
            a = Admission(100, 1)
            try:
                a.finish("nope")
            except KeyError:
                pass
            else:
                raise AssertionError("finish() of an unknown id must raise KeyError")
        """),
    ],
    hints=[
        (0, "solution.py charges only the prompt and admits everything. Count max_new_tokens too."),
        (10, "Reject when need > memory_bytes: waiting would never help."),
        (25, "Queue when used() + need > memory, and also whenever the queue is not empty."),
        (40, "Keep the queue as a list of (rid, need) and start from the front only."),
        (60, "finish(): del running[rid] (raises KeyError), then while queue and used()+queue[0][1] <= memory: pop the head and start it."),
    ],
    solution='''
        class Admission:
            def __init__(self, memory_bytes, kv_bytes_per_token):
                self.memory, self.per_token, self.running, self.queue = memory_bytes, kv_bytes_per_token, {}, []

            def submit(self, rid, prompt_tokens, max_new_tokens):
                need = (prompt_tokens + max_new_tokens) * self.per_token
                if need > self.memory:
                    return "rejected"
                if self.queue or self.used() + need > self.memory:
                    self.queue.append((rid, need))
                    return "queued"
                self.running[rid] = need
                return "running"

            def finish(self, rid):
                del self.running[rid]
                started = []
                while self.queue and self.used() + self.queue[0][1] <= self.memory:
                    name, need = self.queue.pop(0)
                    self.running[name] = need
                    started.append(name)
                return started

            def used(self):
                return sum(self.running.values())
    ''',
    explanation="Admission control turns a crash into a queue; charging the worst case is what makes the guarantee hold.",
    learn=["KV cache sizing", "Admission control", "Head of line fairness"],
    limits=["Real servers allocate the cache in blocks and can preempt; this model reserves it up front."],
)

add(
    slug="fde-preflight-clinic", engagement="Cascade Clinics", stage="Provisioning", language="python",
    title="The air-gapped install fails two hours in",
    difficulty="easy", minutes=30, xp=180,
    summary="Check the site before installing and report every problem at once.",
    ticket="On site the installer stopped after two hours: not enough disk. The next attempt stopped on the driver. Write a "
           "preflight that lists every blocker before anything is changed.",
    objectives=["Check disk, memory, driver version and required images", "Report all failures, not the first",
                "Compare versions as numbers"],
    edit="solution.py",
    files={"solution.py": '''
        def preflight(site, need):
            """site: {"disk_gb", "memory_gb", "driver", "images": [..]}; need: {"disk_gb", "memory_gb", "min_driver", "images"}.

            Return a list of failure codes in this order: "disk", "memory", "driver", then "image:<name>" for each missing
            image in the order need lists them. A missing key in site counts as that check failing. [] means go.
            """
            if site["disk_gb"] < need["disk_gb"]:
                return ["disk"]
            if site["driver"] < need["min_driver"]:
                return ["driver"]
            return []
    '''},
    visible=[("a good site passes", """
        need = {"disk_gb": 500, "memory_gb": 128, "min_driver": "550.54", "images": ["api"]}
        assert preflight({"disk_gb": 900, "memory_gb": 256, "driver": "550.90", "images": ["api"]}, need) == []
    """)],
    hidden=[
        ("all failures are listed in order", """
            need = {"disk_gb": 500, "memory_gb": 128, "min_driver": "550.54", "images": ["api", "model", "ui"]}
            got = preflight({"disk_gb": 100, "memory_gb": 64, "driver": "535.10", "images": ["model"]}, need)
            assert got == ["disk", "memory", "driver", "image:api", "image:ui"], got
        """),
        ("driver versions are numbers, not text", """
            need = {"disk_gb": 1, "memory_gb": 1, "min_driver": "550.54", "images": []}
            base = {"disk_gb": 1, "memory_gb": 1, "images": []}
            assert preflight(dict(base, driver="550.127.05"), need) == []
            assert preflight(dict(base, driver="1000.1"), need) == []
            assert preflight(dict(base, driver="550.9"), need) == ["driver"]
        """),
        ("missing facts fail closed", """
            need = {"disk_gb": 1, "memory_gb": 1, "min_driver": "550.54", "images": ["api"]}
            assert preflight({}, need) == ["disk", "memory", "driver", "image:api"]
        """),
    ],
    hints=[
        (0, "solution.py returns at the first problem. Append to a list and return it at the end."),
        (10, "Use site.get(...) so a missing fact does not raise."),
        (25, "Compare versions as tuples of integers: tuple(int(p) for p in text.split('.'))."),
        (40, "An absent driver must count as a failure, so default it to an empty tuple."),
        (60, "Missing images: ['image:' + n for n in need['images'] if n not in site.get('images', [])]."),
    ],
    solution='''
        def _version(text):
            return tuple(int(p) for p in str(text).split(".") if p)


        def preflight(site, need):
            out = []
            if site.get("disk_gb", -1) < need["disk_gb"]:
                out.append("disk")
            if site.get("memory_gb", -1) < need["memory_gb"]:
                out.append("memory")
            if _version(site.get("driver", "")) < _version(need["min_driver"]):
                out.append("driver")
            return out + ["image:" + n for n in need["images"] if n not in site.get("images", [])]
    ''',
    explanation="On a site with no network every restart costs a visit; a complete preflight is cheap insurance.",
    learn=["Preflight checks", "Version comparison", "Fail closed on unknowns"],
    limits=["The site facts are given; collecting them is the installer's job."],
)

# ══ Harbor Foods ═════════════════════════════════════════════════════════════════════════════════════════════════════

add(
    slug="fde-price-history-harbor", engagement="Harbor Foods", stage="Data engineering", language="sql",
    title="Last month's margin report changes every time Harbor edits a price",
    difficulty="hard", minutes=40, xp=300,
    summary="Keep price history with validity ranges and join each sale to the price of its day.",
    ticket="Prices are overwritten, so old sales are revalued at today's price. Build the history from the change log and the "
           "revenue view that uses it.",
    objectives=["Give every price a from and to date with no gap or overlap", "Value each sale at the price of its date",
                "Keep the current price open ended"],
    edit="solution.sql",
    files={
        "schema.sql": """
            CREATE TABLE price_changes (sku TEXT NOT NULL, effective TEXT NOT NULL, cents INTEGER NOT NULL);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, sku TEXT NOT NULL, sold_on TEXT NOT NULL, qty INTEGER NOT NULL);
            INSERT INTO price_changes VALUES ('HF-1','2026-10-01',100), ('HF-1','2026-11-15',120), ('HF-1','2026-12-10',90),
              ('HF-2','2026-09-01',500);
            INSERT INTO sales VALUES (1,'HF-1','2026-10-20',2), (2,'HF-1','2026-11-15',1), (3,'HF-1','2026-12-28',3),
              (4,'HF-2','2026-12-01',1);
        """,
        "solution.sql": """
            -- price_history(sku, valid_from, valid_to, cents): valid_to is the next change's date (exclusive), NULL for the
            -- current price. revenue(id, cents): qty times the price valid on sold_on.
            CREATE VIEW price_history AS SELECT sku, effective AS valid_from, NULL AS valid_to, cents FROM price_changes;
            CREATE VIEW revenue AS SELECT s.id, s.qty * p.cents AS cents FROM sales s JOIN price_history p ON p.sku = s.sku;
        """,
    },
    visible=[("the current price is open ended", """
        assert rows("SELECT cents FROM price_history WHERE sku = 'HF-2' AND valid_to IS NULL") == [(500,)]
    """)],
    hidden=[
        ("ranges join end to start", """
            got = rows("SELECT valid_from, valid_to, cents FROM price_history WHERE sku = 'HF-1' ORDER BY valid_from")
            assert got == [("2026-10-01", "2026-11-15", 100), ("2026-11-15", "2026-12-10", 120), ("2026-12-10", None, 90)], got
        """),
        ("each sale counts once at its day's price", """
            assert rows("SELECT id, cents FROM revenue ORDER BY id") == [(1, 200), (2, 120), (3, 270), (4, 500)]
        """),
        ("a later price does not rewrite old revenue", """
            rows("INSERT INTO price_changes VALUES ('HF-1','2027-01-01',999)")
            assert rows("SELECT id, cents FROM revenue ORDER BY id") == [(1, 200), (2, 120), (3, 270), (4, 500)]
        """),
    ],
    hints=[
        (0, "solution.sql joins every sale to every price of the article. The history needs a real valid_to."),
        (10, "LEAD(effective) OVER (PARTITION BY sku ORDER BY effective) is the next change date."),
        (25, "Join with s.sold_on >= p.valid_from and, when valid_to is set, s.sold_on < p.valid_to."),
        (40, "The end is exclusive: a sale on the change day gets the new price."),
        (60, "ON p.sku = s.sku AND s.sold_on >= p.valid_from AND (p.valid_to IS NULL OR s.sold_on < p.valid_to)."),
    ],
    solution="""
        CREATE VIEW price_history AS
        SELECT sku, effective AS valid_from, LEAD(effective) OVER (PARTITION BY sku ORDER BY effective) AS valid_to, cents
        FROM price_changes;
        CREATE VIEW revenue AS
        SELECT s.id, s.qty * p.cents AS cents FROM sales s
        JOIN price_history p ON p.sku = s.sku AND s.sold_on >= p.valid_from AND (p.valid_to IS NULL OR s.sold_on < p.valid_to);
    """,
    explanation="History with half open validity ranges makes reports reproducible: each fact keeps the price that applied to it.",
    learn=["Slowly changing dimensions", "Window functions", "Half open ranges"],
    limits=["One currency and one change per article per day."],
)

add(
    slug="fde-webhook-idempotency-harbor", engagement="Harbor Foods", stage="Integration", language="python",
    title="Harbor's supplier sends every delivery notice three times",
    difficulty="medium", minutes=35, xp=240,
    summary="Verify the signature, apply each event once and leave a failed one for the retry.",
    ticket="Stock doubles whenever the supplier's system retries its webhook, and anyone who knows the address can post. "
           "Make the receiver safe.",
    objectives=["Reject a body whose signature is wrong", "Apply each event id exactly once",
                "Let an event that failed be retried"],
    edit="solution.py",
    files={"solution.py": '''
        import hashlib
        import hmac
        import json


        class Receiver:
            """handle(body: bytes, signature: str) -> int status.

            signature is the hex HMAC-SHA256 of the body with the shared secret: wrong -> 401.
            A body that is not JSON with "id", "sku" and an integer "qty" -> 400.
            An id already applied -> 200 and nothing happens. Otherwise call apply(sku, qty): success -> 200;
            if it raises -> 500, and a later delivery of the same id must try again.
            """

            def __init__(self, secret, apply):
                self.secret, self.apply = secret, apply

            def handle(self, body, signature):
                event = json.loads(body)
                self.apply(event["sku"], event["qty"])
                return 200
    '''},
    visible=[("a signed event is applied", """
        import hashlib, hmac
        done = []
        r = Receiver(b"k", lambda s, q: done.append((s, q)))
        body = b'{"id": "e1", "sku": "HF-1", "qty": 4}'
        assert r.handle(body, hmac.new(b"k", body, hashlib.sha256).hexdigest()) == 200 and done == [("HF-1", 4)]
    """)],
    hidden=[
        ("a wrong signature changes nothing", """
            done = []
            r = Receiver(b"k", lambda s, q: done.append(s))
            assert r.handle(b'{"id": "e1", "sku": "HF-1", "qty": 4}', "0" * 64) == 401 and done == []
        """),
        ("redelivery applies once", """
            import hashlib, hmac
            done = []
            r = Receiver(b"k", lambda s, q: done.append(q))
            body = b'{"id": "e2", "sku": "HF-1", "qty": 4}'
            sig = hmac.new(b"k", body, hashlib.sha256).hexdigest()
            assert [r.handle(body, sig) for _ in range(3)] == [200, 200, 200] and done == [4], done
        """),
        ("a failed apply is retried", """
            import hashlib, hmac
            calls = []
            def flaky(sku, qty):
                calls.append(qty)
                if len(calls) == 1:
                    raise RuntimeError("database down")
            r = Receiver(b"k", flaky)
            body = b'{"id": "e3", "sku": "HF-1", "qty": 2}'
            sig = hmac.new(b"k", body, hashlib.sha256).hexdigest()
            assert [r.handle(body, sig), r.handle(body, sig), r.handle(body, sig)] == [500, 200, 200] and calls == [2, 2], calls
        """),
        ("malformed bodies are refused", """
            import hashlib, hmac
            r = Receiver(b"k", lambda s, q: None)
            for body in (b"nonsense", b"[1]", b'{"id": "x", "sku": "HF-1"}', b'{"id": "x", "sku": "HF-1", "qty": "4"}'):
                assert r.handle(body, hmac.new(b"k", body, hashlib.sha256).hexdigest()) == 400, body
        """),
    ],
    hints=[
        (0, "solution.py trusts and reapplies everything. Verify, parse, deduplicate, then apply, in that order."),
        (10, "Compare signatures with hmac.compare_digest."),
        (25, "Keep a set of applied ids on the receiver."),
        (40, "Add the id to the set only after apply() returns."),
        (60, "try: self.apply(...) except Exception: return 500; then self.seen.add(event['id']); return 200."),
    ],
    solution='''
        import hashlib
        import hmac
        import json


        class Receiver:
            def __init__(self, secret, apply):
                self.secret, self.apply, self.seen = secret, apply, set()

            def handle(self, body, signature):
                if not hmac.compare_digest(hmac.new(self.secret, body, hashlib.sha256).hexdigest(), signature):
                    return 401
                try:
                    event = json.loads(body)
                    key, sku, qty = str(event["id"]), str(event["sku"]), event["qty"]
                except (ValueError, KeyError, TypeError):
                    return 400
                if type(qty) is not int:
                    return 400
                if key in self.seen:
                    return 200
                try:
                    self.apply(sku, qty)
                except Exception:
                    return 500
                self.seen.add(key)
                return 200
    ''',
    explanation="At least once delivery is normal; the receiver makes the effect happen exactly once and only for the real sender.",
    learn=["Webhook signatures", "Idempotency", "Retry semantics"],
    limits=["The applied ids are held in memory; production keeps them in the same transaction as the stock change."],
    shortcuts=[("remember-before-applying", '''
        import hashlib
        import hmac
        import json


        class Receiver:
            def __init__(self, secret, apply):
                self.secret, self.apply, self.seen = secret, apply, set()

            def handle(self, body, signature):
                if not hmac.compare_digest(hmac.new(self.secret, body, hashlib.sha256).hexdigest(), signature):
                    return 401
                try:
                    event = json.loads(body)
                    key, sku, qty = event["id"], event["sku"], event["qty"]
                except (ValueError, KeyError, TypeError):
                    return 400
                if type(qty) is not int:
                    return 400
                if key in self.seen:
                    return 200
                self.seen.add(key)
                try:
                    self.apply(sku, qty)
                except Exception:
                    return 500
                return 200
    ''')],
)

# ══ Tidewater Utilities ══════════════════════════════════════════════════════════════════════════════════════════════

add(
    slug="fde-error-budget-tidewater", engagement="Tidewater Utilities", stage="Production readiness", language="python",
    title="Tidewater is paged for noise and slept through the outage",
    difficulty="hard", minutes=40, xp=300,
    summary="Page on error budget burn over two windows instead of a fixed error percentage.",
    ticket="The pilot's alert fires on any five minutes above 1% errors, so it paged twelve times for blips and missed a slow "
           "failure that used up the month. Alert on burn rate.",
    objectives=["Compute burn rate against the objective", "Page only when a long and a short window both burn fast",
                "Open a ticket for a slow burn"],
    edit="solution.py",
    files={"solution.py": '''
        SLO = 0.999


        def decide(minutes):
            """minutes: list of (requests, errors), oldest first, one per minute. Return "page", "ticket" or "ok".

            burn(window) = (errors / requests over the last `window` minutes) / (1 - SLO); 0 when there were no requests.
            page   : burn(60) >= 14.4 and burn(5) >= 14.4
            ticket : otherwise, burn(360) >= 6 and burn(30) >= 6
            """
            requests, errors = minutes[-1]
            return "page" if errors > 0.01 * requests else "ok"
    '''},
    visible=[("a healthy service is quiet", """
        assert decide([(1000, 0)] * 400) == "ok"
    """)],
    hidden=[
        ("a blip does not page", """
            assert decide([(1000, 0)] * 399 + [(1000, 100)]) == "ok"
        """),
        ("a real outage pages", """
            assert decide([(1000, 0)] * 340 + [(1000, 200)] * 60) == "page"
        """),
        ("a recovered outage does not page", """
            out = decide([(1000, 0)] * 340 + [(1000, 200)] * 50 + [(1000, 0)] * 10)
            assert out != "page", out
        """),
        ("a slow burn opens a ticket", """
            assert decide([(1000, 8)] * 360) == "ticket"
        """),
        ("quiet minutes are weighted by traffic", """
            assert decide([(0, 0)] * 10) == "ok"
            assert decide([(100000, 0)] * 359 + [(10, 10)]) == "ok"
        """),
    ],
    hints=[
        (0, "solution.py looks at one minute. Sum requests and errors over a window first, then divide."),
        (10, "minutes[-60:] is the last hour; it also works when there are fewer rows."),
        (25, "With a 99.9% objective the budget is 0.001, so 1.44% errors is a burn of 14.4."),
        (40, "Do not average per minute ratios: a quiet minute would weigh as much as a busy one."),
        (60, "def burn(n): r = sum(x[0] for x in minutes[-n:]); return 0 if not r else sum(x[1] for x in minutes[-n:]) / r / (1 - SLO)."),
    ],
    solution='''
        SLO = 0.999


        def decide(minutes):
            def burn(window):
                part = minutes[-window:]
                requests = sum(r for r, _ in part)
                return sum(e for _, e in part) / requests / (1 - SLO) if requests else 0

            if burn(60) >= 14.4 and burn(5) >= 14.4:
                return "page"
            if burn(360) >= 6 and burn(30) >= 6:
                return "ticket"
            return "ok"
    ''',
    explanation="Burn rate alerts page on what threatens the objective; the short window stops the alert once the problem is over.",
    learn=["Error budgets", "Multi window burn rate alerts", "Traffic weighted ratios"],
    limits=["Windows are computed from a list; a real system queries a time series database."],
)

add(
    slug="fde-token-budget-tidewater", engagement="Tidewater Utilities", stage="Production readiness", language="python",
    title="One department uses up everyone's model capacity",
    difficulty="medium", minutes=35, xp=240,
    summary="Give each tenant a token bucket charged by model tokens, with a clear wait time when it is empty.",
    ticket="A batch job from billing starves the control room assistant. Limit each department by tokens per minute, without "
           "letting an idle one save up an unlimited burst.",
    objectives=["Refill each tenant's bucket with time, up to its capacity", "Charge only requests that are allowed",
                "Say how long to wait"],
    edit="solution.py",
    files={"solution.py": '''
        class Limiter:
            """allow(tenant, tokens, now) -> (allowed: bool, retry_after_seconds: float).

            Each tenant has its own bucket of `capacity` tokens, full at first use, refilled at capacity per 60 seconds.
            Allowed requests take their tokens and return (True, 0.0). Refused ones take nothing and return the seconds
            until the bucket will hold enough; a request larger than capacity returns (False, -1.0).
            """

            def __init__(self, capacity):
                self.capacity, self.used = capacity, 0

            def allow(self, tenant, tokens, now):
                self.used += tokens
                return self.used <= self.capacity, 0.0
    '''},
    visible=[("a request within the budget passes", """
        assert Limiter(600).allow("ops", 100, now=0.0) == (True, 0.0)
    """)],
    hidden=[
        ("tenants are independent", """
            l = Limiter(600)
            assert l.allow("billing", 600, 0.0)[0] and not l.allow("billing", 1, 0.0)[0]
            assert l.allow("control-room", 600, 0.0) == (True, 0.0)
        """),
        ("tokens come back with time and the wait is exact", """
            l = Limiter(600)
            l.allow("a", 600, 0.0)
            ok, wait = l.allow("a", 100, 4.0)
            assert not ok and abs(wait - 6.0) < 1e-6, (ok, wait)
            assert l.allow("a", 100, 10.0) == (True, 0.0)
        """),
        ("idle time does not build a bigger burst", """
            l = Limiter(600)
            l.allow("a", 600, 0.0)
            assert l.allow("a", 600, 3600.0)[0]
            assert not l.allow("a", 1, 3600.0)[0]
        """),
        ("too large never fits and costs nothing", """
            l = Limiter(600)
            assert l.allow("a", 601, 0.0) == (False, -1.0)
            assert l.allow("a", 600, 0.0) == (True, 0.0)
        """),
    ],
    hints=[
        (0, "solution.py has one counter that never refills. Keep (level, last_seen) per tenant."),
        (10, "The refill rate is capacity / 60 tokens per second."),
        (25, "level = min(capacity, level + (now - last) * rate) before every decision."),
        (40, "A refused request must not lower the level."),
        (60, "When level < tokens return (False, (tokens - level) / rate); handle tokens > capacity first."),
    ],
    solution='''
        class Limiter:
            def __init__(self, capacity):
                self.capacity, self.buckets = capacity, {}

            def allow(self, tenant, tokens, now):
                if tokens > self.capacity:
                    return False, -1.0
                rate = self.capacity / 60
                level, last = self.buckets.get(tenant, (self.capacity, now))
                level = min(self.capacity, level + (now - last) * rate)
                if level < tokens:
                    self.buckets[tenant] = (level, now)
                    return False, (tokens - level) / rate
                self.buckets[tenant] = (level - tokens, now)
                return True, 0.0
    ''',
    explanation="Per tenant buckets keep one workload from starving the rest and tell the caller when to come back.",
    learn=["Token buckets", "Fair sharing", "Retry-After"],
    limits=["State is per process; several replicas would share it in a fast store."],
)
