"""Java build labs (Maven, Gradle, launch scripts) and the two static web deployment labs."""

from __future__ import annotations

import re

from .practice_java_kit import Java, Lab, Task, close_of, html_refs, nginx, shell_words, txt, version

LABS: list = []


def lab(slug, title, ticket, files, fix, tasks, concept, evidence=None, keep=()):
    LABS.append(Lab(slug, title, ticket, files, fix, tuple(Task(*t) for t in tasks), concept, evidence or {}, tuple(keep)))


POM = "pom.xml"


def pom(body: str, artifact: str = "app", extra: str = "") -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n  <modelVersion>4.0.0</modelVersion>\n'
            f"  <groupId>com.example</groupId>\n  <artifactId>{artifact}</artifactId>\n  <version>1.0.0</version>\n{extra}{body}</project>\n")


def dep(group, artifact, ver="", scope="", indent="    ") -> str:
    out = f"{indent}<dependency>\n{indent}  <groupId>{group}</groupId>\n{indent}  <artifactId>{artifact}</artifactId>\n"
    out += f"{indent}  <version>{ver}</version>\n" if ver else ""
    out += f"{indent}  <scope>{scope}</scope>\n" if scope else ""
    return out + f"{indent}</dependency>\n"


def deps(f, path="dependencies/dependency") -> dict:
    return {(txt(d, "groupId"), txt(d, "artifactId")): d for d in f.xml(POM).iterfind(path)}


def plugin(f, artifact):
    for p in f.xml(POM).iterfind("build/plugins/plugin"):
        if txt(p, "artifactId") == artifact:
            return p
    return None


def prop(f, name):
    return txt(f.xml(POM), f"properties/{name}")


def resolve(f, value):
    m = re.fullmatch(r"\$\{(.+)\}", value or "")
    return prop(f, m.group(1)) if m else value


def executions(p):
    for e in (p.iterfind("executions/execution") if p is not None else ()):
        yield e, [g.text.strip() for g in e.iterfind("goals/goal")], txt(e, "phase")


# ── classpath ────────────────────────────────────────────────────────────────
_SH = "run-app.sh"
_JARS = ["app.jar", "lib/slf4j-api-2.0.12.jar", "lib/commons-lang3-3.14.0.jar"]


def _classpath(f):
    for words in shell_words(f.text(_SH)):
        if words[0] in ("java", "exec") and "com.example.App" in words:
            for flag in ("-cp", "-classpath", "--class-path"):
                if flag in words[:words.index("com.example.App")]:
                    return words[words.index(flag) + 1]
    return ""


def _entries(f):
    return [e.removeprefix("./") for e in _classpath(f).split(":") if e]


def _covers(f, jar):
    e = _entries(f)
    return jar in e or (jar.startswith("lib/") and "lib/*" in e)


lab("sim-java-classpath", "ClassNotFoundException - Missing JAR on the Runtime",
    "The launch script fails with ClassNotFoundException. All dependency JARs are in lib/. Build a classpath that works on "
    "Linux and includes the application, the libraries it already listed and the PostgreSQL driver.",
    {_SH: '#!/usr/bin/env bash\ncd /app\nCP="app.jar;lib/slf4j-api-2.0.12.jar;lib/commons-lang3-3.14.0.jar"\nexec java -cp "$CP" com.example.App\n'},
    {_SH: [('"app.jar;lib/slf4j-api-2.0.12.jar;lib/commons-lang3-3.14.0.jar"', '"app.jar:lib/slf4j-api-2.0.12.jar:lib/commons-lang3-3.14.0.jar:lib/postgresql-42.7.3.jar"')]},
    [("The application and its libraries are separate classpath entries on Linux", _SH, lambda f: all(_covers(f, j) for j in _JARS),
      "the separator between classpath entries: Linux and Windows differ", "separate the entries with ':' instead of ';'"),
     ("The PostgreSQL driver is on the classpath", _SH, lambda f: _covers(f, "lib/postgresql-42.7.3.jar"), "lib/ and the class named in the log",
      "add lib/postgresql-42.7.3.jar (or lib/*)")],
    "On Linux classpath entries are separated by ':'. A quoted lib/* adds every JAR in that directory.",
    evidence={"logs/run.log": "Error: Could not find or load main class com.example.App\n(after a manual start with only app.jar)\njava.lang.ClassNotFoundException: org.postgresql.Driver\n",
              "logs/lib-contents.txt": "lib/commons-lang3-3.14.0.jar   org/apache/commons/lang3/...\nlib/postgresql-42.7.3.jar      org/postgresql/Driver.class\nlib/slf4j-api-2.0.12.jar       org/slf4j/...\n"},
    keep=[("the script must still start com.example.App from /app", lambda f: ["cd", "/app"] in shell_words(f.text(_SH)) and _classpath(f))])

# ── Maven: broken POM ────────────────────────────────────────────────────────
_REPO = {("org.springframework", "spring-context"): {"6.1.5", "6.1.6"}, ("com.fasterxml.jackson.core", "jackson-databind"): {"2.17.1", "2.17.2"},
         ("org.apache.commons", "commons-lang3"): {"3.14.0"}}
_BF_DEPS = ("  <dependencies>\n" + dep("org.springframework", "spring-context", "6.1.999")
            + dep("com.fasterxml.jackson.core", "jackson-databind", "2.17.1").replace("artifactId>", "artifactID>")
            + dep("org.apache.commons", "commons-lang3", "3.14.0") + "  </dependencies>\n")


def _all_resolve(f):
    d = deps(f)
    return all(txt(d[k], "version") in v for k, v in _REPO.items() if k in d) and ("org.springframework", "spring-context") in d


