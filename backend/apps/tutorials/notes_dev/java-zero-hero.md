@@ 1 JDK, JVM, and project structure
== why
Java source is compiled to bytecode, and the Java Virtual Machine runs that bytecode on any supported platform. The JDK holds the compiler and tools as well as the runtime. Knowing which Java version builds your code and which one runs it prevents a whole class of start-up failures. A project also has to agree on where sources live and where compiled output goes.

```mermaid
flowchart LR
  s["App.java"] -- "javac" --> c["App.class"] -- "java" --> j["JVM"]
```
== concepts
- **javac and java** — The compiler produces `.class` files; the launcher starts a JVM to run them.
- **Package layout** — A class in package `com.example` lives in a matching `com/example` directory.
- **Classpath** — Where the JVM looks for classes and JAR files.
- **--release** — Compiles for a chosen Java version, checking both language level and library APIs.
== example
Compile a packaged class into an output directory and run it.

```java
// src/com/example/App.java
package com.example;

public class App {
    public static void main(String[] args) {
        System.out.println("ready");
    }
}
```

```bash
$ javac --release 17 -d out src/com/example/App.java
$ java -cp out com.example.App
ready
```

The launcher was given the classpath root and the fully qualified class name, not a file path.
== fail
**1. `UnsupportedClassVersionError: ... class file version 65.0 ... up to 61.0`.**

The class was built for Java 21 and run on Java 17. Run on the newer runtime or compile with `--release 17`.

**2. `Error: Could not find or load main class App`.**

The package name was omitted or the classpath points inside the package directory. Run `java -cp out com.example.App` from the project root.

**3. `javac: command not found` although `java` works.**

Only a runtime is installed, or `PATH` does not include the JDK. Install a JDK and set `JAVA_HOME` to it.
== real
Teams pin the JDK version in the build and the container image. The first check on a start-up failure is `java -version` on the machine that actually runs it.
== quiz
? What does javac produce?
+ Bytecode class files
- Native machine code only
- A container image
= The JVM executes the bytecode.
? Which class file version corresponds to Java 17?
+ 61
- 17
- 52
= 52 is Java 8 and 65 is Java 21.
? How do you name the class to run?
+ By its fully qualified name
- By the source file path
- By the JAR checksum
= The package is part of the name.

@@ 2 Types, control flow, and OOP basics
== why
Java is statically typed: every variable has a type the compiler checks. Primitives hold values, while objects are reached through references. Classes combine state with behaviour, and interfaces let code depend on what something does, not on how it is built. These rules explain many surprising comparisons and null errors.
== concepts
- **Primitive and reference types** — `int` holds a number; `Integer` is an object and may be `null`.
- **equals versus ==** — `==` compares references for objects; `equals` compares content when the class defines it.
- **record** — A compact class for immutable data with generated constructor, accessors, `equals` and `hashCode`.
- **Switch expression** — `case X ->` yields a value and does not fall through.
== example
A record and an enum model an order, and a switch picks the shipping fee.

```java
public class Fees {
    enum Speed { STANDARD, EXPRESS }
    record Order(String id, Speed speed) {}

    static int fee(Order o) {
        return switch (o.speed()) {
            case STANDARD -> 5;
            case EXPRESS -> 15;
        };
    }

    public static void main(String[] args) {
        var a = new Order("A1", Speed.EXPRESS);
        var b = new Order("A1", Speed.EXPRESS);
        System.out.println(fee(a));
        System.out.println((a == b) + " " + a.equals(b));
    }
}
```

It prints `15` and then `false true`: two separate objects with equal content. Leaving an enum constant out of the switch expression would be a compile error.
== fail
**1. Two equal strings compare as `false`.**

The code used `==`, which tests identity. Use `equals`, or `Objects.equals` when either side may be null.

**2. `NullPointerException: Cannot invoke "String.length()" because "name" is null`.**

