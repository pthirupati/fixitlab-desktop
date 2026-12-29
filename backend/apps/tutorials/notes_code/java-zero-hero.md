reading: The Java documentation at docs.oracle.com and dev.java, and the Spring Boot reference documentation.

@@ 1 JDK, JVM, and project structure
== why
Java's promise is that compiled code runs the same on a laptop, a Linux server or a container. It manages that with a middle step. The compiler does not produce instructions for a particular processor; it produces bytecode for the Java Virtual Machine, and each platform has its own JVM.

The names are worth getting straight. The JDK (Java Development Kit) contains the tools for building: `javac`, `java`, `jar`, `jshell` and more. The JVM is the engine inside it that loads and runs bytecode. Most setup trouble is a mismatch between the JDK that compiled a program and the one running it.

Project structure matters because Java ties names to places. A package name such as `com.example.shop` corresponds to directories, and build tools expect a standard layout.

== inside
`javac` turns each class in a `.java` file into a `.class` file of bytecode. At run time the JVM loads classes when they are first needed, verifies the bytecode, and starts by interpreting it. Methods that run often are compiled to machine code by the just-in-time (JIT) compiler, which is why a Java program speeds up after it has been running for a while.

Classes are found on the classpath (or module path), a list of directories and JAR files. A JAR is a ZIP archive of classes and resources with a manifest.

| Item | Convention |
|---|---|
| sources | `src/main/java/com/example/App.java` |
| tests | `src/test/java/...` |
| resources | `src/main/resources` |
| class name | `UpperCamelCase`, same as the file for a public class |
| package name | lower case, reversed domain |

Each class file records a major version. Java 21 writes major version 65, and Java 17 writes 61. A JVM refuses class files newer than itself.

Since Java 11, `java Main.java` compiles a single source file in memory and runs it, which is how the examples here work.

> **Tip:** `javac --release 17` compiles for Java 17 and also checks that you use only APIs that exist there.

== diagram
type: flow
title: From source to running machine code
- Source: you write .java files arranged by package
- Compile: javac checks types and emits bytecode class files
- Package: class files and resources are archived into a JAR
- Load: the JVM finds classes on the classpath and verifies them
- Execute: the interpreter runs, and the JIT compiles hot methods

== examples
### Asking the runtime what it is
```java
public class Main {
    public static void main(String[] args) {
        System.out.println(Runtime.version().feature());
        System.out.println(System.getProperty("java.class.version"));
        System.out.println(Main.class.getSimpleName() + " " + args.length);
    }
}
```

```output
21
65.0
Main 0
```

### Classes are loaded and initialised when first used
A static block runs once, at the moment the class is first actively used.

```java
public class Main {
    public static void main(String[] args) {
        System.out.println("main started");
        Config.touch();
        Config.touch();
        System.out.println("main finished");
    }
}

class Config {
    static {
        System.out.println("Config initialised");
    }
    static void touch() {
        System.out.println("touch");
    }
}
```

```output
main started
Config initialised
touch
touch
main finished
```

### Core classes and yours come from different loaders
```java
public class Main {
    public static void main(String[] args) {
        System.out.println(String.class.getClassLoader());
        System.out.println(Main.class.getClassLoader() != null);
        System.out.println(String.class.getModule().getName());
        System.out.println(Main.class.getModule().isNamed());
    }
}
```

The bootstrap loader is shown as `null`. Code from the classpath sits in the unnamed module.

```output
null
true
java.base
false
```

== fail
**1. `java.lang.UnsupportedClassVersionError: ... has been compiled by a more recent version of the Java Runtime (class file version 65.0), this version of the Java Runtime only recognizes class file versions up to 61.0`**

Cause: Code compiled for Java 21 is running on Java 17.

Fix: Run it on 21 or newer, or compile with `--release 17`. Check `java -version` on the machine that fails.

**2. `Error: Could not find or load main class App`**

Cause: The classpath does not include the root of the package tree, or the fully qualified name was not used.

Fix: From the output root run `java -cp out com.example.App`.

**3. `error: class Shop is public, should be declared in a file named Shop.java`**

Cause: A public top-level class is in a file with another name.

Fix: Rename the file or the class so they match.

== practice
By hand, create `src/com/example/App.java`, compile with `javac -d out`, run it with `java -cp out`, then package it with `jar --create --file app.jar --main-class com.example.App -C out .`. It works when `java -jar app.jar` runs, and `javap -v` shows the major version you expect.

== real
Teams fix one JDK version per project through the build tool's toolchain setting, use a long term support release such as 17 or 21, and build in CI with the same version as production. Containers ship a runtime image, sometimes trimmed with `jlink`, and developers switch local versions with a version manager.

== quiz
? What does `javac` produce?
+ Bytecode in class files
- Machine code for the current processor
- A JAR by default
- Interpreted source text
= The JVM executes and later compiles the bytecode.

? Why can a Java service get faster after warming up?
+ The JIT compiles frequently run methods to machine code
- The source is recompiled by javac
- The classpath shrinks
- Garbage collection is switched off
= Hot code is optimised at run time.

? A JVM for Java 17 is given a class of major version 65. What happens?
+ It refuses to load the class
- It runs it and skips new features
- It recompiles it
- It runs it more slowly
= Class files are not forward compatible.

? When is a static initialiser run?
+ Once, on the class's first active use
- Each time an instance is created
- When the JAR is built
- Before the JVM starts
= Initialisation is lazy and happens once.

? Which directory conventionally holds application sources in Maven and Gradle?
+ `src/main/java`
- `source/app`
- `src/java/main`
- `build/classes`
= Tools assume this layout.

@@ 2 Types, control flow, and OOP basics
== why
Java is statically typed: every variable has a type known at compile time, and the compiler rejects mismatches before the program runs. That removes a class of mistakes and lets tools rename and navigate reliably.

Object orientation is how Java code is organised. A class bundles data with the operations on it, and other code talks to it through methods. The point is control: an account that only changes its balance through `deposit` and `withdraw` can guarantee the balance never goes negative.

Two surprises catch most newcomers: comparing objects with `==`, and arithmetic that silently overflows.

== inside
There are primitive types, which hold values directly (`int`, `long`, `double`, `boolean`, `char` and three more), and reference types, which hold a reference to an object. Java always passes arguments by value; for objects the value is the reference.

`==` compares primitive values, or whether two references point to the same object. `equals` compares contents, if the class defines it. A class that overrides `equals` must override `hashCode` consistently.

| Construct | Purpose |
|---|---|
| `class` | state plus behaviour |
| `record` | immutable data with `equals`, `hashCode` and `toString` supplied |
| `interface` | a contract many classes can implement |
| `enum` | a fixed set of instances |
| `sealed` | a type with a known list of subtypes |

Method calls on objects are dispatched at run time according to the actual class, which is polymorphism. Java 21 adds pattern matching in `switch`: over a sealed type the compiler checks that every subtype is handled, so no `default` is needed.

> **Watch out:** `int` wraps around on overflow without an error. Use `Math.addExact` when that must not happen, and `BigDecimal` for money.

== diagram
type: map
title: The kinds of types in Java
center: Java types
- Primitives: values such as int and boolean stored directly
- Classes: objects with fields and methods, accessed by reference
- Records: compact immutable data carriers
- Interfaces: behaviour contracts used for polymorphism
- Enums: a closed set of named instances

