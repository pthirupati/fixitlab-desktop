@@ 1 Nginx architecture and events model
== why
Nginx runs a master process that reads configuration and a few worker processes, each handling many connections with an event loop. It does not need a thread per client, which is why it holds many idle connections cheaply.

```mermaid
flowchart LR
  m["master: config, signals"] --> w1["worker: event loop"] & w2["worker: event loop"]
  c["many clients"] --> w1 & w2
```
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
