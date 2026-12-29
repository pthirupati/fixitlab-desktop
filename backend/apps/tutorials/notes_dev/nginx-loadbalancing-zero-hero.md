@@ 1 Nginx architecture and events model
== why
Nginx runs a master process that reads configuration and a few worker processes, each handling many connections with an event loop. It does not need a thread per client, which is why it holds many idle connections cheaply.

```mermaid
flowchart LR
  m["master: config, signals"] --> w1["worker: event loop"] & w2["worker: event loop"]
  c["many clients"] --> w1 & w2
```
== concepts
- **worker_processes** — The number of workers; `auto` starts one per CPU core, which suits most servers.
- **worker_connections** — The maximum simultaneous connections per worker, counting connections to upstreams as well as to clients.
- **Event loop** — A worker waits on many sockets at once and handles whichever is ready, so one blocking operation delays all of them.
- **Contexts** — Directives live in nested blocks such as `events`, `http`, `server` and `location`, and each is valid only in certain ones.
- **Signals** — `nginx -s reload`, `quit` and `stop` ask the master to re-read configuration, shut down gracefully or exit quickly.
== example
```bash
$ ps -o user,pid,cmd -C nginx
root      810 nginx: master process /usr/sbin/nginx
www-data  811 nginx: worker process
www-data  812 nginx: worker process
$ sudo nginx -t
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
$ sudo nginx -s reload
```

A reload starts new workers with the new configuration and lets old ones finish their requests.
== fail
**1. `bind() to 0.0.0.0:80 failed (98: Address already in use)`.**

Another process holds the port; find it with `ss -tlnp`.

**2. Reload has no effect.**

The new configuration failed to load; read the error log.

**3. `worker_connections are not enough`.**

Raise `worker_connections` and the open file limit.
== real
Run `nginx -t` in the deployment pipeline and before every reload.
== quiz
? Which process serves requests?
+ The worker processes
- The master only
- systemd
- The shell
= The master manages workers.
? What does a reload do to in-flight requests?
+ Old workers finish them
- They are dropped immediately
- They restart from zero
- The server reboots
= It is graceful.

@@ 2 Virtual hosts and reverse proxy
== why
`server` blocks choose a site by name and port; `location` blocks choose behaviour by path. As a reverse proxy, Nginx forwards requests to an application and adds the information it needs about the client.

```mermaid
flowchart LR
  req["Host: shop.example"] --> sv{"server_name match"} --> loc{"location"} -- "/api/" --> app["app :8000"]
  loc -- "/" --> static["files"]
```
== concepts
- **Default server** — The `server` marked `default_server`, or else the first one for that address and port, takes requests whose Host matches no name.
- **Location precedence** — An exact `=` match wins; otherwise the longest prefix is remembered and regular expressions are tried in order unless that prefix uses `^~`.
- **root and alias** — `root` appends the whole request URI to a directory, whereas `alias` replaces the matched location prefix with it.
- **Forwarded headers** — They carry the original host, client address and scheme, which the upstream would otherwise see as coming from the proxy.
- **try_files** — It serves the first path that exists and falls back to a given URI or status, common for single-page applications.
== example
```bash
$ cat /etc/nginx/conf.d/shop.conf
server {
  listen 80;
  server_name shop.example;
  root /srv/shop;
  location /api/ {
    proxy_pass http://127.0.0.1:8000/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}
$ curl -s -H 'Host: shop.example' http://localhost/api/health
```

Because `proxy_pass` ends with `/`, the `/api/` prefix is replaced: the app receives `/health`. Without the slash it would receive `/api/health`.
== fail
**1. 502 Bad Gateway.**

Nothing answers at the upstream. Check the app and the error log (`connect() failed (111: Connection refused)`).

**2. 404 from the application.**

The trailing slash rewrote the path differently than you expected.

**3. Wrong site answers.**

No `server_name` matched, so the default server did.
== real
Applications should trust forwarded headers only from the proxy's address.
== quiz
? With proxy_pass http://app/; inside location /api/, a request for /api/x reaches the app as?
+ /x
- /api/x
- /api/api/x
- /
= The URI part replaces the matched prefix.
? First suspect for 502?
+ The upstream is not reachable
- The browser cache
- DNS of the client
- A missing favicon
= Nginx could not get a valid answer from it.