lab("sim-java-maven-fail", "Maven Build Failing — Unresolved Dependency / Bad POM",
    "mvn package ends in BUILD FAILURE: one dependency entry is malformed and one version does not exist in the company "
    "repository. Keep all three libraries and use versions listed in the repository index.",
    {POM: pom(_BF_DEPS)},
    {POM: [("<version>6.1.999</version>", "<version>6.1.6</version>"),
           ("<artifactID>jackson-databind</artifactID>", "<artifactId>jackson-databind</artifactId>")]},
    [("Every dependency is a well-formed entry", POM,
      lambda f: all(all(c.tag in ("groupId", "artifactId", "version", "scope", "type", "optional", "exclusions", "classifier") for c in d)
                    and txt(d, "groupId") and txt(d, "artifactId") for d in f.xml(POM).iterfind("dependencies/dependency")),
      "element names are case sensitive; compare the three entries", "rename <artifactID> to <artifactId> in the jackson-databind entry"),
     ("spring-context has a version the repository provides", POM, _all_resolve, "the repository index", "change spring-context to version 6.1.6")],
    "Maven validates the model first, then resolves every coordinate against its repositories.",
    evidence={"logs/mvn.log": "[ERROR] Unrecognised tag: 'artifactID' @ line 16\n[ERROR] Could not find artifact org.springframework:spring-context:jar:6.1.999 in company-repo\n[INFO] BUILD FAILURE\n",
              "logs/repository-index.txt": "".join(f"{g}:{a}  {', '.join(sorted(v))}\n" for (g, a), v in _REPO.items())},
    keep=[("all three libraries stay declared", lambda f: {a.text for a in f.xml(POM).iterfind("dependencies/dependency/*") if a.tag.lower() == "artifactid"}
           == {k[1] for k in _REPO})])

# ── Maven: build the project ─────────────────────────────────────────────────
_PROJ = pom("""  <build>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-jar-plugin</artifactId>
        <version>3.4.1</version>
        <configuration>
          <archive>
            <manifest>
              <mainClass>com.example.Main</mainClass>
            </manifest>
          </archive>
        </configuration>
      </plugin>
    </plugins>
  </build>
""", "shop", "  <packaging>pom</packaging>\n")


def _release(f):
    return prop(f, "maven.compiler.release") == "17" or (prop(f, "maven.compiler.source") == prop(f, "maven.compiler.target") == "17")


lab("maven-build-project-do", "Build Java Maven Project",
    "mvn package does not produce a runnable JAR. The project must build a JAR, compile for Java 17 and name the real main "
    "class in the manifest.",
    {POM: _PROJ},
    {POM: [("<packaging>pom</packaging>", "<packaging>jar</packaging>\n  <properties>\n    <maven.compiler.release>17</maven.compiler.release>\n  </properties>"),
           ("com.example.Main<", "com.example.shop.Main<")]},
    [("The project is packaged as a JAR", POM, lambda f: txt(f.xml(POM), "packaging", "jar") == "jar", "the <packaging> element", "set <packaging>jar</packaging>"),
     ("The compiler targets Java 17", POM, _release, "no compiler level is set, so an obsolete default is used",
      "add <properties><maven.compiler.release>17</maven.compiler.release></properties>"),
     ("The manifest names the main class that exists", POM,
      lambda f: txt(plugin(f, "maven-jar-plugin"), "configuration/archive/manifest/mainClass") == "com.example.shop.Main",
      "the package declaration of Main.java", "set <mainClass>com.example.shop.Main</mainClass>")],
    "packaging pom builds no code; the compiler level and manifest entry make the JAR runnable.",
    evidence={"logs/mvn.log": "[INFO] --- install:pom ---\n[INFO] BUILD SUCCESS  (no JAR in target/)\n[ERROR] (with jar packaging) Source option 5 is no longer supported. Use 8 or later.\n",
              "src/main/java/com/example/shop/Main.java": "package com.example.shop;\n\npublic class Main {\n    public static void main(String[] args) {\n        System.out.println(\"shop ready\");\n    }\n}\n"},
    keep=[("the project coordinates and jar plugin stay", lambda f: txt(f.xml(POM), "artifactId") == "shop" and plugin(f, "maven-jar-plugin") is not None)])

# ── Maven: convergence ───────────────────────────────────────────────────────
_ENF = """  <build>
    <plugins>
      <plugin>
        <artifactId>maven-enforcer-plugin</artifactId>
        <version>3.4.1</version>
        <executions>
          <execution>
            <goals><goal>enforce</goal></goals>
            <configuration>
              <rules><dependencyConvergence/></rules>
            </configuration>
          </execution>
        </executions>
      </plugin>
    </plugins>
  </build>
"""
_CONV = pom("  <dependencies>\n" + dep("com.example.libs", "reporting", "2.0.0") + dep("com.example.libs", "audit", "1.4.0")
            + dep("com.fasterxml.jackson.core", "jackson-core", "2.9.8") + "  </dependencies>\n" + _ENF)
_JBOM = ("  <dependencyManagement>\n    <dependencies>\n      <dependency>\n        <groupId>com.fasterxml.jackson</groupId>\n        <artifactId>jackson-bom</artifactId>\n"
         "        <version>2.17.1</version>\n        <type>pom</type>\n        <scope>import</scope>\n      </dependency>\n    </dependencies>\n  </dependencyManagement>\n")


def _old_pin_gone(f):
    d = deps(f).get(("com.fasterxml.jackson.core", "jackson-core"))
    return d is None or resolve(f, txt(d, "version")) in ("", "2.17.1")


def _managed(f):
    m = deps(f, "dependencyManagement/dependencies/dependency")
    bom = m.get(("com.fasterxml.jackson", "jackson-bom"))
    if bom is not None:
        return resolve(f, txt(bom, "version")) == "2.17.1" and txt(bom, "scope") == "import" and txt(bom, "type") == "pom"
    return all(resolve(f, txt(m.get(("com.fasterxml.jackson.core", a)), "version")) == "2.17.1" for a in ("jackson-core", "jackson-databind"))


lab("maven-dependency-conflict", "Maven Dependency Convergence Conflict (Jar Hell)",
    "The application hits NoSuchMethodError in Jackson and the enforcer reports that versions do not converge. Both libraries "
    "must end up on Jackson 2.17.1, managed in one place; the old jackson-core pin must not win.",
    {POM: _CONV},
    {POM: [(dep("com.fasterxml.jackson.core", "jackson-core", "2.9.8"), ""), ("  <dependencies>\n    <dependency>\n      <groupId>com.example.libs</groupId>\n      <artifactId>reporting", _JBOM + "  <dependencies>\n    <dependency>\n      <groupId>com.example.libs</groupId>\n      <artifactId>reporting")]},
    [("The old direct jackson-core 2.9.8 pin is gone", POM, _old_pin_gone, "a direct dependency is nearer than any transitive one",
      "delete the jackson-core 2.9.8 dependency"),
     ("Jackson 2.17.1 is enforced through dependencyManagement", POM, _managed, "dependencyManagement with the Jackson BOM",
      "add dependencyManagement importing com.fasterxml.jackson:jackson-bom:2.17.1 (type pom, scope import)")],
    "Maven picks the nearest declaration, not the newest. dependencyManagement fixes one version for the whole tree.",
    evidence={"logs/mvn.log": "Dependency convergence error for com.fasterxml.jackson.core:jackson-core paths to dependency are:\n+-com.example:app:1.0.0\n  +-com.fasterxml.jackson.core:jackson-core:2.9.8\nand\n+-com.example:app:1.0.0\n  +-com.example.libs:reporting:2.0.0\n    +-com.fasterxml.jackson.core:jackson-databind:2.17.1\n      +-com.fasterxml.jackson.core:jackson-core:2.17.1\njava.lang.NoSuchMethodError: com.fasterxml.jackson.core.JsonParser.getReadCapabilities\n"},
    keep=[("both libraries and the convergence rule must stay", lambda f: {("com.example.libs", "reporting"), ("com.example.libs", "audit")} <= set(deps(f))
           and plugin(f, "maven-enforcer-plugin") is not None and plugin(f, "maven-enforcer-plugin").find(".//dependencyConvergence") is not None
           and prop(f, "enforcer.skip") != "true" and not f.xml(POM).findall(".//exclusion"))])