A reference was never assigned or a lookup returned nothing. Validate at the boundary with `Objects.requireNonNull` and give fields a defined value.

**3. A large total turns negative.**

`int` arithmetic overflowed silently. Use `long`, `Math.addExact` to fail loudly, or `BigDecimal` for money.
== real
Domain objects are often records and enums so that invalid states are hard to express. Code review watches for `==` on objects and for `double` used as currency.
== quiz
? What does == compare for two objects?
+ Whether they are the same instance
- Their field values
- Their class names only
= Content comparison is the job of equals.
? Which can be null?
+ Integer
- int
- boolean
= Primitives always hold a value.
? What does a record generate?
+ Accessors, equals, hashCode and toString
- A database table
- A thread
= It removes boilerplate for data classes.

@@ 3 Collections, generics, and streams
== why
Collections hold groups of objects, generics make the compiler check what goes in them, and streams express filtering and grouping as a pipeline. Choosing the right collection affects speed and correctness. A `HashMap` with a badly written key can lose entries in ways that look impossible. You will meet these types in almost every method signature, so their guarantees are worth learning precisely.
== concepts
- **List, Set, Map** — Ordered elements, unique elements, and key to value lookup.
- **Generics** — `List<String>` rejects other types at compile time.
- **hashCode and equals** — Objects that are equal must return the same hash code.
- **Lazy stream** — Intermediate operations run only when a terminal operation such as `toList` is called.
== example
Orders are grouped by customer and totalled.

```java
import java.util.*;
import java.util.stream.*;

public class Totals {
    record Order(String customer, int amount) {}

    public static void main(String[] args) {
        var orders = List.of(new Order("ana", 30), new Order("bo", 5), new Order("ana", 20));
        Map<String, Integer> totals = orders.stream()
            .collect(Collectors.groupingBy(Order::customer, TreeMap::new,
                     Collectors.summingInt(Order::amount)));
        System.out.println(totals);
    }
}
```

It prints `{ana=50, bo=5}`. The `TreeMap` keeps the keys sorted, which makes the output predictable.
== fail
**1. `ConcurrentModificationException` while looping over a list.**

An element was removed during the for-each loop. Use `removeIf` or the iterator's `remove`.

**2. `IllegalStateException: Duplicate key` from `Collectors.toMap`.**

Two elements produced the same key. Supply a merge function such as `Integer::sum`, or group instead.

**3. A `HashSet` cannot find an object that is in it.**

A field used by `hashCode` changed after insertion, or `hashCode` was not overridden with `equals`. Use immutable keys such as records.
== real
Developers use streams for readable transformations and plain loops when there are side effects. A profiler decides whether a different collection is worth it.
== quiz
? When does a stream pipeline execute?
+ When a terminal operation is called
- When stream() is called
- At compile time
= Intermediate steps are lazy.
? Which collection enforces uniqueness?
+ Set
- List
- An array
= Duplicates are not added to a set.
? What must equal objects share?
+ The same hashCode
- The same memory address
- The same variable name
= Hash-based collections depend on this contract.

@@ 4 Exceptions, logging, and testing
== why
Exceptions report that an operation could not finish, logs record what happened, and tests show the behaviour still works. Handled badly, exceptions are swallowed and the logs say nothing useful. Keeping the original cause and testing failure paths makes production problems far shorter to diagnose. The three work together: an exception stops the bad path, the log explains it later and a test prevents its return.
== concepts
- **Checked and unchecked** — Checked exceptions must be caught or declared; `RuntimeException` subclasses need not be.
- **try-with-resources** — Closes resources automatically, even when the block throws.
- **Logging facade** — SLF4J separates logging calls from the implementation, with `{}` placeholders.
- **JUnit** — `@Test` methods with assertions such as `assertEquals` and `assertThrows`.
== example
A test pins the rule that negative quantities are rejected.