@@ 3 TLS termination and HTTP/2
== why
Nginx can handle TLS for applications behind it and serve HTTP/2, which sends many requests over one connection.

```mermaid
flowchart LR
  c["client"] -- "TLS, HTTP/2" --> n["nginx"] -- "HTTP/1.1" --> app
```
== concepts
- **Certificate chain** — The server's certificate followed by intermediates, concatenated in that order in the `ssl_certificate` file.
- **SNI** — The client names the host during the TLS handshake, so one address can present a different certificate per `server` block.
- **ALPN** — The handshake also negotiates the application protocol, which is how a browser and Nginx agree on HTTP/2.
- **Session resumption** — `ssl_session_cache` lets returning clients skip part of the handshake, saving CPU and a round trip on TLS 1.2.
- **HSTS** — The `Strict-Transport-Security` header tells browsers to use only HTTPS for the site for a stated time.
== example
```bash
$ cat tls.conf
server {
  listen 443 ssl;
  http2 on;
  server_name shop.example;
  ssl_certificate     /etc/ssl/shop/fullchain.pem;
  ssl_certificate_key /etc/ssl/shop/privkey.pem;
  ssl_protocols TLSv1.2 TLSv1.3;
}
$ curl -sI --http2 https://shop.example | head -1
HTTP/2 200
```

`http2 on;` needs nginx 1.25.1 or later; older versions use `listen 443 ssl http2;`.
== fail
**1. `SSL_CTX_use_PrivateKey_file ... key values mismatch`.**

The key does not belong to the certificate.

**2. Some clients report an untrusted certificate.**

The chain lacks the intermediate.

**3. Redirect loop behind another proxy.**

The app sees HTTP; pass `X-Forwarded-Proto` and have it honour it.
== real
Automate renewal and reload, and monitor days until expiry from outside.
== quiz
? Which certificate file should be served?
+ The full chain
- Only the root
- Only the private key
- The CSR
= Clients need the intermediates.
? Terminating TLS means?
+ Nginx decrypts and forwards to the app
- TLS is disabled
- The app decrypts only
- DNS is encrypted
= The proxy holds the certificate.

@@ 4 Upstream pools and health checks
== why
An `upstream` block spreads requests over several servers. Open source Nginx checks health passively: after failures it stops using a server for a while.

```mermaid
flowchart LR
  n["nginx"] --> a["app1"] & b["app2"] & c["app3 (backup)"]
```
== concepts
- **Weighted round robin** — `weight=` gives a larger server a proportionally larger share of requests.
- **least_conn** — Sends each new request to the server with the fewest active connections, which helps when request durations vary.
- **max_fails and fail_timeout** — The failures counted within the window before a server is set aside, and also how long it stays aside; the defaults are 1 and 10 seconds.
- **proxy_next_upstream** — Lists the failures after which the request is tried on another server; non-idempotent requests already sent are not retried by default.
- **Upstream keepalive** — The `keepalive` directive keeps idle connections to backends open for reuse, avoiding a new TCP setup per request.
== example
```bash
$ cat up.conf
upstream app {
  least_conn;
  server 10.0.0.11:8000 max_fails=3 fail_timeout=30s;
  server 10.0.0.12:8000 max_fails=3 fail_timeout=30s;
  server 10.0.0.13:8000 backup;
}
server {
  listen 80;
  location / { proxy_pass http://app; proxy_next_upstream error timeout http_502 http_503; }
}
```

Default balancing is round robin. Active health checks are a feature of NGINX Plus or other load balancers.
== fail
**1. `no live upstreams while connecting to upstream`.**

All servers are marked failed. Check them and the thresholds.

**2. Users are logged out at random.**

Sessions are local to each server. Share them.

**3. A POST ran twice.**

Retrying non-idempotent requests was enabled.
== real
Remove a server from rotation (mark it `down` and reload) before maintenance.
== quiz
? Default balancing method?
+ Round robin
- ip_hash
- least_conn
- random only
= Others must be configured.
? When is a backup server used?
+ When the primary servers are unavailable
- Always
- For half the traffic
- Never
= It is a spare.

