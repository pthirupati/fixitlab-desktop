"""Synthetic interview-answer evaluation corpus, batch D (Terraform, Security, VMware)."""

ITEMS = [
    # ------------------------------------------------------------------ Terraform
    {
        "id": "tf-remote-state-locking",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "Six engineers run Terraform from laptops and CI against the same infrastructure. How do you store state safely and stop two people applying at once?",
        "expert": (
            "I would get the state off laptops and into a remote backend, for example an S3 bucket with versioning and "
            "server-side encryption, plus a DynamoDB table keyed on LockID for locking. In the backend block I set the "
            "bucket, key, region, encrypt and the lock table, then run terraform init with the migrate-state flag so the "
            "existing local file is copied over. From then on plan and apply write a lock item first, so a second run fails "
            "with a lock message instead of corrupting the file. Versioning gives me a rollback if state ever gets damaged, "
            "and IAM restricts who can read it, since state holds secrets in plain text. To verify, I start an apply in one "
            "shell and try another; the second should be refused and show who holds the lock."
        ),
        "expert_terse": (
            "Remote backend: versioned, encrypted S3 bucket with a DynamoDB lock table. Migrate with init. A concurrent "
            "apply gets rejected with lock info. Tighten IAM, because state contains secrets."
        ),
        "expert_nonnative": (
            "We must not keep the state in laptop. I put it in remote backend, S3 bucket with versioning and encryption, and "
            "one DynamoDB table for the lock. After I add the backend block I run terraform init with migrate state option. "
            "Then when one person is running apply, the second person get error that state is locked, so no two writes in "
            "the same time. Also I limit access with IAM because the state have secret values inside."
        ),
        "expert_typos": (
            "i'd move state to a remote backend, s3 bucket w/ versioning and encrption on, and a dynamodb table for lockign. "
            "add the backend block then terraform init -migrate-state. whn a second person runs apply it fails with a lock "
            "error insted of corupting the file. also lock down iam becuase state has secrets in it"
        ),
        "expert_cmd": (
            "terraform { backend \"s3\" { bucket = \"team-tfstate\" key = \"prod/terraform.tfstate\" region = \"us-east-1\" "
            "encrypt = true dynamodb_table = \"tf-locks\" } }\n"
            "aws s3api put-bucket-versioning --bucket team-tfstate --versioning-configuration Status=Enabled\n"
            "terraform init -migrate-state\n"
            "terraform plan   # in a second shell while the first apply runs: expect a state lock error"
        ),
        "good": (
            "Use a remote backend like S3 so everyone shares one state, and enable locking with a DynamoDB table so only "
            "one apply runs at a time. Turn on bucket versioning and encryption as well. Then migrate with terraform init "
            "and test by starting two applies to confirm the second one is blocked."
        ),
        "mediocre": (
            "I would put the state in a remote backend such as S3 instead of local files and enable locking so people "
            "do not overwrite each other's changes."
        ),
        "weak": "Just keep the state file in git and tell everyone on the team to ask in chat before they run apply.",
        "wrong": (
            "I would keep the state in a shared Redis cache and rely on the provider plugin cache to serialize runs. "
            "Terraform fmt takes a mutex on every resource, so concurrent applies automatically queue up and nobody "
            "needs a lock table."
        ),
        "offtopic": (
            "Honestly the best part of our team is the Friday lunch. We rotate who picks the place, and last week "
            "somebody brought homemade dumplings. I am also trying to get everyone to join a weekend hiking group."
        ),
        "stuffing": (
            "terraform backend s3 dynamodb LockID lock versioning encrypt init migrate-state tfstate state iam bucket "
            "force-unlock backend s3 dynamodb_table remote state"
        ),
        "filler": (
            "With Terraform I would carefully analyse the situation, collaborate with the wider team, and follow best "
            "practices so that we deliver a robust, scalable and maintainable solution. Communication and a "
            "well-documented approach are the key things to get right here."
        ),
    },
    {
        "id": "tf-count-vs-for-each",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "You create five subnets with count over a list and someone deletes the second entry. Why does plan want to destroy and recreate others, and how do you fix it?",
        "expert": (
            "With count, each instance is tracked by its numeric index, so subnets are stored as subnet[0] through "
            "subnet[4]. When the second item leaves the list, everything after it shifts down one slot, and Terraform "
            "sees the addresses pointing at different values, so it plans to modify or replace them. The fix is for_each "
            "over a map or set keyed by a stable name, such as the AZ or the subnet name, so state addresses look like "
            "subnet[\"app-b\"] and removing one key only touches that one. To migrate without destroying anything, I "
            "use moved blocks or terraform state mv to rename each index address to its key, then run plan and "
            "confirm it reports zero changes before applying."
        ),
        "expert_terse": (
            "Count addresses by position, so deleting one shifts every later index and triggers replacements. Use "
            "for_each keyed by stable names, move state addresses over, and check plan shows no changes."
        ),
        "expert_nonnative": (
            "When we use count, Terraform remember the resources by the number, like zero, one, two. If I remove the "
            "second item, the next items move their number, so Terraform think they are changed and want to destroy "
            "them. Better is for_each with a map and a stable key, for example the name of subnet. Then removing one key "
            "touch only this one. For migration I do state mv or moved block and I check that plan show no change."
        ),
        "expert_typos": (
            "count tracks things by index so when u delete item 2 everythng after it shifts and tf thinks its all "
            "diffrent. switch to for_each w/ a map keyd by name so adresses are stable. use moved blocks or state mv to "
            "migrate and make sure plan says no changes befor you apply"
        ),
        "expert_cmd": (
            "resource \"aws_subnet\" \"this\" { for_each = var.subnets; cidr_block = each.value.cidr; "
            "availability_zone = each.value.az; vpc_id = aws_vpc.main.id }\n"
            "terraform state mv 'aws_subnet.this[2]' 'aws_subnet.this[\"app-c\"]'\n"
            "terraform plan   # expect: No changes"
        ),
        "good": (
            "Count uses list positions as the identity, so removing an item in the middle shifts the indexes and makes "
            "Terraform think later resources changed. Using for_each with stable keys avoids this. I would migrate "
            "with state mv and run plan to confirm nothing gets destroyed."
        ),
        "mediocre": (
            "Count depends on the order of the list, so changing the list changes the resources. for_each is generally "
            "safer for this kind of case."
        ),
        "weak": "Probably a Terraform bug. I would just apply it and recreate the subnets, or run destroy and start again.",
        "wrong": (
            "This happens because the AWS provider randomizes subnet ordering on every refresh. The correct fix is to "
            "set lifecycle ignore_changes on the VPC and pin the provider to an older version so the subnet ids stop "
            "being regenerated."
        ),
        "offtopic": (
            "I think the real challenge in any job is staying positive. Our manager organises a monthly game night and "
            "it really helps people bond. Outside work I am mostly planning a trip to the coast with my family."
        ),
        "stuffing": (
            "terraform count for_each index address state mv moved plan subnet map set key each.key each.value "
            "toset aws_subnet shift replace count.index for_each"
        ),
        "filler": (
            "Terraform is a powerful tool and I would approach any change thoughtfully. I would review the "
            "requirements, align with stakeholders, apply industry best practices and ensure the outcome is "
            "reliable, secure and easy for the team to support over time."
        ),
    },
    {
        "id": "tf-import-drift",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "A teammate created a production security group by hand in the console. How do you bring it under Terraform management without recreating it?",
        "expert": (
            "I write a resource block that matches the existing group, then import it so state links to the real object. "
            "On a current version I prefer an import block with the resource address and the security group id, then "
            "run terraform plan with the generate-config-out flag to draft the arguments, or I write them by hand and "
            "use the terraform import command. Next I run plan and read it carefully; the goal is zero diff. If it "
            "shows differences in rules, tags or descriptions I adjust the configuration until it matches reality, "
            "because otherwise the next apply would silently alter production. Only then do I commit it and let CI "
            "apply, and I tell the team the console is no longer the place to edit it."
        ),
        "expert_terse": (
            "Write the matching resource block, import by id (import block or CLI), then iterate on the config until plan shows no diff. Commit it and stop console edits."
        ),
        "expert_nonnative": (
            "First I write the resource block in code same like the real security group. Then I do import with the "
            "id of group, new Terraform can use import block, or the old command. After this I run plan and I look if "
            "have any difference. I fix my code until the plan say no changes, because if not, apply can change the "
            "production by accident. At the end we agree nobody edit in console again."
        ),
        "expert_typos": (
            "write a resource block that mirrors the sg then import it by id, import block or terraform import. "
            "then run plan and keep tweaking the config til theres no diff, otherwise the next apply will chnage "
            "prod rules by accidnet. commit it after and tell evryone to stop clickops"
        ),
        "expert_cmd": (
            "import { to = aws_security_group.web; id = \"sg-0abc123def456\" }\n"
            "terraform plan -generate-config-out=generated.tf\n"
            "terraform plan   # iterate until: No changes\n"
            "terraform apply"
        ),
        "good": (
            "Write a resource block for the group and use terraform import with its id so the state knows about it. "
            "Then run plan and tweak the configuration until it shows no changes, so the apply will not alter "
            "production rules."
        ),
        "mediocre": (
            "I would use terraform import to add the existing security group to the state and then check the plan "
            "looks right."
        ),
        "weak": "Delete the security group in the console and let Terraform create a new one, it is quicker.",
        "wrong": (
            "Run terraform refresh and Terraform will automatically discover every resource in the account and write "
            "the configuration for you. Then use terraform taint on the group so it takes ownership of it."
        ),
        "offtopic": (
            "I find that good communication beats tools every time. We have a very friendly office with a coffee "
            "machine everyone argues about. This weekend I am hoping to finally repaint my living room."
        ),
        "stuffing": (
            "terraform import state resource id sg security group plan drift generate-config-out import block "
            "aws_security_group no changes diff tags rules clickops import"
        ),
        "filler": (
            "I would handle the Terraform migration professionally, engaging the relevant people, documenting "
            "everything and following established processes. The goal is a clean, repeatable and compliant "
            "outcome that fits our overall infrastructure strategy."
        ),
    },
    {
        "id": "tf-stuck-state-lock",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "A CI runner crashed mid-apply and now every run fails with Error acquiring the state lock. What do you check, and how do you safely clear it?",
        "expert": (
            "First I read the error, because it prints the lock ID, who took it, the operation and the timestamp. I "
            "confirm that run is truly dead: check the CI job status, make sure no other apply is running, and look at "
            "the DynamoDB lock table item if the backend is S3. Only once I am sure nobody is writing do I run "
            "terraform force-unlock with that lock ID. I also check whether the crash left a partial apply, so I run a "
            "fresh plan and compare against the state, since resources may exist that were never recorded. If so I "
            "import them. Afterwards I add a timeout and lock-timeout flag in CI so this recovers more cleanly next time."
        ),
        "expert_terse": (
            "Read the lock id and owner from the error, verify the CI job is really dead, then terraform force-unlock <id>. Re-plan afterward to catch half-applied resources and import any orphans."
        ),
        "expert_nonnative": (
            "I look the error message first, it show the lock id and who has the lock and the time. I check that the "
            "CI job is really finished or killed, and nobody else is running apply. When I am sure, I use terraform "
            "force-unlock with the id. After, I run the plan again because the crash maybe leave some resources "
            "created but not in state, then I import it if need."
        ),
        "expert_typos": (
            "read the error its got the lock id owner and time. make sure the ci job is realy dead and no one else "
            "is applyin. then terraform force-unlock <id>. rerun plan after becuase the crash cud have left "
            "half created resources not in state, import them if so"
        ),
        "expert_cmd": (
            "terraform plan   # note Lock Info: ID, Who, Created\n"
            "aws dynamodb get-item --table-name tf-locks --key '{\"LockID\":{\"S\":\"team-tfstate/prod/terraform.tfstate\"}}'\n"
            "terraform force-unlock 3f1c9a2e-0000-4a1b-9c2d-aaaaaaaaaaaa\n"
            "terraform plan"
        ),
        "good": (
            "The error shows the lock id and who holds it. I would confirm the CI job is dead and no one else is "
            "applying, then use terraform force-unlock with that id. After that I would run plan again to check "
            "nothing was left half applied."
        ),
        "mediocre": (
            "I would find the lock and remove it with force-unlock after making sure nobody else is running Terraform."
        ),
        "weak": "Just delete the state file and run apply again, that normally clears whatever is stuck.",
        "wrong": (
            "The lock is held by the provider plugin process, so I would kill terraform-provider-aws on the runner and "
            "rerun terraform init -upgrade. That regenerates the lock file and releases the remote state lock."
        ),
        "offtopic": (
            "What I enjoy most is the mentoring side of things. We have a great culture where seniors pair with new "
            "joiners. On weekends I usually cook for friends and try out new recipes from my grandmother."
        ),
        "stuffing": (
            "terraform force-unlock lock id dynamodb LockID state lock apply ci runner crash plan import lock-timeout "
            "s3 backend who created operation force-unlock state"
        ),
        "filler": (
            "When facing a Terraform problem I would stay calm, gather the facts and work with the team to determine "
            "the best approach. Following best practices and clear communication ensures we resolve issues and "
            "deliver dependable results."
        ),
    },
    {
        "id": "tf-multi-env-layout",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "Design a Terraform layout for dev, staging and prod that reuses code but limits the blast radius of a bad change. What would you choose?",
        "expert": (
            "I would put reusable pieces in versioned modules, each in its own repo or tagged directory, and keep thin "
            "root configurations per environment that only pass variables. Each environment gets its own state, with a "
            "different backend key or even a separate account, so a mistake in dev can never touch prod state. I "
            "avoid relying only on workspaces for prod separation because they share a backend and credentials. "
            "Prod modules are pinned to a released tag while dev tracks newer ones, so changes are promoted. CI runs "
            "plan on pull request, requires approval for prod apply, and I split big stacks, like network and "
            "compute, so a plan stays small and fast. Verification is the plan output reviewed before merge."
        ),
        "expert_terse": (
            "Versioned modules, thin per-environment roots with separate state and ideally separate accounts. Pin prod to released module tags, plan on PR, gated apply, and split large stacks."
        ),
        "expert_nonnative": (
            "I make the common code as modules with version tag. For each environment I have small root folder with "
            "only variables. Every environment use own state file, better also different cloud account, so the error "
            "in dev cannot reach prod. I do not use only workspace for this. Prod use the tagged version of module, "
            "dev can test the new one first. In CI, plan run on pull request and prod apply need one approval."
        ),
        "expert_typos": (
            "modules for the reusable stuff with version tags, then a small root dir per env that just passes vars. "
            "seperate state per env and preferably seperate accounts so a dev mistake cant hit prod. workspaces "
            "alone arent enough isolation. pin prod to a tag, plan on PR, manual aproval for prod apply"
        ),
        "expert_cmd": (
            "modules/vpc  modules/app   # tagged v1.4.0\n"
            "envs/dev/main.tf:  module \"app\" { source = \"git::https://git.example.com/tf-modules.git//app?ref=v1.5.0-rc1\" }\n"
            "envs/prod/main.tf: module \"app\" { source = \"git::https://git.example.com/tf-modules.git//app?ref=v1.4.0\" }\n"
            "terraform -chdir=envs/prod init -backend-config=prod.hcl\n"
            "terraform -chdir=envs/prod plan -out=tfplan"
        ),
        "good": (
            "I would use modules for the shared code and a separate root and state per environment, ideally in "
            "separate accounts. Prod would pin a released module version. CI would run plan on pull requests and "
            "require approval before applying to prod."
        ),
        "mediocre": (
            "Use modules so code is reused, and keep separate state for each environment so they don't affect each other."
        ),
        "weak": "Copy the same files into three folders and change the names. If something breaks we can fix it in prod.",
        "wrong": (
            "I would put all three environments in one state file and use the count meta-argument with a conditional "
            "on terraform.workspace to switch. Terraform locks prevent prod resources from being changed unless the "
            "dev tag matches, so blast radius is handled."
        ),
        "offtopic": (
            "I like working somewhere with flexible hours so I can pick up my kids. Our last offsite was a bowling "
            "evening and it was honestly a lot of fun. I am also training for a half marathon in spring."
        ),
        "stuffing": (
            "terraform modules workspaces backend state per environment account pinned version tag source ref plan "
            "apply ci approval root module envs dev staging prod blast radius"
        ),
        "filler": (
            "For a multi-environment Terraform setup I would design a clean and scalable architecture, aligning with "
            "organisational standards and best practices. Collaboration with stakeholders and attention to "
            "governance would ensure a secure, maintainable and future-proof platform."
        ),
    },
    {
        "id": "tf-refactor-moved",
        "technology": "Terraform",
        "topic": "terraform",
        "round_type": "technical",
        "question": "You must rename a resource and move it into a module in a live production stack without any destroy or downtime. Walk through exactly how you do it.",
        "expert": (
            "Terraform tracks identity by address, so a rename looks like destroy plus create unless I tell it "
            "otherwise. I add a moved block mapping the old address to the new one inside the module, for example "
            "from aws_db_instance.main to module.db.aws_db_instance.main, and commit it with the refactor. Then I run "
            "plan and look for the line saying the resource has moved, with no create or destroy. For older versions "
            "or one-off cases, terraform state mv does the same against the state, after I take a state backup. As a "
            "safety net, I put prevent_destroy on critical resources first so a mistake errors out, and I only apply "
            "when the plan summary shows zero adds and zero destroys."
        ),
        "expert_terse": (
            "Use a moved block from old address to the module address, or state mv after backing up state. Add prevent_destroy beforehand, and apply only if plan shows zero adds/destroys."
        ),
        "expert_nonnative": (
            "Terraform know resource by the address, so if I only rename, it think destroy and create. I write a "
            "moved block from the old address to new address in the module. Then I run plan, and it must say the "
            "resource is moved, no create no destroy. For old Terraform I use state mv, but first I make a backup of "
            "state. Also I put prevent_destroy before, as the safety, and I apply only if plan has zero destroy."
        ),
        "expert_typos": (
            "terraform ids resources by address so a plain rename = destroy+create. add a moved block old addr -> "
            "module addr, then plan and check it says moved with no destroy. on old versions use state mv after "
            "backing up state. i also set prevent_destroy first just incase and only aplly when theres 0 to destroy"
        ),
        "expert_cmd": (
            "terraform state pull > backup.tfstate\n"
            "moved { from = aws_db_instance.main  to = module.db.aws_db_instance.main }\n"
            "lifecycle { prevent_destroy = true }\n"
            "terraform plan   # expect: 0 to add, 0 to change, 0 to destroy; 1 moved\n"
            "terraform apply"
        ),
        "good": (
            "I would add a moved block from the old address to the new module address so Terraform treats it as a "
            "move and not a recreate. Then run plan and make sure it shows no destroys, and back up the state before "
            "applying."
        ),
        "mediocre": (
            "I would use terraform state mv so the resource is renamed in the state, then run plan to see that nothing changes."
        ),
        "weak": "Rename it in the code and apply during a quiet hour. If it gets recreated we will restore from backup.",
        "wrong": (
            "Terraform automatically detects renamed resources by comparing their ARNs, so you just rename the block "
            "and run terraform refresh. If it still shows a destroy, set create_before_destroy on the database and "
            "that guarantees zero downtime."
        ),
        "offtopic": (
            "Over the years I learned that being approachable matters. People remember kindness more than code. "
            "These days I spend my evenings gardening and my tomatoes are finally coming in, which makes me very happy."
        ),
        "stuffing": (
            "terraform moved block state mv address module rename refactor prevent_destroy plan state pull backup "
            "no destroy create_before_destroy lifecycle module.db address moved"
        ),
        "filler": (
            "A production refactor in Terraform requires careful planning, strong communication and a focus on "
            "quality. I would engage the stakeholders, follow our change process and make sure we deliver a safe, "
            "robust and well-governed outcome."
        ),
    },
    # ------------------------------------------------------------------ Security
    {
        "id": "sec-sql-injection",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "A login form builds its query by concatenating the username into the SQL string. How can it be attacked and how do you fix it properly?",
        "expert": (
            "Because user input becomes part of the SQL text, an attacker can type something like a quote followed by "
            "OR 1=1 and a comment marker, which changes the query logic and can log in as anyone, or use UNION to "
            "read other tables. The real fix is parameterized queries, also called prepared statements, where the "
            "SQL structure is sent first and the values are bound separately, so they are never parsed as code. An "
            "ORM does this for you if you avoid raw string building. I add input validation as a second layer, run "
            "the application with a least-privilege database account, and test with a tool like sqlmap or a manual "
            "payload to verify the injection no longer works."
        ),
        "expert_terse": (
            "Concatenation lets input rewrite the query, e.g. ' OR 1=1 --. Use parameterized queries so values are bound, not parsed. Least-privilege DB user, validate input, retest with sqlmap."
        ),
        "expert_nonnative": (
            "The user input go inside the SQL text, so attacker can write quote and OR 1=1, and the query is changed "
            "and he can enter without password. Also he can use UNION to read other table. The good solution is "
            "prepared statement, where the query and the value are sent separate and the value is never executed as "
            "code. Additionally I give to database account only minimum rights and I test with sqlmap after fix."
        ),
        "expert_typos": (
            "since input is glued into the sql, attacker can send ' OR 1=1 -- and bypass login or use UNION to dump "
            "tables. fix is parametrized queries / prepared statments so values are bound not parsed. also least "
            "privelege db account and validate input. rerun sqlmap to confrim its fixed"
        ),
        "expert_cmd": (
            "cursor.execute(\"SELECT id FROM users WHERE name = %s AND pw_hash = %s\", (username, pw_hash))\n"
            "GRANT SELECT, INSERT, UPDATE ON app.* TO 'webapp'@'10.0.%';\n"
            "sqlmap -u 'https://app.example.com/login' --data='user=a&pass=b' --batch"
        ),
        "good": (
            "An attacker can inject SQL through the username, for example with a quote and OR 1=1, to bypass the "
            "login. The fix is to use parameterized queries or prepared statements instead of concatenation, and to "
            "test again afterwards with a payload or sqlmap."
        ),
        "mediocre": (
            "It is SQL injection. You should use prepared statements and validate user input so attackers cannot send bad queries."
        ),
        "weak": "I would just block the quote character and hope that is enough, or put it behind a firewall.",
        "wrong": (
            "This is a cross-site scripting issue. The fix is to HTML-encode the username on output and set a CSRF "
            "token on the form, which stops the attacker from running scripts against the database."
        ),
        "offtopic": (
            "I think the key to a good team is regular retrospectives and a bit of humour. We celebrate birthdays "
            "with cake every month. Personally I am busy this weekend helping a friend move into a new apartment."
        ),
        "stuffing": (
            "sql injection parameterized prepared statement bind sqlmap union OR 1=1 orm least privilege escape "
            "validation waf quote comment sqli prepared bind"
        ),
        "filler": (
            "In terms of security I would take a holistic, defence-in-depth approach, working closely with the "
            "development team. Following industry best practices and maintaining awareness of risk allows us to "
            "build robust and trustworthy applications."
        ),
    },
    {
        "id": "sec-password-storage",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "How should a web application store user passwords, and why is a fast hash like plain SHA-256 a poor choice?",
        "expert": (
            "You never store the password, you store the output of a slow, salted, purpose-built password hashing "
            "function such as argon2id, bcrypt or scrypt. Each user gets a unique random salt, so identical passwords "
            "produce different hashes and precomputed rainbow tables are useless. The work factor is tunable, so I "
            "set it so one hash takes roughly a hundred milliseconds on our hardware and raise it over time. Plain "
            "SHA-256 is designed to be fast, so a GPU can try billions of guesses per second if the database leaks. "
            "On login I verify with the library's constant-time compare, rehash when parameters are outdated, and "
            "add rate limiting and breach-password checks."
        ),
        "expert_terse": (
            "Store only a salted argon2id or bcrypt hash with a tuned cost. SHA-256 is too fast, so GPUs crack leaks quickly. Unique salts, constant-time verify, rate limit logins."
        ),
        "expert_nonnative": (
            "We do not save the password itself. We save the hash from slow algorithm like argon2id or bcrypt, with "
            "different random salt for every user. This way same passwords give different hashes and rainbow table "
            "cannot help. SHA-256 is very fast, so if the database is stolen, the attacker with GPU can test billions "
            "password each second. We choose the cost so one hash take around 100 ms, and we increase it later."
        ),
        "expert_typos": (
            "never store the actual password, store a salted hash from argon2id or bcrypt w/ a tuned work factor. "
            "uniqe salt per user kills rainbow tables. sha256 is way to fast, gpus can brute force bilions a "
            "second if the db leaks. use a constant time compare and rate limit loguns"
        ),
        "expert_cmd": (
            "from argon2 import PasswordHasher; ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)\n"
            "hash = ph.hash(password)\n"
            "ph.verify(hash, attempt); ph.check_needs_rehash(hash)\n"
            "htpasswd -nbB -C 12 alice 'example-pass'"
        ),
        "good": (
            "Store a salted hash made with a slow algorithm like bcrypt or argon2, with a unique salt per user. "
            "SHA-256 is too fast so attackers can brute force it easily after a breach. Also add rate limiting on "
            "login attempts."
        ),
        "mediocre": (
            "You should hash passwords with a salt using something like bcrypt rather than storing them in plain text."
        ),
        "weak": "Encrypt them with AES and keep the key in the code so we can decrypt them when users forget.",
        "wrong": (
            "The best approach is to use MD5 twice and base64 encode the result, because base64 is a form of "
            "encryption that attackers cannot reverse. SHA-256 is bad only because its output is too long for the "
            "database column."
        ),
        "offtopic": (
            "My favourite thing about the job is the remote flexibility. I get to walk my dog at lunch. The team also "
            "has a book club where we read mostly novels, and we just finished a really fun mystery."
        ),
        "stuffing": (
            "argon2id bcrypt scrypt salt pepper hash work factor cost rainbow table gpu pbkdf2 constant-time "
            "rehash rate limit sha256 brute force salt argon2id"
        ),
        "filler": (
            "Protecting user credentials is a vital part of security. I would apply recognised standards, consult "
            "with the security team and make sure that our approach is compliant, scalable and aligned with "
            "industry best practice for the long term."
        ),
    },
    {
        "id": "sec-leaked-cloud-key",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "An engineer pushed a cloud access key to a public GitHub repo twenty minutes ago. What are your first steps and what follow-up do you do?",
        "expert": (
            "Speed matters, because bots scrape GitHub within minutes. First I deactivate the key in IAM right away, "
            "without waiting to clean up the repo, then create a replacement for any legitimate workload and move it "
            "into a secrets manager. Next I review CloudTrail for that access key id to see what it did: new users, "
            "instances, S3 reads, or role assumptions, and I revoke any sessions and delete anything unexpected. Only "
            "then do I remove the secret from git history with git filter-repo or BFG and force push, knowing it "
            "must still be treated as burned. Finally I enable secret scanning and a pre-commit hook, tighten the "
            "key's permissions, and write a short blameless postmortem."
        ),
        "expert_terse": (
            "Disable the key immediately, rotate it, audit CloudTrail for its activity, kill any sessions and rogue resources. Then scrub history, add secret scanning and pre-commit hooks, and move creds to a vault."
        ),
        "expert_nonnative": (
            "First thing, I disable the key in IAM immediately because the bots are fast. Then I make a new key for the "
            "real application and put it in secrets manager. I check CloudTrail for what this key did, like new "
            "users, new servers or reading S3, and I delete the things I do not expect. After, I clean the git "
            "history, but the key is still burned. At the end we add secret scanning and pre-commit hook."
        ),
        "expert_typos": (
            "disable the key in iam first, bots scrape github in minutes. rotate it and put the new one in a secrets "
            "manager. check cloudtrail for everything that key id did, unexpeted users instances s3 reads, and revoke "
            "sessions. then scrub history w/ filter-repo, enable secret scaning and a pre-comit hook"
        ),
        "expert_cmd": (
            "aws iam update-access-key --user-name ci-deploy --access-key-id AKIAEXAMPLEKEY1 --status Inactive\n"
            "aws cloudtrail lookup-events --lookup-attributes AttributeKey=AccessKeyId,AttributeValue=AKIAEXAMPLEKEY1\n"
            "aws iam create-access-key --user-name ci-deploy\n"
            "git filter-repo --replace-text secrets.txt; git push --force --all"
        ),
        "good": (
            "I would deactivate the key straight away, then rotate it and check CloudTrail for any suspicious use. "
            "After that I would remove it from the git history and enable secret scanning so it does not happen again."
        ),
        "mediocre": (
            "Revoke the exposed key, generate a new one and delete the commit from the repository."
        ),
        "weak": "Delete the file from the repo and ask the engineer to be more careful next time.",
        "wrong": (
            "Deleting the repository on GitHub is enough since the key only lives there, and the cloud provider "
            "automatically encrypts any leaked key so it cannot be used. I would simply change the repo to private "
            "and consider the incident closed."
        ),
        "offtopic": (
            "Mistakes happen and I always say we should be kind to each other. Our team lunches are the best way to "
            "unwind. This weekend I am visiting my parents and we are probably going to watch the football."
        ),
        "stuffing": (
            "iam access key rotate revoke cloudtrail git filter-repo bfg secret scanning gitleaks pre-commit "
            "secrets manager sessions least privilege credential leak incident postmortem trufflehog"
        ),
        "filler": (
            "A credential exposure is serious, so I would act decisively and communicate transparently with all "
            "stakeholders. By following our incident process and security best practices we can contain the "
            "situation and strengthen our overall posture."
        ),
    },
    {
        "id": "sec-tls-chain-error",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "Browsers accept your HTTPS site, but a Java client reports PKIX path building failed. How do you diagnose the certificate problem?",
        "expert": (
            "That error usually means the client cannot build a trusted chain, and a common cause is a server that "
            "sends only the leaf certificate without the intermediate. Browsers can fetch missing intermediates, "
            "while Java does not. I run openssl s_client with the connect and servername options and showcerts to see "
            "exactly what the server presents and the verify return code. If the intermediate is missing, I "
            "concatenate leaf then intermediate into the fullchain file and reload the web server. If the chain is "
            "complete, the issuing CA may be private, so I import its root into the Java truststore with keytool. "
            "Then I rerun s_client and the client to confirm verify return code 0."
        ),
        "expert_terse": (
            "Likely a missing intermediate; browsers fetch it, Java does not. Check with openssl s_client -showcerts, serve the full chain, or import a private root into the truststore, then confirm verify code 0."
        ),
        "expert_nonnative": (
            "This error mean Java cannot make the trust chain. Many times the server send only the leaf certificate "
            "and not the intermediate. Browser can download the missing one, but Java cannot. I use openssl s_client "
            "with showcerts to see what server give. If intermediate is missing I make the fullchain file, leaf and "
            "then intermediate, and reload the server. If CA is private, I import root to the truststore by keytool."
        ),
        "expert_typos": (
            "pkix path building failed = java cant build the chain. prob the server only sends the leaf and no "
            "intermediate, browsers go fetch it but java wont. run openssl s_client -showcerts to see whats served, "
            "fix by serving fullchain. if its a private ca then keytool -import the root. recheck verify code is 0"
        ),
        "expert_cmd": (
            "openssl s_client -connect app.example.com:443 -servername app.example.com -showcerts </dev/null\n"
            "cat leaf.crt intermediate.crt > fullchain.pem; nginx -t && systemctl reload nginx\n"
            "keytool -importcert -alias corp-root -file corp-root.pem -keystore $JAVA_HOME/lib/security/cacerts\n"
            "openssl s_client -connect app.example.com:443 -verify_return_error </dev/null"
        ),
        "good": (
            "It means Java cannot build a trusted chain. Probably the server is not sending the intermediate "
            "certificate. I would check with openssl s_client -showcerts, serve the full chain, or add a private CA to "
            "the truststore, then retest."
        ),
        "mediocre": (
            "The certificate chain is probably incomplete or not trusted by Java, so I would check the certificates and fix the chain."
        ),
        "weak": "Tell the Java client to ignore certificate errors, that is what most people do.",
        "wrong": (
            "This is a DNS problem. Java caches the A record and the PKIX error means the TTL expired, so I would "
            "flush the resolver and lower the TLS version to 1.0 on the server to make the old client work."
        ),
        "offtopic": (
            "I always say that good relationships with colleagues make the work easier. Our office has a lovely "
            "rooftop where we sometimes eat lunch. I am planning a long weekend away to see some friends."
        ),
        "stuffing": (
            "openssl s_client showcerts servername intermediate fullchain leaf keytool truststore cacerts pkix chain "
            "root ca verify return code sni nginx reload x509 chain"
        ),
        "filler": (
            "When a certificate issue appears I would investigate methodically and collaborate with the platform "
            "team. By applying security best practices and clear documentation, we can resolve it and keep our "
            "services trustworthy and compliant."
        ),
    },
    {
        "id": "sec-service-to-service-zero-trust",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "Design how you would secure service-to-service traffic inside a Kubernetes cluster so that one compromised pod cannot move laterally across the platform.",
        "expert": (
            "I assume any pod can be compromised, so I layer controls. Default-deny NetworkPolicies per namespace, "
            "then explicit allows only between services that must talk. On top of that, mutual TLS through a service "
            "mesh or SPIFFE-style workload identities gives each service a short-lived certificate, so callers are "
            "authenticated and traffic is encrypted, and authorization policies say which identity may call which "
            "endpoint. Each pod gets its own service account with minimal RBAC, no automounted token unless needed, "
            "and secrets come from a vault with short TTLs. I enforce pod security standards, drop capabilities, "
            "and verify by running a test pod and confirming denied connections and audit logs."
        ),
        "expert_terse": (
            "Default-deny network policies, mTLS with workload identity and short-lived certs, identity-based authz policies, per-service least-privilege service accounts, vault secrets, hardened pods. Test with a rogue pod."
        ),
        "expert_nonnative": (
            "I think every pod can be hacked, so I use many layers. First, NetworkPolicy default deny in each "
            "namespace, and allow only the needed connections. Then mutual TLS with service mesh, each service have "
            "short certificate with its own identity, and authorization policy decide who can call who. Every pod "
            "use own service account with small rights. Secrets come from vault. After, I test with one temporary pod "
            "to see the traffic is blocked."
        ),
        "expert_typos": (
            "assume a pod will get popped so layer it. default deny networkpolicies then allow only required flows. "
            "mtls via a mesh w/ short lived workload certs and authz policies by identity. one service account per "
            "app w/ minimal rbac, secrets from vault. enforce pod security and test with a rogue pod to confrim denies"
        ),
        "expert_cmd": (
            "kubectl apply -f default-deny.yaml   # podSelector: {}, policyTypes: [Ingress, Egress]\n"
            "kubectl label ns payments istio-injection=enabled\n"
            "kubectl apply -f peerauthentication-strict.yaml   # mtls: mode: STRICT\n"
            "kubectl apply -f authorizationpolicy.yaml\n"
            "kubectl run probe --rm -it --image=busybox -n payments -- wget -qO- --timeout=3 http://orders:8080"
        ),
        "good": (
            "I would use default-deny network policies and only allow the required connections, add mutual TLS with a "
            "service mesh so services authenticate each other, and give every workload its own limited service "
            "account. I would then test from an unauthorised pod to check it is blocked."
        ),
        "mediocre": (
            "Use network policies to restrict which pods can talk and encrypt traffic between services with TLS."
        ),
        "weak": "Put everything in a private subnet behind a firewall. Internal traffic is already safe.",
        "wrong": (
            "Kubernetes secrets are encrypted by default with AES, so lateral movement is already prevented. I would "
            "just open the NodePort range to the cluster CIDR and rely on kube-proxy to authenticate each pod by its IP address."
        ),
        "offtopic": (
            "What matters most to me is a supportive team and clear communication. We do a weekly show and tell and "
            "someone usually brings snacks. I am thinking of taking up pottery in the evenings."
        ),
        "stuffing": (
            "networkpolicy default-deny mtls service mesh istio spiffe spire rbac serviceaccount least privilege "
            "vault pod security admission authorizationpolicy lateral movement zero trust mtls"
        ),
        "filler": (
            "A zero trust approach is essential in modern environments. I would partner with the platform and "
            "security teams, adopt well-regarded frameworks and ensure our design is resilient, scalable and aligned "
            "with organisational policy."
        ),
    },
    {
        "id": "sec-compromised-host-ir",
        "technology": "Security",
        "topic": "security",
        "round_type": "technical",
        "question": "EDR flags a production Linux server beaconing to an unknown IP. Walk through your incident response from containment through recovery and lessons learned.",
        "expert": (
            "First I confirm it is real and scope it, then contain without destroying evidence: isolate the host with "
            "a security group or EDR network quarantine rather than powering it off, so memory stays intact. I "
            "capture volatile data, memory and a disk snapshot, and preserve logs with a chain-of-custody note. Then "
            "I analyze the connections, processes, persistence such as cron, systemd units and authorized_keys, and "
            "hunt for the same indicators on other hosts and in network logs. For eradication I rebuild from a known-"
            "good image instead of cleaning, rotate any credentials that host touched, and patch the entry point. "
            "Recovery is staged with monitoring, and afterwards I run a blameless review and update detections."
        ),
        "expert_terse": (
            "Confirm and scope, isolate via network quarantine (don't power off), capture memory and disk, find persistence and the entry point, hunt for IOCs elsewhere, rebuild from clean image, rotate credentials, then postmortem."
        ),
        "expert_nonnative": (
            "First I confirm the alert is real and I find the scope. Then I isolate the server from network, but I do "
            "not power off, because memory is evidence. I take memory dump and disk snapshot and save the logs. I "
            "check the process, the connection, and persistence like cron, systemd and ssh keys, and I search same "
            "indicators in other servers. For clean, I rebuild from good image and change all credentials. Last, we "
            "do review and improve detection."
        ),
        "expert_typos": (
            "confirm its real and scope it. isolate the box w/ edr quarantine or sg change, dont power off or you lose "
            "memory. grab memory + disk snapshot and presrve logs. check procs connecions and persistance (cron "
            "systemd authorized_keys), hunt iocs on other hosts. rebuild from gold image, rotate creds, do a postmotem"
        ),
        "expert_cmd": (
            "aws ec2 modify-instance-attribute --instance-id i-0abc123 --groups sg-quarantine\n"
            "ss -tunap; ps auxf; lsof -i -nP\n"
            "avml /mnt/evidence/mem.lime; aws ec2 create-snapshot --volume-id vol-0abc123\n"
            "crontab -l; systemctl list-unit-files --state=enabled; cat ~/.ssh/authorized_keys\n"
            "grep -r 203.0.113.50 /var/log/ ; # then rebuild from image and rotate credentials"
        ),
        "good": (
            "I would isolate the server from the network but keep it running, take a memory and disk snapshot, "
            "analyze the processes and connections to find persistence, and check other servers for the same "
            "indicators. Then rebuild from a clean image, rotate credentials and write up lessons learned."
        ),
        "mediocre": (
            "Isolate the machine, investigate what happened, clean it up and restore normal service, then document the incident."
        ),
        "weak": "Reboot the server and run antivirus. If the alert goes away we are fine.",
        "wrong": (
            "The beaconing is almost certainly a DDoS attack inbound, so I would add the IP to the load balancer "
            "rate limiter, increase the autoscaling group size and wipe the logs to free disk space so the server "
            "keeps up with the load."
        ),
        "offtopic": (
            "I believe in strong team spirit when things get hectic. We usually order pizza on late nights and "
            "make jokes to keep morale up. Away from work I am looking forward to a quiet weekend reading."
        ),
        "stuffing": (
            "incident response isolate quarantine memory dump volatile disk snapshot ioc persistence cron systemd "
            "authorized_keys edr c2 beacon eradicate rebuild rotate credentials forensics chain of custody postmortem"
        ),
        "filler": (
            "In a security incident I would remain calm, coordinate with all relevant stakeholders and follow the "
            "established process. Clear communication, thorough documentation and a commitment to continuous "
            "improvement help us handle any threat effectively."
        ),
    },
    # ------------------------------------------------------------------ VMware
    {
        "id": "vmw-vmotion-vs-svmotion",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "What is the difference between vMotion and Storage vMotion in vSphere, and what do you need in place before you can use each one?",
        "expert": (
            "vMotion moves a running VM's compute from one ESXi host to another, copying memory over the network and "
            "switching execution with almost no interruption, while the disks stay on the same datastore. Storage "
            "vMotion keeps the VM on its host and relocates its virtual disks and config to a different datastore "
            "while it runs. For vMotion you need both hosts managed by the same vCenter, a VMkernel port enabled for "
            "vMotion on a fast network, shared access to the VM's datastore, compatible CPU features or an EVC mode, "
            "and matching port groups. Storage vMotion needs access to both datastores from the host and enough free "
            "space. I verify by pinging the VM during the migration and checking the task in vCenter."
        ),
        "expert_terse": (
            "vMotion moves a running VM between hosts (memory over the vMotion network, same storage); Storage vMotion moves its disks between datastores. vMotion needs vMotion vmkernel, shared storage, CPU compatibility or EVC."
        ),
        "expert_nonnative": (
            "vMotion move the running virtual machine from one ESXi host to another host, the memory is copied by "
            "network and the disk stay in the same datastore. Storage vMotion is opposite, the VM stay on same host "
            "but the disk go to other datastore. For vMotion we need vCenter, vMotion VMkernel port, shared "
            "datastore, same network port group and compatible CPU or EVC. For Storage vMotion we need free space."
        ),
        "expert_typos": (
            "vmotion moves a live vm between esxi hosts, memory copied over the vmotion network, storage stays put. "
            "storage vmotion moves the vmdks to another datastore while the vm stays on its host. vmotion needs a "
            "vmkernel port tagged for vmotion, shared datasotre, matching portgroups and cpu compat or evc. ping the "
            "vm during the move to verify"
        ),
        "expert_cmd": (
            "esxcli network ip interface tag add -i vmk1 -t VMotion\n"
            "vmkping -I vmk1 192.168.50.12\n"
            "Get-VM web01 | Move-VM -Destination (Get-VMHost esx02.lab.local)\n"
            "Get-VM web01 | Move-VM -Datastore (Get-Datastore ds-ssd-02)"
        ),
        "good": (
            "vMotion moves a running VM from one host to another with no downtime, and Storage vMotion moves its "
            "disks to another datastore. vMotion needs a vMotion VMkernel network, shared storage and compatible "
            "CPUs. I would check the migration task finished and the VM stayed reachable."
        ),
        "mediocre": (
            "vMotion moves a VM between hosts and Storage vMotion moves it between datastores, both without shutting the VM down."
        ),
        "weak": "They both just move the VM somewhere else. You probably need to power it off first to be safe.",
        "wrong": (
            "vMotion copies the VM's disks to a backup datastore for disaster recovery, and Storage vMotion takes a "
            "snapshot of memory to restart the VM on a second host after a crash. Both require a Distributed Switch "
            "and vSAN licensing to work."
        ),
        "offtopic": (
            "I love how collaborative the infrastructure team is here. We do a team breakfast every other Tuesday "
            "and people swap stories about their holidays. This weekend I hope to go fishing with my brother."
        ),
        "stuffing": (
            "vmotion svmotion storage vmotion esxi vcenter vmkernel evc shared datastore cpu compatibility vmdk "
            "portgroup live migration vmkping migrate vmotion"
        ),
        "filler": (
            "In a VMware environment I would approach any migration carefully, working with the operations team and "
            "following best practices. Planning, communication and thorough testing ensure a reliable, scalable and "
            "well-supported virtual infrastructure."
        ),
    },
    {
        "id": "vmw-snapshot-consolidation",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "A database VM got very slow after a backup, and vCenter shows a Virtual machine disks consolidation is needed warning. What is happening and how do you resolve it?",
        "expert": (
            "The backup tool took a snapshot, which freezes the base disk and sends new writes to a delta VMDK. "
            "When the backup finished, the snapshot removal failed or got stuck, often due to a lock or low free "
            "space, so delta files remained and the VM keeps reading through a long chain, which hurts I/O. "
            "First I check Snapshot Manager and the datastore for -delta.vmdk and -000001.vmdk files, and make sure "
            "the datastore has enough free space, since consolidation merges deltas back and needs room. Then I "
            "use Consolidate on the VM, in off-peak hours because it generates heavy I/O and may briefly stun the "
            "VM. Afterwards I confirm the warning cleared, the delta files are gone, and latency has recovered."
        ),
        "expert_terse": (
            "Backup snapshot wasn't removed, leaving delta disks and a long chain that slows I/O. Check free datastore space and orphaned deltas, then run Consolidate off-hours and confirm the files and latency clear."
        ),
        "expert_nonnative": (
            "The backup make a snapshot, and new writes go to the delta disk. After the backup, the snapshot delete "
            "is failed, maybe because of lock or no free space, so the delta files stay and VM is slow because chain "
            "is long. I look the datastore for delta vmdk files and I check free space. Then I run Consolidate on "
            "the VM in the quiet time, because it make heavy disk load. After this I verify the warning is gone."
        ),
        "expert_typos": (
            "backup snapshot never got removed so theres a delta disk chain and io goes through all of it, thats "
            "why its slow. check snapshot manager and the datastore for -000001.vmdk / delta files and free space. "
            "then right click vm > snapshots > consolidate off hours, it hamers the storage. confirm the warnig cleared"
        ),
        "expert_cmd": (
            "vim-cmd vmsvc/getallvms | grep dbvm01\n"
            "vim-cmd vmsvc/snapshot.get 42\n"
            "ls -lh /vmfs/volumes/ds01/dbvm01/*.vmdk; df -h /vmfs/volumes/ds01\n"
            "vim-cmd vmsvc/snapshot.removeall 42\n"
            "Get-VM dbvm01 | Get-Snapshot"
        ),
        "good": (
            "The backup left a snapshot behind so the VM is running on delta disks, which slows I/O. I would check "
            "the datastore has free space, then run Consolidate from vCenter outside business hours and confirm the "
            "delta files and the warning disappear."
        ),
        "mediocre": (
            "There are leftover snapshots from the backup. I would delete them or consolidate the disks in vCenter to fix the performance."
        ),
        "weak": "Reboot the VM and maybe the host. If it is still slow, restore from last night's backup.",
        "wrong": (
            "The warning means the VM's memory is overcommitted and ballooning is merging disks incorrectly. I would "
            "increase the VM's RAM reservation and run vmkfstools -c to format the datastore again so the disks "
            "consolidate."
        ),
        "offtopic": (
            "I appreciate a workplace with real work-life balance. Our team has a standing game of table tennis at "
            "lunch and I am terrible at it. On Sunday I will probably catch up on sleep and do some laundry."
        ),
        "stuffing": (
            "snapshot consolidate delta vmdk -000001 datastore free space backup vcenter snapshot manager "
            "vim-cmd removeall chain stun io latency consolidation snapshot"
        ),
        "filler": (
            "For VMware performance concerns I would investigate in a structured manner, coordinate with the storage "
            "and backup teams and apply best practices, so we deliver a stable, efficient and well-managed virtual "
            "environment."
        ),
    },
    {
        "id": "vmw-ha-vs-drs",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "Explain vSphere HA versus DRS: what problem does each solve, and what happens to VMs when an ESXi host in the cluster fails?",
        "expert": (
            "HA is about availability: hosts in the cluster heartbeat to each other and to datastores, and when one "
            "host fails, the elected primary restarts its VMs on the surviving hosts. That is a restart, so the guest "
            "OS does boot again and there is a short outage. Admission control reserves capacity so the survivors "
            "have room. DRS is about balance: it watches CPU and memory load and uses vMotion to move running VMs, "
            "or recommends moves, and it also honours affinity rules and places VMs at power-on. Both need shared "
            "storage and a cluster. I verify HA by checking cluster Summary for configured failover capacity and "
            "by testing with a host in a lab."
        ),
        "expert_terse": (
            "HA restarts VMs elsewhere after a host failure (brief outage, admission control reserves spare capacity). DRS balances load by vMotioning VMs and applying affinity rules. Both need a cluster and shared storage."
        ),
        "expert_nonnative": (
            "HA is for availability. The hosts check each other with heartbeat, and if one host is dead, the VM from "
            "this host are restarted in other hosts, so there is small downtime because the operating system boot "
            "again. Admission control keep some free capacity for this. DRS is for balance, it look at CPU and "
            "memory use and move the running VM with vMotion, and it follow the affinity rules."
        ),
        "expert_typos": (
            "ha = availability. hosts heartbeat and if one dies its vms get restarted on the survivors (so a short "
            "outage, guest reboots). admission control holds back spare capcity. drs = balance, uses vmotion to move "
            "running vms by cpu/mem load and respects affinity rules. both need shared storage and a clustr"
        ),
        "expert_cmd": (
            "Get-Cluster Prod01 | Set-Cluster -HAEnabled:$true -DrsEnabled:$true -DrsAutomationLevel FullyAutomated\n"
            "Get-Cluster Prod01 | Set-Cluster -HAAdmissionControlEnabled:$true -HAFailoverLevel 1\n"
            "Get-Cluster Prod01 | Get-VMHost | Select Name,ConnectionState"
        ),
        "good": (
            "HA restarts VMs on other hosts when a host fails, so there is a short outage, and admission control "
            "keeps spare capacity. DRS balances load by moving running VMs with vMotion and following affinity "
            "rules. I would check the cluster summary to verify both are enabled."
        ),
        "mediocre": (
            "HA restarts virtual machines if a host fails, and DRS balances the load across the hosts in the cluster."
        ),
        "weak": "HA and DRS are basically the same, both keep VMs running. If a host fails you just power the VMs on by hand.",
        "wrong": (
            "HA live-migrates VMs with zero downtime using vMotion when a host fails, and DRS is the backup feature "
            "that copies VMs to a remote site every night. Both work only if every host has identical hardware and "
            "no shared storage."
        ),
        "offtopic": (
            "The thing I like about teams like yours is the friendly vibe. We have a Slack channel purely for pet "
            "photos. Over the weekend I plan to visit a farmers market and maybe bake some bread."
        ),
        "stuffing": (
            "vsphere ha drs vmotion admission control heartbeat datastore heartbeating affinity anti-affinity "
            "cluster failover capacity restart priority isolation response drs ha"
        ),
        "filler": (
            "VMware clusters give organisations great resilience, and I would configure them thoughtfully in line "
            "with business needs. Working with stakeholders and following vendor guidance ensures a dependable, "
            "scalable and cost-effective platform."
        ),
    },
    {
        "id": "vmw-cpu-ready",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "Users report an application VM is sluggish, yet its guest shows only 40% CPU. How do you confirm CPU contention on the ESXi host and fix it?",
        "expert": (
            "Guest CPU numbers can look fine while the VM waits for physical cores. I check CPU ready, either in "
            "the vCenter performance charts or in esxtop, where I press c and look at the %RDY column for that VM; "
            "sustained values above roughly five percent per vCPU deserve attention, and ten or more is bad. I "
            "also compare %CSTP for co-stop, which hints at too many vCPUs on a big VM. The usual causes are "
            "overcommitted vCPU-to-core ratios and oversized VMs. The fix is right-sizing, reducing vCPU counts "
            "where usage is low, moving noisy VMs with vMotion or DRS to quieter hosts, or checking limits. Then I "
            "recheck ready time and user response."
        ),
        "expert_terse": (
            "Check CPU ready: esxtop (c) %RDY and %CSTP, or vCenter ready charts. Over ~5% per vCPU is contention. Right-size vCPUs, rebalance via vMotion/DRS, remove CPU limits, then recheck."
        ),
        "expert_nonnative": (
            "Inside the guest the CPU can look ok, but VM maybe wait for the physical core. I use esxtop, press c, "
            "and watch %RDY for the VM. If it is more than five percent for each vCPU, it is a problem, and I also "
            "see %CSTP. Normally reason is too many vCPU in the host or the VM is too big. I fix by reduce vCPU, move "
            "VM to other host with vMotion or DRS. Later I measure again the ready time."
        ),
        "expert_typos": (
            "guest cpu % lies, the vm may just be waiting for pcpu. run esxtop, hit c and check %RDY (and %CSTP) for "
            "the vm. >5% per vcpu is a red flag. causes = overcomited vcpus or oversized vms. rightsize vcpus, "
            "vmotion/drs it to a quiter host, check for cpu limits, then watch rdy again"
        ),
        "expert_cmd": (
            "esxtop   # press c, then V for VMs only; watch %RDY, %CSTP, %MLMTD\n"
            "esxtop -b -d 5 -n 60 > /tmp/esxtop.csv\n"
            "Get-Stat -Entity (Get-VM app01) -Stat cpu.ready.summation -Realtime\n"
            "Set-VM app01 -NumCpu 2 -Confirm:$false"
        ),
        "good": (
            "The VM is probably waiting on the host for CPU time, so I would look at CPU ready in esxtop or the "
            "vCenter charts. If it is high I would reduce the vCPUs, move the VM or others to a less busy host, and "
            "then measure again."
        ),
        "mediocre": (
            "It might be CPU contention on the host. I would check performance charts and maybe give the VM fewer or more CPUs."
        ),
        "weak": "Add more vCPUs and RAM to the VM until it feels faster.",
        "wrong": (
            "Sluggishness with low guest CPU means the datastore is out of inodes. I would run vmkfstools -D and "
            "extend the VMFS volume, then enable memory ballooning on the VM to free up CPU cycles."
        ),
        "offtopic": (
            "I find that the best teams share a sense of humour. Last month we had a potluck and my colleague made "
            "an amazing curry. In my spare time I am learning guitar, though my neighbours might disagree."
        ),
        "stuffing": (
            "esxtop %RDY %CSTP cpu ready co-stop vcpu overcommit pcpu right-size vmotion drs limits shares "
            "vcenter performance chart contention %MLMTD ready"
        ),
        "filler": (
            "When a VMware workload underperforms, I would analyse the situation holistically and engage the right "
            "teams. By following performance best practices and monitoring, we can ensure a responsive, efficient "
            "and scalable environment."
        ),
    },
    {
        "id": "vmw-datastore-latency",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "Several VMs on one VMFS datastore show disk latency spikes above 50 ms. How do you work out whether the problem is the host, the fabric or the array?",
        "expert": (
            "I split latency into layers using esxtop disk views. In the device or adapter view, DAVG is the time "
            "the array and fabric take, KAVG is time in the ESXi kernel, usually queueing, and GAVG is what the guest "
            "sees, roughly the sum. High DAVG, above about 20 to 30 ms, points toward the array or SAN path, so I "
            "look at array controller load, port errors, or a noisy neighbour. High KAVG suggests queue depth "
            "limits, so I check the device queue and whether too many VMs share the LUN. I also verify path policy "
            "and dead paths, and consider Storage I/O Control or moving the busiest VMs with Storage vMotion."
        ),
        "expert_terse": (
            "esxtop disk view: DAVG high means array/fabric, KAVG high means host queueing, GAVG is the guest's total. Check paths and path policy, queue depth, LUN sharing, array load, then SIOC or svMotion the noisy VMs."
        ),
        "expert_nonnative": (
            "I use esxtop in the disk view and look three numbers. DAVG is the time for array and the SAN fabric, "
            "KAVG is the time inside ESXi kernel, normally queue, and GAVG is what the virtual machine see. If DAVG "
            "is high, like more than 20 or 30 ms, then the problem is on the array or path, so I check the array "
            "load and the port errors. If KAVG is high, I check the queue depth and how many VMs are on the same LUN."
        ),
        "expert_typos": (
            "esxtop disk view, look at davg kavg and gavg. davg high (20-30ms+) = array or san fabric problem, kavg "
            "high = queueing in the esxi kernel so check queue depth and how many vms share the lun. also look for "
            "dead paths and the psp setting, then use sioc or storage vmotion the noisy vms off"
        ),
        "expert_cmd": (
            "esxtop   # press d (adapter) or u (device); watch DAVG/cmd, KAVG/cmd, GAVG/cmd, QUED\n"
            "esxcli storage core path list | grep -E 'State|Device'\n"
            "esxcli storage nmp device list\n"
            "esxcli storage core device list -d naa.600508b1001c0000 | grep -i queue"
        ),
        "good": (
            "I would use esxtop to compare DAVG, KAVG and GAVG. High DAVG points to the array or SAN, while high "
            "KAVG points to queueing on the host. I would also check the paths are healthy and move the busiest VMs "
            "to another datastore."
        ),
        "mediocre": (
            "I would look at storage performance metrics in vCenter and esxtop to see if the latency is on the host or the storage array."
        ),
        "weak": "Probably the storage is just old. I would ask the storage team to fix it or buy faster disks.",
        "wrong": (
            "High latency on VMFS is caused by too many vCPUs, so I would watch %RDY and lower the vCPU counts. "
            "DAVG is the time spent in the guest OS, so if it is high I would reinstall VMware Tools on every VM."
        ),
        "offtopic": (
            "What I value is honest feedback and a relaxed environment. Our team usually grabs coffee together on "
            "Thursday mornings. Next weekend I am helping my sister decorate her new house, which should be fun."
        ),
        "stuffing": (
            "esxtop davg kavg gavg qued queue depth lun vmfs path psp nmp sioc storage vmotion array fabric "
            "latency naa multipath esxcli device davg kavg"
        ),
        "filler": (
            "Storage latency is a common concern, and I would address it with a structured, collaborative approach. "
            "By following VMware recommendations and engaging the storage team, we can deliver a resilient and "
            "high-performing virtual environment."
        ),
    },
    {
        "id": "vmw-vsan-rolling-patch",
        "technology": "VMware",
        "topic": "vmware",
        "round_type": "technical",
        "question": "Design a process to patch a 16-host vSAN cluster to a new ESXi build with no application downtime and no loss of data redundancy risk.",
        "expert": (
            "I would use vSphere Lifecycle Manager with a cluster image so every host converges on the same ESXi "
            "version, drivers and firmware. First I run a pre-check: confirm the vSAN health is green, no resyncs "
            "in progress, compatible HCL for the build, and that the cluster has capacity to lose a host. I patch "
            "one host at a time, entering maintenance mode with the Ensure accessibility option for a quick update, "
            "or Full data migration if the host will be away long or my policies, like FTT=1, would leave data "
            "exposed. DRS vMotions VMs off, the host updates and reboots, I wait for resync to finish and health to "
            "go green, then proceed. I keep a rollback plan with the previous image."
        ),
        "expert_terse": (
            "vLCM cluster image, pre-check vSAN health, HCL and spare capacity. Rolling one host at a time via maintenance mode (ensure accessibility, or full migration if risky), DRS evacuates, wait for resync and green health before the next."
        ),
        "expert_nonnative": (
            "I use vSphere Lifecycle Manager with one image for the cluster, so all host have the same version. "
            "Before start, I check vSAN health is green, no resync is running, and the build is on the HCL, and the "
            "cluster can lose one host. Then I patch one host by one. I enter maintenance mode, with ensure "
            "accessibility for the short work, or full data migration if risk is high. DRS move the VMs, host "
            "reboot, and I wait the resync finish before the next host."
        ),
        "expert_typos": (
            "use vlcm w/ a cluster image so all hosts match. precheck: vsan health green, no resyncs running, hcl "
            "ok for the new build and capacity to lose a host. patch one host at a time, maint mode with ensure "
            "accessibilty (or full data migration if its risky/long), drs evacuates vms, wait for resync + green "
            "before moving on. keep the old image for rollbck"
        ),
        "expert_cmd": (
            "esxcli vsan cluster get; esxcli vsan debug resync summary get\n"
            "esxcli system maintenanceMode set -e true -m ensureObjectAccessibility\n"
            "# or: -m evacuateAllData\n"
            "esxcli software vib list | head; vim-cmd hostsvc/maintenance_mode_exit\n"
            "esxcli vsan debug object health summary get   # wait for healthy before the next host"
        ),
        "good": (
            "I would use vSphere Lifecycle Manager to patch one host at a time. Check vSAN health first, put each "
            "host in maintenance mode so DRS moves the VMs, patch and reboot, and wait for vSAN resync to finish "
            "before touching the next host."
        ),
        "mediocre": (
            "Patch the hosts one by one with maintenance mode and vMotion so applications stay up, and check vSAN is healthy in between."
        ),
        "weak": "Schedule a maintenance window, shut down all the VMs and patch every host at the same time.",
        "wrong": (
            "I would remove half of the hosts from the cluster permanently and patch them offline, since vSAN "
            "automatically mirrors data to the vCenter database. Maintenance mode is unnecessary because vMotion "
            "runs on its own during a reboot."
        ),
        "offtopic": (
            "I have always enjoyed being part of a close team where people support one another. We once hosted a "
            "charity bake sale and it went brilliantly. This weekend I am mostly planning to visit the beach."
        ),
        "stuffing": (
            "vlcm lifecycle manager vsan maintenance mode ensure accessibility full data migration resync ftt "
            "drs vmotion cluster image hcl health rolling patch esxi firmware ensureObjectAccessibility"
        ),
        "filler": (
            "A vSAN upgrade demands careful project management and strong communication. I would align with all "
            "stakeholders, follow VMware best practices and ensure the work is completed with minimal risk and "
            "maximum reliability for the business."
        ),
    },
]