```java
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PriceTest {
    static int total(int unit, int qty) {
        if (qty < 0) throw new IllegalArgumentException("qty must be >= 0: " + qty);
        return unit * qty;
    }

    @Test void multiplies() {
        assertEquals(90, total(30, 3));
    }

    @Test void rejectsNegative() {
        var e = assertThrows(IllegalArgumentException.class, () -> total(30, -1));
        assertEquals("qty must be >= 0: -1", e.getMessage());
    }
}
```

Both pass. If `total` added instead of multiplying, the first would report `expected: <90> but was: <33>`.
== fail
**1. An operation fails and nothing appears in the logs.**

An empty `catch` block swallowed the exception. Handle it meaningfully or rethrow, and never catch only to ignore.

**2. The stack trace ends at your wrapper and the real reason is missing.**

A new exception was thrown without the original. Pass it as the cause: `new OrderException("save failed", e)`.

**3. The log shows the message but no stack trace.**

The code logged `e.getMessage()`. Pass the exception as the last argument: `log.error("save failed for {}", id, e)`.
== real
Services log each failure once, at the layer that can act on it, with identifiers and no secrets. Every fixed bug gets a test.
== quiz
? What does try-with-resources guarantee?
+ Declared resources are closed
- No exception is thrown
- The block is retried
= Closing happens on both success and failure.
? How do you keep the original failure?
+ Pass it as the cause of the new exception
- Print only its message
- Return null
= The trace then shows Caused by.
? What does assertThrows verify?
+ That the code raises the expected exception
- That nothing is thrown
- That a log line exists
= It returns the exception for further checks.

@@ 5 Build tools: Maven and Gradle
== why
A build tool downloads dependencies, compiles, tests and packages the project the same way everywhere. Maven describes the project in `pom.xml` and follows a fixed lifecycle; Gradle uses build scripts and a task graph. Most build failures are dependency or version problems that the tool can explain if asked. Both tools also record which versions were chosen, which is where you look when two libraries disagree.
== concepts
- **Coordinates** — `groupId:artifactId:version` identifies a library.
- **Maven lifecycle** — Running `package` also runs the earlier phases, including `compile` and `test`.
- **Scope** — A test-scoped dependency is not shipped with the application.
- **Wrapper** — `mvnw` or `gradlew` runs the tool version the project pins.
== example
Build a project and ask where a library came from.

```bash
$ ./mvnw -q clean package
$ ls target/*.jar
target/shop-1.0.0.jar
$ ./mvnw dependency:tree -Dincludes=org.slf4j:slf4j-api
[INFO] com.example:shop:jar:1.0.0
[INFO] \- ch.qos.logback:logback-classic:jar:1.5.18:compile
[INFO]    \- org.slf4j:slf4j-api:jar:2.0.17:compile
```

The tree shows that `slf4j-api` was not declared directly; `logback-classic` brought it in. The Gradle equivalent is `./gradlew dependencies`.
== fail
**1. `NoSuchMethodError` at runtime although the build succeeded.**

Two libraries need different versions of a third and the older one was selected. Inspect the tree and set the version in `dependencyManagement` or a Gradle platform.

**2. `package org.junit.jupiter.api does not exist`.**

The test library is missing, or a test-scoped dependency is used from main code. Declare it and keep test imports under `src/test/java`.

**3. It builds on one laptop and fails in CI.**

The machines use different tool or JDK versions, or depend on a JAR that exists only in a local repository. Use the wrapper, set the Java release and publish internal artifacts to a shared repository.
== real
Pipelines run the wrapper from a clean checkout and cache downloads. Dependency updates arrive as small reviewed changes with a security scan.
== quiz
? What does mvn package do first?
+ Runs the earlier lifecycle phases
- Deploys to production
- Deletes the source
= Phases run in order.
? What is a transitive dependency?
+ One pulled in by another dependency
- One used only once
- A deleted library
= The tree command reveals its path.
? Why commit the wrapper?
+ Everyone builds with the same tool version
- It stores passwords
- It replaces the JDK
= The wrapper downloads the pinned version.