# ── Maven: Java release ──────────────────────────────────────────────────────
_VM = "src/main/java/com/example/App.java"
_VM_BAD = """package com.example;

import java.util.List;

public class App {
    public static void main(String[] args) {
        List<String> stages = List.of("build", "test", "ship");
        System.out.println("first=" + stages.getFirst() + " last=" + stages.getLast());
    }
}
"""


def _release17(f):
    p = plugin(f, "maven-compiler-plugin")
    extra = [txt(p, f"configuration/{k}") for k in ("release", "source", "target")] if p is not None else []
    return prop(f, "maven.compiler.release") == "17" and all(v in ("", "17", "${maven.compiler.release}") for v in extra)


lab("java-runtime-version-mismatch", "UnsupportedClassVersionError — Compiled for a Newer JDK",
    "The application dies with UnsupportedClassVersionError (class file 65, runtime supports 61). Production stays on Java 17: "
    "compile for release 17 and replace the calls that only exist in Java 21.",
    {POM: pom("", "release-tool", "  <properties>\n    <maven.compiler.release>21</maven.compiler.release>\n  </properties>\n"), _VM: _VM_BAD},
    {POM: [("<maven.compiler.release>21", "<maven.compiler.release>17")],
     _VM: [("stages.getFirst()", "stages.get(0)"), ("stages.getLast()", "stages.get(stages.size() - 1)")]},
    [("The build targets Java 17", POM, _release17, "maven.compiler.release; class file 61 is Java 17", "set <maven.compiler.release>17</maven.compiler.release>"),
     ("The code uses only Java 17 APIs", _VM, lambda f: not f.java(_VM).has(r"\. (?:getFirst|getLast) \(") and f.java(_VM).has(r"stages \. get \( 0 \)")
      and f.java(_VM).has(r"stages \. get \( stages \. size \( \) - 1 \)"),
      "List.getFirst() and getLast() were added in Java 21", "use stages.get(0) and stages.get(stages.size() - 1)")],
    "A newer compiler can target an older release, but then the newer library methods are not available.",
    evidence={"logs/run.log": "java.lang.UnsupportedClassVersionError: com/example/App has been compiled by a more recent version of the Java Runtime (class file version 65.0), this version of the Java Runtime only recognizes class file versions up to 61.0\n",
              "logs/java-version.txt": "openjdk version \"17.0.11\" 2024-04-16\n"},
    keep=[("the program still prints the first and last stage", lambda f: f.java(_VM).has(r'"first=" \+') and f.java(_VM).has(r'" last=" \+')
           and f.java(_VM).has(r'List \. of \( "build" , "test" , "ship" \)'))])

# ── Maven: JaCoCo ────────────────────────────────────────────────────────────
_JAC = pom("""  <build>
    <plugins>
      <plugin>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>3.2.5</version>
        <configuration>
          <argLine>-Xmx1g</argLine>
        </configuration>
      </plugin>
      <plugin>
        <groupId>org.jacoco</groupId>
        <artifactId>jacoco-maven-plugin</artifactId>
        <version>0.8.12</version>
      </plugin>
    </plugins>
  </build>
""")


def _goal(f, goal, phases):
    return any(goal in goals and phase in phases for _, goals, phase in executions(plugin(f, "jacoco-maven-plugin")))


def _gate(f):
    for e, goals, _ in executions(plugin(f, "jacoco-maven-plugin")):
        if "check" in goals:
            for limit in e.iterfind("configuration/rules/rule/limits/limit"):
                if txt(limit, "counter", "INSTRUCTION") == "LINE" and txt(limit, "value", "COVEREDRATIO") == "COVEREDRATIO" and 0.8 <= float(txt(limit, "minimum", "0")) <= 1:
                    return True
    return False


_JEXEC = """        <version>0.8.12</version>
        <executions>
          <execution>
            <id>agent</id>
            <goals><goal>prepare-agent</goal></goals>
          </execution>
          <execution>
            <id>report</id>
            <phase>verify</phase>
            <goals><goal>report</goal></goals>
          </execution>
          <execution>
            <id>gate</id>
            <goals><goal>check</goal></goals>
            <configuration>
              <rules>
                <rule>
                  <element>BUNDLE</element>
                  <limits>
                    <limit>
                      <counter>LINE</counter>
                      <value>COVEREDRATIO</value>
                      <minimum>0.80</minimum>
                    </limit>
                  </limits>
                </rule>
              </rules>
            </configuration>
          </execution>
        </executions>
"""

lab("jacoco-coverage-missing", "JaCoCo Coverage Report Missing — Build Gate Fails",
    "The pipeline gate fails because no coverage report exists. Attach the JaCoCo agent (without losing the tests' 1 GB heap), "
    "write the report in the test or verify phase, and fail the build below 80 percent line coverage.",
    {POM: _JAC},
    {POM: [("<argLine>-Xmx1g</argLine>", "<argLine>@{argLine} -Xmx1g</argLine>"), ("        <version>0.8.12</version>\n", _JEXEC)]},
    [("The coverage agent is prepared and reaches the test JVM", POM,
      lambda f: any("prepare-agent" in g for _, g, _ in executions(plugin(f, "jacoco-maven-plugin")))
      and "@{argLine}" in txt(plugin(f, "maven-surefire-plugin"), "configuration/argLine", "@{argLine}"),
      "a prepare-agent execution, and Surefire's argLine which overwrites the agent option",
      "add a prepare-agent execution and change argLine to @{argLine} -Xmx1g"),
     ("A report is generated in the test or verify phase", POM, lambda f: _goal(f, "report", ("test", "verify")), "an execution of the report goal with a phase",
      "add an execution with goal report bound to verify"),
     ("The build fails below 80 percent line coverage", POM, _gate, "the check goal with a LINE COVEREDRATIO rule",
      "add a check execution with a BUNDLE rule: LINE, COVEREDRATIO, minimum 0.80")],
    "JaCoCo only measures what its agent saw, and only reports or gates when a goal is bound.",
    evidence={"logs/ci.log": "[INFO] Tests run: 48, Failures: 0\n[ERROR] quality gate: target/site/jacoco/jacoco.xml not found\n"},
    keep=[("tests keep their 1 GB heap", lambda f: "-Xmx1g" in txt(plugin(f, "maven-surefire-plugin"), "configuration/argLine"))])