== examples
### Equality and overflow
```java
import java.math.BigDecimal;

public class Main {
    public static void main(String[] args) {
        String a = "java";
        String b = new String("java");
        System.out.println((a == b) + " " + a.equals(b));
        System.out.println(Integer.MAX_VALUE + 1);
        System.out.println(0.1 + 0.2);
        System.out.println(new BigDecimal("0.1").add(new BigDecimal("0.2")));
        System.out.println(7 / 2 + " " + 7 / 2.0 + " " + -7 % 3);
    }
}
```

```output
false true
-2147483648
0.30000000000000004
0.3
3 3.5 -1
```

### Encapsulation that protects a rule
```java
public class Main {
    public static void main(String[] args) {
        Account acc = new Account();
        acc.deposit(50);
        try {
            acc.withdraw(80);
        } catch (IllegalStateException e) {
            System.out.println(e.getMessage());
        }
        System.out.println(acc.balance());
    }
}

class Account {
    private long balance;

    void deposit(long amount) {
        if (amount <= 0) throw new IllegalArgumentException("amount must be positive");
        balance += amount;
    }

    void withdraw(long amount) {
        if (amount > balance) throw new IllegalStateException("insufficient funds");
        balance -= amount;
    }

    long balance() { return balance; }
}
```

```output
insufficient funds
50
```

### Sealed types and exhaustive switch
```java
public class Main {
    sealed interface Shape permits Circle, Rect {}
    record Circle(double r) implements Shape {}
    record Rect(double w, double h) implements Shape {}

    static double area(Shape s) {
        return switch (s) {
            case Circle c -> Math.PI * c.r() * c.r();
            case Rect r -> r.w() * r.h();
        };
    }

    public static void main(String[] args) {
        for (Shape s : new Shape[] {new Circle(1), new Rect(2, 3)}) {
            System.out.printf("%s %.2f%n", s, area(s));
        }
        System.out.println(new Rect(2, 3).equals(new Rect(2, 3)));
    }
}
```

```output
Circle[r=1.0] 3.14
Rect[w=2.0, h=3.0] 6.00
true
```

== fail
**1. `Exception in thread "main" java.lang.NullPointerException: Cannot invoke "String.length()" because "name" is null`**

Cause: A method was called on a reference that points to nothing. The message names the local variable only when the class was compiled with debug information; otherwise it shows a placeholder such as `<local1>`.

Fix: Initialise it, reject null at the boundary with `Objects.requireNonNull`, or return `Optional` where absence is normal.

**2. `error: incompatible types: possible lossy conversion from double to int`**

Cause: Assigning a wider type to a narrower one.

Fix: Decide how to round, then cast explicitly, for example `(int) Math.round(x)`.

**3. Two equal-looking `Integer` values compare unequal with `==`**

Cause: `==` compares references. Only a small range of boxed values is guaranteed to be shared.

Fix: Use `equals` or `Objects.equals`.

== practice
Model a library loan with a record for the book, a class for the loan that refuses a second return, and a sealed `Result` type with success and failure records. It passes when invalid operations are impossible or rejected, and adding a third result type fails to compile until the switch handles it.

== real
Modern code bases favour records and immutable objects, keep fields private, and depend on interfaces at module boundaries so implementations can be swapped in tests. Money uses `BigDecimal` or integer minor units, and static analysis tools flag `==` on objects and unchecked overflow.

== quiz
? What does `==` compare for two objects?
+ Whether both references point to the same object
- Their field values
- Their `toString` results
- Their classes
= Content comparison uses `equals`.

? What happens on `Integer.MAX_VALUE + 1`?
+ It wraps to the minimum value
- An exception is thrown
- It becomes a long
- It stays at the maximum
= Integer arithmetic wraps silently.

? Java passes an object to a method. What can the method do?
+ Mutate the object, but not reassign the caller's variable
- Reassign the caller's variable
- Only read a copy of the object
- Nothing, objects are immutable
= The reference is passed by value.

? Why can a switch over a sealed interface omit `default`?
+ The compiler knows all permitted subtypes
- Switch ignores unknown values
- Records cannot be null
- Java adds one that returns zero
= Exhaustiveness is checked at compile time.

? What does a record generate?
+ Accessors, constructor, `equals`, `hashCode` and `toString`
- Setters for every component
- A database table
- A builder class
= Its fields are final.

@@ 3 Collections, generics, and streams
== why
Programs mostly handle groups of things. The collections framework supplies the standard containers, so you choose behaviour (ordered, unique, keyed, queued) instead of writing data structures.

Generics let a container say what it holds. A `List<Order>` cannot receive a string by accident, and no cast is needed when reading.

Streams express processing as a pipeline (filter these, transform them, group the result) that states what you want and leaves the looping to the library.

== inside
`ArrayList` is a growable array: fast indexed access and appending, slow insertion at the front. `HashMap` finds entries through `hashCode` and `equals`, on average in constant time, with no useful iteration order. `LinkedHashMap` keeps insertion order and `TreeMap` keeps keys sorted, with logarithmic operations.

Generics are checked at compile time and then erased. At run time a `List<String>` and a `List<Integer>` have the same class. Wildcards express variance: read from `? extends T`, write into `? super T`.

A stream has a source, intermediate operations and one terminal operation. Intermediate operations are lazy: nothing happens until the terminal one asks, and elements then flow through the pipeline one at a time. A stream can be consumed once.

| Need | Choose |
|---|---|
| ordered, indexed | `ArrayList` |
| membership test | `HashSet` |
| key to value | `HashMap` |
| sorted keys | `TreeMap` |
| queue or stack | `ArrayDeque` |

> **Watch out:** `List.of` and `stream().toList()` return unmodifiable lists.

== diagram
type: flow
title: Elements moving through a stream pipeline
- Source: a collection supplies elements on demand
- Filter: each element is tested and may be dropped
- Map: survivors are transformed one at a time
- Limit: the pipeline can stop early once it has enough
- Terminal: toList, sum or groupingBy pulls and builds the result

== examples
### Grouping and summing
```java
import java.util.*;
import java.util.stream.*;

public class Main {
    record Order(String customer, int total) {}

    public static void main(String[] args) {
        List<Order> orders = List.of(new Order("bo", 30), new Order("ana", 50), new Order("bo", 45));
        Map<String, Integer> totals = orders.stream().collect(
            Collectors.groupingBy(Order::customer, TreeMap::new, Collectors.summingInt(Order::total)));
        System.out.println(totals);
        System.out.println(orders.stream().filter(o -> o.total() > 40).map(Order::customer).toList());
    }
}
```

```output
{ana=50, bo=75}
[ana, bo]
```

### Laziness and short-circuiting
```java
import java.util.stream.*;

public class Main {
    public static void main(String[] args) {
        var pipeline = Stream.of(1, 2, 3, 4, 5)
            .filter(n -> { System.out.println("filter " + n); return n % 2 == 1; })
            .map(n -> n * 10);
        System.out.println("built");
        System.out.println(pipeline.limit(2).toList());
    }
}
```

Elements 4 and 5 are never examined.

```output
built
filter 1
filter 2
filter 3
[10, 30]
```

### Erasure and unmodifiable results
```java
import java.util.*;

public class Main {
    static double sum(List<? extends Number> numbers) {
        double s = 0;
        for (Number n : numbers) s += n.doubleValue();
        return s;
    }

    public static void main(String[] args) {
        System.out.println(new ArrayList<String>().getClass() == new ArrayList<Integer>().getClass());
        System.out.println(sum(List.of(1, 2.5, 3L)));
        try {
            List.of(1, 2).add(3);
        } catch (UnsupportedOperationException e) {
            System.out.println("unmodifiable");
        }
    }
}
```