@@ 6 Spring Boot foundations
== why
Spring creates your application's objects and wires them together; Spring Boot configures it from the libraries on the classpath and embeds the web server. You get a runnable JAR with little setup. When something fails to start, understanding beans and component scanning tells you where to look. Most start-up errors name a missing bean, a busy port or a bad property, and each points to a different fix.

```mermaid
flowchart LR
  m["main class"] --> scan["component scan"] --> ctx["beans in context"] --> web["embedded server"]
```
== concepts
- **Bean** — An object created and managed by the Spring container.
- **Constructor injection** — Dependencies arrive as constructor arguments and can be `final`.
- **Auto-configuration** — Boot configures components when the matching classes and properties are present.
- **Component scan** — `@SpringBootApplication` scans its own package and the packages below it.
== example
A service is injected into a runner that executes at start-up.

```java
package com.example.shop;

import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.stereotype.Service;

@SpringBootApplication
public class ShopApplication {
    public static void main(String[] args) {
        SpringApplication.run(ShopApplication.class, args);
    }

    @Bean
    CommandLineRunner hello(Greeter greeter) {
        return args -> System.out.println(greeter.greet("ops"));
    }
}

@Service
class Greeter {
    String greet(String who) { return "hello " + who; }
}
```

Start-up logs end with a `Started ShopApplication` line, followed by `hello ops` from the runner.
== fail
**1. `required a bean of type '...' that could not be found`.**

The class has no stereotype annotation or sits outside the scanned package. Move it under the application class's package or register it explicitly.

**2. `Web server failed to start. Port 8080 was already in use.`**

Another process holds the port. Stop it or set `server.port`.

**3. `The dependencies of some of the beans in the application context form a cycle`.**

Two beans need each other through their constructors. Move the shared logic into a third class.
== real
Teams start services from a common template with the same starters and health checks. Running with `--debug` prints the condition report showing why auto-configuration did or did not apply.
== quiz
? What is a Spring bean?
+ An object managed by the container
- A compiled JAR
- A database row
= Spring creates and wires it.
? Which packages does @SpringBootApplication scan by default?
+ Its own package and subpackages
- Every class on the classpath
- Only java.lang
= Classes elsewhere are not discovered.
? Why prefer constructor injection?
+ Dependencies are explicit and easy to test
- It removes the need for classes
- It makes beans global variables
= A test can simply pass fakes to the constructor.

@@ 7 REST APIs and validation
== why
A REST controller maps HTTP requests to Java methods and converts objects to and from JSON. Validation annotations reject bad input at the edge, and a consistent error body helps clients handle it. Without them, malformed data travels inward and fails somewhere far harder to debug. The controller is also the public face of a service, so its status codes and field names are promises to callers.
== concepts
- **@RestController** — Return values are written to the response body.
- **@RequestBody and @Valid** — Deserialise the JSON and then check its constraints.
- **Constraint annotations** — `@NotBlank`, `@Positive` and others from Jakarta Validation.
- **ProblemDetail** — Spring's representation of the standard problem details error format.
== example
An endpoint refuses a product with a blank name or non-positive price.

```java
record NewProduct(@NotBlank String name, @Positive int price) {}

@RestController
@RequestMapping("/products")
class ProductController {
    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    NewProduct create(@Valid @RequestBody NewProduct body) {
        return body;
    }
}
```

Imports are omitted.

```bash
$ curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/products \
    -H 'Content-Type: application/json' -d '{"name":"","price":0}'
400
$ curl -s localhost:8080/products -H 'Content-Type: application/json' -d '{"name":"Pen","price":2}'
{"name":"Pen","price":2}
```

The first request never reached the method body.
== fail
**1. Invalid input is accepted despite the annotations.**

`@Valid` is missing or no validation provider is on the classpath. Add the validation starter and annotate the parameter.

**2. `415 Unsupported Media Type`.**