# ── Maven: shade ─────────────────────────────────────────────────────────────
_SHADE = pom("  <dependencies>\n" + dep("org.postgresql", "postgresql", "42.7.3") + dep("com.example.libs", "signed-crypto", "1.2.0") + """  </dependencies>
  <build>
    <plugins>
      <plugin>
        <artifactId>maven-shade-plugin</artifactId>
        <version>3.5.3</version>
        <executions>
          <execution>
            <phase>package</phase>
            <goals><goal>shade</goal></goals>
            <configuration>
              <createDependencyReducedPom>false</createDependencyReducedPom>
            </configuration>
          </execution>
        </executions>
      </plugin>
    </plugins>
  </build>
""", "cli")


def _shade_conf(f):
    p = plugin(f, "maven-shade-plugin")
    confs = [p.find("configuration")] + [e.find("configuration") for e, g, _ in executions(p) if "shade" in g]
    return [c for c in confs if c is not None]


def _transformer(f, suffix):
    return [t for c in _shade_conf(f) for t in c.iterfind("transformers/transformer") if t.get("implementation", "").endswith("." + suffix)]


def _excluded(f):
    got = {x.text.strip() for c in _shade_conf(f) for x in c.iterfind("filters/filter/excludes/exclude")}
    return {"META-INF/*.SF", "META-INF/*.DSA", "META-INF/*.RSA"} <= got and any(
        txt(x, "artifact") == "*:*" for c in _shade_conf(f) for x in c.iterfind("filters/filter"))


_TRANS = """              <createDependencyReducedPom>false</createDependencyReducedPom>
              <transformers>
                <transformer implementation="org.apache.maven.plugins.shade.resource.ManifestResourceTransformer">
                  <mainClass>com.example.cli.Main</mainClass>
                </transformer>
                <transformer implementation="org.apache.maven.plugins.shade.resource.ServicesResourceTransformer"/>
              </transformers>
              <filters>
                <filter>
                  <artifact>*:*</artifact>
                  <excludes>
                    <exclude>META-INF/*.SF</exclude>
                    <exclude>META-INF/*.DSA</exclude>
                    <exclude>META-INF/*.RSA</exclude>
                  </excludes>
                </filter>
              </filters>
"""

lab("java-maven-shade-plugin-manifest", "Shaded Uber-JAR Has No Main-Class Manifest",
    "java -jar on the shaded JAR says 'no main manifest attribute'. Set com.example.cli.Main as main class, merge "
    "META-INF/services files (the JDBC driver is loaded that way) and strip dependency signature files from all artifacts.",
    {POM: _SHADE},
    {POM: [("              <createDependencyReducedPom>false</createDependencyReducedPom>\n", _TRANS)]},
    [("The manifest names com.example.cli.Main", POM,
      lambda f: any(txt(t, "mainClass") == "com.example.cli.Main" for t in _transformer(f, "ManifestResourceTransformer")),
      "shade's transformers", "add a ManifestResourceTransformer with <mainClass>com.example.cli.Main</mainClass>"),
     ("Service registration files are merged", POM, lambda f: _transformer(f, "ServicesResourceTransformer"), "a second transformer for META-INF/services",
      "add a ServicesResourceTransformer"),
     ("Signature files of signed dependencies are excluded", POM, _excluded, "a filter on artifact *:* with excludes",
      "add a filter on *:* excluding META-INF/*.SF, META-INF/*.DSA and META-INF/*.RSA")],
    "An uber-JAR flattens many JARs: the manifest, service files and signatures all need explicit handling.",
    evidence={"logs/run.log": "$ java -jar target/cli-1.0.0.jar\nno main manifest attribute, in target/cli-1.0.0.jar\n(with -cp) java.lang.SecurityException: Invalid signature file digest for Manifest main attributes\n(with -cp) java.sql.SQLException: No suitable driver\n"},
    keep=[("shading stays bound to package with both dependencies", lambda f: any("shade" in g and p == "package" for _, g, p in executions(plugin(f, "maven-shade-plugin")))
           and len(deps(f)) == 2)])

# ── Maven: surefire runs nothing ─────────────────────────────────────────────
_SF = pom("""  <dependencies>
  </dependencies>
  <build>
    <plugins>
      <plugin>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>2.12.4</version>
        <configuration>
          <includes>
            <include>**/*Spec.java</include>
          </includes>
        </configuration>
      </plugin>
    </plugins>
  </build>
""", "billing")


def _discovers(f):
    p = plugin(f, "maven-surefire-plugin")
    inc = [x.text.strip() for x in p.iterfind("configuration/includes/include")]
    return (not inc or any(i in ("**/*Test.java", "**/*Test.class", "**/*Test*.java") for i in inc)) and not p.findall("configuration/excludes/exclude")


def _jupiter(f):
    d = deps(f)
    hit = d.get(("org.junit.jupiter", "junit-jupiter"))
    return hit is not None and txt(hit, "scope") == "test" and version(resolve(f, txt(hit, "version")))[:1] == (5,)