```output
true
6.5
unmodifiable
```

== fail
**1. `java.util.ConcurrentModificationException`**

Cause: A list was structurally changed while a for-each loop was iterating over it.

Fix: Use `removeIf`, an explicit `Iterator.remove`, or build a new list.

**2. `java.lang.IllegalStateException: stream has already been operated upon or closed`**

Cause: A stream was consumed twice.

Fix: Create a new stream from the source, or store the result of the first terminal operation.

**3. A value put in a `HashMap` cannot be found again**

Cause: The key class lacks consistent `equals` and `hashCode`, or the key was mutated after insertion.

Fix: Use immutable keys such as records.

== practice
From a list of sales records, produce total per region sorted by name and the three largest sales. Write it with loops and again with streams. It is right when both agree, the input is unchanged and an empty list works.

== real
Service code declares interface types (`List`, `Map`) and returns unmodifiable copies so callers cannot corrupt internal state. Large data is filtered in the database rather than loaded and streamed. Parallel streams are used sparingly, only after measurement, and never for blocking calls, since they share a common thread pool by default.

== quiz
? When do intermediate stream operations run?
+ When a terminal operation requests elements
- As soon as they are declared
- When the source is created
- On a separate thread immediately
= Streams are lazy.

? Which map keeps keys sorted?
+ `TreeMap`
- `HashMap`
- `LinkedHashMap`
- `IdentityHashMap`
= LinkedHashMap keeps insertion order instead.

? What is type erasure?
+ Generic type arguments are not kept on the object at run time
- Primitive types are removed
- Unused classes are deleted
- Types are inferred at run time
= Both lists share one class.

? What happens on `List.of(1).add(2)`?
+ `UnsupportedOperationException`
- The element is appended
- A new list is returned
- A compile error
= The list is unmodifiable.

? What must agree with `equals` for hash-based collections?
+ `hashCode`
- `compareTo` in all cases
- `toString`
- `clone`
= Equal objects must have equal hashes.

@@ 4 Exceptions, logging, and testing
== why
Things fail: files are missing, networks drop, input is wrong. Exceptions give failure a path out of a method that cannot be silently ignored, carrying the reason and the place it happened.

Logging records what a running program did, for the times when you were not watching. Tests run your code against expectations so that a change that breaks behaviour is found before users do. The three belong together: tests prove failures are handled, and logs explain the ones you did not predict.

== inside
When an exception is thrown, the JVM unwinds the call stack until a matching `catch` is found. The stack trace records the path. `finally` runs on every exit, and try-with-resources closes resources in reverse order of opening.

| Kind | Examples | Rule |
|---|---|---|
| checked | `IOException`, `SQLException` | must be caught or declared |
| unchecked | `IllegalArgumentException`, `NullPointerException` | usually a programming error |
| `Error` | `OutOfMemoryError` | do not try to recover |

Wrapping an exception should keep the original as the cause, so the trace shows `Caused by:`.

`java.util.logging` is built in; many applications use SLF4J with Logback. Each logger has a level, and messages below it are discarded. Handlers send records to the console or files.

A test arranges data, acts, and asserts the result. JUnit is the usual framework.

> **Rule:** Handle an exception where you can do something about it. Log it once, not at every layer on the way up.

== diagram
type: flow
title: An exception travelling up the stack
- Throw: a low level method detects the problem
- Unwind: frames are left, running finally blocks and closing resources
- Wrap: a layer may rethrow with a domain message and the cause
- Handle: a boundary catches it and decides the response
- Record: the boundary logs it once with the stack trace

== examples
### Order of closing and finally
```java
public class Main {
    record Res(String id) implements AutoCloseable {
        public void close() { System.out.println("close " + id); }
    }

    public static void main(String[] args) {
        try (Res a = new Res("a"); Res b = new Res("b")) {
            throw new IllegalStateException("boom");
        } catch (IllegalStateException e) {
            System.out.println("caught " + e.getMessage());
        } finally {
            System.out.println("finally");
        }
    }
}
```

Resources close before the `catch` block runs.

```output
close b
close a
caught boom
finally
```

### Keeping the cause, and logging
The custom handler prints only level and message, without timestamps.

```java
import java.util.logging.*;

public class Main {
    public static void main(String[] args) {
        Logger log = Logger.getLogger("shop");
        log.setUseParentHandlers(false);
        log.addHandler(new Handler() {
            public void publish(LogRecord r) {
                if (isLoggable(r)) System.out.println(r.getLevel() + " " + r.getMessage());
            }
            public void flush() {}
            public void close() {}
        });
        log.setLevel(Level.INFO);
        log.fine("not shown");
        try {
            try {
                Integer.parseInt("12x");
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException("bad quantity", e);
            }
        } catch (IllegalArgumentException e) {
            log.warning(e.getMessage() + " | cause: " + e.getCause().getMessage());
        }
    }
}
```

```output
WARNING bad quantity | cause: For input string: "12x"
```

### What a test framework does
This miniature shows the mechanism: run checks, report, keep going.

```java
public class Main {
    static int discount(int total) {
        if (total < 0) throw new IllegalArgumentException("negative total");
        return total >= 100 ? total / 10 : 0;
    }

    static void check(String label, Runnable test) {
        try {
            test.run();
            System.out.println("PASS " + label);
        } catch (AssertionError e) {
            System.out.println("FAIL " + label + ": " + e.getMessage());
        }
    }

    static void equal(Object expected, Object actual) {
        if (!expected.equals(actual)) throw new AssertionError("expected " + expected + " but was " + actual);
    }

    public static void main(String[] args) {
        check("ten percent at 100", () -> equal(10, discount(100)));
        check("nothing below 100", () -> equal(0, discount(99)));
        check("rounds up", () -> equal(11, discount(105)));
    }
}
```

The third expectation is deliberately wrong: integer division truncates.

```output
PASS ten percent at 100
PASS nothing below 100
FAIL rounds up: expected 11 but was 10
```

With JUnit 5 (needs the library) the same check is:

```java
@Test
void tenPercentAtHundred() {
    assertEquals(10, Shop.discount(100));
}
```

== fail
**1. `error: unreported exception IOException; must be caught or declared to be thrown`**

Cause: A checked exception is neither handled nor declared.

Fix: Catch it where you can act, or add `throws IOException` to the method.

**2. A failure happens but nothing appears anywhere**

Cause: An empty `catch` block swallowed it.

Fix: Handle it, rethrow it, or log it with the exception object.

**3. `SLF4J: No SLF4J providers were found.`**

Cause: The logging API is present without an implementation.

Fix: Add one provider such as `logback-classic` to the runtime dependencies.

== practice
Write a CSV line parser that throws a custom exception naming the line number and keeping the cause. Add tests for a good line, a short line and a bad number. Done when each failure test checks the message, and the program logs a bad line once and continues.

== real
Web services translate exceptions to responses in one place, include a request id in every log line, emit structured JSON logs and never log passwords or tokens. CI runs unit tests on every change and integration tests against real databases, often in containers.

== quiz
? In what order are try-with-resources resources closed?
+ Reverse of the order they were opened
- The order opened
- In parallel
- Only at garbage collection
= Later resources may depend on earlier ones.

? Which must be declared or caught?
+ `IOException`
- `NullPointerException`
- `IllegalArgumentException`
- `ArithmeticException`
= The others are unchecked.

? Why pass the original exception as the cause?
+ The trace keeps where and why it first failed
- It makes the exception checked
- It retries the operation
- It suppresses logging
= Look for `Caused by`.

