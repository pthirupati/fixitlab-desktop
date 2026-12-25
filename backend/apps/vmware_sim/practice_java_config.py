"""Java labs whose fault is in Spring configuration, JVM options, logging or deployment files."""

from __future__ import annotations

import re

from .practice_java_kit import GB, MB, Lab, Task, as_list, docs, flat, millis, num, shell_words, size

YML = "src/main/resources/application.yml"
JVM = "jvm.options"
LABS: list = []


def lab(slug, title, ticket, files, fix, tasks, concept, evidence=None, keep=()):
    LABS.append(Lab(slug, title, ticket, files, fix, tuple(Task(*t) for t in tasks), concept, evidence or {}, tuple(keep)))


def y(f, key, default=None):
    return f.yml(YML).get(key, default)


def between(value, low, high) -> bool:
    return value is not None and low <= value <= high


# ── actuator health ──────────────────────────────────────────────────────────
def _readiness(f):
    inc = [s.replace("-", "").lower() for s in as_list(y(f, "management.endpoint.health.group.readiness.include"))]
    return "db" in inc and "legacypayment" not in inc and y(f, "management.endpoint.health.probes.enabled") is True


lab("actuator-health-failing", "Spring Boot Actuator Health Endpoint Returning DOWN",
    "GET /actuator/health answers 503 DOWN. The legacy payment service was switched off last week, but its health indicator is "
    "still active. Turn that indicator off and expose liveness and readiness probes, with readiness following the database.",
    {YML: """server:
  port: 8080
management:
  endpoints:
    web:
      exposure:
        include: health,info
  health:
    legacy-payment:
      enabled: true
legacy:
  payment:
    health-url: http://payments-v1.internal:7000/ping
"""},
    {YML: [("      enabled: true\n", "      enabled: false\n  endpoint:\n    health:\n      probes:\n        enabled: true\n      group:\n        readiness:\n          include: readinessState,db\n")]},
    [("The retired legacy payment indicator no longer counts towards health", YML,
      lambda f: y(f, "management.health.legacypayment.enabled") is False, "the health indicator switches under management.health",
      "set management.health.legacy-payment.enabled to false"),
     ("Liveness and readiness probes are exposed and readiness includes the database", YML, _readiness,
      "management.endpoint.health (singular), which is where probes and groups are configured",
      "set management.endpoint.health.probes.enabled: true and management.endpoint.health.group.readiness.include: readinessState,db")],
    "A health indicator for a dependency that no longer exists keeps the whole application DOWN. Disable that one indicator, not health checking as a whole.",
    evidence={"logs/health.log": "GET /actuator/health 503\n{\"status\":\"DOWN\",\"components\":{\"db\":{\"status\":\"UP\"},\"legacyPayment\":{\"status\":\"DOWN\",\"details\":{\"error\":\"connect timed out: payments-v1.internal:7000\"}}}}\n"},
    keep=[("the database health check and the health endpoint must stay enabled", lambda f: y(f, "management.health.db.enabled", True) is not False
           and y(f, "management.health.defaults.enabled", True) is not False and "health" in as_list(y(f, "management.endpoints.web.exposure.include")))])

# ── GC pauses ────────────────────────────────────────────────────────────────
_GC = ("UseParallelGC", "UseG1GC", "UseZGC", "UseSerialGC", "UseShenandoahGC")


def _collector(j):
    return [g for g in _GC if j.flag(g) is True]


def _pause(f):
    j = f.jvm()
    if _collector(j) == ["UseZGC"]:
        return True
    return _collector(j) == ["UseG1GC"] and between(num(j.flag("MaxGCPauseMillis") or 0), 50, 250)


lab("gc-pause-excessive", "Excessive GC Pauses Causing Request Latency Spikes",
    "p99 latency spikes to several seconds. The GC log shows long Full GC pauses. The service runs on an 8 GB host, keeps about "
    "900 MB of live objects, and must keep pauses near 200 ms or less.",
    {JVM: "-Xms256m\n-Xmx512m\n-XX:+UseParallelGC\n-Xlog:gc*:file=/var/log/app/gc.log:time,uptime\n-Dfile.encoding=UTF-8\n"},
    {JVM: [("-Xms256m\n-Xmx512m\n-XX:+UseParallelGC\n", "-Xms3g\n-Xmx3g\n-XX:+UseG1GC\n-XX:MaxGCPauseMillis=200\n")]},
    [("A low-pause collector is selected with a pause goal of at most 250 ms", JVM, _pause,
      "which collector is selected; ParallelGC optimises throughput, not pause length",
      "replace -XX:+UseParallelGC with -XX:+UseG1GC and add -XX:MaxGCPauseMillis=200"),
     ("The heap is fixed at a size between 2 and 6 GB", JVM,
      lambda f: between(f.jvm().heap("Xmx"), 2 * GB, 6 * GB) and f.jvm().heap("Xms") == f.jvm().heap("Xmx"),
      "the initial and maximum heap compared with the 900 MB live set", "set -Xms3g and -Xmx3g")],
    "A heap barely larger than the live set forces constant full collections. Size the heap well above the live set and pick a collector with a pause-time goal.",
    evidence={"logs/gc.log": "[812.4s] GC(911) Pause Full (Ergonomics) 498M->461M(512M) 2874.331ms\n[816.9s] GC(912) Pause Full (Ergonomics) 505M->463M(512M) 3012.008ms\n"},
    keep=[("GC logging must stay on", lambda f: f.jvm().starting("-Xlog:gc"))])

# ── direct buffers ───────────────────────────────────────────────────────────
_NIO = "src/main/java/com/example/io/ChunkReader.java"


def _reuse(f):
    j = f.java(_NIO)
    body = j.body("read")
    if "allocateDirect" in body:
        head = re.split(r"\b(?:while|for|do)\b", body)[0]
        if "allocateDirect" not in head or "allocateDirect" in body[len(head):]:
            return False
    return bool(j.has(r"allocate(?:Direct)? \(") and re.search(r"\. (?:clear|compact) \( \)", body))