lab("java-maven-surefire-no-tests", "Maven Surefire Runs Zero Tests (Green But Untested)",
    "mvn test is green but says 'Tests run: 0'. The tests are JUnit 5 classes named *Test. Make Surefire discover and run them, "
    "and make a run with no tests fail from now on.",
    {POM: _SF},
    {POM: [("  <dependencies>\n  </dependencies>\n", "  <dependencies>\n" + dep("org.junit.jupiter", "junit-jupiter", "5.10.2", "test") + "  </dependencies>\n"),
           ("<version>2.12.4</version>", "<version>3.2.5</version>"),
           ("          <includes>\n            <include>**/*Spec.java</include>\n          </includes>\n", "          <failIfNoTests>true</failIfNoTests>\n")]},
    [("The test classes match Surefire's include patterns", POM, _discovers, "the include pattern against the class names",
      "remove the <includes> block (or include **/*Test.java)"),
     ("A JUnit 5 engine and a Surefire that understands it are present", POM,
      lambda f: _jupiter(f) and version(txt(plugin(f, "maven-surefire-plugin"), "version"))[:1] >= (3,),
      "the test dependency and the plugin version", "add org.junit.jupiter:junit-jupiter:5.10.2 (test scope) and set Surefire 3.2.5"),
     ("A build that runs no tests fails", POM, lambda f: txt(plugin(f, "maven-surefire-plugin"), "configuration/failIfNoTests") == "true",
      "Surefire's failIfNoTests setting", "add <failIfNoTests>true</failIfNoTests> to the plugin configuration")],
    "Zero tests is a silent success unless you ask Surefire to fail on it.",
    evidence={"logs/mvn.log": "[INFO] --- surefire:2.12.4:test ---\nNo tests to run.\nTests run: 0, Failures: 0, Errors: 0, Skipped: 0\n[INFO] BUILD SUCCESS\n",
              "logs/test-sources.txt": "src/test/java/com/example/InvoiceTest.java\nsrc/test/java/com/example/TaxTest.java\n"},
    keep=[("tests must not be skipped", lambda f: prop(f, "skipTests") != "true" and prop(f, "maven.test.skip") != "true"
           and txt(plugin(f, "maven-surefire-plugin"), "configuration/skip") != "true" and txt(plugin(f, "maven-surefire-plugin"), "configuration/testFailureIgnore") != "true")])

# ── Gradle ───────────────────────────────────────────────────────────────────
GRADLE = "build.gradle"


def code(f, path=GRADLE) -> str:
    """Gradle script without comments, tokens joined by spaces."""
    return Java(f.text(path)).s


def block(s: str, name: str) -> str:
    m = re.search(rf"(?<![\w.]){name} \{{", s)
    if not m:
        return ""
    depth, i = 1, m.end()
    while depth and i < len(s):
        depth += (s[i] == "{") - (s[i] == "}")
        i += 1
    return s[m.end():i - 1]


def coords(s: str, conf: str = r"\w+") -> list:
    return re.findall(rf"\b{conf} (?:\( )?['\"]([^'\"]+)['\"]", s)


_GD = """plugins {
    id 'java'
}

repositories {
    mavenCentral()
}

configurations.all {
    resolutionStrategy {
        force 'com.google.guava:guava:20.0'
    }
}

dependencies {
    implementation 'com.example.libs:legacy-export:1.3.0'
    implementation 'com.example.libs:search-client:4.0.0'
}
"""


def _no_old(f):
    s = code(f)
    return not any(c.startswith("com.google.guava:guava:") and version(c.split(":")[2])[:1] < (32,) for c in re.findall(r"['\"]([^'\"]+)['\"]", s))


def _pinned(f):
    s = code(f)
    spots = block(block(s, "dependencies"), "constraints") + " " + block(s, "resolutionStrategy")
    return any(c.startswith("com.google.guava:guava:32.1.3-jre") for c in re.findall(r"['\"]([^'\"]+)['\"]", spots))


lab("java-gradle-dependency-conflict", "Gradle Transitive Version Conflict (Runtime LinkageError)",
    "search-client needs Guava 32, but an old 'force' keeps Guava 20 and the app fails with NoSuchMethodError. Get rid of the "
    "downgrade and pin Guava 32.1.3-jre with a dependency constraint so it cannot drift back.",
    {GRADLE: _GD},
    {GRADLE: [("configurations.all {\n    resolutionStrategy {\n        force 'com.google.guava:guava:20.0'\n    }\n}\n\n", ""),
              ("dependencies {\n", "dependencies {\n    constraints {\n        implementation('com.google.guava:guava:32.1.3-jre') {\n            because 'search-client needs Guava 32'\n        }\n    }\n\n")]},
    [("Nothing forces a Guava older than 32", GRADLE, _no_old, "the resolutionStrategy block", "delete the force of guava 20.0"),
     ("Guava 32.1.3-jre is pinned by a constraint", GRADLE, _pinned, "a constraints block inside dependencies",
      "add constraints { implementation('com.google.guava:guava:32.1.3-jre') } inside dependencies")],
    "Gradle normally picks the newest version; a force overrides that for every path.",
    evidence={"logs/dependencyInsight.txt": "com.google.guava:guava:20.0 (forced)\n   +--- com.example.libs:legacy-export:1.3.0 (requested 20.0)\n   \\--- com.example.libs:search-client:4.0.0 (requested 32.1.3-jre)\n",
              "logs/app.log": "java.lang.NoSuchMethodError: com.google.common.collect.ImmutableList.toImmutableList()\n"},
    keep=[("both libraries stay, with their transitive dependencies", lambda f: {"com.example.libs:legacy-export:1.3.0", "com.example.libs:search-client:4.0.0"} <= set(coords(code(f), "implementation"))
           and not re.search(r"transitive = false|exclude ", code(f)))])

_GT = """plugins {
    id 'java'
}

repositories {
    mavenCentral()
}

dependencies {
    testImplementation 'junit:junit:4.13.2'
}

test {
    onlyIf { false }
}
"""


def _platform(f):
    s = code(f)
    return "useJUnitPlatform ( )" in block(s, "test") or "useJUnitPlatform ( )" in block(s, "testing")


def _has_jupiter(f):
    got = coords(block(code(f), "dependencies"), r"(?:testImplementation)")
    return any(re.match(r"org\.junit\.jupiter:junit-jupiter(?::5\.[\d.]+)?$", c) for c in got) and (
        any(c.startswith("org.junit.jupiter:junit-jupiter:") for c in got) or "org.junit:junit-bom:5" in code(f))