@@ 5 Rate limiting and connection limits
== why
Limits protect the application from bursts and abuse. `limit_req` controls request rate with a leaky bucket; `limit_conn` caps simultaneous connections.

```mermaid
flowchart LR
  r["requests"] --> z{"zone per client IP: within rate + burst?"}
  z -- yes --> app
  z -- no --> e["429"]
```
== concepts
- **Zone** — Shared memory that all workers use to track each key's state, so a limit applies across the whole server.
- **Key** — The value that requests are grouped by, such as `$binary_remote_addr`; an empty key is not limited.
- **Rate** — An average expressed per second or minute and enforced at fine granularity, so `10r/s` means one request every 100 ms without a burst.
- **nodelay** — Burst requests are served immediately instead of being queued and spaced out to match the rate.
- **Dry run** — `limit_req_dry_run on` logs what would have been rejected without rejecting it, useful for choosing values.
== example
```bash
$ cat limits.conf
limit_req_zone $binary_remote_addr zone=api:10m rate=10r/s;
limit_conn_zone $binary_remote_addr zone=conns:10m;
server {
  location /api/ {
    limit_req zone=api burst=20 nodelay;
    limit_conn conns 20;
    limit_req_status 429;
    proxy_pass http://app;
  }
}
$ grep 'limiting requests' /var/log/nginx/error.log | tail -1
```

The default rejection status is 503, so set 429 explicitly.
== fail
**1. All users are limited together.**

Nginx sees a load balancer's address. Configure the real IP module with trusted proxies.

**2. Legitimate page loads rejected.**

No burst allowance.

**3. The directive is ignored.**

A nested level redefines limits.
== real
Set different limits for login, API and static content.
== quiz
? Default status for a rejected request?
+ 503
- 429
- 404
- 200
= Change it with limit_req_status.
? What does burst provide?
+ Room for short spikes above the rate
- More workers
- TLS
- Caching
= Excess within the burst is accepted.

@@ 6 Caching and compression
== why
Serving a stored response saves work on the application; compression saves bandwidth. Both need care about what may be shared between users.

```mermaid
flowchart LR
  r["request"] --> c{"in cache and fresh?"}
  c -- HIT --> resp
  c -- MISS --> app --> store --> resp
```
== concepts
- **Cache key** — The string that identifies a stored response, by default built from `$scheme$proxy_host$request_uri`.
- **Validity and inactive** — `proxy_cache_valid` or response headers decide how long an entry is fresh; `inactive` removes entries nobody requests.
- **Serving stale** — `proxy_cache_use_stale` can return an expired copy while the upstream is erroring or an update is in progress.
- **Cache lock** — `proxy_cache_lock` lets one request fill a missing entry while others wait, instead of all reaching the application.
- **gzip_types** — Lists the content types to compress in addition to `text/html`; images and video are usually compressed already.
== example
```bash
$ cat cache.conf
proxy_cache_path /var/cache/nginx levels=1:2 keys_zone=app:10m max_size=1g inactive=60m;
server {
  gzip on;
  gzip_types text/css application/javascript application/json;
  location /catalog/ {
    proxy_cache app;
    proxy_cache_valid 200 1m;
    add_header X-Cache-Status $upstream_cache_status;
    proxy_pass http://app;
  }
}
$ curl -sI http://localhost/catalog/ | grep X-Cache
X-Cache-Status: HIT
```

The first request shows MISS; repeat it to see HIT.
== fail
**1. One user sees another's page.**

Personal responses were cached. Never cache authenticated content without a safe key.

**2. Always MISS.**

The app sends `Cache-Control: no-store` or `Set-Cookie`.

**3. Updates not visible.**

Still within validity; version asset URLs.
== real
Short caching of busy anonymous pages absorbs traffic spikes.
== quiz
? Which header from the app prevents caching by default?
+ Set-Cookie
- Content-Type
- Date
- Server
= Nginx does not cache such responses.
? What does HIT mean?
+ Served from the cache
- Sent to the app
- Blocked
- Compressed
= No upstream request was made.