lab("java-direct-buffer-oom", "OutOfMemoryError: Direct Buffer Memory (Off-Heap Leak)",
    "The file service dies with 'OutOfMemoryError: Direct buffer memory'. The container can spare at most 1 GB for direct "
    "buffers. Cap direct memory between 256 MB and 1 GB, let the JVM reclaim unused buffers, and stop allocating one per chunk.",
    {JVM: "-Xmx2g\n-XX:+UseG1GC\n-XX:+DisableExplicitGC\n",
     _NIO: """package com.example.io;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;

public class ChunkReader {
    private static final int CHUNK = 1024 * 1024;

    public long read(FileChannel channel) throws IOException {
        long total = 0;
        while (true) {
            ByteBuffer buffer = ByteBuffer.allocateDirect(CHUNK);
            int n = channel.read(buffer);
            if (n < 0) {
                return total;
            }
            total += n;
        }
    }
}
"""},
    {JVM: [("-XX:+DisableExplicitGC\n", "-XX:MaxDirectMemorySize=512m\n")],
     _NIO: [("        while (true) {\n            ByteBuffer buffer = ByteBuffer.allocateDirect(CHUNK);\n",
             "        ByteBuffer buffer = ByteBuffer.allocateDirect(CHUNK);\n        while (true) {\n            buffer.clear();\n")]},
    [("Direct memory is capped between 256 MB and 1 GB", JVM, lambda f: between(size(f.jvm().flag("MaxDirectMemorySize") or 0), 256 * MB, GB),
      "the direct-memory limit option, which is missing", "add -XX:MaxDirectMemorySize=512m"),
     ("Explicit GC, which NIO uses to reclaim direct buffers, is not disabled", JVM, lambda f: f.jvm().flag("DisableExplicitGC") is not True,
      "a flag that stops System.gc() from doing anything", "remove -XX:+DisableExplicitGC"),
     ("One buffer is allocated once and reused for every chunk", _NIO, _reuse, "where allocateDirect is called relative to the loop",
      "move ByteBuffer.allocateDirect(CHUNK) above the while loop and call buffer.clear() at the start of each pass")],
    "Direct buffers are freed only when their small heap objects are collected. Allocating in a loop, with explicit GC disabled, exhausts native memory.",
    evidence={"logs/app.log": "java.lang.OutOfMemoryError: Cannot reserve 1048576 bytes of direct buffer memory (allocated: 1073741824, limit: 1073741824)\n  at java.nio.ByteBuffer.allocateDirect\n  at com.example.io.ChunkReader.read(ChunkReader.java:14)\n"},
    keep=[("the heap setting and the read loop must remain", lambda f: f.jvm().heap("Xmx") == 2 * GB and f.java(_NIO).has(r"channel \. read \("))])

# ── keystore password ────────────────────────────────────────────────────────
lab("java-keystore-wrong-password", "TLS Keystore Password Wrong — Server Won't Start HTTPS",
    "The HTTPS connector fails with 'keystore password was incorrect'. The correct password is injected by the platform as the "
    "environment variable KEYSTORE_PASSWORD; passwords must not be written in the file. Check the store type and key alias too.",
    {YML: """server:
  port: 8443
  ssl:
    enabled: true
    key-store: file:/app/certs/server.p12
    key-store-password: changeit
    key-store-type: JKS
    key-alias: tomcat
"""},
    {YML: [("password: changeit", "password: ${KEYSTORE_PASSWORD}"), ("type: JKS", "type: PKCS12"), ("alias: tomcat", "alias: payments-tls")]},
    [("The keystore password comes from KEYSTORE_PASSWORD", YML, lambda f: y(f, "server.ssl.keystorepassword") == "${KEYSTORE_PASSWORD}",
      "server.ssl.key-store-password and the ${...} placeholder syntax", "set server.ssl.key-store-password: ${KEYSTORE_PASSWORD}"),
     ("The store type matches the keystore file", YML, lambda f: str(y(f, "server.ssl.keystoretype")).upper() == "PKCS12",
      "the 'Keystore type' line of the keytool listing", "set server.ssl.key-store-type: PKCS12"),
     ("The key alias names the private key that exists", YML, lambda f: y(f, "server.ssl.keyalias") == "payments-tls",
      "the alias names in the keytool listing", "set server.ssl.key-alias: payments-tls")],
    "Password, store type and alias must all match the keystore on disk. Secrets belong in the environment, not in the configuration file.",
    evidence={"logs/startup.log": "java.io.IOException: keystore password was incorrect\nCaused by: java.security.UnrecoverableKeyException: failed to decrypt safe contents entry\n",
              "logs/keytool-list.txt": "$ keytool -list -keystore /app/certs/server.p12 -storepass \"$KEYSTORE_PASSWORD\"\nKeystore type: PKCS12\nYour keystore contains 1 entry\npayments-tls, 12 Mar 2026, PrivateKeyEntry\n"},
    keep=[("TLS must stay enabled on 8443 with the same keystore", lambda f: y(f, "server.ssl.enabled") is True and y(f, "server.port") == 8443
           and y(f, "server.ssl.keystore") == "file:/app/certs/server.p12")])

# ── TLS protocols ────────────────────────────────────────────────────────────
_SEC = "conf/java.security.override"


def _ciphers(f):
    c = as_list(y(f, "server.ssl.ciphers"))
    return bool(c) and all("GCM" in s or "CHACHA20" in s for s in c)


lab("java-ssl-protocol-disabled", "TLSv1.0/1.1 Still Enabled — Harden the TLS Protocols",
    "A scan reports TLS 1.0/1.1 and CBC cipher suites on port 8443. Serve only TLS 1.2 and 1.3 with authenticated-encryption "
    "(GCM or ChaCha20) suites, and disable TLSv1 and TLSv1.1 for the JVM's outbound connections too.",
    {YML: """server:
  port: 8443
  ssl:
    enabled: true
    key-store: file:/app/certs/server.p12
    key-store-password: ${KEYSTORE_PASSWORD}
    ciphers: TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA,TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,TLS_AES_256_GCM_SHA384
""", _SEC: "# merged into the JVM security properties at start\njdk.tls.disabledAlgorithms=SSLv3, RC4, DES, MD5withRSA\n"},
    {YML: [("    ciphers: TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA,", "    enabled-protocols: TLSv1.2,TLSv1.3\n    ciphers: ")],
     _SEC: [("=SSLv3, ", "=SSLv3, TLSv1, TLSv1.1, ")]},
    [("The connector enables exactly TLS 1.2 and 1.3", YML, lambda f: sorted(as_list(y(f, "server.ssl.enabledprotocols"))) == ["TLSv1.2", "TLSv1.3"],
      "server.ssl.enabled-protocols, which is not set", "add server.ssl.enabled-protocols: TLSv1.2,TLSv1.3"),
     ("Only GCM or ChaCha20 cipher suites are offered", YML, _ciphers, "the CBC suite in server.ssl.ciphers",
      "remove TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA from server.ssl.ciphers"),
     ("TLSv1 and TLSv1.1 are disabled JVM-wide", _SEC, lambda f: {"TLSv1", "TLSv1.1"} <= set(as_list(f.props(_SEC).get("jdk.tls.disabledalgorithms"))),
      "the jdk.tls.disabledAlgorithms list", "add TLSv1 and TLSv1.1 to jdk.tls.disabledAlgorithms")],
    "The connector setting protects inbound traffic; jdk.tls.disabledAlgorithms also covers clients inside the JVM.",
    evidence={"logs/scan.txt": "8443/tcp  TLSv1.0 offered\n8443/tcp  TLSv1.1 offered\n8443/tcp  weak suite TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA\n"},
    keep=[("TLS stays enabled and the earlier disabled algorithms stay disabled", lambda f: y(f, "server.ssl.enabled") is True
           and {"SSLv3", "RC4", "DES", "MD5withRSA"} <= set(as_list(f.props(_SEC).get("jdk.tls.disabledalgorithms"))))])