? A logger is at INFO. What happens to a `fine` message?
+ It is discarded
- It is promoted to INFO
- It throws
- It is written after shutdown
= Fine is below Info.

? What is wrong with logging the same exception at every layer?
+ One failure appears many times and obscures the logs
- Exceptions can only be logged once by the JVM
- It loses the stack trace
- It changes control flow
= Log at the boundary that handles it.

@@ 5 Build tools: Maven and Gradle
== why
A real project has dozens of libraries, each with its own dependencies, plus tests, packaging and publishing. Doing this by hand with `javac` and a folder of JARs breaks as soon as two people have different copies.

A build tool makes the build a description in the repository. Anyone can run one command and get the same artifact. Maven describes the project in XML (`pom.xml`) and runs a fixed lifecycle. Gradle describes it in a Kotlin or Groovy script and runs a graph of tasks. Both download libraries from repositories such as Maven Central.

Neither tool is available in this course's runner, so their files appear without output, and the underlying algorithms are shown in plain Java.

== inside
A dependency is identified by coordinates: group, artifact and version. Each library declares its own dependencies, so the tool builds a graph and must pick one version when two paths ask for different ones.

| Question | Maven | Gradle |
|---|---|---|
| version conflict | the nearest to the root wins; first declared on a tie | the highest version wins by default |
| run tests | `mvn test` | `./gradlew test` |
| build artifact | `mvn package` | `./gradlew build` |
| show graph | `mvn dependency:tree` | `./gradlew dependencies` |
| pin the tool version | Maven Wrapper `mvnw` | Gradle Wrapper `gradlew` |

In Maven's default lifecycle the phases `validate`, `compile`, `test`, `package`, `verify`, `install` and `deploy` run in order, and asking for one runs those before it. Gradle instead works out which tasks your request depends on and skips those whose inputs and outputs have not changed.

Scopes or configurations say where a library is needed: test-only libraries should not ship.

> **Tip:** Commit the wrapper scripts. Developers and CI then use the same tool version without installing it.

== diagram
type: flow
title: What happens in a build
- Read: the build file declares plugins and dependencies
- Resolve: the dependency graph is downloaded and conflicts settled
- Compile: main sources, then test sources
- Test: the tests run and a failure stops the build
- Package: classes and resources become a JAR

== examples
### Nearest wins against highest wins
The same graph gives different answers under the two rules.

```java
import java.util.*;

public class Main {
    record Dep(String name, int version) {}
    static final Map<Dep, List<Dep>> GRAPH = Map.of(
        new Dep("app", 1), List.of(new Dep("web", 1), new Dep("json", 2)),
        new Dep("web", 1), List.of(new Dep("json", 3), new Dep("log", 1)));

    static Map<String, Integer> resolve(boolean nearestWins) {
        Map<String, Integer> chosen = new TreeMap<>();
        Deque<Dep> queue = new ArrayDeque<>(List.of(new Dep("app", 1)));
        while (!queue.isEmpty()) {
            Dep d = queue.poll();
            Integer have = chosen.get(d.name());
            if (have != null && (nearestWins || have >= d.version())) continue;
            chosen.put(d.name(), d.version());
            queue.addAll(GRAPH.getOrDefault(d, List.of()));
        }
        return chosen;
    }

    public static void main(String[] args) {
        System.out.println("nearest " + resolve(true));
        System.out.println("highest " + resolve(false));
    }
}
```

```output
nearest {app=1, json=2, log=1, web=1}
highest {app=1, json=3, log=1, web=1}
```

### Task ordering
A build tool runs each prerequisite once, before the task that needs it.

```java
import java.util.*;

public class Main {
    static final Map<String, List<String>> NEEDS = Map.of(
        "compile", List.of(),
        "test", List.of("compile"),
        "jar", List.of("compile"),
        "build", List.of("test", "jar"));

    static void run(String task, Set<String> done) {
        if (done.contains(task)) return;
        NEEDS.get(task).forEach(t -> run(t, done));
        done.add(task);
        System.out.println("> " + task);
    }

    public static void main(String[] args) {
        run("build", new HashSet<>());
    }
}
```

```output
> compile
> test
> jar
> build
```

A dependency in each tool (needs Maven or Gradle):

```xml
<dependency>
  <groupId>org.junit.jupiter</groupId>
  <artifactId>junit-jupiter</artifactId>
  <version>5.10.2</version>
  <scope>test</scope>
</dependency>
```

```kotlin
dependencies {
    testImplementation("org.junit.jupiter:junit-jupiter:5.10.2")
}
```

== fail
**1. `java.lang.NoSuchMethodError` at run time although compilation passed**

Cause: Conflict resolution put an older or newer version on the classpath than the one a library was compiled against.

Fix: Inspect the dependency tree, then align versions with Maven `dependencyManagement` or a Gradle platform or constraint.

**2. `Could not resolve dependencies for project`**

Cause: Wrong coordinates, a missing repository or blocked network or credentials.

Fix: Check the exact coordinates and repository settings; in Maven, `-U` forces a new check after a cached failure.

**3. `error: release version 21 not supported`**

Cause: The build runs on an older JDK than the target.

Fix: Point `JAVA_HOME` at a suitable JDK or configure a toolchain.

== practice
Create a small project with each tool's init command, add one library and one test-scoped library, and print the dependency tree. Done when a clean clone builds with the wrapper only and the test library is absent from the runtime classpath.

== real
Organisations route downloads through an internal repository manager, manage versions centrally with a bill of materials, scan dependencies for vulnerabilities and use build caches in CI. Versions are pinned and upgraded by automated pull requests, so changes are reviewed.

== quiz
? Under Maven's rule, root declares `x:2` directly and a library brings `x:3`. Which is used?
+ x:2
- x:3
- Both
- The build always fails
= The nearer declaration wins.

? What does `mvn package` also run?
+ The earlier phases, including compile and test
- Only packaging
- Deployment to the remote repository
- Nothing before it
= Phases are ordered.

? Why commit the wrapper?
+ Everyone uses the same build tool version
- It stores dependencies in Git
- It replaces the JDK
- It speeds up the compiler
= It downloads the declared version.

? What is the point of a test scope?
+ The library is available to tests and not shipped
- The library is tested by the tool
- It runs tests faster
- It skips tests
= It stays off the runtime classpath.

? A class compiles but a method is missing at run time. First check?
+ Which version of the library resolution selected
- The IDE colour settings
- The package name of your tests
- The JAR file name
= Version conflicts are the usual cause.

@@ 6 Spring Boot foundations
== why
A service is made of objects that need each other: a controller needs a service, the service needs a repository, the repository needs a database connection. If each object creates its own collaborators, swapping one for a test double or a different implementation means editing the code that uses it.

Dependency injection turns this around. A class states what it needs, usually as constructor parameters, and a container supplies it. Spring is that container. Spring Boot adds sensible automatic configuration, an embedded web server and externalised settings, so that a runnable service needs very little setup.

Spring Boot is not available in this course's runner. Its code appears without output, and the mechanism underneath, a small container built with reflection, runs in plain Java.

== inside
At startup `SpringApplication.run` creates the application context. It scans packages from the main class's package downward for classes marked `@Component`, `@Service`, `@Repository` or `@RestController`, records a definition for each, then creates them in dependency order. The resulting objects are beans, one instance each by default (singleton scope).

Auto-configuration classes are conditional: they apply only if something is on the classpath or a bean is missing. Adding the web starter brings an embedded Tomcat; defining your own bean usually makes the default step back.