@@ 7 WebSocket and sticky sessions
== why
A WebSocket starts as HTTP and upgrades to a long-lived connection; the proxy must pass the upgrade headers. Sticky sessions send a client to the same server, which hides local state at a cost in balance.

```mermaid
sequenceDiagram
  participant C as client
  participant N as nginx
  participant A as app
  C->>N: GET with Upgrade: websocket
  N->>A: forwards upgrade headers
  A-->>C: 101 Switching Protocols
  C->>A: messages both ways
```
== concepts
- **Upgrade headers** — `Upgrade` and `Connection` apply to a single hop, so the proxy must set them again toward the backend.
- **map** — It derives a variable from another, here choosing the `Connection` value according to whether the client asked to upgrade.
- **Idle timeout** — The read timeout measures the gap between two reads from the backend, so periodic ping frames keep a quiet socket open.
- **ip_hash** — Chooses the server from the client address, using the first three octets of IPv4, so a whole /24 lands together.
- **Draining** — A reload keeps old workers alive while their WebSockets stay open, unless `worker_shutdown_timeout` limits the wait.
== example
```bash
$ cat ws.conf
map $http_upgrade $connection_upgrade { default upgrade; '' close; }
upstream chat { ip_hash; server 10.0.0.11:3000; server 10.0.0.12:3000; }
server {
  location /ws/ {
    proxy_pass http://chat;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_read_timeout 3600s;
  }
}
```
== fail
**1. Handshake returns 400 or 200 instead of 101.**

Upgrade headers were not forwarded.

**2. Connections drop after a minute.**

`proxy_read_timeout` defaults to 60s; raise it or send pings.

**3. One server gets most users.**

`ip_hash` with many users behind one address.
== real
Prefer shared session storage over stickiness so any server can be drained.
== quiz
? Status for a successful upgrade?
+ 101
- 200
- 301
- 204
= Switching Protocols.
? Default proxy_read_timeout?
+ 60 seconds
- 1 hour
- No timeout
- 5 seconds
= Idle sockets are closed after it.

@@ 8 ModSecurity and WAF basics
== why
ModSecurity inspects requests against rules, commonly the OWASP Core Rule Set, and can log or block attacks such as injection attempts.

```mermaid
flowchart LR
  r --> ms["ModSecurity + CRS: anomaly score"] --> t{"over threshold?"}
  t -- yes --> b["403 (or log only)"]
  t -- no --> app
```
== concepts
- **Rule** — A `SecRule` names what to inspect, the pattern or operator to apply and the action to take.
- **Processing phases** — Rules run at defined points, such as request headers, request body and response, so they see only data available then.
- **Anomaly scoring** — Each matching CRS rule adds to a score, and the request is blocked only when the total reaches the threshold.
- **Paranoia level** — A CRS setting that enables progressively stricter rules, catching more at the cost of more false positives.
- **Rule exclusion** — A targeted change that stops one rule inspecting one parameter or path while leaving the rest of the protection on.
== example
```bash
$ cat waf.conf
modsecurity on;
modsecurity_rules_file /etc/nginx/modsec/main.conf;
$ grep SecRuleEngine /etc/nginx/modsec/modsecurity.conf
SecRuleEngine DetectionOnly
$ curl -s -o /dev/null -w '%{http_code}\n' "http://localhost/?q=1%27%20OR%20%271%27=%271"
200
```

This needs the ModSecurity nginx connector module. In DetectionOnly the request passes and is logged; after tuning, `SecRuleEngine On` would answer 403.
== fail
**1. Legitimate forms are blocked.**

False positives. Add exclusions for the specific rule and parameter.

**2. `unknown directive "modsecurity"`.**

The module is not loaded.

**3. Blocking enabled on day one broke checkout.**

Observe first.
== real
Review audit logs, tune, then enforce; keep fixing the application too.
== quiz
? DetectionOnly means?
+ Rules are evaluated and logged, not blocked
- Everything is blocked
- WAF is off
- Only HTTPS is checked
= Use it to tune.
? Commonly used rule set?
+ OWASP Core Rule Set
- RFC 1918
- CIS kernel list
- PCI card list
= CRS covers common web attacks.