# ── expired truststore ───────────────────────────────────────────────────────
_TS = "spring.ssl.bundle.jks.partner.truststore."
lab("java-truststore-expired-cert", "Expired CA in Truststore Breaks Outbound TLS",
    "Calls to the partner API fail with CertificateExpiredException. A new truststore has already been delivered. Point the "
    "partner bundle at it, and undo the emergency change that switched hostname verification off.",
    {YML: """spring:
  ssl:
    bundle:
      jks:
        partner:
          truststore:
            location: file:/app/certs/truststore-2019.p12
            password: ${TRUSTSTORE_PASSWORD}
            type: PKCS12
partner:
  client:
    ssl-bundle: partner
    verify-hostname: false
"""},
    {YML: [("truststore-2019.p12", "truststore-2026.p12"), ("verify-hostname: false", "verify-hostname: true")]},
    [("The partner bundle uses the truststore that holds a valid CA for the partner", YML,
      lambda f: y(f, _TS + "location") == "file:/app/certs/truststore-2026.p12",
      "which store in the certificate report has an unexpired CA that issued the partner certificate", "set the truststore location to file:/app/certs/truststore-2026.p12"),
     ("Hostname verification is on again", YML, lambda f: y(f, "partner.client.verifyhostname", True) is True,
      "partner.client", "set partner.client.verify-hostname: true")],
    "An expired trust anchor must be replaced. Disabling verification hides the error and removes the protection.",
    evidence={"logs/client.log": "javax.net.ssl.SSLHandshakeException: PKIX path validation failed: java.security.cert.CertPathValidatorException: validity check failed\nCaused by: java.security.cert.CertificateExpiredException: NotAfter: Sat Nov 30 00:00:00 UTC 2024\n",
              "logs/certificate-report.txt": "partner certificate issuer: CN=Partner Root G2\n/app/certs/truststore-2019.p12     CN=Partner Root G1     expired 2024-11-30\n/app/certs/truststore-2026.p12     CN=Partner Root G2     valid until 2034-06-01\n/app/certs/truststore-staging.p12  CN=Staging Test Root   valid until 2030-01-01\n"},
    keep=[("the bundle keeps its type and environment-provided password", lambda f: y(f, _TS + "password") == "${TRUSTSTORE_PASSWORD}"
           and y(f, _TS + "type") == "PKCS12" and y(f, "partner.client.sslbundle") == "partner")])

# ── untrusted chain ──────────────────────────────────────────────────────────
_PEM = "src/main/resources/certs/payments-ca.pem"
_ROOT_B64 = "TUlJQmZ6Q0NBU2FnQXdJQkFnSVVSWGhoYlhCc1pWSnZiM1JEUVRJd01qWXdDZ1lJ"
_INT_B64 = "TUlJQmtqQ0NBVG1nQXdJQkFnSVVSWGhoYlhCc1pVbHpjM1ZwYm1kRFFUSXdNall3"


def _pem(body: str, label: str) -> str:
    return f"# {label}\n-----BEGIN CERTIFICATE-----\n{body}\n-----END CERTIFICATE-----\n"