| Annotation | Meaning |
|---|---|
| `@SpringBootApplication` | configuration, auto-configuration and component scan |
| `@Bean` | a method whose return value becomes a bean |
| `@Value` | inject one property |
| `@ConfigurationProperties` | bind a group of properties to a type |
| `@Profile` | include only when a profile is active |

Settings come from several sources. Command line arguments override environment variables, which override `application.properties` or `application.yml` inside the JAR.

> **Note:** Features such as `@Transactional` work through a proxy around the bean. A method calling another on `this` bypasses the proxy, so the annotation on the inner method has no effect.

== diagram
type: flow
title: Application context startup
- Environment: properties are gathered from files, variables and arguments
- Scan: component classes are found under the base package
- Define: bean definitions and conditional auto-configuration are registered
- Create: beans are constructed with their dependencies injected
- Serve: the embedded server starts and accepts requests

== examples
### A container in thirty lines
It reads a constructor's parameter types, builds those first and caches each instance.

```java
import java.lang.reflect.*;
import java.util.*;

public class Main {
    static class Repo {
        Repo() { System.out.println("create Repo"); }
    }
    static class Service {
        Service(Repo repo) { System.out.println("create Service"); }
    }
    static class Controller {
        Controller(Service service, Repo repo) { System.out.println("create Controller"); }
    }

    static final Map<Class<?>, Object> beans = new HashMap<>();

    static <T> T get(Class<T> type) throws Exception {
        Object found = beans.get(type);
        if (found == null) {
            Constructor<?> c = type.getDeclaredConstructors()[0];
            List<Object> args = new ArrayList<>();
            for (Class<?> p : c.getParameterTypes()) args.add(get(p));
            found = c.newInstance(args.toArray());
            beans.put(type, found);
        }
        return type.cast(found);
    }

    public static void main(String[] args) throws Exception {
        get(Controller.class);
        System.out.println(get(Repo.class) == get(Repo.class));
    }
}
```

`Repo` is needed twice but created once.

```output
create Repo
create Service
create Controller
true
```

### Why constructor injection is easy to test
No container is needed: pass a fake.

```java
public class Main {
    interface Prices { int of(String sku); }

    static class Checkout {
        private final Prices prices;
        Checkout(Prices prices) { this.prices = prices; }
        int total(String... skus) {
            int sum = 0;
            for (String s : skus) sum += prices.of(s);
            return sum;
        }
    }

    public static void main(String[] args) {
        Checkout test = new Checkout(sku -> 10);
        System.out.println(test.total("a", "b", "c"));
    }
}
```

```output
30
```

### Property precedence
```java
import java.util.*;

public class Main {
    public static void main(String[] args) {
        Map<String, String> file = Map.of("server.port", "8080", "app.name", "shop");
        Map<String, String> env = Map.of("server.port", "9000");
        Map<String, String> cli = Map.of("app.name", "shop-canary");

        Map<String, String> effective = new TreeMap<>();
        for (var source : List.of(file, env, cli)) effective.putAll(source);
        System.out.println(effective);
    }
}
```

Later, higher priority sources replace earlier values. Spring also maps the variable `SERVER_PORT` to `server.port`.

```output
{app.name=shop-canary, server.port=9000}
```

The same service in Spring Boot (needs the framework):

```java
@SpringBootApplication
public class ShopApplication {
    public static void main(String[] args) {
        SpringApplication.run(ShopApplication.class, args);
    }
}

@RestController
class PriceController {
    private final PriceService prices;
    PriceController(PriceService prices) { this.prices = prices; }

    @GetMapping("/prices/{sku}")
    int price(@PathVariable String sku) { return prices.of(sku); }
}
```

== fail
**1. `Parameter 0 of constructor in ... required a bean of type ... that could not be found.`**

Cause: The needed class is not annotated, or lives outside the scanned packages.

Fix: Annotate it or declare a `@Bean`, and keep the application class in the root package.

**2. `Web server failed to start. Port 8080 was already in use.`**

Cause: Another process, often an earlier run, holds the port.

Fix: Stop it, or set `server.port`.

**3. `The dependencies of some of the beans in the application context form a cycle`**

Cause: Two beans require each other through constructors.

Fix: Move the shared logic into a third class. Avoid re-enabling circular references.

== practice
Create a service with a controller, a service and an in-memory repository behind an interface. Provide a second implementation under a `dev` profile and a property that changes behaviour. Done when the service is unit tested without Spring and the profile switches implementations with no code change.

== real
Production applications use constructor injection, typed `@ConfigurationProperties` validated at startup, profiles only for real environment differences, and Actuator health endpoints for load balancers. Secrets come from the environment or a secret manager, not from the packaged files.

== quiz
? What does constructor injection make easy?
+ Creating the class in a test with fake collaborators
- Changing fields by reflection at run time
- Hiding which dependencies exist
- Creating a new instance per method call
= Dependencies are explicit parameters.

? How many instances of a `@Service` exist by default?
+ One per application context
- One per request
- One per injection point
- One per thread
= Singleton scope; avoid mutable request data in fields.

? A command line argument and `application.properties` set the same key. Which applies?
+ The command line argument
- The file
- The first one read alphabetically
- Startup fails
= External sources override packaged defaults.

? Why may `this.save()` ignore `@Transactional` on `save`?
+ The call does not pass through the proxy
- Transactions work only on static methods
- The annotation needs a port
- Spring removes it at compile time
= Proxies intercept external calls.

? A component is in a sibling package of the application class. What happens by default?
+ It is not found by component scanning
- It is found after a delay
- It becomes a prototype bean
- The build fails
= Scanning starts at the application's package and goes down.

@@ 7 REST APIs and validation
== why
Services talk to browsers, phones and other services mostly over HTTP with JSON. A REST-style API arranges this around resources: URLs name things, methods say what to do with them, and status codes say how it went. Following those conventions means clients, proxies and tools behave correctly without reading your code.

Validation guards the boundary. Everything arriving in a request may be missing, malformed or hostile. Checking it at the edge and answering with a precise error keeps bad data out of the database and saves the caller from guessing.

== inside
An HTTP request has a method, a path, headers and possibly a body. The server routes on method and path, reads and parses the body, validates it, calls business logic and writes a status, headers and body.

| Method | Meaning | Idempotent |
|---|---|---|
| GET | read | yes |
| POST | create or act | no |
| PUT | replace | yes |
| PATCH | change part | not necessarily |
| DELETE | remove | yes |

Idempotent means repeating the request has the same intended effect as sending it once, which decides what a client may safely retry.

Common statuses: 200 OK, 201 Created (with a `Location` header), 204 No Content, 400 malformed or invalid, 401 not authenticated, 403 not permitted, 404 missing, 409 conflict, 500 server fault.

In Spring, Jackson converts JSON to a Java object, `@Valid` triggers Jakarta Validation on its annotations, and a `@RestControllerAdvice` turns exceptions into error responses.

> **Rule:** Never return 200 with an error message inside. Clients, monitoring and caches trust the status code.

== diagram
type: flow
title: Handling one API request
- Route: method and path select the handler
- Parse: the body is converted from JSON to an object
- Validate: field rules are checked and failures become 400
- Act: business logic runs and may report a conflict
- Respond: status, headers and body are written

== examples
### A real HTTP exchange with the JDK
`HttpServer` and `HttpClient` are part of Java. Port 0 asks for any free port.