The client did not send `Content-Type: application/json`. Set the header.

**3. An API response loops or exposes internal columns.**

The controller returns a JPA entity with two-way relations. Map entities to response records that hold only public fields.
== real
Teams handle exceptions in a `@RestControllerAdvice` so every service returns the same error shape. Controllers stay thin and call services.
== quiz
? What triggers validation of a request body?
+ @Valid on the parameter
- Returning a record
- The URL name
= Annotations on fields are checked only when asked.
? Which status fits a failed validation?
+ 400
- 201
- 500
= The client sent bad data.
? Why not return entities directly?
+ Internal fields and relations can leak or recurse
- Entities cannot be Java objects
- JSON forbids numbers
= A response type fixes the contract.

@@ 8 Persistence with JPA
== why
JPA maps Java objects to relational tables, with Hibernate as the usual implementation and Spring Data providing repositories. It removes repetitive SQL, but the SQL still runs. Transaction boundaries and fetch strategy decide whether a page costs two queries or two hundred. You therefore need to know what the mapping does, not only which method to call, before the table grows large.
== concepts
- **Entity** — A class annotated `@Entity` with an `@Id`, mapped to a table.
- **Repository** — An interface extending `JpaRepository` gets standard operations and derived queries.
- **@Transactional** — Changes to managed entities are flushed when the transaction commits.
- **Fetch type** — Collections load lazily by default; `@ManyToOne` is eager unless set otherwise.
== example
Orders and their items are loaded in one query.

```java
public interface OrderRepository extends JpaRepository<Order, Long> {

    @Query("select distinct o from Order o join fetch o.items where o.status = :status")
    List<Order> findWithItems(@Param("status") String status);
}
```

```properties
spring.jpa.show-sql=true
spring.jpa.hibernate.ddl-auto=validate
```

With SQL logging on, calling `findWithItems` and reading each order's items shows a single joined `select`. With a plain `findByStatus` you would see one more `select` per order. `validate` checks the mapping against the schema without changing it.
== fail
**1. `LazyInitializationException ... no Session`.**

A lazy collection was read after the transaction ended. Fetch it in the query or map to a response object inside the service transaction.

**2. A list endpoint issues hundreds of selects.**

Each row triggers its own load of a relation. Use `join fetch` or `@EntityGraph`, and take care when combining collection fetches with paging.

**3. `@Transactional` seems to be ignored.**

The method was called from within the same class, which bypasses the Spring proxy. Put it on a separate bean and call it through that.
== real
Schema changes are managed by Flyway or Liquibase, not generated in production. Developers read the logged SQL before merging new queries.
== quiz
? What causes the N+1 problem?
+ Loading a relation separately for each result row
- Using a primary key
- Committing once
= A fetch join collapses those queries.
? When are changes to a managed entity written?
+ When the transaction flushes and commits
- Only when save is called twice
- At compile time
= Dirty checking finds the changes.
? Which ddl-auto value only verifies the schema?
+ validate
- create
- create-drop
= The other two recreate tables.

@@ 9 Security and configuration
== why
Spring Security filters every request before it reaches a controller, and externalised configuration lets one build run in every environment. Mistakes here are quiet: a rule that is too broad, or a password committed to the repository. State access rules explicitly and keep secrets outside the code. The same artifact should behave safely on a laptop, in a test environment and in production.
== concepts
- **SecurityFilterChain** — A bean that declares which requests need which authority.
- **Rule order** — The first matching request matcher wins, so specific rules come first.
- **Password encoder** — Stores salted, slow hashes such as BCrypt.
- **Property precedence** — Environment variables and command line arguments override values in `application.properties`.
== example
Health is public, admin paths need a role and everything else needs a login.

```java
@Bean
SecurityFilterChain api(HttpSecurity http) throws Exception {
    http
        .authorizeHttpRequests(auth -> auth
            .requestMatchers("/actuator/health").permitAll()
            .requestMatchers("/admin/**").hasRole("ADMIN")
            .anyRequest().authenticated())
        .httpBasic(Customizer.withDefaults());
    return http.build();
}
```