@@ 9 Observability and access log analytics
== why
The access log records every request; with timing fields it separates slowness in the network, in Nginx and in the application.

```mermaid
flowchart LR
  log["access log: status, request_time, upstream_response_time"] --> agg["aggregate"] --> alert["5xx rate, p95"]
```
== concepts
- **log_format** — A named template of variables; adding fields is how you gain the ability to ask new questions later.
- **$upstream_connect_time** — Time taken to establish the upstream connection, which separates network or backlog trouble from slow application code.
- **Multiple upstream values** — When Nginx tries more than one server, upstream fields list each result, so parsers must handle commas.
- **Error log** — It records why a request failed, such as a refused connection or a timeout, which the access log's status alone does not.
- **stub_status** — A module that exposes connection and request counters for a metrics exporter to scrape.
== example
```bash
$ cat log.conf
log_format timed '$remote_addr "$request" $status $request_time $upstream_response_time';
access_log /var/log/nginx/access.log timed;
$ awk '{print $(NF-2)}' /var/log/nginx/access.log | sort | uniq -c | sort -rn | head -3
   9820 200
    121 304
     57 502
```

With this format the status is the third field from the end. `request_time` includes sending to the client; `upstream_response_time` is the application.
== fail
**1. High request_time, low upstream time.**

Slow clients or large responses, not the app.

**2. Upstream time shows `-`.**

Served without the upstream (cache or static) or the request never reached it.

**3. Log fills the disk.**

Configure rotation.
== real
Alert on the share of 5xx and on p95 upstream time per location.
== quiz
? Which variable is the app's response time?
+ $upstream_response_time
- $request_time
- $time_local
- $body_bytes_sent
= request_time includes the client side.
? Status 499 in nginx logs means?
+ The client closed the connection first
- Server crash
- Rate limited
- Not found
= It is nginx's own code.

@@ 10 High-availability pairs and failover
== why
One load balancer is a single point of failure. A common pair uses keepalived to move a virtual IP to the standby when the active node or its Nginx fails.

```mermaid
flowchart LR
  vip["virtual IP"] --> a["lb1 MASTER"]
  vip -. "moves on failure" .-> b["lb2 BACKUP"]
  a <-- "VRRP" --> b
```
== concepts
- **Virtual IP** — An address that belongs to the service rather than a machine and is assigned to whichever node is currently active.
- **VRRP priority** — The healthy node with the highest priority becomes master, and others take over when its advertisements stop.
- **virtual_router_id** — Identifies the pair's VRRP group and must match on both nodes while differing from other groups on the same network.
- **Preemption** — By default a recovered higher-priority node takes the address back; `nopreempt`, set with `state BACKUP`, leaves it where it is.
- **Active-active** — Two virtual IPs with opposite priorities let both nodes serve traffic, provided either one can carry the full load.
== example
```bash
$ cat /etc/keepalived/keepalived.conf
vrrp_script chk_nginx {
  script "/usr/bin/pgrep nginx"
  interval 2
  weight -30
}
vrrp_instance VI_1 {
  state MASTER
  interface eth0
  virtual_router_id 51
  priority 110
  virtual_ipaddress { 10.0.0.100/24 }
  track_script { chk_nginx }
}
$ ip -4 addr show eth0 | grep 10.0.0.100
```

The backup uses `state BACKUP` and priority 100. When the check fails the master's priority drops to 80 and the address moves.
== fail
**1. Both nodes hold the address.**

VRRP traffic is blocked between them.

**2. No failover when nginx dies.**

Only the host is checked.

**3. The standby serves an old configuration.**

Deploy both together.
== real
Cloud platforms usually provide a managed load balancer instead, because virtual IPs often do not work there.
== quiz
? Protocol keepalived uses between the pair?
+ VRRP
- BGP only
- HTTP
- SMTP
= It elects who holds the address.
? Why track the nginx process?
+ So failover happens when the service dies, not only the host
- To restart the kernel
- For TLS
- For logs
= A live host with a dead proxy is useless.