```java
import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.net.http.*;
import java.net.http.HttpResponse.BodyHandlers;

public class Main {
    public static void main(String[] args) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/items", ex -> {
            String body = new String(ex.getRequestBody().readAllBytes());
            int status = 405;
            String reply = "method not allowed";
            if (ex.getRequestMethod().equals("POST")) {
                status = body.isBlank() ? 400 : 201;
                reply = body.isBlank() ? "name is required" : "created " + body;
                if (status == 201) ex.getResponseHeaders().add("Location", "/items/1");
            }
            byte[] out = reply.getBytes();
            ex.sendResponseHeaders(status, out.length);
            ex.getResponseBody().write(out);
            ex.close();
        });
        server.start();
        URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/items");
        try (HttpClient client = HttpClient.newHttpClient()) {
            for (String body : new String[] {"pen", ""}) {
                var request = HttpRequest.newBuilder(uri).POST(HttpRequest.BodyPublishers.ofString(body)).build();
                var r = client.send(request, BodyHandlers.ofString());
                System.out.println(r.statusCode() + " " + r.body() + " " + r.headers().firstValue("Location").orElse("-"));
            }
            var get = client.send(HttpRequest.newBuilder(uri).build(), BodyHandlers.ofString());
            System.out.println(get.statusCode() + " " + get.body());
        } finally {
            server.stop(0);
        }
    }
}
```

```output
201 created pen /items/1
400 name is required -
405 method not allowed
```

### Collecting every validation error
Report all problems at once, in a stable order.

```java
import java.util.*;

public class Main {
    record NewUser(String email, int age) {}

    static Map<String, String> validate(NewUser u) {
        Map<String, String> errors = new LinkedHashMap<>();
        if (u.email() == null || !u.email().contains("@")) errors.put("email", "must be an email address");
        if (u.age() < 18) errors.put("age", "must be at least 18");
        return errors;
    }

    public static void main(String[] args) {
        System.out.println(validate(new NewUser("ana@example.com", 30)));
        System.out.println(validate(new NewUser("ana", 12)));
    }
}
```

```output
{}
{email=must be an email address, age=must be at least 18}
```

The declarative form in Spring Boot (needs the web and validation starters):

```java
record NewUser(@NotBlank @Email String email, @Min(18) int age) {}

@PostMapping("/users")
ResponseEntity<Void> create(@Valid @RequestBody NewUser user) {
    long id = service.create(user);
    return ResponseEntity.created(URI.create("/users/" + id)).build();
}
```

== fail
**1. Validation annotations are ignored**

Cause: `@Valid` is missing on the parameter, or no validation implementation is on the classpath.

Fix: Add `@Valid` and `spring-boot-starter-validation`.

**2. The client receives 415 with `Content-Type 'text/plain;charset=UTF-8' is not supported`**

Cause: JSON was sent without the JSON content type.

Fix: Send `Content-Type: application/json`.

**3. A retried request creates two orders**

Cause: POST is not idempotent and the first response was lost.

Fix: Accept an idempotency key from the client and store the result under it.

== practice
Design endpoints for a to-do list, with statuses for success, invalid input, missing item and conflicting update. Implement them and exercise each with `curl -i`. It passes when no error returns 200 and every 400 names the field.

== real
APIs are described with OpenAPI, return a consistent error format such as Problem Details (RFC 9457), paginate every list, set timeouts on outgoing calls and add fields without breaking old clients. Request and response types are kept separate from database entities.

== quiz
? Which method is not idempotent by definition?
+ POST
- GET
- PUT
- DELETE
= Repeating a POST may create again.

? Which status fits a successful creation?
+ 201
- 204
- 302
- 400
= Include a Location header.

? A logged-in user may not delete another's record. Which status?
+ 403
- 401
- 400
- 500
= 401 is for missing or invalid authentication.

? Why separate API types from entities?
+ So clients cannot set or see fields that were not intended
- Records cannot be saved in any database
- JSON forbids annotations on entities
- It removes the need for validation
= It prevents over-posting and leaking data.

? Where should input validation happen?
+ At the server boundary, even if the client also checks
- Only in the browser
- Only in the database
- After the data is saved
= Clients can be bypassed.

@@ 8 Persistence with JPA
== why
Applications keep their data in relational databases, which hold rows and relationships, while Java works with objects and references. Writing the translation by hand is repetitive. JPA (Jakarta Persistence) is the standard API for object-relational mapping, and Hibernate is its most common implementation.

JPA saves boilerplate and adds behaviour you must understand. It decides when SQL runs. Not knowing that leads to the classic problems: hundreds of queries for one page, updates nobody asked for, and lazy loading errors.

It is not available in this course's runner, so entity code appears without output and the mechanisms are modelled in plain Java.

== inside
An entity is a class mapped to a table, with an `@Id`. The `EntityManager` keeps a persistence context, usually for one transaction. Within it each row is represented by exactly one object (the identity map). Loaded entities are *managed*: at flush time Hibernate compares them with the snapshot taken at load and writes `UPDATE` statements for changes, with no save call.

| State | Meaning |
|---|---|
| transient | new, unknown to the context |
| managed | tracked; changes are written |
| detached | was managed, context closed |
| removed | scheduled for deletion |

Associations can load lazily or eagerly. By default in JPA, to-one associations are eager and to-many are lazy. A lazy association is a placeholder that queries on first access, and only while the context is open.

Loading 100 customers and then touching each one's orders runs 1 + 100 queries. A fetch join or an entity graph loads them together.

> **Tip:** Turn on SQL logging in development and count statements per request.

== diagram
type: flow
title: An entity through one transaction
- Find: a query loads the row and takes a snapshot
- Manage: the context returns the same object for the same id
- Modify: code changes fields with no SQL yet
- Flush: the object is compared with the snapshot and SQL is sent
- Commit: the database transaction ends and the context closes

== examples
### Identity map and dirty checking
```java
import java.util.*;

public class Main {
    static class User { long id; String name; User(long id, String name) { this.id = id; this.name = name; } }

    static final Map<Long, String> table = new HashMap<>(Map.of(1L, "Ana"));
    static final Map<Long, User> context = new HashMap<>();
    static final Map<Long, String> snapshot = new HashMap<>();

    static User find(long id) {
        return context.computeIfAbsent(id, key -> {
            System.out.println("SELECT " + key);
            snapshot.put(key, table.get(key));
            return new User(key, table.get(key));
        });
    }

    static void flush() {
        context.forEach((id, u) -> {
            if (!u.name.equals(snapshot.get(id))) {
                System.out.println("UPDATE " + id + " name=" + u.name);
                table.put(id, u.name);
                snapshot.put(id, u.name);
            }
        });
    }

    public static void main(String[] args) {
        User a = find(1);
        User b = find(1);
        System.out.println(a == b);
        flush();
        a.name = "Anna";
        flush();
    }
}
```

One `SELECT`, no statement for the unchanged flush, and an `UPDATE` without any save method.

```output
SELECT 1
true
UPDATE 1 name=Anna
```

### Counting the N+1 problem
```java
import java.util.*;

public class Main {
    static int queries = 0;

    static List<Integer> customers() { queries++; return List.of(1, 2, 3); }
    static List<String> ordersOf(int customer) { queries++; return List.of("o" + customer); }
    static Map<Integer, List<String>> customersWithOrders() {
        queries++;
        return new TreeMap<>(Map.of(1, List.of("o1"), 2, List.of("o2"), 3, List.of("o3")));
    }

    public static void main(String[] args) {
        for (int c : customers()) ordersOf(c);
        System.out.println("lazy loop: " + queries);
        queries = 0;
        customersWithOrders();
        System.out.println("fetch join: " + queries);
    }
}
```