lab("java-gradle-test-task-skipped", "Gradle 'test' Task Skipped — JUnit Platform Not Wired",
    "./gradlew test runs nothing, yet the build passes. The tests are written for JUnit 5. Re-enable the task, run it on the "
    "JUnit Platform and add the Jupiter dependency and platform launcher.",
    {GRADLE: _GT},
    {GRADLE: [("testImplementation 'junit:junit:4.13.2'", "testImplementation 'org.junit.jupiter:junit-jupiter:5.10.2'\n    testRuntimeOnly 'org.junit.platform:junit-platform-launcher'"),
              ("    onlyIf { false }\n", "    useJUnitPlatform()\n")]},
    [("The test task is not switched off", GRADLE, lambda f: not re.search(r"onlyIf \{ false \}|enabled = false|exclude ", block(code(f), "test")),
      "what the test block does", "remove onlyIf { false }"),
     ("Tests run on the JUnit Platform", GRADLE, _platform, "the test block", "add useJUnitPlatform() inside test { }"),
     ("JUnit Jupiter and the platform launcher are test dependencies", GRADLE,
      lambda f: _has_jupiter(f) and any(c.startswith("org.junit.platform:junit-platform-launcher") for c in coords(code(f), "testRuntimeOnly")),
      "the test dependencies", "add testImplementation 'org.junit.jupiter:junit-jupiter:5.10.2' and testRuntimeOnly 'org.junit.platform:junit-platform-launcher'")],
    "Gradle runs JUnit 5 tests only when the task uses the JUnit Platform and an engine is on the test classpath.",
    evidence={"logs/gradle.log": "> Task :test SKIPPED\nBUILD SUCCESSFUL in 2s\n"},
    keep=[("the java plugin and repository stay", lambda f: "mavenCentral ( )" in code(f) and re.search(r"id 'java'", code(f)))])

_WR = "gradle/wrapper/gradle-wrapper.properties"
_SHA = {"8.5": "9d926787066a081739e8200858338b4a69e837c3a821a33aca9db09dd4a41026",
        "8.7": "544c35d6bd849ae8a5ed0bcea39ba677dc40f49df7d1835561582da2009b961d",
        "8.10.2": "31c55713e40233a8303827ceb42ca48a47267a0ad4bab9177123121e71524c26"}


def _wrapper_url(f):
    v = f.text(_WR)
    m = re.search(r"(?m)^distributionUrl=https\\?://services\.gradle\.org/distributions/gradle-([\d.]+)-(?:bin|all)\.zip\s*$", v)
    return m.group(1) if m else ""


lab("java-gradle-wrapper-version-mismatch", "Gradle Wrapper Version Mismatch Breaks the Build",
    "The build fails: the Spring Boot plugin and the Java 21 toolchain need Gradle 8.5 or newer, and the wrapper pins 6.9. "
    "Move to an approved 8.x distribution and record its checksum from the approved list.",
    {_WR: "distributionBase=GRADLE_USER_HOME\ndistributionPath=wrapper/dists\ndistributionUrl=https\\://services.gradle.org/distributions/gradle-6.9-bin.zip\nzipStoreBase=GRADLE_USER_HOME\nzipStorePath=wrapper/dists\n"},
    {_WR: [("gradle-6.9-bin.zip\n", "gradle-8.10.2-bin.zip\ndistributionSha256Sum=" + _SHA["8.10.2"] + "\n")]},
    [("The wrapper downloads an approved Gradle 8.x over HTTPS", _WR, lambda f: _wrapper_url(f) in _SHA and f.text(_WR).count("distributionUrl=") == 1
      and "distributionUrl=https" in f.text(_WR), "distributionUrl and the approved list", "set distributionUrl to https\\://services.gradle.org/distributions/gradle-8.10.2-bin.zip"),
     ("The distribution checksum matches that version", _WR,
      lambda f: _wrapper_url(f) in _SHA and f.props(_WR).get("distributionsha256sum") == _SHA[_wrapper_url(f)],
      "distributionSha256Sum", "add distributionSha256Sum with the value listed for your version")],
    "The wrapper decides which Gradle runs. A checksum makes the download verifiable.",
    evidence={"logs/gradle.log": "Plugin [id: 'org.springframework.boot', version: '3.3.0'] requires Gradle 7.6.4 or later; toolchain Java 21 requires Gradle 8.5\n",
              "logs/approved-distributions.txt": "".join(f"gradle-{v}-bin.zip  sha256 {s}\n" for v, s in _SHA.items())},
    keep=[("the wrapper locations stay", lambda f: f.props(_WR).get("distributionbase") == "GRADLE_USER_HOME" and f.props(_WR).get("zipstorepath") == "wrapper/dists")])

_GP, _SG = "gradle.properties", "settings.gradle"
_BAD1, _BAD2, _GOOD = "build-cache/3fa91c07", "build-cache/b0d4e2aa", "build-cache/77c1f09e"
_LOCK = "build-cache/build-cache-1.lock"


lab("gradle-build-cache-corrupt", "Corrupt Gradle Build Cache Failing the Build",
    "Builds fail unpacking cache entries and waiting for a lock. The cache was moved to a shared NFS path, where concurrent "
    "writes truncated entries. Delete the corrupt entries and the stale lock, keep caching on, and use a local directory again.",
    {_GP: "org.gradle.caching=true\norg.gradle.parallel=true\n",
     _SG: "rootProject.name = 'reports'\n\nbuildCache {\n    local {\n        directory = '/mnt/nfs/gradle-cache'\n    }\n}\n",
     _BAD1: "entry 3fa91c07\nsize 48211\nTRUNCATED\n", _BAD2: "entry b0d4e2aa\nsize 1032\nTRUNCATED\n",
     _GOOD: "entry 77c1f09e\nsize 9120\ncomplete\n", _LOCK: "owner pid 2291 (process no longer exists)\n"},
    {_BAD1: None, _BAD2: None, _LOCK: None, _SG: [("'/mnt/nfs/gradle-cache'", "'/root/.gradle/build-cache'")]},
    [("Both corrupt cache entries are deleted", _SG, lambda f: _BAD1 not in f and _BAD2 not in f and _GOOD in f,
      "the entry names in the build log; delete those files in the project tree", "delete build-cache/3fa91c07 and build-cache/b0d4e2aa"),
     ("The stale lock is removed", _SG, lambda f: _LOCK not in f, "the lock file and its owner", "delete build-cache/build-cache-1.lock"),
     ("The local cache no longer lives on the NFS share", _SG, lambda f: "/mnt/nfs" not in code(f, _SG) and "enabled = false" not in code(f, _SG),
      "buildCache.local.directory in settings.gradle", "set directory = '/root/.gradle/build-cache' (or remove the override)")],
    "Cache entries are disposable, so delete the broken ones; a shared file system is not a safe local cache.",
    evidence={"logs/gradle.log": "> Failed to load cache entry 3fa91c07: Could not unpack: unexpected end of ZLIB input stream\n> Failed to load cache entry b0d4e2aa: Could not unpack\n> Timeout waiting to lock build cache (/mnt/nfs/gradle-cache). Owner PID: 2291\n"},
    keep=[("build caching stays enabled and the healthy entry stays", lambda f: f.props(_GP).get("org.gradle.caching") == "true" and _GOOD in f
           and "rootProject . name = 'reports'" in code(f, _SG))])

