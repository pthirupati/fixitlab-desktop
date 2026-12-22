"""Synthetic interview-answer eval corpus (Java, React, AWS), 18 items."""

ITEMS = [
    # ------------------------------------------------------------------ JAVA
    {
        "id": "java-hashmap-equals-hashcode",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "What happens if you use your own custom class as a HashMap key without overriding equals and hashCode?",
        "expert": (
            "If you skip them, the class inherits the identity-based versions from Object, so two instances holding "
            "identical data count as different keys. You put a value with one instance, then look it up with a fresh "
            "but equal-looking instance and get null, because the hash usually lands in another bucket and even if it "
            "did not, equals would return false. You also quietly collect duplicate entries and waste memory. The fix "
            "is to override both consistently, built from the same fields, and preferably immutable ones, using "
            "Objects.hash and Objects.equals or just a record. I would verify with a unit test: put, then get with an "
            "equal instance returns the value, and size stays one after two puts."
        ),
        "expert_terse": (
            "Default identity equals and hashCode mean equal-looking keys never match, so get returns null and "
            "duplicates pile up. Override both on the same immutable fields, or use a record, and unit-test a "
            "second equal instance."
        ),
        "expert_nonnative": (
            "When we do not override equals and hashCode, Java compare the objects by their memory address. So two "
            "objects with same data are different keys for the HashMap. If I put one and search with the other "
            "object, I receive null, and the map also keep duplicates. To fix, I write both methods using the same "
            "fields, and I prefer immutable fields, because a mutable key can be lost inside the bucket. After that "
            "I make small test: put, then get with equal object."
        ),
        "expert_typos": (
            "without equals and hashcode overriden the map uses object identity so two keys with the same data are "
            "diffrent. you put one then get with another and you get null, plus duplicates pile up in teh map. fix "
            "is to overide both using same fields, keep them immutable, or just use a record. then write a quick "
            "unit test thta does put and get wiht an equal object"
        ),
        "expert_cmd": (
            "record Key(String id, int region) {}; @Override public boolean equals(Object o) { return o instanceof "
            "Key k && Objects.equals(id, k.id) && region == k.region; }; @Override public int hashCode() { return "
            "Objects.hash(id, region); }; map.put(new Key(\"a\",1), v); assertEquals(v, map.get(new Key(\"a\",1)));"
        ),
        "good": (
            "The map will treat two objects with the same field values as different keys because the default "
            "methods compare references. A lookup with an equal object returns null and you can end up with "
            "duplicate entries. You should override equals and hashCode together using the same fields, then test "
            "that put followed by get with an equal object works."
        ),
        "mediocre": (
            "The map will not find the key properly because the object is compared by reference. You should "
            "implement equals and hashCode in the class so lookups behave correctly."
        ),
        "weak": (
            "I think it still works most of the time, maybe a bit slower. If something goes wrong I would just "
            "use strings as keys instead and avoid the problem."
        ),
        "wrong": (
            "The HashMap will throw a ClassCastException at insert time because every key must implement "
            "Comparable. You have to add compareTo and make the class Serializable, otherwise the JVM rejects the "
            "entry and falls back to a TreeMap that sorts the buckets automatically."
        ),
        "offtopic": (
            "Honestly the best part of our office is the Friday lunch where everybody brings a dish. Last weekend I "
            "went hiking with friends and we barely made it back before the rain started. I enjoy teams that laugh "
            "together."
        ),
        "stuffing": (
            "HashMap equals hashCode Object identity bucket collision Objects.hash Objects.equals record immutable "
            "key get put null duplicate hashCode equals contract load factor treeify junit"
        ),
        "filler": (
            "With Java I would approach this carefully, analyse the situation from every angle and collaborate "
            "closely with the team. We should follow best practices and industry standards so that we deliver a "
            "robust, scalable and maintainable solution that the whole organisation can be proud of."
        ),
    },
    {
        "id": "java-checked-vs-unchecked",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "Explain the difference between checked and unchecked exceptions in Java and how you decide which one to throw in your own API.",
        "expert": (
            "Checked exceptions extend Exception but not RuntimeException, and the compiler forces callers to catch "
            "them or declare them with throws. They model conditions a caller can reasonably recover from, like an "
            "IOException when a file is missing or a remote call fails. Unchecked ones, RuntimeException subclasses "
            "and Errors, are not enforced and usually signal programming mistakes or unrecoverable states, such as "
            "NullPointerException, IllegalArgumentException or OutOfMemoryError. In my own APIs I throw checked "
            "exceptions for expected failures at a boundary where a retry or fallback makes sense, and unchecked for "
            "violated preconditions. I always wrap with the original cause so the stack trace survives, never swallow "
            "in an empty catch, and I write tests asserting the exact exception type."
        ),
        "expert_terse": (
            "Checked: compiler makes you handle or declare, for recoverable stuff like I/O. Unchecked: RuntimeException "
            "or Error, for bugs and broken preconditions. I pick by whether the caller can do something useful, and "
            "always chain the cause."
        ),
        "expert_nonnative": (
            "Checked exception is the one the compiler force you to handle, with try catch or with throws in the "
            "method. It is used when the caller can recover, for example file not found or network problem. "
            "Unchecked exception come from RuntimeException, and compiler does not check it. It is for programmer "
            "mistakes like null pointer or wrong argument. In my API, I use checked when caller can retry, and "
            "unchecked for bad input. I also keep the original cause in the new exception."
        ),
        "expert_typos": (
            "checked ones extend Exception and the compiler makes you catch or declare them, good for recoverable "
            "things like IOException. unchecked are RuntimeExcpetion or Error, not enforced, mostly bugs like NPE "
            "or ilegal argument. in my api i use checked when the caller can retry or fallback, unchecked for bad "
            "preconditions, and allways pass the cause along"
        ),
        "expert_cmd": (
            "public Config load(Path p) throws IOException { ... }; if (limit < 0) throw new "
            "IllegalArgumentException(\"limit\"); catch (SQLException e) { throw new RepositoryException(\"load "
            "failed\", e); }; assertThrows(IllegalArgumentException.class, () -> svc.run(-1));"
        ),
        "good": (
            "Checked exceptions must be caught or declared, and they are meant for problems the caller might "
            "recover from, like IO errors. Unchecked exceptions extend RuntimeException and represent bugs such as "
            "null pointers or bad arguments. I would use checked for expected failures and unchecked for invalid "
            "input, and keep the cause when wrapping."
        ),
        "mediocre": (
            "Checked exceptions are checked by the compiler and unchecked ones are not. You use checked ones when "
            "you want callers to handle the error and unchecked ones for other cases."
        ),
        "weak": (
            "I usually just wrap everything in try catch Exception and print the error, that way the program never "
            "crashes and I do not need to think about the types."
        ),
        "wrong": (
            "Checked exceptions are the ones that happen at runtime while the program is running, and unchecked "
            "exceptions are caught at compile time by the JVM bytecode verifier. Because of that you should only "
            "ever throw unchecked exceptions from public APIs, since checked ones slow down the garbage collector."
        ),
        "offtopic": (
            "I think good engineering starts with a friendly culture, so I like stand-ups that stay short and "
            "include a bit of humour. Over the weekend I am planning to try a new ramen place downtown with my "
            "cousins, then catch up on a series."
        ),
        "stuffing": (
            "Exception RuntimeException checked unchecked throws throw try catch finally Error IOException "
            "NullPointerException IllegalArgumentException cause stack trace compiler recoverable assertThrows "
            "try-with-resources checked"
        ),
        "filler": (
            "In Java, exception handling is something I treat very seriously. I would review the requirements "
            "thoughtfully, align with stakeholders and apply proven patterns to guarantee a reliable, clean and "
            "future-proof codebase, always communicating clearly along the way."
        ),
    },
    {
        "id": "java-heap-oom-diagnosis",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "A Java service in production dies with OutOfMemoryError: Java heap space after running for several hours. How do you find the cause?",
        "expert": (
            "First I would decide whether it is a genuine leak or just an undersized heap, by reading the GC logs "
            "or running jstat -gcutil against the process: if old generation keeps climbing after every full "
            "collection, something is being retained. I would make sure the JVM runs with "
            "-XX:+HeapDumpOnOutOfMemoryError and a dump path, or capture one live with jcmd <pid> GC.heap_dump. "
            "Then I open it in Eclipse MAT, run the leak suspects report and study the dominator tree for the "
            "biggest retained sets, which are often a static map, an unbounded cache or listeners never removed. "
            "Comparing two dumps hours apart shows what grows. After fixing the reference I redeploy and watch the "
            "post-GC heap flatten over a soak test."
        ),
        "expert_terse": (
            "Check whether old gen keeps rising after full GCs. Grab a heap dump on OOM or with jcmd, open in MAT, "
            "find the dominator holding the memory, usually an unbounded cache or static collection, fix it and soak test."
        ),
        "expert_nonnative": (
            "First I check if this is real leak or the heap is only too small. I look the GC log or use jstat, and "
            "if the old generation is growing after each full GC, then objects are still referenced. I enable heap "
            "dump on out of memory, or I take one with jcmd. Then I open the dump in Eclipse MAT and see the leak "
            "suspects and the biggest objects, often a static map or a cache without limit. After the fix, I run "
            "long test."
        ),
        "expert_typos": (
            "first check gc logs or jstat to see if old gen keeps growing after full gcs, thats a leak not a small "
            "heap. turn on HeapDumpOnOutOfMemoryError or use jcmd GC.heap_dump, open it in MAT and look at leak "
            "suspects / dominater tree. usualy a static map or unbounded cahce. fix the refernce and soak test it"
        ),
        "expert_cmd": (
            "jstat -gcutil <pid> 5000; java -XX:+HeapDumpOnOutOfMemoryError -XX:HeapDumpPath=/var/dumps -Xlog:gc*:file=gc.log "
            "-jar app.jar; jcmd <pid> GC.heap_dump /tmp/h1.hprof; open h1.hprof in Eclipse MAT -> Leak Suspects"
        ),
        "good": (
            "I would check the GC logs to see if memory keeps growing, then take a heap dump with jcmd or enable "
            "dump on OOM and analyse it in Eclipse MAT to find which objects dominate the heap. Then I would fix "
            "the code holding the references and monitor memory after the deploy."
        ),
        "mediocre": (
            "I would look at the memory usage and take a heap dump to see what is using the memory, then try to "
            "fix whatever object is too large."
        ),
        "weak": (
            "Probably just increase the heap size to something huge and restart the service every night so it "
            "does not run out of memory again."
        ),
        "wrong": (
            "That error means the thread stack is too small, so you should raise -Xss and also increase "
            "-XX:MaxMetaspaceSize, because heap space errors come from too many class loaders. Switching on "
            "parallel streams will then spread the load and release the memory faster."
        ),
        "offtopic": (
            "What I like about this field is the community. We have a book club at work and our team lead bakes "
            "cookies every other sprint. On Sunday I am visiting my parents and helping my dad repaint the fence."
        ),
        "stuffing": (
            "OutOfMemoryError heap dump jcmd jstat jmap Eclipse MAT dominator tree leak suspects old generation "
            "GC logs HeapDumpOnOutOfMemoryError -Xmx retained heap cache static map soak test"
        ),
        "filler": (
            "When a Java application has memory trouble, I would take a structured and thoughtful approach, "
            "engage the right people and make sure we follow best practices. The goal is a robust, scalable "
            "outcome that keeps customers happy and the platform healthy."
        ),
    },
    {
        "id": "java-deadlock-hang",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "Your Java application hangs under load with low CPU and requests stuck. How would you confirm a deadlock and eliminate it?",
        "expert": (
            "A hang with idle CPU suggests threads are blocked, so I take a thread dump with jstack -l <pid> or "
            "jcmd <pid> Thread.print, and take two or three a few seconds apart to see what is not moving. The JVM "
            "detects deadlocks on monitors and ownable synchronizers and prints a block that says Found one "
            "Java-level deadlock, with each thread, the lock it holds and the lock it is waiting for. That reveals "
            "the cycle, for example thread A holds X and wants Y while B holds Y and wants X. The fix is a "
            "consistent global lock order, smaller critical sections, or tryLock with a timeout on ReentrantLock, "
            "or avoiding nested locks entirely. I then rerun the same load and confirm fresh dumps show no cycle."
        ),
        "expert_terse": (
            "Low CPU plus stuck requests: jstack or jcmd Thread.print a few times, look for the 'Found one Java-level "
            "deadlock' section and the lock cycle. Fix with a fixed lock ordering or tryLock with timeout, retest under load."
        ),
        "expert_nonnative": (
            "If CPU is low but the application is hanging, I think the threads are waiting for each other. I take "
            "thread dump with jstack or jcmd, two or three times with some seconds between. The JVM will print "
            "'Found one Java-level deadlock' and show which thread hold which lock and wait for which. Then I "
            "understand the cycle. To fix, I make the same order for taking the locks everywhere, or I use tryLock "
            "with timeout. After that I do the load test again and check the dumps."
        ),
        "expert_typos": (
            "low cpu and stuck requests means blocked threads. run jstack -l pid or jcmd Thread.print a couple "
            "times, the jvm prints Found one Java-level deadlock with who holds what. you will see a cyle like A "
            "has X wants Y. fix by consistant lock ordering or tryLock with a timout, then rerun the laod test"
        ),
        "expert_cmd": (
            "jcmd <pid> Thread.print > t1.txt; sleep 5; jcmd <pid> Thread.print > t2.txt; jstack -l <pid> | grep -A20 "
            "'Found one Java-level deadlock'; if (lock.tryLock(200, TimeUnit.MILLISECONDS)) { try { ... } finally { lock.unlock(); } }"
        ),
        "good": (
            "I would take thread dumps with jstack and look for the deadlock report, which shows the threads and "
            "the locks they are waiting on. Then I would change the code so locks are always acquired in the same "
            "order, or use tryLock with a timeout, and rerun the load test to check the hang is gone."
        ),
        "mediocre": (
            "I would take a thread dump and look at which threads are blocked, then change the locking code so the "
            "threads stop waiting on each other."
        ),
        "weak": (
            "I would restart the application and hope it does not happen again. If it does, maybe add more "
            "servers behind the load balancer."
        ),
        "wrong": (
            "A hang with low CPU is a garbage collection storm, so I would raise the young generation size and "
            "switch on -XX:+UseParallelGC. Deadlocks cannot show up in a thread dump anyway, they are only "
            "visible in the heap histogram from jmap."
        ),
        "offtopic": (
            "My favourite part of the week is the retrospective, where people share stories and we order pizza. I "
            "am also training for a half marathon with a couple of colleagues, so lots of early morning runs and "
            "good conversation."
        ),
        "stuffing": (
            "deadlock jstack jcmd Thread.print thread dump BLOCKED monitor lock ordering ReentrantLock tryLock "
            "timeout synchronized cycle Found one Java-level deadlock jconsole VisualVM nested locks"
        ),
        "filler": (
            "For a Java hang, I would remain calm, gather everyone involved and take a holistic view of the "
            "system. Following established best practices and clear communication, we can deliver a resilient, "
            "scalable and high quality solution for the business."
        ),
    },
    {
        "id": "java-gc-pause-latency",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "Your Java API has p99 latency spikes that line up with long garbage collection pauses. How would you investigate and tune it?",
        "expert": (
            "I would start by switching on unified GC logging, -Xlog:gc*:file=gc.log, and lining pause times up "
            "against the p99 spikes. If the long pauses are full collections or heavy old-generation work, I look "
            "at whether the heap is too tight or whether big short-lived allocations are getting promoted too "
            "early. On a modern JDK I would use G1 with a pause goal such as -XX:MaxGCPauseMillis=100, set -Xms "
            "equal to -Xmx and leave headroom, and if sub-ten-millisecond pauses are required, consider ZGC. I "
            "would also cut the allocation rate in hot paths. Finally I compare logs in GCViewer before and after "
            "and confirm the p99 improves under the same load test."
        ),
        "expert_terse": (
            "Enable GC logging, correlate pauses with spikes, check for full GCs or premature promotion. Use G1 with "
            "a pause target, fixed Xms=Xmx, or ZGC for tiny pauses; reduce allocations; verify p99 under the same load."
        ),
        "expert_nonnative": (
            "First I enable the GC log and compare the pause time with the latency spikes in monitoring. Then I "
            "see if it is full GC or too much promotion to old generation. I use G1 collector with a goal for "
            "maximum pause, I set the min and max heap the same size, and I give enough free memory. If we need "
            "very low pause, I try ZGC. Also I reduce the object creation in hot code. At end I run same load "
            "test and compare the logs."
        ),
        "expert_typos": (
            "turn on gc logging with -Xlog:gc* and line up the pauses with the p99 spikes. check for full gcs or "
            "too much promotoin to old gen. use G1 with MaxGCPauseMillis, set Xms = Xmx, or ZGC if you need tiny "
            "pauses. also cut allocatons in hot paths. then compare logs in gcviewer and rerun teh load test"
        ),
        "expert_cmd": (
            "java -Xlog:gc*:file=gc.log:time,uptime -XX:+UseG1GC -XX:MaxGCPauseMillis=100 -Xms8g -Xmx8g -jar app.jar; "
            "jstat -gcutil <pid> 1000; # sub-10ms: -XX:+UseZGC; load test, compare gc.log in GCViewer"
        ),
        "good": (
            "I would enable GC logging and compare pause times with the latency spikes. If full GCs are the "
            "problem I would increase the heap or move to G1 with a pause time goal, maybe ZGC for very low "
            "latency, and then rerun the load test to confirm the p99 improved."
        ),
        "mediocre": (
            "I would look at the GC logs and tune the garbage collector settings or heap size until the pauses "
            "are shorter."
        ),
        "weak": (
            "I would call System.gc() regularly so the memory is cleaned up before it gets bad, or just add a "
            "bigger server."
        ),
        "wrong": (
            "Long pauses come from the JIT compiler recompiling methods, so I would disable the JIT with "
            "-Xint and cap the thread pool at two threads. Garbage collection never stops application threads in "
            "modern JVMs, so the logs are not useful here."
        ),
        "offtopic": (
            "I really value work-life balance and our company has a great remote policy. On the weekend we are "
            "hosting a small barbecue for the neighbours, and I am in charge of the playlist, which is a "
            "responsibility I take seriously."
        ),
        "stuffing": (
            "GC pause G1 ZGC MaxGCPauseMillis Xms Xmx full GC promotion old generation young generation Xlog:gc "
            "GCViewer jstat allocation rate heap p99 latency stop-the-world humongous"
        ),
        "filler": (
            "Performance in Java is important to me and I would tackle it methodically. I would work with the "
            "team, apply recognised best practices and keep stakeholders informed so we ship a robust, scalable, "
            "well engineered result that delights users."
        ),
    },
    {
        "id": "java-parallel-stream-blocking",
        "technology": "Java",
        "topic": "java",
        "round_type": "technical",
        "question": "A request handler uses parallelStream() to call a slow downstream service and latency collapses under load. Explain why and how you would redesign it.",
        "expert": (
            "Parallel streams run on the common ForkJoinPool, which is sized to roughly cores minus one and shared "
            "by the entire JVM. When tasks block on network I/O they hold those few workers, so concurrent "
            "requests queue behind each other and any other parallel work in the process stalls as well. It is "
            "built for CPU-bound, non-blocking work. I would move to CompletableFuture or structured concurrency on "
            "a dedicated, bounded executor sized for I/O, or virtual threads on Java 21, and add per-call "
            "timeouts plus a bulkhead so one slow dependency cannot eat all capacity. I would prove it with a "
            "thread dump showing commonPool workers stuck in socket reads before, and flat latency in a load test "
            "afterwards."
        ),
        "expert_terse": (
            "Parallel streams share the small common ForkJoinPool, so blocking I/O starves it and requests queue. "
            "Use a dedicated bounded executor or virtual threads with CompletableFuture, add timeouts and a bulkhead, "
            "confirm via thread dump and load test."
        ),
        "expert_nonnative": (
            "The parallel stream use the common ForkJoinPool, and this pool is small, about number of cores minus "
            "one, and it is shared in all the JVM. When the tasks wait for the network, they block the threads, "
            "so the other requests must wait in the queue. This pool is for CPU work, not for blocking calls. I "
            "will use CompletableFuture with own executor for I/O, or virtual threads in Java 21, and add timeout "
            "and bulkhead. Then I check by thread dump and load test."
        ),
        "expert_typos": (
            "parallelStream runs on the common forkjoin pool which is tiny (cores-1) and shared by the whole jvm. "
            "blocking io hogs those threads so requests queue up and everything else stalls. use completablefuture "
            "with its own bounded executor or virtual threads on 21, add timouts and a bulkhead. check with a "
            "thread dump and a laod test"
        ),
        "expert_cmd": (
            "ExecutorService io = Executors.newFixedThreadPool(32); CompletableFuture.supplyAsync(() -> client.call(x), io)"
            ".orTimeout(2, TimeUnit.SECONDS); # Java 21: Executors.newVirtualThreadPerTaskExecutor(); jcmd <pid> Thread.print | grep commonPool"
        ),
        "good": (
            "Parallel streams use the shared common ForkJoinPool, which has few threads, so blocking calls to a "
            "slow service use them all up and other requests wait. I would use CompletableFuture with a separate "
            "executor sized for I/O, add timeouts, and check with a load test that latency holds."
        ),
        "mediocre": (
            "The parallel stream uses a limited thread pool and the slow service blocks it. I would use a "
            "different way of running the calls concurrently."
        ),
        "weak": (
            "I would just remove the parallel stream and call the service in a loop, or add some caching "
            "somewhere and see if it gets faster."
        ),
        "wrong": (
            "Parallel streams create a new thread for every element, so under load the JVM runs out of file "
            "descriptors and the OS throttles it. The fix is to switch to a synchronized ArrayList and set "
            "-XX:ParallelGCThreads to a higher number."
        ),
        "offtopic": (
            "I like when a company encourages learning, so I joined the lunch and learn group last year. My "
            "weekend is mostly family time, we are driving to the lake and my niece insists on bringing her "
            "entire collection of stuffed animals."
        ),
        "stuffing": (
            "parallelStream ForkJoinPool commonPool blocking I/O CompletableFuture executor virtual threads "
            "bulkhead timeout orTimeout thread dump Java 21 structured concurrency bounded pool latency "
            "supplyAsync"
        ),
        "filler": (
            "Java concurrency is a broad area and I would approach any redesign with care. I would gather "
            "requirements, collaborate across teams and rely on best practices to ensure the final solution is "
            "scalable, robust and easy to maintain over time."
        ),
    },
    # ----------------------------------------------------------------- REACT
    {
        "id": "react-list-keys",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "Why does React want a key prop on elements rendered from an array, and what can go wrong if you use the array index as the key?",
        "expert": (
            "Keys let reconciliation match each child between renders, so React knows which item was added, moved "
            "or removed rather than tearing down and rebuilding the list. With a stable unique id, the existing "
            "component instance and its state are reused for the right item. With the index, if the list is "
            "reordered, filtered or something is inserted at the top, the index-to-item mapping shifts, so state "
            "such as a controlled input's text or a checkbox sticks to the wrong row, and you do extra DOM work. "
            "For a static list that never changes the index is harmless. I would use a database id, and I check "
            "by typing in the inputs, reversing the list and seeing whether the text follows its row."
        ),
        "expert_terse": (
            "Keys identify items across renders so React can reuse the right instance. Index keys break when the "
            "list reorders or inserts, because state attaches to the wrong row. Use stable ids; test by reversing the list."
        ),
        "expert_nonnative": (
            "React use the key for know which element is which between the renders, so it can only update what "
            "changed. If I use the index and the list order change, or I add item on top, the indexes move to "
            "other items. Then the state, like text inside input, stay in wrong row, and also React do more work "
            "in the DOM. Index is fine when list is static. Better I use unique id from the data. I test by "
            "reversing the list with some typed inputs."
        ),
        "expert_typos": (
            "keys let react match children between renders so it knows whats added moved or removed. using index "
            "breaks when you reorder, filter or insert at the top, becuase the state like input text stays with "
            "the index not the item. use a stable id from the data. test it by typing in inputs then reversng the list"
        ),
        "expert_cmd": (
            "{items.map(item => <Row key={item.id} item={item} />)}; // not key={index}; // verify: type into inputs, "
            "items.reverse(), check text follows its row; eslint react/no-array-index-key"
        ),
        "good": (
            "Keys help React work out which items changed so it can reuse components efficiently. Using the index "
            "is a problem when items are reordered or inserted, because component state like input values ends up "
            "on the wrong item. I would use a unique id from the data and test by reordering the list."
        ),
        "mediocre": (
            "The key helps React identify list items so it updates them properly. Using the index is not great, "
            "so it is better to use something unique."
        ),
        "weak": (
            "React just gives a warning if you forget it, so I add Math.random() as the key to make the warning "
            "go away."
        ),
        "wrong": (
            "The key prop is passed to the component as a normal prop that you read to sort the array, and React "
            "uses it to decide the CSS order of the elements. Using the index is wrong because index keys make "
            "React skip the virtual DOM entirely."
        ),
        "offtopic": (
            "What I love about frontend teams is the creative energy, we often brainstorm on a whiteboard with "
            "snacks. This weekend I am going to a pottery workshop with my sister, and honestly I am hoping my "
            "bowl comes out round."
        ),
        "stuffing": (
            "key prop reconciliation virtual DOM list map index stable id unique component state reorder diff "
            "algorithm react/no-array-index-key controlled input remount children fiber"
        ),
        "filler": (
            "React is a wonderful library and I would approach list rendering thoughtfully. I would collaborate "
            "with my teammates, follow community best practices and make sure we build a clean, scalable and "
            "maintainable user interface for our customers."
        ),
    },
    {
        "id": "react-useeffect-fetch-loop",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "A component fetches data in useEffect and stores it in state, but the network tab shows endless requests. What is likely wrong and how do you fix it?",
        "expert": (
            "Setting state re-renders the component, and if the effect runs after every render it fetches again, "
            "sets state again and loops. That happens when there is no dependency array, or when the array holds "
            "an object or function created inline in the body, because it is a new reference each render and "
            "fails the comparison. I would pass a dependency array containing only primitives or stable values, "
            "memoize objects with useMemo and callbacks with useCallback, or hoist them out of the component. I "
            "would also add cleanup with an AbortController so stale requests are cancelled. To verify, the network "
            "tab should show one request per real input change and the exhaustive-deps lint rule stays clean."
        ),
        "expert_terse": (
            "Effect reruns every render: missing deps array or an unstable object or function in it, so setState "
            "retriggers it. Use primitive deps, memoize or hoist, abort stale calls, confirm one request per change."
        ),
        "expert_nonnative": (
            "The problem is the effect run after every render. When we set the state, component render again, so "
            "the effect fetch again and it is a loop. Usually there is no dependency array, or inside it there is "
            "an object or function that is created new in each render. I fix with array of simple values, or I "
            "use useMemo and useCallback. I add AbortController in the cleanup also. Then I see in network tab "
            "only one request for each change."
        ),
        "expert_typos": (
            "setting state rerenders the component and if the effect runs every render it refetches and loops. "
            "usualy no dependency array or an object/function in the array thats recreated each render. use "
            "primatives, useMemo / useCallback or move it outside. add abortcontroler in cleanup. check network "
            "tab shows one request per change"
        ),
        "expert_cmd": (
            "useEffect(() => { const ac = new AbortController(); fetch(`/api/items?q=${q}`, { signal: ac.signal })"
            ".then(r => r.json()).then(setItems); return () => ac.abort(); }, [q]); // eslint react-hooks/exhaustive-deps"
        ),
        "good": (
            "The effect is probably running after every render because the dependency array is missing or contains "
            "an object that changes each time, and setting state triggers another render. I would fix the "
            "dependencies using primitives or useMemo and useCallback, and check the network tab shows one request."
        ),
        "mediocre": (
            "It is probably a problem with the dependency array of useEffect, so the effect keeps running. I "
            "would fix the dependencies."
        ),
        "weak": (
            "I would move the fetch somewhere else, maybe into a button click, or add a timer so it does not "
            "call the server so often."
        ),
        "wrong": (
            "useEffect is designed to run on every state change in the whole app, so the loop comes from the "
            "server returning a 304. The solution is to put the fetch call directly in the render body and wrap "
            "the component in React.StrictMode to cache the response."
        ),
        "offtopic": (
            "My manager is great, she organises quarterly offsites with escape rooms and board games. Next "
            "weekend I am visiting a farmers market and planning to cook something with way too many tomatoes."
        ),
        "stuffing": (
            "useEffect dependency array useCallback useMemo setState re-render fetch AbortController cleanup "
            "exhaustive-deps infinite loop reference equality useRef network tab stale closure"
        ),
        "filler": (
            "I would look at this React issue with a calm and analytical mindset, discuss it with the team and "
            "apply modern best practices. Our objective is to deliver a robust, performant and scalable "
            "component that the organisation can rely on."
        ),
    },
    {
        "id": "react-stale-closure-interval",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "A counter incremented by setInterval inside a useEffect with an empty dependency array always shows 1 instead of counting up. Why, and how do you fix it?",
        "expert": (
            "The effect ran once on mount, so the interval callback closed over the count from that first render, "
            "which is zero. Every tick does setCount(0 + 1), so the value stays at one, because a closure keeps "
            "the variables from the render in which it was created. The cleanest fix is the functional updater, "
            "setCount(c => c + 1), which never reads the captured value. Alternatively list count in the "
            "dependency array and clear the interval in the cleanup, or keep the latest value in a ref. In every "
            "case return clearInterval from the effect. I would confirm by watching the UI count past two and "
            "checking under StrictMode that only one interval is alive."
        ),
        "expert_terse": (
            "Stale closure: the callback captured count=0 on mount. Use setCount(c => c + 1), or add count to deps "
            "with cleanup, or a ref. Always clear the interval; verify it counts past 2."
        ),
        "expert_nonnative": (
            "The effect run only one time when component mount, so the function inside interval remember the "
            "count of first render, it is zero. Every second it do zero plus one, then stay at one. This is stale "
            "closure. Best fix is use setCount with a function, like c => c + 1, then no need to read old value. "
            "Or we can put count in dependency and clean the interval, or use a ref. I always clear interval in "
            "the cleanup and check the number go above two."
        ),
        "expert_typos": (
            "the effect only runs on mount so the callback closes over count from the first render which is 0, "
            "every tick is setCount(0+1) so it sticks at 1. stale closure. fix with setCount(c => c+1), or put "
            "count in the deps and clear the intervall in cleanup, or use a ref. check it counts past two and "
            "only one inteval runs in strictmode"
        ),
        "expert_cmd": (
            "useEffect(() => { const id = setInterval(() => setCount(c => c + 1), 1000); return () => clearInterval(id); }, []);"
        ),
        "good": (
            "The interval callback captured the initial value of count because the effect only ran once, so it "
            "keeps setting it to one. Using the functional form setCount(c => c + 1) fixes it without needing the "
            "dependency, and I should clear the interval in cleanup and check that it counts up."
        ),
        "mediocre": (
            "It is a closure problem, the callback uses an old value of count. Using a function inside setCount "
            "or changing the dependencies should help."
        ),
        "weak": (
            "I would try using a normal variable instead of state, or call forceUpdate on a timer and see if "
            "the number changes."
        ),
        "wrong": (
            "setInterval is not supported inside React components because the virtual DOM resets every timer "
            "after one tick. You must replace it with setTimeout inside the render body, and wrap the counter "
            "in useLayoutEffect so the browser repaints before the state changes."
        ),
        "offtopic": (
            "I find that good communication matters more than anything, so I like our daily coffee chat where "
            "we talk about everything except work. This Saturday I am going to a concert with friends and we "
            "already argued about the setlist."
        ),
        "stuffing": (
            "setInterval useEffect closure stale useState functional updater setCount c => c + 1 clearInterval "
            "cleanup useRef dependency array StrictMode render mount timer count"
        ),
        "filler": (
            "React hooks can be subtle, and I would handle such an issue with patience and professionalism. I "
            "would partner with colleagues, follow best practices and aim for a robust and maintainable "
            "implementation that scales gracefully with the product."
        ),
    },
    {
        "id": "react-typing-lag-large-table",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "Typing in a search box feels laggy because a table with thousands of rows re-renders on every keystroke. How do you diagnose and fix it?",
        "expert": (
            "I would open the React DevTools Profiler, record while typing and see which components re-render and "
            "how long each commit takes. Typically the input state lives in a parent, so the whole table "
            "re-renders. I would push the state down into the input component, or debounce the value feeding the "
            "filter, wrap the row component in React.memo with stable props, memoize the filtered list with "
            "useMemo, and use useDeferredValue or startTransition so typing stays responsive. For thousands of "
            "rows I would virtualise with react-window so only visible rows are mounted. Then I re-profile and "
            "confirm the commit time per keystroke falls to a few milliseconds."
        ),
        "expert_terse": (
            "Profile with React DevTools, find the parent state forcing a full table rerender. Colocate or debounce "
            "state, memo rows, useMemo the filter, useDeferredValue, virtualise with react-window, re-profile."
        ),
        "expert_nonnative": (
            "First I use the Profiler in React DevTools and record when I type, to see what component render and "
            "how long it take. Most times the state of the input is in the parent, so all table render again. I "
            "move the state to the input, or I debounce it, and I use React.memo for rows and useMemo for the "
            "filtered list. I can use useDeferredValue too. For thousands of rows I use react-window for show "
            "only visible rows. After this I measure again."
        ),
        "expert_typos": (
            "open react devtools profiler and record while typing to see whats rerendering. usualy the input "
            "state is in a parent so the whole table rerenders. move state down or debounce it, React.memo the "
            "rows, useMemo the filterd list, useDeferredValue. for thousands of rows use react-window. then "
            "profile agian"
        ),
        "expert_cmd": (
            "React DevTools > Profiler > record while typing; const Row = React.memo(RowImpl); const visible = "
            "useMemo(() => rows.filter(r => r.name.includes(q)), [rows, q]); const dq = useDeferredValue(q); <FixedSizeList itemCount={visible.length} .../>"
        ),
        "good": (
            "I would use the React Profiler to see what re-renders on each keystroke. The fix is likely to keep "
            "the input state out of the parent, memoize the rows with React.memo and the filter with useMemo, and "
            "virtualise the list so only visible rows render. Then I profile again to confirm."
        ),
        "mediocre": (
            "I would check what is re-rendering and use memoization so the table does not update every time, "
            "maybe also debounce the input."
        ),
        "weak": (
            "I would reduce the number of rows by showing only ten per page and tell users that search can be "
            "slow, or just upgrade their laptops."
        ),
        "wrong": (
            "The lag is caused by the browser garbage collector clearing the virtual DOM, so I would set "
            "shouldComponentUpdate to always return true and move the table into a Web Worker, since React "
            "components can render in worker threads without any changes."
        ),
        "offtopic": (
            "We have an amazing office with bean bags and a ping pong table, and I enjoy chatting with people "
            "from other departments. Later this month I am taking a short trip to the coast to see my "
            "grandparents and eat way too much seafood."
        ),
        "stuffing": (
            "Profiler React.memo useMemo useCallback useDeferredValue startTransition debounce virtualization "
            "react-window react-virtualized re-render commit state colocation keystroke filter DevTools"
        ),
        "filler": (
            "When React performance matters, I strive to be thorough and customer focused. I would sit down with "
            "the team, analyse the situation and use industry best practices to ensure a snappy, scalable and "
            "delightful experience for everyone."
        ),
    },
    {
        "id": "react-context-rerender-state-design",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "Your app passes user and theme through one React Context, and every consumer re-renders when any field changes. How would you restructure state to avoid that?",
        "expert": (
            "Context re-renders every consumer whenever the provider's value reference changes, so one object "
            "holding unrelated fields couples them all together. I would split it into separate contexts, one for "
            "rarely changing data like theme and another for the user, and memoize each value with useMemo so it "
            "only changes when it truly should. Splitting state and dispatch into two contexts helps too. If "
            "updates are frequent or the tree is large, I would move to a store with selector subscriptions, such "
            "as Zustand or Redux Toolkit with useSelector, so a component re-renders only when its chosen slice "
            "changes. Server data belongs in React Query, not context. I would verify with the Profiler's "
            "highlight-updates option that unrelated components stay quiet."
        ),
        "expert_terse": (
            "Context rerenders all consumers on any value change. Split contexts by update frequency, memoize values, "
            "or use a selector store like Zustand or Redux Toolkit; keep server state in React Query; check with Profiler."
        ),
        "expert_nonnative": (
            "With Context, all the consumers render again when the value of provider is change, so if one object "
            "have many fields, they are linked. I will split to many contexts, for example one for theme and one "
            "for user, and I use useMemo for the value. If update happen often, I use a store with selectors like "
            "Zustand or Redux Toolkit, then component only render when its piece change. Server data I keep in "
            "React Query. I verify with the Profiler."
        ),
        "expert_typos": (
            "context rerenders every consumer when the provider value changes so one big object couples "
            "everything. split into seperate contexts (theme vs user), memoize the value with useMemo. if updates "
            "are frequent use a selector store like zustand or redux toolkit useSelector. server data goes in "
            "react query. check with profiler highlight updates"
        ),
        "expert_cmd": (
            "const ThemeCtx = createContext(); const UserCtx = createContext(); const value = useMemo(() => ({ user }), [user]); "
            "const name = useStore(s => s.user.name);  // zustand selector; React DevTools > Profiler > highlight updates"
        ),
        "good": (
            "Every consumer re-renders when the context value changes, so I would split the single context into "
            "smaller ones such as theme and user and memoize the values. For frequent updates I would use a store "
            "like Zustand or Redux with selectors, and check with the Profiler that only the right components render."
        ),
        "mediocre": (
            "Context causes re-renders for all consumers, so I would use smaller contexts or a state library "
            "so that fewer components update."
        ),
        "weak": (
            "I would just put everything in global variables or localStorage and read it when needed, then call "
            "window.location.reload when something changes."
        ),
        "wrong": (
            "React Context re-renders consumers because it serialises the value to JSON on each update. The fix "
            "is to wrap the provider in React.StrictMode and replace useContext with componentWillReceiveProps, "
            "which only fires for changed fields."
        ),
        "offtopic": (
            "I appreciate teams that celebrate small wins, we have a bell we ring after each release. Outside "
            "work I have been learning guitar and this weekend I am playing for my neighbours, so wish me luck "
            "with the chords."
        ),
        "stuffing": (
            "Context Provider useContext useMemo split contexts selector Zustand Redux Toolkit useSelector "
            "React Query re-render value reference dispatch state Profiler highlight updates consumer"
        ),
        "filler": (
            "State management in React is a key decision, and I would make it collaboratively with my team. "
            "Applying best practices and clear communication, we can create a robust, scalable architecture that "
            "will serve the business well into the future."
        ),
    },
    {
        "id": "react-ssr-hydration-mismatch",
        "technology": "React",
        "topic": "javascript",
        "round_type": "technical",
        "question": "A server-rendered Next.js page logs 'Hydration failed because the initial UI does not match' in production only. How do you track down and resolve it?",
        "expert": (
            "Hydration expects the first client render to produce exactly the markup the server sent. Mismatches "
            "come from non-deterministic output during render: Date.now or Math.random, locale or timezone "
            "formatting that differs between server and browser, reading window or localStorage, or invalid HTML "
            "nesting such as a div inside a p that the browser silently repairs. I would compare the server HTML "
            "in view-source with the client DOM, use the error diff, and bisect components to find the offender. "
            "Fixes are computing browser-only values inside useEffect after mount, passing timestamps as props, "
            "using suppressHydrationWarning only for harmless text, or a dynamic import with ssr false for "
            "client-only widgets. I verify with a clean console on a production build."
        ),
        "expert_terse": (
            "First client render must equal server HTML. Look for Date, random, locale or window use in render, or "
            "invalid nesting. Move browser-only logic to useEffect, pass values as props, dynamic import with ssr false."
        ),
        "expert_nonnative": (
            "Hydration need that first render in browser is exactly same like HTML from the server. The mismatch "
            "happen when render use things that change, like Date.now, Math.random, different locale or time "
            "zone, or window and localStorage. Also bad HTML nesting, like div inside p. I compare view-source "
            "with the browser DOM and find the component by removing parts. Then I move browser logic to "
            "useEffect, send timestamp as props, or use dynamic import with ssr false. I check the console in "
            "production build."
        ),
        "expert_typos": (
            "hydration needs the first client render to match the server html exactly. causes are Date.now, "
            "Math.random, locale/timezone formatting, reading window or localstorage during render, or invalid "
            "nesting like div in p. compare view-source to the dom, bisect the componets. move browser stuff to "
            "useEffect, pass timestamps as props, dynamic import ssr:false. check the prod buld console"
        ),
        "expert_cmd": (
            "curl -s https://site/page | diff - <(rendered DOM); const [now, setNow] = useState(null); useEffect(() => setNow(Date.now()), []); "
            "const Chart = dynamic(() => import('./Chart'), { ssr: false }); next build && next start"
        ),
        "good": (
            "The HTML rendered on the server differs from what React renders first in the browser. Common causes "
            "are dates, random values, locale formatting, using window during render, or invalid HTML nesting. I "
            "would compare the server output to the client DOM and move browser-only code into useEffect or load it "
            "dynamically without SSR."
        ),
        "mediocre": (
            "The server and client render different content, so React complains. I would find the component "
            "producing different output and make both sides match."
        ),
        "weak": (
            "I would turn off server rendering for the page or hide the console warning, since users probably "
            "do not see it anyway."
        ),
        "wrong": (
            "That error means the webpack bundle was minified incorrectly, so the production build mangles the "
            "component names. You fix it by disabling tree shaking in next.config.js and clearing the CDN cache, "
            "after which hydration will stop using the DOM."
        ),
        "offtopic": (
            "I enjoy working with people who share ideas openly, and our team has a little tradition of "
            "swapping playlists on Fridays. This weekend I am attending my friend's wedding and I still have to "
            "pick a gift."
        ),
        "stuffing": (
            "hydration Next.js SSR mismatch Date.now Math.random useEffect suppressHydrationWarning dynamic "
            "import ssr false window localStorage locale timezone invalid HTML nesting view-source client render "
            "server HTML"
        ),
        "filler": (
            "Next.js applications can present tricky issues, and I would handle them with a thoughtful, "
            "data-informed process. Working together with colleagues and following best practices, we can ensure "
            "a reliable, scalable and high quality experience for users."
        ),
    },
    # ------------------------------------------------------------------- AWS
    {
        "id": "aws-s3-accessdenied",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "An application gets AccessDenied reading an object from S3 even though its IAM policy allows s3:GetObject. What else do you check?",
        "expert": (
            "AccessDenied despite an allow means something else is denying or the allow does not match. I would "
            "check the bucket policy for an explicit deny or a condition such as aws:SourceVpce or "
            "aws:SecureTransport, S3 Block Public Access if the access is anonymous, and whether the policy "
            "resource covers arn:aws:s3:::bucket/* for objects rather than only the bucket ARN. For cross-account "
            "access both sides must allow, and objects uploaded by another account may need ownership controls. If "
            "the object uses SSE-KMS the caller also needs kms:Decrypt on the key. I would confirm the principal "
            "with aws sts get-caller-identity, test with the policy simulator, and read CloudTrail for the denial reason."
        ),
        "expert_terse": (
            "An explicit deny or mismatch somewhere: bucket policy conditions, resource ARN missing /*, Block Public "
            "Access, cross-account both sides, KMS decrypt permission. Verify identity with sts, simulator, CloudTrail."
        ),
        "expert_nonnative": (
            "If IAM policy allow but still AccessDenied, then another thing is blocking. I check the bucket "
            "policy for explicit deny or conditions like VPC endpoint or secure transport. I check the resource "
            "ARN have slash star for the objects, not only the bucket. If is cross account, both account must "
            "allow. If object is encrypted with KMS, the role need kms:Decrypt. I use sts get-caller-identity to "
            "see who is calling, the policy simulator, and CloudTrail."
        ),
        "expert_typos": (
            "allow in iam but still denied means something else denies. check bucket policy for explicit deny or "
            "conditions (sourceVpce, securetransport), resource arn needs bucket/* not just the bucket, block "
            "public acess, cross acount needs both sides, and kms:Decrypt if sse-kms. use sts get-caller-identity, "
            "policy simulater and cloudtrail"
        ),
        "expert_cmd": (
            "aws sts get-caller-identity; aws s3api get-bucket-policy --bucket B; aws s3api get-public-access-block --bucket B; "
            "aws s3api head-object --bucket B --key K; aws kms describe-key --key-id K; aws iam simulate-principal-policy ..."
        ),
        "good": (
            "I would look at the bucket policy for explicit denies or conditions, check that the IAM resource ARN "
            "includes the objects path with /*, and see if the object is encrypted with KMS, which needs "
            "decrypt permission. CloudTrail and the policy simulator can confirm what is being denied."
        ),
        "mediocre": (
            "Check the bucket policy and the permissions on the role, since there may be a deny or something "
            "missing, and look at the S3 settings."
        ),
        "weak": (
            "I would make the bucket public so it works, or give the role AdministratorAccess to be safe."
        ),
        "wrong": (
            "That is almost always because the S3 bucket is in the wrong Availability Zone, so you need to "
            "move the object to the same subnet as the application and open port 443 in the bucket's security "
            "group, since S3 permissions are controlled by network ACLs."
        ),
        "offtopic": (
            "I really enjoy collaborating with a diverse team and our monthly volunteering day is a highlight "
            "for me. On Sunday I will probably sleep in, make pancakes and finally watch the movie everyone has "
            "been recommending."
        ),
        "stuffing": (
            "S3 AccessDenied bucket policy IAM s3:GetObject explicit deny KMS kms:Decrypt Block Public Access "
            "aws:SourceVpce cross-account ARN bucket/* sts get-caller-identity CloudTrail policy simulator "
            "object ownership"
        ),
        "filler": (
            "With AWS, I would handle access problems in a careful and structured way, working with security "
            "and platform teams. By following best practices and the well-architected principles, we can "
            "deliver a secure, scalable and resilient solution."
        ),
    },
    {
        "id": "aws-ec2-role-s3-no-keys",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "An application on EC2 needs to read from an S3 bucket. How do you grant access without putting access keys on the instance?",
        "expert": (
            "I would create an IAM role with a least-privilege policy allowing only the needed actions, such as "
            "s3:GetObject and s3:ListBucket on that bucket's ARNs, with a trust policy that lets "
            "ec2.amazonaws.com assume it. That role goes into an instance profile attached to the instance. The "
            "SDK then fetches temporary credentials automatically from the instance metadata service, and AWS "
            "rotates them, so nothing is stored on disk. I would also require IMDSv2 to reduce SSRF risk. To "
            "verify, I run aws sts get-caller-identity on the box and see the assumed-role ARN, then try aws s3 ls "
            "on the bucket without any configured keys."
        ),
        "expert_terse": (
            "Attach an IAM role via instance profile, trust ec2.amazonaws.com, scope to the bucket with least "
            "privilege. SDK gets rotating temp creds from IMDS; enforce IMDSv2; verify with sts get-caller-identity."
        ),
        "expert_nonnative": (
            "I create one IAM role with minimum permission, for example GetObject and ListBucket only for this "
            "bucket, and the trust policy allow the EC2 service to assume it. Then I put it in instance profile "
            "and attach to the instance. The SDK take the temporary credentials from metadata service by itself, "
            "and they rotate automatically, so no keys in the disk. I also set IMDSv2 required. To check, I run "
            "sts get-caller-identity and aws s3 ls."
        ),
        "expert_typos": (
            "make an iam role with least privelege (s3:GetObject + ListBucket on that bucket only), trust policy "
            "for ec2.amazonaws.com, put it in an instance profile and attach to the instance. sdk grabs temp "
            "creds from the metadata service and they rotate, no keys on disk. require imdsv2. verify with sts "
            "get-caller-identity then aws s3 ls"
        ),
        "expert_cmd": (
            "aws iam create-role --role-name app-s3 --assume-role-policy-document file://trust-ec2.json; aws iam put-role-policy ...; "
            "aws iam create-instance-profile --instance-profile-name app-s3; aws iam add-role-to-instance-profile ...; "
            "aws ec2 associate-iam-instance-profile ...; aws sts get-caller-identity; aws s3 ls s3://bucket"
        ),
        "good": (
            "I would create an IAM role with a policy for just that bucket, attach it to the instance through an "
            "instance profile, and let the SDK use the temporary credentials from the metadata service. Then I "
            "would test with sts get-caller-identity and an s3 ls, without any stored keys."
        ),
        "mediocre": (
            "Use an IAM role attached to the EC2 instance with permissions for S3, so the application does not "
            "need to store keys."
        ),
        "weak": (
            "I would put the access key in an environment variable or a config file on the server and be "
            "careful not to share it."
        ),
        "wrong": (
            "You should generate a long-lived access key for the root account and store it in the instance's "
            "user data, then add the EC2 security group to the S3 bucket policy because security groups are "
            "what authorise S3 API calls."
        ),
        "offtopic": (
            "I like it when a team has clear social rituals, like our monthly game night and the shared "
            "snack drawer. This weekend I am planning a picnic in the park if the weather holds up and bringing "
            "my dog along."
        ),
        "stuffing": (
            "IAM role instance profile EC2 S3 trust policy sts:AssumeRole temporary credentials metadata "
            "service IMDSv2 least privilege s3:GetObject s3:ListBucket get-caller-identity SDK credential "
            "provider chain"
        ),
        "filler": (
            "AWS offers many ways to manage permissions and I would choose the approach that follows best "
            "practices. By collaborating with the security team and thinking carefully about the design, we can "
            "reach a secure, scalable and maintainable setup."
        ),
    },
    {
        "id": "aws-ssh-timeout-ec2",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "You cannot SSH into a new EC2 instance in a public subnet and the connection times out. Walk me through what you check.",
        "expert": (
            "A timeout, as opposed to connection refused or permission denied, points at the network path. First "
            "the security group must allow inbound TCP 22 from my IP. Then the subnet route table needs a "
            "0.0.0.0/0 route to an internet gateway, the instance needs a public or Elastic IP, and the network "
            "ACL must allow 22 inbound plus ephemeral ports outbound, since NACLs are stateless. I also check the "
            "instance passed its status checks and the OS firewall is not dropping traffic. Reachability Analyzer "
            "is handy for pinpointing the blocking hop, and if I am still stuck I would use Session Manager or "
            "EC2 Instance Connect. I verify with ssh -vvv and nc -zv on port 22."
        ),
        "expert_terse": (
            "Timeout means network path: security group 22 from my IP, route to IGW, public or Elastic IP, NACL both "
            "directions, status checks. Use Reachability Analyzer; verify with ssh -vvv or nc -zv."
        ),
        "expert_nonnative": (
            "If it is timeout, not refused, the problem is in the network. First I check security group allow "
            "port 22 from my IP. Then the route table of the subnet need default route to the internet gateway, "
            "and the instance must have public IP or Elastic IP. I check NACL too, because it is stateless and "
            "need rule for both direction. Also the status checks of instance. I can use Reachability Analyzer, "
            "and test with ssh -vvv."
        ),
        "expert_typos": (
            "timeout not refused so its the network path. security group needs tcp 22 from my ip, route table "
            "needs 0.0.0.0/0 to the igw, instance needs public or elastic ip, nacl must allow 22 in and "
            "ephemeral out becuase stateless. check status checks. use reachability analyser, else ssm session "
            "manager. verify ssh -vvv / nc -zv"
        ),
        "expert_cmd": (
            "aws ec2 describe-security-groups --group-ids sg-x; aws ec2 describe-route-tables --filters Name=association.subnet-id,Values=subnet-x; "
            "aws ec2 describe-network-acls ...; aws ec2 describe-instance-status --instance-ids i-x; nc -zv <ip> 22; ssh -vvv -i key.pem ec2-user@<ip>"
        ),
        "good": (
            "A timeout usually means a network problem, so I would check the security group allows port 22 from "
            "my IP, the route table has a route to an internet gateway, the instance has a public IP, and the NACL "
            "is not blocking. I would then test with ssh -v or try Session Manager."
        ),
        "mediocre": (
            "I would check the security group and the networking settings of the subnet to make sure port 22 "
            "is open and the instance is reachable."
        ),
        "weak": (
            "I would reboot the instance a couple of times, or terminate it and launch a new one until SSH "
            "works."
        ),
        "wrong": (
            "A timeout means the SSH key pair is wrong, so you should regenerate the key in IAM and attach it "
            "to the instance's EBS volume. Also open port 22 on the S3 gateway endpoint, because SSH traffic "
            "is routed through the S3 service."
        ),
        "offtopic": (
            "I appreciate good mentors, and my first team lead used to bring in homemade banana bread every "
            "Monday. This weekend I am going to a friend's housewarming and probably getting lost on the way, "
            "as usual."
        ),
        "stuffing": (
            "EC2 SSH timeout security group port 22 route table internet gateway Elastic IP NACL "
            "ephemeral stateless Reachability Analyzer status checks ssh -vvv nc subnet"
        ),
        "filler": (
            "When an instance in AWS is unreachable, I would stay organised and systematic, communicate with "
            "stakeholders and follow established best practices so that we restore access quickly and deliver a "
            "dependable, scalable environment."
        ),
    },
    {
        "id": "aws-lambda-rds-connections",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "Lambda functions connecting to your RDS PostgreSQL database trigger 'too many connections' errors during traffic spikes. How do you fix it?",
        "expert": (
            "Each concurrent Lambda execution environment opens its own connection, so a spike of a thousand "
            "concurrent invocations can blow past max_connections, which is derived from the instance memory. I "
            "would put RDS Proxy in front of the database to pool and multiplex connections, and point the "
            "functions at the proxy endpoint. I would also create the connection outside the handler so warm "
            "invocations reuse it, set reserved concurrency to cap parallelism, and keep short timeouts. Longer "
            "term, size the instance class appropriately. I would confirm by watching the DatabaseConnections "
            "CloudWatch metric and proxy metrics during a load test, and by running SELECT count(*) FROM "
            "pg_stat_activity to see it plateau well below the limit."
        ),
        "expert_terse": (
            "Every concurrent Lambda holds its own connection and exceeds max_connections. Add RDS Proxy for pooling, "
            "init connections outside the handler, cap reserved concurrency, verify via DatabaseConnections and pg_stat_activity."
        ),
        "expert_nonnative": (
            "Each Lambda environment that run at same time open one connection, so when traffic jump, we pass "
            "the max_connections of the database. I use RDS Proxy in the middle, it make pool and share the "
            "connections, and Lambda connect to the proxy endpoint. I also open connection outside of handler "
            "so warm invocation can reuse it, and I put reserved concurrency for limit. Then I watch the "
            "DatabaseConnections metric and check pg_stat_activity during the load test."
        ),
        "expert_typos": (
            "every concurent lambda opens its own connection so a spike blows past max_connections. put rds "
            "proxy in front to pool/multiplex and point the functions at the proxy endpoint. create the "
            "connection outside the handler so warm invokes reuse it, set reserved concurency. check "
            "DatabaseConnections in cloudwatch and pg_stat_activity during a load tets"
        ),
        "expert_cmd": (
            "aws rds create-db-proxy --db-proxy-name app-proxy --engine-family POSTGRESQL ...; aws lambda put-function-concurrency "
            "--function-name fn --reserved-concurrent-executions 100; psql -c 'SELECT count(*) FROM pg_stat_activity;'; psql -c 'SHOW max_connections;'"
        ),
        "good": (
            "Each concurrent Lambda opens its own database connection, so spikes exceed the connection limit. I "
            "would use RDS Proxy to pool the connections, reuse the connection across warm invocations by creating "
            "it outside the handler, and limit concurrency. Then I would check the connection count in CloudWatch."
        ),
        "mediocre": (
            "Lambda opens too many connections to the database, so you should use connection pooling like RDS "
            "Proxy or limit how many functions run."
        ),
        "weak": (
            "I would just upgrade the database to a much larger instance or restart it when the error shows "
            "up."
        ),
        "wrong": (
            "The problem is that Lambda shares one network interface across the whole region, so you should "
            "move the database to a public subnet and enable S3 Transfer Acceleration. Setting the function "
            "timeout to fifteen minutes will let connections wait their turn."
        ),
        "offtopic": (
            "What keeps me motivated is the people, we have a fun channel for pet photos and a team lunch on "
            "the last Thursday of the month. This weekend I am finally cleaning out my garage, which has been on "
            "my list for ages."
        ),
        "stuffing": (
            "Lambda RDS Proxy max_connections connection pooling PostgreSQL pg_stat_activity reserved "
            "concurrency DatabaseConnections CloudWatch handler init warm invocation VPC multiplexing "
            "Aurora serverless timeout"
        ),
        "filler": (
            "Serverless on AWS is powerful and I would look at database scaling issues with a clear head. "
            "Together with the team and by following well-architected best practices, we can achieve a "
            "reliable, cost effective and highly scalable system."
        ),
    },
    {
        "id": "aws-alb-504-intermittent",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "Users see intermittent 504 Gateway Timeout errors from your Application Load Balancer in front of an ECS service. How do you troubleshoot?",
        "expert": (
            "A 504 means the ALB could not get a response from the target in time, or the connection to it "
            "failed. I would start with the ALB access logs and CloudWatch metrics such as TargetResponseTime, "
            "HTTPCode_ELB_504_Count and UnHealthyHostCount. If a backend request takes longer than the ALB idle "
            "timeout, sixty seconds by default, I either speed up the application or raise the timeout. I would "
            "also check that the application's keep-alive timeout is longer than the ALB's, otherwise the target "
            "closes connections the load balancer is still reusing. Security groups must allow the ALB to reach "
            "the target port, health checks should pass, and tasks should not be restarting under CPU starvation. "
            "Afterwards I watch the 504 count drop to zero."
        ),
        "expert_terse": (
            "504 is ALB not getting a timely target response. Read access logs, TargetResponseTime and 504 metrics, "
            "compare idle timeout with request duration, keep-alive longer than ALB, check SGs, health checks, task restarts."
        ),
        "expert_nonnative": (
            "The 504 mean the load balancer not receive answer from the target on time, or it cannot connect. I "
            "look the ALB access log and CloudWatch metrics, like TargetResponseTime and the 504 count. If the "
            "request is slower than idle timeout, which is 60 seconds by default, I make the app faster or "
            "increase the timeout. Also the keep-alive in the app must be bigger than the ALB one. I check "
            "security groups, health check and if the tasks restart."
        ),
        "expert_typos": (
            "504 means the alb didnt get a response from the target in time or couldnt connect. look at access "
            "logs and cloudwatch (TargetResponseTime, HTTPCode_ELB_504_Count, UnHealthyHostCount). compare idle "
            "timeout (60s default) to request duration, make app keepalive longer than the alb, check security "
            "groups, helth checks and task restarts"
        ),
        "expert_cmd": (
            "aws elbv2 describe-load-balancer-attributes --load-balancer-arn ARN; aws elbv2 modify-load-balancer-attributes "
            "--attributes Key=idle_timeout.timeout_seconds,Value=120; aws elbv2 describe-target-health --target-group-arn TG; "
            "aws cloudwatch get-metric-statistics --metric-name HTTPCode_ELB_504_Count ..."
        ),
        "good": (
            "A 504 means the load balancer timed out waiting for the targets. I would check the ALB access logs "
            "and metrics like TargetResponseTime, compare slow requests with the idle timeout, make sure the app "
            "keep-alive is longer, and check the health checks and security groups for the tasks."
        ),
        "mediocre": (
            "The load balancer is timing out waiting for the backend, so I would check the logs and the health "
            "of the service and maybe increase the timeout."
        ),
        "weak": (
            "I would restart the ECS service whenever it happens, or tell users to refresh the page and try "
            "again."
        ),
        "wrong": (
            "504 errors mean the DNS record in Route 53 has expired, so you should lower the TTL to zero and "
            "attach an Elastic IP directly to the load balancer. The ALB cannot time out by itself because it "
            "is a Layer 3 device that never inspects HTTP."
        ),
        "offtopic": (
            "I like workplaces that value kindness, and my current team organises a gratitude round every "
            "Friday which I find lovely. This weekend I am planning to bake bread and then visit a small art "
            "gallery with my partner."
        ),
        "stuffing": (
            "ALB 504 idle timeout TargetResponseTime HTTPCode_ELB_504_Count UnHealthyHostCount access logs "
            "keep-alive ECS target group health check security group CloudWatch deregistration delay "
            "connection draining"
        ),
        "filler": (
            "When faced with errors in an AWS environment I would remain systematic and professional. By "
            "working with the wider team and adopting best practices, we can build a resilient, scalable and "
            "dependable service that earns customer trust."
        ),
    },
    {
        "id": "aws-multi-region-dr-design",
        "technology": "AWS",
        "topic": "aws",
        "round_type": "technical",
        "question": "Design disaster recovery for a three-tier web application on AWS with an RPO of five minutes and an RTO of thirty minutes if the primary region is lost.",
        "expert": (
            "That target fits a warm standby, or at least pilot light, in a second region. For data I would use "
            "Aurora Global Database, which typically replicates in under a second, plus S3 cross-region "
            "replication and DynamoDB global tables where relevant. Infrastructure is defined in Terraform or "
            "CloudFormation, with AMIs and container images replicated, and a scaled-down copy of the app tier "
            "runs in the secondary region ready to scale up. Route 53 health checks with failover routing shift "
            "traffic. Failover means promoting the secondary Aurora cluster, scaling out the fleet and flipping "
            "DNS with a low TTL. I would run regular game days, measure actual RTO and RPO using replica lag "
            "metrics, and replicate secrets and KMS keys too."
        ),
        "expert_terse": (
            "Warm standby in a second region: Aurora Global Database, S3 CRR, replicated images and IaC, small app "
            "tier scaled up on failover, Route 53 failover with low TTL. Game-day it and track replica lag."
        ),
        "expert_nonnative": (
            "For this RPO and RTO I choose warm standby in the second region. Database is Aurora Global Database "
            "because the replication lag is very small, and S3 cross-region replication for files. I keep the "
            "infrastructure as code in Terraform, and copy the images and AMIs to the other region. In secondary "
            "region a small copy of the application is running, and in failover we promote the database, scale "
            "up, and change DNS with Route 53. We must test with game days and watch the replica lag."
        ),
        "expert_typos": (
            "warm standby in a second region fits 5min rpo / 30min rto. aurora global database for the data (sub "
            "second lag), s3 crr, dynamodb global tables if used. iac in terraform, replicate amis and images, "
            "keep a scaled down app tier running. route53 health checks + failover routing, promote the "
            "secondry cluster, scale out. run game days and watch replica lag"
        ),
        "expert_cmd": (
            "aws rds create-global-cluster --global-cluster-identifier app-global --source-db-cluster-identifier ARN; "
            "aws s3api put-bucket-replication --bucket B --replication-configuration file://crr.json; terraform apply -var region=us-west-2; "
            "aws rds failover-global-cluster ...; aws route53 change-resource-record-sets ... (failover records)"
        ),
        "good": (
            "I would use a warm standby in another region with Aurora Global Database for low replication lag and "
            "S3 replication, infrastructure as code for the stack, and Route 53 failover to shift traffic. On "
            "failover I would promote the database and scale up, and I would test it regularly to confirm the RTO."
        ),
        "mediocre": (
            "Run a copy of the application in a second region with the database replicated, and use Route 53 "
            "to send traffic there if the first region fails."
        ),
        "weak": (
            "I would take backups regularly and if the region goes down we can restore them somewhere else when "
            "someone has time."
        ),
        "wrong": (
            "Multi-AZ RDS already covers regional disasters because the standby replica sits in another "
            "region automatically. You just add a second Availability Zone to the Auto Scaling group and "
            "CloudFront will handle the database failover with its edge caches."
        ),
        "offtopic": (
            "I think resilience in a team comes from trust, and we have a tradition of sharing a long lunch "
            "after every big release. This weekend I plan to visit the farmers market, then a long hike if the "
            "weather cooperates."
        ),
        "stuffing": (
            "RPO RTO warm standby pilot light multi-region Aurora Global Database S3 "
            "cross-region replication DynamoDB Route 53 failover health checks Terraform "
            "AMI game day replica lag"
        ),
        "filler": (
            "Disaster recovery on AWS is a critical topic and I would design it with great care. By "
            "partnering with stakeholders, applying the well-architected framework and best practices, we can "
            "deliver a robust, scalable and resilient architecture for the business."
        ),
    },
]