```output
lazy loop: 4
fetch join: 1
```

The entity and query in JPA (needs a provider and database):

```java
@Entity
class Customer {
    @Id @GeneratedValue Long id;
    String name;
    @OneToMany(mappedBy = "customer") List<Order> orders = new ArrayList<>();
}

List<Customer> result = em.createQuery(
    "select distinct c from Customer c left join fetch c.orders", Customer.class)
    .getResultList();
```

== fail
**1. `LazyInitializationException: failed to lazily initialize a collection of role: ... could not initialize proxy - no Session`**

Cause: A lazy association was touched after the persistence context closed.

Fix: Fetch what the view needs inside the transaction, or map to a response object there.

**2. A data change is saved although nobody called save**

Cause: A managed entity was modified, and dirty checking wrote it.

Fix: Do not modify managed entities for display purposes; copy to a separate object.

**3. A list page is slow and the log repeats the same query**

Cause: N+1 loading.

Fix: Use `join fetch`, an entity graph or batch fetching, and add a test that counts queries.

== practice
Map customers and orders, list customers with order counts, and log the SQL. Reduce it to a fixed number of queries whatever the number of customers. Done when doubling the data leaves the statement count unchanged.

== real
Teams manage the schema with migration tools such as Flyway or Liquibase, never automatic schema generation in production. They add optimistic locking with `@Version`, paginate queries, and write reporting queries as projections or SQL instead of loading entity graphs.

== quiz
? How is a change to a managed entity saved?
+ Dirty checking writes it at flush
- Only by calling `update` explicitly
- When the object is garbage collected
- Immediately on each setter
= The context compares with the snapshot.

? Two finds for one id in the same context return what?
+ The same object instance
- Two equal copies
- A proxy and a copy that diverge
- An error on the second
= The identity map guarantees it.

? What is the N+1 problem?
+ One query for a list, then one more per row for related data
- An off-by-one in page numbers
- Too many columns in a table
- A duplicate primary key
= Fetch related data together.

? When does lazy loading fail?
+ When accessed after the context is closed
- When the collection is empty
- When the table has an index
- When inside a transaction
= There is nothing left to run the query.

? What does `@Version` provide?
+ Detection of concurrent modification
- Schema migration
- API versioning
- Caching of queries
= A stale update fails instead of overwriting.

@@ 9 Security and configuration
== why
A service holds other people's data and credentials to other systems. Two areas decide much of its exposure: how it verifies who is calling and what they may do, and how it receives settings and secrets.

The mistakes are ordinary ones: passwords stored as fast hashes or plain text, a database password committed to Git, an endpoint that checks login but not ownership, a query built by joining strings.

Configuration belongs here because the same build should run in every environment, with differences and secrets supplied from outside.

== inside
Authentication establishes identity; authorisation decides access. In Spring Security a chain of servlet filters runs before your controller: one extracts credentials, another verifies them and stores the result in the security context, a later one applies the access rules.

Passwords are stored with a slow, salted algorithm such as bcrypt, scrypt, Argon2 or PBKDF2. The salt makes equal passwords hash differently; the slowness makes guessing expensive.

| Threat | Defence |
|---|---|
| SQL injection | parameterised queries |
| stolen password database | salted slow hashes |
| reading another user's record | ownership check on every object access |
| leaked secret in Git | environment or secret manager, then rotate |
| forged browser requests | CSRF protection for cookie sessions |

Configuration is read from files, environment variables and arguments, with external values overriding packaged ones. Validate required settings at startup so a missing value stops the service immediately.

> **Rule:** A secret that has been committed must be treated as leaked. Deleting the file does not remove it from history; rotate it.

== diagram
type: layers
title: Checks a request passes through
- Transport: TLS protects data on the network
- Authentication: credentials are verified and an identity established
- Authorisation: rules decide whether this identity may call this operation
- Ownership: the service checks the specific record belongs to the caller
- Data access: parameterised queries keep input out of the SQL text

== examples
### Salted, slow password hashing
The JDK includes PBKDF2. Real code generates a random salt per user; fixed ones are used here so the run repeats.

```java
import java.security.MessageDigest;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;

public class Main {
    static byte[] hash(String password, String salt) throws Exception {
        var spec = new PBEKeySpec(password.toCharArray(), salt.getBytes(), 600_000, 256);
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
    }

    public static void main(String[] args) throws Exception {
        byte[] stored = hash("correct horse", "salt-for-ana");
        System.out.println(stored.length);
        System.out.println(MessageDigest.isEqual(stored, hash("correct horse", "salt-for-ana")));
        System.out.println(MessageDigest.isEqual(stored, hash("Correct horse", "salt-for-ana")));
        System.out.println(MessageDigest.isEqual(stored, hash("correct horse", "salt-for-bo")));
    }
}
```

```output
32
true
false
false
```

### Failing fast on missing configuration
```java
import java.util.*;

public class Main {
    static List<String> missing(Map<String, String> env, String... required) {
        return Arrays.stream(required).filter(k -> env.getOrDefault(k, "").isBlank()).toList();
    }

    public static void main(String[] args) {
        Map<String, String> env = Map.of("DB_URL", "jdbc:postgresql://db/shop", "DB_PASSWORD", " ");
        System.out.println("missing " + missing(env, "DB_URL", "DB_PASSWORD", "API_KEY"));
    }
}
```

```output
missing [DB_PASSWORD, API_KEY]
```

### Ownership, not just login
```java
import java.util.*;

public class Main {
    record Invoice(int id, String owner) {}
    static final Map<Integer, Invoice> DB = Map.of(1, new Invoice(1, "ana"), 2, new Invoice(2, "bo"));

    static int status(String user, int id) {
        if (user == null) return 401;
        Invoice inv = DB.get(id);
        if (inv == null || !inv.owner().equals(user)) return 404;
        return 200;
    }

    public static void main(String[] args) {
        System.out.println(status(null, 1));
        System.out.println(status("ana", 1));
        System.out.println(status("ana", 2));
    }
}
```

Returning 404 for someone else's record avoids confirming that it exists.

```output
401
200
404
```

A rule set in Spring Security 6 (needs the framework):

```java
@Bean
SecurityFilterChain web(HttpSecurity http) throws Exception {
    return http.authorizeHttpRequests(a -> a
            .requestMatchers("/health").permitAll()
            .anyRequest().authenticated())
        .httpBasic(Customizer.withDefaults())
        .build();
}
```

== fail
**1. `There is no PasswordEncoder mapped for the id "null"`**

Cause: Spring's delegating encoder found a stored password without an algorithm prefix.

Fix: Store encoded values such as `{bcrypt}...`, produced by the encoder. Do not switch to plain text.

**2. POST requests return 403 although the user is logged in**

Cause: CSRF protection is on and the request carries no token.

Fix: Send the token for cookie-based sessions. Disable protection only for stateless APIs that do not authenticate with cookies.

**3. `Could not resolve placeholder 'db.password' in value "${db.password}"`**

Cause: The property is not supplied in this environment.

Fix: Set the variable or secret and validate settings at startup.

== practice
Add login and an ownership rule to a small API, with tests for no credentials, wrong password, another user's record and the success case. Search the repository history for secrets. It passes when all four tests behave and no secret is in the code.

== real
Organisations usually delegate login to an identity provider and validate its tokens in each service. Secrets come from a secret manager with rotation, dependencies are scanned, and security-relevant events are logged without credentials.