# ── static site on App Platform ──────────────────────────────────────────────
_SPEC, _IDX = ".do/app.yaml", "public/index.html"


def _site(f):
    return f.doc(_SPEC)["static_sites"][0]


def _dir(f):
    return str(_site(f).get("source_dir", "/")).strip("/")


def _assets(f):
    refs = [r for t, r in html_refs(f.text(_IDX)) if t in ("link", "img", "script")]
    return len(refs) >= 2 and all(("public/" + r.lstrip("/")) in f for r in refs)


lab("deploy-html-site-do", "Deploy HTML Static Site",
    "The static site on DigitalOcean App Platform shows nothing useful. The pages live in public/. Serve that folder, use "
    "index.html and the custom 404.html, and fix the asset links: paths are case sensitive.",
    {_SPEC: "name: brochure\nstatic_sites:\n- name: web\n  github:\n    repo: example-org/brochure\n    branch: main\n  source_dir: /\n  index_document: home.html\n  routes:\n  - path: /\n",
     _IDX: """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Brochure</title>
  <link rel="stylesheet" href="/Assets/Site.css">
</head>
<body>
  <img src="/images/logo.svg" alt="Company logo">
  <h1>Welcome</h1>
</body>
</html>
""",
     "public/404.html": "<!DOCTYPE html>\n<html lang=\"en\"><head><title>Not found</title></head><body><h1>Page not found</h1></body></html>\n",
     "public/assets/site.css": "body { font-family: system-ui, sans-serif; }\n",
     "public/assets/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>\n'},
    {_SPEC: [("source_dir: /\n  index_document: home.html\n", "source_dir: /public\n  index_document: index.html\n  error_document: 404.html\n")],
     _IDX: [("/Assets/Site.css", "/assets/site.css"), ("/images/logo.svg", "/assets/logo.svg")]},
    [("The site is built from the public folder", _SPEC, lambda f: _dir(f) == "public", "static_sites[0].source_dir", "set source_dir: /public"),
     ("index.html and the custom 404 page are configured", _SPEC,
      lambda f: _site(f).get("index_document") == "index.html" and _site(f).get("error_document") == "404.html",
      "index_document and error_document", "set index_document: index.html and error_document: 404.html"),
     ("Every asset the home page loads exists at that path", _IDX, _assets, "the href and src values against the file tree",
      "use /assets/site.css and /assets/logo.svg")],
    "The app spec decides what is published and which documents answer / and missing pages.",
    evidence={"logs/deploy.log": "GET /                 404\nGET /index.html       404 (published root is the repository, pages are under /public)\nGET /Assets/Site.css  404\n"},
    keep=[("the app keeps its repository and route", lambda f: _site(f)["github"]["repo"] == "example-org/brochure" and _site(f)["routes"] == [{"path": "/"}]
           and "Welcome" in f.text(_IDX))])

# ── nginx document root ──────────────────────────────────────────────────────
_NG = "nginx/shop.conf"


def _server(f):
    return next(body for words, body in nginx(f.text(_NG)) if words == ["server"])


def _values(body, name):
    return [w[1:] for w, b in body if b is None and w and w[0] == name]


def _location(body, path):
    return next((b for w, b in body if b is not None and w[:1] == ["location"] and w[-1] == path), [])


def _docroot(f):
    s = _server(f)
    root = _values(_location(s, "/"), "root") or _values(s, "root")
    return bool(root) and root[-1][0].rstrip("/") == "/var/www/shop/current/public"


def _asset_dir(f):
    s = _server(f)
    loc = _location(s, "/assets/")
    alias = _values(loc, "alias")
    if alias:
        return alias[-1][0] == "/var/www/shop/shared/assets/"
    root = _values(loc, "root") or _values(s, "root")
    return bool(root) and root[-1][0].rstrip("/") == "/var/www/shop/shared"


lab("sim-html-nginx-root", "Nginx Wrong Document Root",
    "The shop answers with the default 'Welcome to nginx' page. The release is in /var/www/shop/current/public and the uploaded "
    "assets in /var/www/shop/shared/assets. Serve both, and show the site's own 404.html for missing pages.",
    {_NG: """server {
    listen 80;
    server_name shop.example.com;
    root /usr/share/nginx/html;
    index index.html;

    location / {
        try_files $uri $uri/ =404;
    }

    location /assets/ {
        expires 7d;
    }
}
"""},
    {_NG: [("root /usr/share/nginx/html;", "root /var/www/shop/current/public;\n    error_page 404 /404.html;"),
           ("        expires 7d;\n", "        alias /var/www/shop/shared/assets/;\n        expires 7d;\n")]},
    [("Pages are served from the current release", _NG, _docroot, "the root directive", "set root /var/www/shop/current/public;"),
     ("/assets/ is served from the shared assets directory", _NG, _asset_dir, "the difference between alias and root inside a location",
      "add alias /var/www/shop/shared/assets/; to location /assets/"),
     ("Missing pages get the site's 404.html", _NG, lambda f: ["404", "/404.html"] in _values(_server(f), "error_page"), "the error_page directive",
      "add error_page 404 /404.html; to the server block")],
    "root appends the request path to a directory; alias replaces the location prefix with it.",
    evidence={"logs/tree.txt": "/var/www/shop/current/public/index.html\n/var/www/shop/current/public/404.html\n/var/www/shop/shared/assets/app.css\n/var/www/shop/shared/assets/hero.jpg\n",
              "logs/access.log": "GET /                200  \"Welcome to nginx!\"\nGET /assets/app.css  404\n"},
    keep=[("the server keeps its name, port and try_files", lambda f: ["shop.example.com"] in _values(_server(f), "server_name") and ["80"] in _values(_server(f), "listen")
           and _values(_location(_server(f), "/"), "try_files"))])

# ── Terraform clone against vCenter ──────────────────────────────────────────
_TF = "iac/vsphere-vm.tf"


def hcl(text: str) -> dict:
    """{(block type, *labels): {attribute or nested block key: value}}; values are space-joined tokens."""
    stripped = re.sub(r'("(?:\\.|[^"\\\n])*")|#[^\n]*', lambda m: m.group(1) or "", text)
    toks = Java(stripped).toks

    def body(i: int, end: int) -> dict:
        out: dict = {}
        while i < end:
            head = [toks[i]]
            i += 1
            while toks[i] not in ("=", "{"):
                head.append(toks[i].strip('"'))
                i += 1
            if toks[i] == "{":
                j = close_of(toks, i)
                key, value, i = tuple(head), body(i + 1, j), j + 1
            else:
                key, i = head[0], i + 1
                start = i
                i = close_of(toks, i) + 1 if toks[i] in ("[", "{") else i + 1
                while i < end and toks[i] == ".":
                    i += 2
                value = " ".join(toks[start:i]).replace(" . ", ".")
            if key in out:
                raise ValueError(f"duplicate {key}")
            out[key] = value
        return out

    return body(0, len(toks))


def _data(f, kind, label):
    return hcl(f.text(_TF)).get(("data", kind, label), {})


def _named(kind, label, name):
    return lambda f: _data(f, kind, label).get("name") == f'"{name}"'


def _wired(f):
    doc = hcl(f.text(_TF))
    vm = doc.get(("resource", "vsphere_virtual_machine", "app"), {})
    lookups = [("vsphere_resource_pool", "pool"), ("vsphere_datastore", "ds"), ("vsphere_network", "net"), ("vsphere_virtual_machine", "template")]
    return (all(doc.get(("data", k, n), {}).get("datacenter_id") == "data.vsphere_datacenter.dc.id" for k, n in lookups)
            and vm.get("name") == '"app-01"' and vm.get("num_cpus") == "4" and vm.get("memory") == "8192"
            and vm.get("resource_pool_id") == "data.vsphere_resource_pool.pool.id" and vm.get("datastore_id") == "data.vsphere_datastore.ds.id"
            and vm.get(("network_interface",), {}).get("network_id") == "data.vsphere_network.net.id"
            and vm.get(("clone",), {}).get("template_uuid") == "data.vsphere_virtual_machine.template.id")


def _lookup(kind, label, name):
    scope = "" if kind == "vsphere_datacenter" else "  datacenter_id = data.vsphere_datacenter.dc.id\n"
    return f'data "{kind}" "{label}" {{\n  name          = "{name}"\n{scope}}}\n\n'


_TF_BAD = (_lookup("vsphere_datacenter", "dc", "Datacenter1") + _lookup("vsphere_resource_pool", "pool", "Cluster1/Resources")
           + _lookup("vsphere_datastore", "ds", "datastore1") + _lookup("vsphere_network", "net", "VM Network")
           + _lookup("vsphere_virtual_machine", "template", "ubuntu-template") + """resource "vsphere_virtual_machine" "app" {
  name             = "app-01"
  resource_pool_id = data.vsphere_resource_pool.pool.id
  datastore_id     = data.vsphere_datastore.ds.id
  num_cpus         = 4
  memory           = 8192

  network_interface {
    network_id = data.vsphere_network.net.id
  }

  disk {
    label = "disk0"
    size  = 100
  }

  clone {
    template_uuid = data.vsphere_virtual_machine.template.id
  }
}
""")
_TF_NAMES = [('"Datacenter1"', '"DC-East"'), ('"Cluster1/Resources"', '"Prod-Cluster/Resources"'), ('"datastore1"', '"vsan-prod-01"'),
             ('"VM Network"', '"VLAN110-Prod-App"'), ('"ubuntu-template"', '"tpl-rhel9-golden"')]

lab("terraform-vmware-vm-clone-from-template", "Terraform → VMware: VM Clone Plan Targets the Wrong vSphere Objects",
    "terraform plan fails in the vSphere data-source lookups: iac/vsphere-vm.tf (/root/iac/vsphere-vm.tf on the runner) names objects "
    "that do not exist. Clone app-01 in the production datacenter and cluster, from the current RHEL 9 golden template, onto "
    "production storage with room for its 100 GB disk, on the production application network.",
    {_TF: _TF_BAD}, {_TF: _TF_NAMES},
    [("The datacenter is the production datacenter", _TF, _named("vsphere_datacenter", "dc", "DC-East"), "data.vsphere_datacenter.dc against the inventory",
      'set name = "DC-East" in data "vsphere_datacenter" "dc"'),
     ("The resource pool is the production cluster's root pool", _TF, _named("vsphere_resource_pool", "pool", "Prod-Cluster/Resources"),
      "the cluster listed under the production datacenter", 'set name = "Prod-Cluster/Resources" in data "vsphere_resource_pool" "pool"'),
     ("The datastore is production storage with enough free space", _TF, _named("vsphere_datastore", "ds", "vsan-prod-01"),
      "role and free space of each datastore", 'set name = "vsan-prod-01" in data "vsphere_datastore" "ds"'),
     ("The network is the production application port group", _TF, _named("vsphere_network", "net", "VLAN110-Prod-App"),
      "the port groups and their purpose", 'set name = "VLAN110-Prod-App" in data "vsphere_network" "net"'),
     ("The clone source is the current RHEL 9 golden template", _TF, _named("vsphere_virtual_machine", "template", "tpl-rhel9-golden"),
      "which templates are current and which retired", 'set name = "tpl-rhel9-golden" in data "vsphere_virtual_machine" "template"')],
    "vSphere data sources look objects up by exact name within a datacenter; take the names from the inventory, not from defaults.",
    evidence={"logs/terraform-plan.log": "Error: error fetching datacenter: datacenter 'Datacenter1' not found\n  with data.vsphere_datacenter.dc,\n  on vsphere-vm.tf line 1\n",
              "inventory/vcenter.txt": """DATACENTERS
  DC-East     production
  DC-Lab      test only

CLUSTERS (resource pool path: <cluster>/Resources)
  DC-East   Prod-Cluster
  DC-Lab    Lab-Cluster

DATASTORES (DC-East)
  vsan-prod-01     role: production   free: 3.8 TB
  nfs-prod-arch    role: archive      free: 9.0 TB
  local-esx01      role: scratch      free: 60 GB

PORT GROUPS (DC-East)
  VLAN110-Prod-App     production application servers
  VLAN120-Prod-DB      production databases
  VLAN900-Quarantine   isolation

TEMPLATES (DC-East)
  tpl-rhel9-golden     RHEL 9    current
  tpl-rhel8-golden     RHEL 8    retired
  tpl-rhel9-beta       RHEL 9    unapproved test build
"""},
    keep=[("app-01 keeps its size and is still built from the five data sources", _wired)])