```bash
$ curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/orders
401
$ SPRING_DATASOURCE_PASSWORD="$DB_PASSWORD" java -jar shop.jar
```

The anonymous call is refused, and the database password arrives from the environment, not from the JAR.
== fail
**1. The log prints `Using generated security password` in a deployed service.**

No user store or identity provider is configured, so Boot created a default account. Configure real authentication.

**2. `POST` returns 403 while `GET` works.**

CSRF protection is on and the request lacks a token. Send the token for browser sessions; disable it only for stateless APIs that never authenticate with cookies.

**3. A property change has no effect in production.**

An environment variable or argument overrides the file. Check the sources in order, using the actuator `env` endpoint on a protected network.
== real
Secrets come from a vault or the platform's secret store and are rotated. Security rules have tests that assert both allowed and denied calls.
== quiz
? Which matcher rule applies when several match?
+ The first declared
- The last declared
- All of them together
= Put narrow rules before anyRequest.
? Which overrides application.properties?
+ An environment variable
- A code comment
- The JAR file name
= External values take precedence.
? How should user passwords be stored?
+ As salted slow hashes
- As plain text
- Base64 encoded
= Encoding is reversible; hashing is not.

@@ 10 Production deployment and troubleshooting
== why
In production you diagnose a running JVM without a debugger. Memory limits, garbage collection, blocked threads and slow dependencies show up as latency or restarts. The JDK includes tools that capture what the process is doing, and collecting that evidence before restarting is what lets you fix the cause. Good practice is to decide in advance which evidence to capture, because a restart destroys most of it.
== concepts
- **Heap sizing** — `-Xmx` or `-XX:MaxRAMPercentage` caps the heap; the process also needs memory outside it.
- **jcmd** — Sends diagnostic commands to a running JVM.
- **Thread dump** — A snapshot of every thread's state and stack.
- **Actuator health** — Endpoints a platform uses to decide whether to send traffic or restart.
== example
A service stops responding, so its threads and heap are captured first.

```bash
$ jcmd -l
4127 shop.jar
$ jcmd 4127 Thread.print > threads.txt
$ grep -c 'java.lang.Thread.State: BLOCKED' threads.txt
42
$ jcmd 4127 GC.heap_info
$ jcmd 4127 GC.heap_dump /var/dumps/shop.hprof
```

`jcmd -l` output is abbreviated. Forty-two blocked threads point to lock contention: search the dump for `waiting to lock` and find the thread that holds that monitor. A heap dump contains application data, so protect it.
== fail
**1. The container exits with code 137 and no Java exception.**

The kernel or platform killed the process for exceeding its memory limit. Lower the heap percentage to leave room for metaspace, stacks and native buffers.

**2. `java.lang.OutOfMemoryError: Java heap space`.**

Objects are retained or the heap is too small for the load. Run with `-XX:+HeapDumpOnOutOfMemoryError` and inspect what holds the memory.

**3. Requests hang and CPU is low.**

Threads wait on a database pool or an HTTP call with no timeout. Confirm in the thread dump, then set timeouts and fix the slow dependency.
== real
On-call engineers follow a runbook: capture dumps, note the deploy and traffic changes, then restart or roll back. GC logs from `-Xlog:gc*` are kept for later comparison.
== quiz
? What does jcmd Thread.print provide?
+ Stacks and states of the JVM's threads
- The source code
- A list of database tables
= It shows what each thread is doing.
? Why must the heap be smaller than the container limit?
+ The JVM also uses memory outside the heap
- The heap cannot exceed 1 GB
- Containers ignore memory
= Exceeding the limit gets the process killed.
? What does exit code 137 indicate?
+ The process received SIGKILL
- A compile error
- A successful shutdown
= 128 plus signal 9, commonly from memory limits.