== quiz
? Why add a salt to password hashes?
+ Equal passwords then produce different hashes and precomputed tables fail
- It encrypts the password reversibly
- It makes hashing faster
- It replaces the need for TLS
= The salt is stored with the hash and need not be secret.

? What stops SQL injection?
+ Parameterised queries
- Hiding table names
- Using POST instead of GET
- Longer column types
= Input is sent as data, not SQL text.

? A secret was pushed and then deleted in a later commit. What now?
+ Rotate it
- Nothing, it is gone
- Rename the file
- Make the variable private
= History still holds it.

? Authentication succeeded. What remains?
+ Deciding whether this user may do this to this object
- Nothing
- Hashing the response
- Restarting the session
= Missing object checks are a common flaw.

? Why fail at startup on missing settings?
+ The problem appears at deployment instead of during a user request
- It reduces memory use
- Java requires all variables
- It hides the error from logs
= Fail early and clearly.

@@ 10 Production deployment and troubleshooting
== why
A Java service that works on a laptop meets new problems in production: a memory limit set by a container, a pool that runs out of connections, a deadlock that appears under load, a restart that cuts requests off mid-way.

You will not attach a debugger to it. You need the service to report on itself (health, metrics, logs) and you need to know which questions the JVM can answer while it runs: what are the threads doing, what fills the heap, why did it stop.

== inside
Objects live on the heap. The garbage collector frees those no longer reachable from roots such as thread stacks and static fields. A leak in Java is memory that is still referenced but never used again. The process also uses memory outside the heap (metaspace, thread stacks, buffers), so a container limit must be larger than the maximum heap.

| Symptom | First look |
|---|---|
| high CPU | several thread dumps, find the repeating stacks |
| hangs, low CPU | thread dump: blocked or waiting threads, pool exhaustion |
| growing memory | heap dump and dominator analysis, GC log |
| killed without a stack trace | container exit status and kernel OOM messages |
| slow requests | latency metrics, downstream calls, timeouts |

`jcmd <pid> Thread.print` writes a thread dump and `jcmd <pid> GC.heap_dump file.hprof` a heap dump. `-XX:+HeapDumpOnOutOfMemoryError` captures the heap at the moment of failure, and `-XX:MaxRAMPercentage` sizes the heap relative to the container limit.

On SIGTERM the JVM runs shutdown hooks. A graceful shutdown stops taking new work, finishes what is in flight within a deadline and then exits.

> **Watch out:** Heap dumps contain real data, including secrets. Store and delete them accordingly.

== diagram
type: flow
title: A graceful rolling restart
- Signal: the platform sends SIGTERM to the old instance
- Drain: it is removed from the load balancer and accepts no new work
- Finish: in-flight requests complete within a time limit
- Close: pools and connections are released and logs flushed
- Exit: the process ends before the platform forces a kill

== examples
### Finishing work before stopping
A latch holds the queued tasks back, so shutdown happens while work is still pending and the output order is fixed.

```java
import java.util.concurrent.*;

public class Main {
    public static void main(String[] args) throws InterruptedException {
        ExecutorService pool = Executors.newSingleThreadExecutor();
        CountDownLatch gate = new CountDownLatch(1);
        for (int i = 1; i <= 3; i++) {
            int id = i;
            pool.submit(() -> {
                gate.await();
                System.out.println("handled " + id);
                return null;
            });
        }
        pool.shutdown();
        try {
            pool.submit(() -> {});
        } catch (RejectedExecutionException e) {
            System.out.println("new work rejected");
        }
        gate.countDown();
        System.out.println("drained " + pool.awaitTermination(5, TimeUnit.SECONDS));
    }
}
```

```output
new work rejected
handled 1
handled 2
handled 3
drained true
```

### Finding a deadlock from inside the JVM
Two threads take two locks in opposite order. The management API reports them, as a thread dump would.

```java
import java.lang.management.ManagementFactory;
import java.util.concurrent.CountDownLatch;

public class Main {
    static void start(Object first, Object second, CountDownLatch both) {
        Thread t = new Thread(() -> {
            synchronized (first) {
                both.countDown();
                try { both.await(); } catch (InterruptedException e) { return; }
                synchronized (second) {}
            }
        });
        t.setDaemon(true);
        t.start();
    }

    public static void main(String[] args) throws Exception {
        Object a = new Object(), b = new Object();
        CountDownLatch both = new CountDownLatch(2);
        start(a, b, both);
        start(b, a, both);
        var threads = ManagementFactory.getThreadMXBean();
        long[] stuck;
        while ((stuck = threads.findDeadlockedThreads()) == null) Thread.sleep(10);
        System.out.println("deadlocked threads: " + stuck.length);
    }
}
```

```output
deadlocked threads: 2
```

### Bounding a cache so it cannot leak
```java
import java.util.*;

public class Main {
    public static void main(String[] args) {
        Map<String, Integer> cache = new LinkedHashMap<>(16, 0.75f, true) {
            protected boolean removeEldestEntry(Map.Entry<String, Integer> e) {
                return size() > 2;
            }
        };
        cache.put("a", 1);
        cache.put("b", 2);
        cache.get("a");
        cache.put("c", 3);
        System.out.println(cache.keySet());
    }
}
```

`b` was least recently used, so it was evicted.

```output
[a, c]
```

== fail
**1. `java.lang.OutOfMemoryError: Java heap space`**

Cause: A leak, an unbounded collection, or a request that loads too much at once.

Fix: Take a heap dump, find what holds the memory, bound or stream it. Raising `-Xmx` only delays a leak.

**2. The container restarts with exit code 137 and no Java exception**

Cause: The process was killed, commonly for exceeding the container memory limit.

Fix: Leave headroom above the heap for native memory and check the platform's OOMKilled status.

**3. `java.net.BindException: Address already in use`**

Cause: Another process or a still running old instance owns the port.

Fix: Find it (`ss -ltnp` on Linux, `lsof -i :8080` on macOS) and stop it or change the port.

== practice
Run a small service, create a deadlock endpoint and a leaking endpoint, then diagnose both using only `jcmd` and a heap analyser. Add a health check and graceful shutdown. Done when you can name the lock owners and the leaking collection, and a restart under load drops no requests.

== real
Services run in containers with health and readiness probes, export metrics (commonly through Micrometer), ship structured logs and keep GC logging on. Timeouts and pool limits are set on every dependency. Releases are rolled out gradually with a tested rollback, and incidents end in a written review.

== quiz
? What is a memory leak in Java?
+ Objects still referenced although no longer needed
- Memory the programmer forgot to free with delete
- Any garbage collection pause
- A full disk
= The collector cannot free reachable objects.

? CPU is idle but requests hang. What do you collect first?
+ A thread dump
- A new build
- The source formatting report
- The JAR's manifest
= It shows what each thread waits for.

? Why set the container limit above `-Xmx`?
+ The JVM uses memory outside the heap
- The heap doubles on every request
- Containers reserve half for Java
- Otherwise the JIT is disabled
= Metaspace, stacks and buffers count too.

? What does `shutdown()` on an executor do?
+ Stops accepting tasks and lets queued ones finish
- Kills running threads at once
- Discards the queue
- Restarts the pool
= `shutdownNow` attempts to interrupt and returns pending tasks.

? How is a deadlock usually prevented?
+ Acquiring locks in a consistent order
- Adding more threads
- Using a larger heap
- Catching `Exception`
= Without a cycle there is no deadlock.