def _blocks(text):
    return ["".join(b.split()) for b in re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", text, re.S)]


lab("ssl-handshake-failed", "SSL Handshake Failure — Untrusted Certificate Chain",
    "HTTPS calls to payments.acme.internal fail with 'PKIX path building failed': the server's chain ends at an internal CA "
    "the client does not trust. Add the Acme root CA to the application's PEM trust file and make the client use that bundle.",
    {_PEM: _pem("TUlJQlZqQ0NBUDJnQXdJQkFnSVVUMnhrVkdWemRFTkJNakF4T1RBS0JnZ3Foa2pP", "CN=Old Proxy CA"),
     YML: """spring:
  ssl:
    bundle:
      pem:
        payments:
          truststore:
            certificate: classpath:certs/payments-ca.pem
payments:
  url: https://payments.acme.internal
  client:
    ssl-bundle: default
"""},
    {_PEM: [("-----END CERTIFICATE-----\n", "-----END CERTIFICATE-----\n" + _pem(_ROOT_B64, "CN=Acme Root CA"))],
     YML: [("ssl-bundle: default", "ssl-bundle: payments")]},
    [("The trust file contains the Acme root CA certificate", _PEM, lambda f: _ROOT_B64 in _blocks(f.text(_PEM)),
      "which certificate is self-signed in the chain report; the CA distribution file has its PEM block",
      "append the certificate block from ca-distribution/acme-root.pem to " + _PEM),
     ("The payments client uses the payments trust bundle", YML, lambda f: y(f, "payments.client.sslbundle") == "payments",
      "the bundle name the client is told to use", "set payments.client.ssl-bundle: payments")],
    "A client trusts a chain only if it ends at a certificate in its trust store, and only for the bundle it actually uses.",
    evidence={"logs/client.log": "javax.net.ssl.SSLHandshakeException: PKIX path building failed: unable to find valid certification path to requested target\n",
              "logs/chain.txt": "$ openssl s_client -connect payments.acme.internal:443\n 0 s:CN=payments.acme.internal   i:CN=Acme Issuing CA\n 1 s:CN=Acme Issuing CA          i:CN=Acme Root CA\nVerify error: unable to get local issuer certificate\n",
              "ca-distribution/acme-root.pem": _pem(_ROOT_B64, "CN=Acme Root CA (self-signed, published by the security team)"),
              "ca-distribution/staging-root.pem": _pem(_INT_B64, "CN=Acme Staging Root (test environments only)")},
    keep=[("the existing certificate and the HTTPS URL must remain, and staging CAs must not be trusted", lambda f: len(_blocks(f.text(_PEM))) >= 1
           and _INT_B64 not in _blocks(f.text(_PEM)) and y(f, "payments.url") == "https://payments.acme.internal"
           and y(f, "spring.ssl.bundle.pem.payments.truststore.certificate") == "classpath:certs/payments-ca.pem"
           and not any("trustall" in k for k in f.yml(YML)))])

# ── heap OOM ─────────────────────────────────────────────────────────────────
_REQ = "src/main/java/com/example/web/RequestHistory.java"


def _bounded(f):
    j = f.java(_REQ)
    if not j.has(r"\. (?:add|addLast|offer|push) \("):
        return True
    return j.has(r"(?:while|if) \( (?:this \. )?history \. size \( \) (?:>|>=) \w+ \) \{? (?:this \. )?history \. (?:removeFirst|pollFirst|poll|remove) \( 0? ?\)")


lab("jvm-heap-oom", "OutOfMemoryError: Java Heap Space Under Load",
    "The API runs out of heap under load. The container has 4 GB. Give the heap 1 to 3 GB, write a heap dump to /var/dumps on "
    "the next OutOfMemoryError, and stop the request history growing without limit (the newest 1000 entries are enough).",
    {JVM: "-Xmx256m\n-XX:+UseG1GC\n",
     _REQ: """package com.example.web;

import java.util.ArrayDeque;
import java.util.Deque;

public class RequestHistory {
    private static final int LIMIT = 1000;
    private final Deque<Request> history = new ArrayDeque<>();

    public synchronized void record(Request request) {
        history.addLast(request);
    }

    public synchronized Request latest() {
        return history.peekLast();
    }
}
"""},
    {JVM: [("-Xmx256m\n", "-Xmx2g\n-XX:+HeapDumpOnOutOfMemoryError\n-XX:HeapDumpPath=/var/dumps\n")],
     _REQ: [("        history.addLast(request);\n", "        history.addLast(request);\n        while (history.size() > LIMIT) {\n            history.removeFirst();\n        }\n")]},
    [("The maximum heap is between 1 and 3 GB", JVM, lambda f: between(f.jvm().heap("Xmx"), GB, 3 * GB), "-Xmx against the container size", "set -Xmx2g"),
     ("A heap dump is written to /var/dumps on OutOfMemoryError", JVM,
      lambda f: f.jvm().flag("HeapDumpOnOutOfMemoryError") is True and str(f.jvm().flag("HeapDumpPath")).startswith("/var/dumps"),
      "the two HeapDump options", "add -XX:+HeapDumpOnOutOfMemoryError and -XX:HeapDumpPath=/var/dumps"),
     ("The request history is bounded", _REQ, _bounded, "what record() adds and what it never removes",
      "after history.addLast(request), add: while (history.size() > LIMIT) { history.removeFirst(); }")],
    "A bigger heap only delays a leak. Bound the collection, and keep the dump option so the next problem can be diagnosed.",
    evidence={"logs/app.log": "java.lang.OutOfMemoryError: Java heap space\n  at com.example.web.RequestHistory.record(RequestHistory.java:11)\n",
              "logs/histogram.txt": " num   #instances     #bytes  class name\n   1:     1843201  176947296  com.example.web.Request\n"},
    keep=[("record() and latest() must still work on the history", lambda f: "history" in f.java(_REQ).body("record")
           and "history . peekLast ( )" in f.java(_REQ).body("latest"))])

# ── metaspace ────────────────────────────────────────────────────────────────
_PLUG = "src/main/java/com/example/plugin/PluginRunner.java"
lab("jvm-metaspace-oom", "OutOfMemoryError: Metaspace From Classloader Leak",
    "After a few dozen plugin reloads the service fails with 'OutOfMemoryError: Metaspace'. Cap Metaspace between 256 and "
    "512 MB, close each plugin class loader after use, and stop keeping loaded classes in a static cache.",
    {JVM: "-Xmx1g\n-XX:+UseG1GC\n",
     _PLUG: """package com.example.plugin;

import java.net.URL;
import java.net.URLClassLoader;
import java.util.ArrayList;
import java.util.List;

public class PluginRunner {
    private static final List<Class<?>> LOADED = new ArrayList<>();

    public void run(URL jar) throws Exception {
        URLClassLoader loader = new URLClassLoader(new URL[] {jar});
        Class<?> type = loader.loadClass("plugin.Main");
        LOADED.add(type);
        Runnable task = (Runnable) type.getDeclaredConstructor().newInstance();
        task.run();
    }
}
"""},
    {JVM: [("-Xmx1g\n", "-Xmx1g\n-XX:MaxMetaspaceSize=384m\n")],
     _PLUG: [("    private static final List<Class<?>> LOADED = new ArrayList<>();\n\n", ""),
             ("        URLClassLoader loader = new URLClassLoader(new URL[] {jar});\n        Class<?> type = loader.loadClass(\"plugin.Main\");\n        LOADED.add(type);\n        Runnable task = (Runnable) type.getDeclaredConstructor().newInstance();\n        task.run();\n",
              "        try (URLClassLoader loader = new URLClassLoader(new URL[] {jar})) {\n            Class<?> type = loader.loadClass(\"plugin.Main\");\n            Runnable task = (Runnable) type.getDeclaredConstructor().newInstance();\n            task.run();\n        }\n"),
             ("import java.util.ArrayList;\nimport java.util.List;\n", "")]},
    [("Metaspace is capped between 256 and 512 MB", JVM, lambda f: between(size(f.jvm().flag("MaxMetaspaceSize") or 0), 256 * MB, 512 * MB),
      "the Metaspace limit option", "add -XX:MaxMetaspaceSize=384m"),
     ("Each URLClassLoader is closed after use", _PLUG,
      lambda f: f.java(_PLUG).has(r"try \( (?:final )?(?:URLClassLoader|var) \w+ = new URLClassLoader") or f.java(_PLUG).has(r"finally \{ (?:if \( loader != null \) \{? )?loader \. close \( \)"),
      "URLClassLoader is AutoCloseable", "declare the loader in try-with-resources: try (URLClassLoader loader = new URLClassLoader(new URL[] {jar})) { ... }"),
     ("No static collection keeps loaded classes alive", _PLUG, lambda f: not f.java(_PLUG).has(r"static [^;(]*(?:List|Map|Set|Collection) < [^;]*Class\b"),
      "the static field that holds Class objects; a class keeps its whole loader reachable", "delete the LOADED field, its add() call and the unused imports")],
    "A class loader can be unloaded only when neither it nor any of its classes is reachable.",
    evidence={"logs/app.log": "java.lang.OutOfMemoryError: Metaspace\n  at java.net.URLClassLoader.defineClass\n",
              "logs/classloaders.txt": "$ jcmd 1 VM.classloader_stats\nClassLoader           Classes  ChunkSz\njava.net.URLClassLoader x 74   31080    248 MB\n"},
    keep=[("the plugin must still be loaded and run", lambda f: f.java(_PLUG).has(r'loadClass \( "plugin.Main" \)') and f.java(_PLUG).has(r"\. run \( \)"))])

# ── container OOMKilled ──────────────────────────────────────────────────────
_DEP = "k8s/deployment.yaml"


def _container(f):
    return f.doc(_DEP)["spec"]["template"]["spec"]["containers"][0]


lab("sim-java-oom", "Container OOMKilled — JVM Heap Larger Than the cgroup Limit",
    "The pod is OOMKilled (exit 137) although Java never throws OutOfMemoryError. Its limit is 2Gi and must stay 2Gi. Let the "
    "JVM size its heap from the container limit (50 to 75 percent) and reserve the full limit as the memory request.",
    {JVM: "-Xms4g\n-Xmx4g\n-XX:-UseContainerSupport\n-XX:+UseG1GC\n-XX:+ExitOnOutOfMemoryError\n",
     _DEP: """apiVersion: apps/v1
kind: Deployment
metadata:
  name: catalog
spec:
  replicas: 2
  selector:
    matchLabels: {app: catalog}
  template:
    metadata:
      labels: {app: catalog}
    spec:
      containers:
      - name: catalog
        image: registry.example.com/catalog:3.4.1
        resources:
          requests:
            memory: 512Mi
          limits:
            memory: 2Gi
"""},
    {JVM: [("-Xms4g\n-Xmx4g\n-XX:-UseContainerSupport\n", "-XX:MaxRAMPercentage=65\n")], _DEP: [("memory: 512Mi", "memory: 2Gi")]},
    [("The heap is a share (50 to 75 percent) of the container limit, with no fixed -Xms/-Xmx", JVM,
      lambda f: f.jvm().heap("Xmx") is None and f.jvm().heap("Xms") is None and between(num(f.jvm().flag("MaxRAMPercentage") or 0), 50, 75),
      "the fixed heap sizes and the MaxRAMPercentage option", "remove -Xms4g and -Xmx4g and add -XX:MaxRAMPercentage=65"),
     ("Container awareness is not switched off", JVM, lambda f: f.jvm().flag("UseContainerSupport") is not False,
      "a flag that makes the JVM size itself from the host", "remove -XX:-UseContainerSupport"),
     ("The memory request equals the 2Gi limit", _DEP, lambda f: _container(f)["resources"]["requests"]["memory"] == "2Gi",
      "resources.requests.memory", "set resources.requests.memory: 2Gi")],
    "The kernel kills a container whose total memory passes the limit, including memory outside the heap. Leave headroom above the heap.",
    evidence={"logs/kubectl-describe.txt": "Last State:  Terminated\n  Reason:    OOMKilled\n  Exit Code: 137\n"},
    keep=[("the limit stays 2Gi and the JVM still exits on a heap OOM", lambda f: _container(f)["resources"]["limits"]["memory"] == "2Gi"
           and f.jvm().flag("ExitOnOutOfMemoryError") is True and _container(f)["image"] == "registry.example.com/catalog:3.4.1")])


# ── startup probe ────────────────────────────────────────────────────────────
def _probe(f, name):
    return _container(f)[name]


def _budget(f):
    p = _probe(f, "startupProbe")
    total = p.get("initialDelaySeconds", 0) + p.get("periodSeconds", 10) * p.get("failureThreshold", 3)
    return 60 <= total <= 300


lab("container-startup-probe", "Spring Boot Pod Killed by an Aggressive Startup Probe",
    "New pods restart in a loop. A cold start takes up to 60 seconds but the startup probe gives up after about 9. Allow at "
    "least 60 seconds (no more than 5 minutes), and point liveness and readiness at their own actuator probe paths.",
    {_DEP: """apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders
spec:
  replicas: 3
  selector:
    matchLabels: {app: orders}
  template:
    metadata:
      labels: {app: orders}
    spec:
      containers:
      - name: orders
        image: registry.example.com/orders:2.0.3
        startupProbe:
          httpGet: {path: /actuator/health, port: 8080}
          periodSeconds: 3
          failureThreshold: 3
        livenessProbe:
          httpGet: {path: /actuator/health, port: 8080}
          periodSeconds: 10
        readinessProbe:
          httpGet: {path: /actuator/health, port: 8080}
          periodSeconds: 5
"""},
    {_DEP: [("periodSeconds: 3\n          failureThreshold: 3", "periodSeconds: 5\n          failureThreshold: 24"),
            ("livenessProbe:\n          httpGet: {path: /actuator/health,", "livenessProbe:\n          httpGet: {path: /actuator/health/liveness,"),
            ("readinessProbe:\n          httpGet: {path: /actuator/health,", "readinessProbe:\n          httpGet: {path: /actuator/health/readiness,")]},
    [("The startup probe allows between 60 and 300 seconds", _DEP, _budget, "failureThreshold multiplied by periodSeconds",
      "set periodSeconds: 5 and failureThreshold: 24 on startupProbe"),
     ("Liveness and readiness use their own probe paths", _DEP,
      lambda f: _probe(f, "livenessProbe")["httpGet"]["path"] == "/actuator/health/liveness" and _probe(f, "readinessProbe")["httpGet"]["path"] == "/actuator/health/readiness",
      "the path of each probe; liveness must not depend on the database",
      "set livenessProbe path /actuator/health/liveness and readinessProbe path /actuator/health/readiness")],
    "The startup probe holds back liveness until the application is up. Its budget must exceed the worst cold start.",
    evidence={"logs/events.txt": "Warning  Unhealthy  Startup probe failed: connection refused\nNormal   Killing    Container orders failed startup probe, will be restarted\n",
              "logs/app.log": "Started OrdersApplication in 41.7 seconds (process running for 43.2)\n"},
    keep=[("all three probes stay, as HTTP checks on port 8080, with the same image", lambda f: all(_probe(f, n)["httpGet"]["port"] == 8080
           for n in ("startupProbe", "livenessProbe", "readinessProbe")) and _container(f)["image"] == "registry.example.com/orders:2.0.3")])

# ── JWT ──────────────────────────────────────────────────────────────────────
lab("jwt-token-expired", "JWT Validation Failing — Clock Skew and Short Expiry",
    "Users are logged out almost at once and some fresh tokens are rejected. Security policy: access tokens live 5 to 60 minutes "
    "and validators allow 30 to 120 seconds of clock skew. The issuer must also match what the identity service puts in tokens.",
    {YML: """security:
  jwt:
    access-token-ttl: 30s
    clock-skew: 0s
    issuer: https://auth.example.com
    secret: ${JWT_SECRET}
    verify-signature: true
"""},
    {YML: [("ttl: 30s", "ttl: 15m"), ("skew: 0s", "skew: 60s"), ("issuer: https://auth.example.com", "issuer: https://id.example.com/realms/shop")]},
    [("Access tokens live between 5 and 60 minutes", YML, lambda f: between(millis(y(f, "security.jwt.accesstokenttl")), 300_000, 3_600_000),
      "security.jwt.access-token-ttl", "set access-token-ttl: 15m"),
     ("Between 30 and 120 seconds of clock skew is tolerated", YML, lambda f: between(millis(y(f, "security.jwt.clockskew")), 30_000, 120_000),
      "security.jwt.clock-skew, and the clock difference in the log", "set clock-skew: 60s"),
     ("The expected issuer matches the tokens", YML, lambda f: y(f, "security.jwt.issuer") == "https://id.example.com/realms/shop",
      "the iss claim of the decoded token", "set issuer: https://id.example.com/realms/shop")],
    "Hosts never agree exactly on the time. A short lifetime with no skew allowance rejects valid tokens.",
    evidence={"logs/auth.log": "JwtValidationException: Jwt expired (server clock is 41s ahead of the identity service)\nJwtValidationException: The iss claim is not valid\n",
              "logs/token.json": "{\"iss\": \"https://id.example.com/realms/shop\", \"sub\": \"u-1001\", \"iat\": 1766574000}\n"},
    keep=[("signature verification and the secret from the environment must stay", lambda f: y(f, "security.jwt.verifysignature") is True
           and y(f, "security.jwt.secret") == "${JWT_SECRET}")])

# ── Kafka ────────────────────────────────────────────────────────────────────
_BROKERS = {"kafka-1.prod.internal:9092", "kafka-2.prod.internal:9092", "kafka-3.prod.internal:9092"}


def _brokers(f):
    v = y(f, "spring.kafka.producer.bootstrapservers", y(f, "spring.kafka.bootstrapservers"))
    got = set(as_list(v))
    return len(got) >= 2 and got <= _BROKERS


def _kp(f, key, default=None):
    return y(f, "spring.kafka.producer.properties." + key, default)


lab("kafka-producer-timeout", "Kafka Producer Timing Out — TimeoutException on send()",
    "send() fails with TimeoutException. The old broker was decommissioned; the cluster is now kafka-1, kafka-2 and kafka-3 "
    "(.prod.internal:9092). Allow at least 15 s per request and 10 s of blocking, keep the delivery timeout consistent, and require acks from all in-sync replicas.",
    {YML: """spring:
  kafka:
    producer:
      bootstrap-servers: kafka-old.prod.internal:9092
      acks: 1
      properties:
        linger.ms: 100
        request.timeout.ms: 500
        delivery.timeout.ms: 600
        max.block.ms: 500
"""},
    {YML: [("kafka-old.prod.internal:9092", "kafka-1.prod.internal:9092,kafka-2.prod.internal:9092,kafka-3.prod.internal:9092"), ("acks: 1", "acks: all"),
           ("request.timeout.ms: 500", "request.timeout.ms: 30000"), ("delivery.timeout.ms: 600", "delivery.timeout.ms: 120000"), ("max.block.ms: 500", "max.block.ms: 60000")]},
    [("The producer bootstraps from the current brokers only", YML, _brokers, "spring.kafka.producer.bootstrap-servers",
      "set bootstrap-servers to kafka-1.prod.internal:9092,kafka-2.prod.internal:9092,kafka-3.prod.internal:9092"),
     ("Request, blocking and delivery timeouts are realistic and consistent", YML,
      lambda f: num(_kp(f, "request.timeout.ms")) >= 15000 and num(_kp(f, "max.block.ms")) >= 10000
      and num(_kp(f, "delivery.timeout.ms")) >= num(_kp(f, "request.timeout.ms")) + num(_kp(f, "linger.ms", 0)),
      "the rule delivery.timeout.ms >= linger.ms + request.timeout.ms", "set request.timeout.ms 30000, delivery.timeout.ms 120000 and max.block.ms 60000"),
     ("The producer waits for all in-sync replicas", YML, lambda f: str(y(f, "spring.kafka.producer.acks")).lower() in ("all", "-1"),
      "spring.kafka.producer.acks", "set acks: all")],
    "Bootstrap addresses must be reachable, and the delivery timeout bounds the whole send including retries.",
    evidence={"logs/app.log": "WARN  NetworkClient - Connection to node -1 (kafka-old.prod.internal/10.0.4.9:9092) could not be established.\norg.apache.kafka.common.errors.TimeoutException: Topic orders not present in metadata after 500 ms.\n"})


# ── Log4j2 ───────────────────────────────────────────────────────────────────
_L4J = "src/main/resources/log4j2.xml"


def _console(f):
    root = f.xml(_L4J)
    for c in root.iterfind("Appenders/Console"):
        p = c.find("PatternLayout")
        pat = (p.get("pattern") or p.findtext("Pattern") or "") if p is not None else ""
        if "%d" in pat and re.search(r"%-?\d*(?:p|level|le)\b", pat) and re.search(r"%(?:m|msg|message)\b", pat):
            yield c.get("name")


def _root_logger(f):
    r = f.xml(_L4J).find("Loggers/Root")
    return r is not None and r.get("level", "").lower() == "info" and any(a.get("ref") in set(_console(f)) for a in r.iterfind("AppenderRef"))


lab("log4j-config-missing", "Missing Log4j2 Configuration — App Logs Nothing",
    "Only errors appear, on stderr, because log4j2.xml is an empty stub. Provide a console appender whose pattern shows time, "
    "level and message, log INFO at the root, and DEBUG for the application package com.example.",
    {_L4J: '<?xml version="1.0" encoding="UTF-8"?>\n<Configuration status="warn">\n  <Appenders>\n  </Appenders>\n  <Loggers>\n  </Loggers>\n</Configuration>\n'},
    {_L4J: [("  <Appenders>\n  </Appenders>\n  <Loggers>\n  </Loggers>\n",
             '  <Appenders>\n    <Console name="stdout" target="SYSTEM_OUT">\n      <PatternLayout pattern="%d{ISO8601} %-5level %logger{36} - %msg%n"/>\n    </Console>\n  </Appenders>\n  <Loggers>\n    <Logger name="com.example" level="debug"/>\n    <Root level="info">\n      <AppenderRef ref="stdout"/>\n    </Root>\n  </Loggers>\n')]},
    [("A console appender prints time, level and message", _L4J, lambda f: any(True for _ in _console(f)), "Appenders: a Console with a PatternLayout",
      'add <Console name="stdout" target="SYSTEM_OUT"> with <PatternLayout pattern="%d{ISO8601} %-5level %logger{36} - %msg%n"/>'),
     ("The root logger is INFO and writes to that appender", _L4J, _root_logger, "Loggers: Root and its AppenderRef",
      'add <Root level="info"><AppenderRef ref="stdout"/></Root>'),
     ("com.example logs at DEBUG", _L4J, lambda f: any(x.get("name") == "com.example" and x.get("level", "").lower() == "debug" for x in f.xml(_L4J).iterfind("Loggers/Logger")),
      "a named Logger element", 'add <Logger name="com.example" level="debug"/>')],
    "Without a usable configuration Log4j2 falls back to printing errors only.",
    evidence={"logs/stderr.log": "ERROR StatusLogger No Root logger was configured, creating default ERROR-level Root logger with Console appender\n"})

# ── Logback rolling ──────────────────────────────────────────────────────────
_LB = "src/main/resources/logback-spring.xml"


def _rolling(f):
    root = f.xml(_LB)
    used = {a.get("ref") for a in root.iterfind("root/appender-ref")}
    for a in root.iterfind("appender"):
        p = a.find("rollingPolicy")
        if a.get("class", "").endswith("RollingFileAppender") and a.get("name") in used and p is not None:
            yield p


def _pattern(f):
    return any("SizeAndTimeBased" in p.get("class", "") and "%d" in p.findtext("fileNamePattern", "") and "%i" in p.findtext("fileNamePattern", "")
               and between(size(p.findtext("maxFileSize", "0")), MB, 200 * MB) for p in _rolling(f))


lab("java-logback-rolling-policy", "Logback Without Rolling Policy Fills the Disk",
    "app.log has grown to 38 GB and filled the disk. Roll the file by day and size (at most 200 MB per file), keep at most 30 "
    "days, and cap the total at 5 GB or less.",
    {_LB: """<configuration>
  <appender name="FILE" class="ch.qos.logback.core.FileAppender">
    <file>/var/log/app/app.log</file>
    <encoder>
      <pattern>%d %-5level %logger - %msg%n</pattern>
    </encoder>
  </appender>
  <root level="INFO">
    <appender-ref ref="FILE"/>
  </root>
</configuration>
"""},
    {_LB: [('class="ch.qos.logback.core.FileAppender">', 'class="ch.qos.logback.core.rolling.RollingFileAppender">'),
           ("    <encoder>", '    <rollingPolicy class="ch.qos.logback.core.rolling.SizeAndTimeBasedRollingPolicy">\n      <fileNamePattern>/var/log/app/app.%d{yyyy-MM-dd}.%i.log.gz</fileNamePattern>\n      <maxFileSize>100MB</maxFileSize>\n      <maxHistory>14</maxHistory>\n      <totalSizeCap>3GB</totalSizeCap>\n    </rollingPolicy>\n    <encoder>')]},
    [("The file rolls by date and size, at most 200 MB each", _LB, _pattern, "the appender class and a SizeAndTimeBasedRollingPolicy with %d and %i",
      "use RollingFileAppender with SizeAndTimeBasedRollingPolicy, fileNamePattern /var/log/app/app.%d{yyyy-MM-dd}.%i.log.gz and maxFileSize 100MB"),
     ("No more than 30 days and 5 GB are kept", _LB,
      lambda f: any(between(int(p.findtext("maxHistory", "0")), 1, 30) and between(size(p.findtext("totalSizeCap", "0")), 200 * MB, 5 * GB) for p in _rolling(f)),
      "maxHistory and totalSizeCap", "set maxHistory 14 and totalSizeCap 3GB")],
    "A plain FileAppender grows forever. Rotation needs a size limit, a retention period and a total cap.",
    evidence={"logs/df.txt": "Filesystem  Size  Used Avail Use% Mounted on\n/dev/vdb     40G   40G     0 100% /var/log\n-rw-r--r-- 1 app app 38G /var/log/app/app.log\n"},
    keep=[("the log stays in /var/log/app/app.log at INFO", lambda f: f.xml(_LB).find("root").get("level") == "INFO"
           and any((a.findtext("file") or "").strip() == "/var/log/app/app.log" for a in f.xml(_LB).iterfind("appender")))])

# ── Hikari ───────────────────────────────────────────────────────────────────
_H = "spring.datasource.hikari."
lab("spring-db-connection-pool", "HikariCP Pool Exhausted — Connection Is Not Available",
    "Requests time out waiting for a database connection: the pool has one connection. PostgreSQL accepts 100 connections "
    "shared by 4 replicas, and a firewall drops connections older than 10 minutes. Callers should give up after 2 to 10 seconds.",
    {YML: """spring:
  datasource:
    url: jdbc:postgresql://db.prod.internal:5432/orders
    username: orders
    password: ${DB_PASSWORD}
    hikari:
      maximum-pool-size: 1
      connection-timeout: 120000
      max-lifetime: 1800000
"""},
    {YML: [("maximum-pool-size: 1\n", "maximum-pool-size: 20\n"), ("connection-timeout: 120000", "connection-timeout: 5000"), ("max-lifetime: 1800000", "max-lifetime: 540000")]},
    [("Each replica has 10 to 25 connections", YML, lambda f: between(num(y(f, _H + "maximumpoolsize")), 10, 25), "100 server connections divided by 4 replicas",
      "set maximum-pool-size: 20"),
     ("Waiting for a connection gives up after 2 to 10 seconds", YML, lambda f: between(millis(y(f, _H + "connectiontimeout")), 2000, 10000),
      "connection-timeout (milliseconds)", "set connection-timeout: 5000"),
     ("Connections are retired before the firewall drops them", YML, lambda f: between(millis(y(f, _H + "maxlifetime")), 30000, 590000),
      "max-lifetime against the 10 minute limit", "set max-lifetime: 540000")],
    "Pool size is bounded by what the database can serve across all replicas, and connections must be recycled before the network kills them.",
    evidence={"logs/app.log": "java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 120000ms (total=1, active=1, idle=0, waiting=63)\n"},
    keep=[("the datasource stays the same database with its password from the environment", lambda f: y(f, "spring.datasource.url") == "jdbc:postgresql://db.prod.internal:5432/orders"
           and y(f, "spring.datasource.password") == "${DB_PASSWORD}")])

# ── Tomcat threads ───────────────────────────────────────────────────────────
_T = "server.tomcat."
lab("tomcat-max-threads", "Tomcat Thread Pool Maxed Out — Requests Queue and Time Out",
    "Requests queue and time out at about 150 concurrent users on a 4 vCPU node, although CPU is idle: handlers mostly wait on "
    "I/O. Use 100 to 400 worker threads with at least 10 spare, a bounded accept queue of 50 to 500, and a 2 to 30 s connection timeout.",
    {YML: """server:
  port: 8080
  tomcat:
    threads:
      max: 5
      min-spare: 1
    accept-count: 10000
    connection-timeout: -1
"""},
    {YML: [("max: 5\n", "max: 200\n"), ("min-spare: 1\n", "min-spare: 20\n"), ("accept-count: 10000", "accept-count: 100"), ("connection-timeout: -1", "connection-timeout: 10s")]},
    [("There are 100 to 400 worker threads, at least 10 kept ready", YML,
      lambda f: between(num(y(f, _T + "threads.max")), 100, 400) and between(num(y(f, _T + "threads.minspare")), 10, num(y(f, _T + "threads.max"))),
      "server.tomcat.threads", "set threads.max: 200 and threads.min-spare: 20"),
     ("The accept queue is bounded to 50 to 500", YML, lambda f: between(num(y(f, _T + "acceptcount")), 50, 500), "server.tomcat.accept-count",
      "set accept-count: 100"),
     ("Idle connections time out after 2 to 30 seconds", YML, lambda f: between(millis(y(f, _T + "connectiontimeout")), 2000, 30000),
      "server.tomcat.connection-timeout", "set connection-timeout: 10s")],
    "For I/O-bound handlers the thread count limits throughput. A huge queue only turns overload into timeouts.",
    evidence={"logs/metrics.txt": "tomcat_threads_busy 5\ntomcat_threads_config_max 5\nprocess_cpu_usage 0.11\nqueued_connections 2413\n"},
    keep=[("the service stays on port 8080", lambda f: y(f, "server.port") == 8080)])

# ── port in use ──────────────────────────────────────────────────────────────
_APP = "src/main/resources/application.properties"
_HC = "deploy/healthcheck.sh"


def _port(f, key):
    v = str(f.props(_APP).get(key, ""))
    m = re.fullmatch(r"\$\{\w+:(\d+)\}", v)
    return m.group(1) if m else v


lab("sim-java-spring-fail", "Spring Boot Port Already in Use — Startup Aborts",
    "Startup aborts with 'Port 8080 was already in use': the edge proxy owns 8080 on this host. The port registry assigns this "
    "service 8085 for traffic and 8086 for management. Update the health check script to match.",
    {_APP: "spring.application.name=inventory\nserver.port=8080\nmanagement.server.port=8080\nmanagement.endpoints.web.exposure.include=health\n",
     _HC: "#!/usr/bin/env bash\ncurl -fsS http://127.0.0.1:8080/actuator/health\n"},
    {_APP: [("\nserver.port=8080", "\nserver.port=8085"), ("management.server.port=8080", "management.server.port=8086")], _HC: [("8080", "8086")]},
    [("The application listens on 8085", _APP, lambda f: _port(f, "server.port") == "8085", "server.port", "set server.port=8085"),
     ("Management endpoints listen on 8086", _APP, lambda f: _port(f, "management.server.port") == "8086", "management.server.port",
      "set management.server.port=8086"),
     ("The health check calls the management port", _HC,
      lambda f: any(w[0] == "curl" and "http://127.0.0.1:8086/actuator/health" in w for w in shell_words(f.text(_HC))),
      "the URL in the script", "change the URL to http://127.0.0.1:8086/actuator/health")],
    "Two processes cannot bind the same port, and everything that calls the service must follow a port change.",
    evidence={"logs/startup.log": "***************************\nAPPLICATION FAILED TO START\n***************************\nWeb server failed to start. Port 8080 was already in use.\n",
              "logs/ss.txt": "$ ss -ltnp\nLISTEN 0 4096 0.0.0.0:8080 users:((\"envoy\",pid=812,fd=33))\n"},
    keep=[("the health endpoint stays exposed", lambda f: "health" in f.props(_APP).get("management.endpoints.web.exposure.include", ""))])

# ── missing property ─────────────────────────────────────────────────────────
_CLIENT = "src/main/java/com/example/inventory/InventoryClient.java"
lab("spring-boot-startup-fail", "Spring Boot Fails to Start — Bean Creation Exception",
    "Startup fails with UnsatisfiedDependencyException while creating inventoryClient: the properties it needs are not "
    "configured. The inventory service is at http://inventory.prod.internal:8081; the team standard timeout is 2000 ms (500 to 10000 allowed).",
    {YML: "spring:\n  application:\n    name: checkout\napp:\n  region: eu-west-1\n"},
    {YML: [("app:\n  region: eu-west-1\n", "app:\n  region: eu-west-1\n  inventory:\n    base-url: http://inventory.prod.internal:8081\n    timeout-ms: 2000\n")]},
    [("The inventory base URL is configured", YML, lambda f: y(f, "app.inventory.baseurl") == "http://inventory.prod.internal:8081",
      "the first @Value key in InventoryClient.java", "add app.inventory.base-url: http://inventory.prod.internal:8081"),
     ("The inventory timeout is an integer number of milliseconds", YML,
      lambda f: type(y(f, "app.inventory.timeoutms")) is int and between(y(f, "app.inventory.timeoutms"), 500, 10000),
      "the second @Value key, which is bound to an int", "add app.inventory.timeout-ms: 2000")],
    "A @Value without a default makes its property mandatory: the bean cannot be created without it.",
    evidence={"logs/startup.log": "UnsatisfiedDependencyException: Error creating bean with name 'checkoutService' ... 'inventoryClient'\nCaused by: java.lang.IllegalArgumentException: Could not resolve placeholder 'app.inventory.base-url' in value \"${app.inventory.base-url}\"\n",
              _CLIENT: "package com.example.inventory;\n\n@Component\npublic class InventoryClient {\n    public InventoryClient(@Value(\"${app.inventory.base-url}\") String baseUrl,\n                           @Value(\"${app.inventory.timeout-ms}\") int timeoutMs) {\n    }\n}\n"},
    keep=[("the existing settings must remain", lambda f: y(f, "app.region") == "eu-west-1" and y(f, "spring.application.name") == "checkout")])

# ── placeholder ──────────────────────────────────────────────────────────────
lab("java-spring-property-placeholder", "Unresolved ${} Property Placeholder Crashes Startup",
    "Startup fails: could not resolve placeholder 'APP_API_KEY'. The platform injects the key as PAYMENTS_API_KEY (see the "
    "environment dump). APP_REGION is optional and must default to eu-west-1. No key may be written into the file.",
    {YML: "app:\n  api-key: ${APP_API_KEY}\n  region: ${APP_REGION}\n  retries: 3\n"},
    {YML: [("${APP_API_KEY}", "${PAYMENTS_API_KEY}"), ("${APP_REGION}", "${APP_REGION:eu-west-1}")]},
    [("app.api-key reads the variable the platform provides", YML, lambda f: y(f, "app.apikey") in ("${PAYMENTS_API_KEY}", "${APP_API_KEY:${PAYMENTS_API_KEY}}"),
      "the names in the environment dump", "set api-key: ${PAYMENTS_API_KEY}"),
     ("app.region falls back to eu-west-1 when APP_REGION is unset", YML, lambda f: y(f, "app.region") == "${APP_REGION:eu-west-1}",
      "the ${NAME:default} form", "set region: ${APP_REGION:eu-west-1}")],
    "A placeholder with no default stops startup when the variable is missing. Never give a secret a literal default.",
    evidence={"logs/startup.log": "java.lang.IllegalArgumentException: Could not resolve placeholder 'APP_API_KEY' in value \"${APP_API_KEY}\"\n",
              "logs/env.txt": "JAVA_HOME=/usr/lib/jvm/java-17\nPAYMENTS_API_KEY=********\nTZ=UTC\n"},
    keep=[("the retry setting must remain", lambda f: y(f, "app.retries") == 3)])

# ── wrong profile ────────────────────────────────────────────────────────────
_PROD = "src/main/resources/application-prod.yml"
_UNIT = "deploy/orders.service"


def _active(f):
    env = {}
    for line in f.text(_UNIT).splitlines():
        m = re.match(r"\s*Environment=\"?SPRING_PROFILES_ACTIVE=([^\"\s]*)", line)
        if m:
            env["p"] = m.group(1)
    if "p" in env:
        return env["p"]
    exec_line = " ".join(x for x in f.text(_UNIT).splitlines() if x.startswith("ExecStart="))
    m = re.search(r"--spring\.profiles\.active=(\S+)|-Dspring\.profiles\.active=(\S+)", exec_line)
    if m:
        return m.group(1) or m.group(2)
    v = str(y(f, "spring.profiles.active", ""))
    m = re.fullmatch(r"\$\{\w+:(\w+)\}", v)
    return m.group(1) if m else v


def _prod(f, key):
    out: dict = {}
    for d in docs(f.text(_PROD)):
        out.update(flat(d))
    return out.get(key)


lab("java-spring-profile-not-active", "Wrong Spring Profile Active in Production",
    "The production service started with development settings and wrote to an in-memory database. Make the prod profile the "
    "active one for this unit, and make sure prod only validates the schema instead of recreating it.",
    {_UNIT: "[Unit]\nDescription=Orders API\n\n[Service]\nUser=orders\nEnvironment=SPRING_PROFILES_ACTIVE=dev\nExecStart=/usr/bin/java -jar /opt/orders/orders.jar\n",
     YML: "spring:\n  application:\n    name: orders\n  datasource:\n    url: jdbc:h2:mem:devdb\n",
     _PROD: "spring:\n  datasource:\n    url: jdbc:postgresql://db.prod.internal:5432/orders\n    password: ${DB_PASSWORD}\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n"},
    {_UNIT: [("ACTIVE=dev", "ACTIVE=prod")], _PROD: [("create-drop", "validate")]},
    [("The unit starts the application with the prod profile", _UNIT, lambda f: _active(f) == "prod",
      "the unit's environment, which overrides anything in application.yml", "set Environment=SPRING_PROFILES_ACTIVE=prod"),
     ("The prod profile only validates the database schema", _PROD, lambda f: _prod(f, "spring.jpa.hibernate.ddlauto") in ("validate", "none"),
      "spring.jpa.hibernate.ddl-auto", "set ddl-auto: validate")],
    "Profile settings apply only when the profile is active, so check what a dormant profile would do before switching it on.",
    evidence={"logs/startup.log": "The following 1 profile is active: \"dev\"\nH2 console available. Database: jdbc:h2:mem:devdb\n"},
    keep=[("the development default and the prod database must stay", lambda f: y(f, "spring.datasource.url") == "jdbc:h2:mem:devdb"
           and _prod(f, "spring.datasource.url") == "jdbc:postgresql://db.prod.internal:5432/orders" and "ExecStart=/usr/bin/java" in f.text(_UNIT))])
