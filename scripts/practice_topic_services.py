"""One ticket per named database-service lab of the `database` technology (db-redis-down, db-postgres-fsync-off, ...).

solution.py holds the service's configuration as text. The tests parse it and apply a small model of what the server does
with it (start, accept clients, lose or keep data), so every configuration that behaves correctly passes."""
from practice_topic_lib import py_family

_PARSE = '''import re
c = {}
for _line in CONFIG.splitlines():
    _line = _line.split('#')[0].strip()
    if not _line or _line.startswith('['):
        continue
    _m = re.match(r'([\\w.\\-]+)\\s*(?:[=:]|\\s)\\s*(.*)$', _line)
    if _m:
        c[_m.group(1)] = _m.group(2).strip().strip('"').strip("'")
def num(k, d=None):
    v = c.get(k, d)
    assert v is not None, k + ' is not set'
    return float(v)
def size(k):
    m = re.fullmatch(r'(\\d+(?:\\.\\d+)?)\\s*([kmgtKMGT]?)[iI]?[bB]?', c.get(k, ''))
    assert m, k + ' is not set to a size: ' + repr(c.get(k))
    return float(m.group(1)) * 1024 ** ('kmgt'.find(m.group(2).lower()) + 1 if m.group(2) else 0)
def secs(k):
    m = re.fullmatch(r'(\\d+)\\s*(ms|s|min|h|d)?', c.get(k, ''))
    assert m, k + ' is not set to a duration: ' + repr(c.get(k))
    return int(m.group(1)) * {'ms': 0.001, None: 1, 's': 1, 'min': 60, 'h': 3600, 'd': 86400}[m.group(2)]
GB = 1024 ** 3
MB = 1024 ** 2
'''


def svc(slug, title, symptom, goal, start, fixed, rules, hints, learn):
    def build(v):
        def wrap(cfg):
            return f'# Configuration under test. Edit the text between the quotes.\nCONFIG = """\n{cfg.strip()}\n"""\n'

        tests = [(name, _PARSE + f"assert {expr}, {name!r}") for name, expr in rules]
        return dict(title=title, symptom=symptom, goal=goal,
                    ask=goal + ". Edit the CONFIG text in solution.py; the checks apply it to a model of the server. Keep settings that are already correct.",
                    start=wrap(start), ref=wrap(fixed), visible=tests[:1], hidden=tests[1:] or tests[:1], hints=hints, learn=learn,
                    why=learn[0].upper() + learn[1:] + ".",
                    limits="The server is a model driven by your configuration text; no real database process runs.")

    py_family("svc-" + slug, slug)(build)


svc("create-postgres-database", "Provision the application database and its owner", "The new service needs a database; the draft would make the app a superuser and use the wrong encoding.",
    "Create database shop owned by the unprivileged role shop_app with UTF8 encoding",
    "database = shop\nowner = postgres\nencoding = SQL_ASCII\napp_role = shop_app\napp_role_superuser = on\napp_role_login = off",
    "database = shop\nowner = shop_app\nencoding = UTF8\napp_role = shop_app\napp_role_superuser = off\napp_role_login = on",
    [("shop is owned by the application role", "c['database'] == 'shop' and c['owner'] == 'shop_app'"), ("the encoding is UTF8", "c['encoding'].upper() == 'UTF8'"),
     ("the app role can log in", "c['app_role_login'] == 'on'"), ("the app role is not a superuser", "c['app_role_superuser'] == 'off'")],
    ["Who should own the objects the application creates?", "A dedicated login role owns its database; it needs no superuser.", "owner = shop_app, encoding = UTF8, superuser off, login on."],
    "give an application its own database and least-privileged owner")
svc("database-rhel-mysql-dual-lab", "MySQL on RHEL will not start after the datadir moved", "mysqld was pointed at /data/mysql on RHEL; SELinux and ownership still match the old path.",
    "Make MySQL start from /data/mysql with the right owner, SELinux context and socket",
    "datadir = /data/mysql\ndatadir_owner = root\nselinux_context = default_t\nselinux_mode = enforcing\nsocket = /data/mysql/mysql.sock\nclient_socket = /var/lib/mysql/mysql.sock",
    "datadir = /data/mysql\ndatadir_owner = mysql\nselinux_context = mysqld_db_t\nselinux_mode = enforcing\nsocket = /var/lib/mysql/mysql.sock\nclient_socket = /var/lib/mysql/mysql.sock",
    [("mysql owns the data directory", "c['datadir_owner'] == 'mysql' and c['datadir'] == '/data/mysql'"), ("SELinux lets mysqld read it", "c['selinux_context'] == 'mysqld_db_t'"),
     ("SELinux stays enforcing", "c['selinux_mode'] == 'enforcing'"), ("clients find the socket", "c['socket'] == c['client_socket']")],
    ["mysqld runs as user mysql under an SELinux policy.", "Label the new directory mysqld_db_t, do not disable SELinux, and keep client and server socket equal.", "datadir_owner = mysql, selinux_context = mysqld_db_t, socket = client_socket."],
    "move a MySQL data directory on RHEL without disabling SELinux")
svc("db-cassandra-down", "Cassandra node will not join the cluster", "Node 10.0.0.12 exits at startup: it advertises localhost and cannot reach a seed.",
    "Let node 10.0.0.12 start and join the cluster prod through seed 10.0.0.11",
    "cluster_name: Test Cluster\nlisten_address: localhost\nrpc_address: localhost\nseeds: 127.0.0.1\nendpoint_snitch: SimpleSnitch",
    "cluster_name: prod\nlisten_address: 10.0.0.12\nrpc_address: 10.0.0.12\nseeds: 10.0.0.11\nendpoint_snitch: GossipingPropertyFileSnitch",
    [("the cluster name matches", "c['cluster_name'] == 'prod'"), ("other nodes can reach it", "c['listen_address'] == '10.0.0.12' and c['rpc_address'] == '10.0.0.12'"),
     ("it contacts the seed", "'10.0.0.11' in c['seeds']"), ("the snitch is rack aware", "c['endpoint_snitch'] == 'GossipingPropertyFileSnitch'")],
    ["Which addresses would another node use to talk to this one?", "Cluster name must match, addresses must be the node's own IP, seeds must be an existing node.", "listen_address: 10.0.0.12 and seeds: 10.0.0.11."],
    "configure the addresses and seeds a Cassandra node needs")
svc("db-clickhouse-down", "ClickHouse is not reachable from the reporting hosts", "The server listens on localhost only and its memory limit exceeds the machine (16 GB).",
    "Serve HTTP on port 8123 to the network within the machine's memory",
    "listen_host: 127.0.0.1\nhttp_port: 8124\nmax_server_memory_usage: 64G",
    "listen_host: 0.0.0.0\nhttp_port: 8123\nmax_server_memory_usage: 12G",
    [("remote hosts can connect", "c['listen_host'] in ('0.0.0.0', '::')"), ("on the expected port", "num('http_port') == 8123"), ("memory fits the machine", "GB <= size('max_server_memory_usage') <= 14 * GB")],
    ["netstat would show which address it listens on.", "Listen on all interfaces, use the standard port, and keep the server below physical memory.", "listen_host: 0.0.0.0, http_port: 8123, max_server_memory_usage: 12G."],
    "make ClickHouse reachable without overcommitting memory")
svc("db-couchdb-down", "CouchDB refuses to start and has no admin", "CouchDB 3 exits without an admin account, and binds to localhost.",
    "Define an admin, bind to the network on 5984 and require authentication",
    "bind_address = 127.0.0.1\nport = 5984\nadmin_user =\nadmin_password =\nrequire_valid_user = false",
    "bind_address = 0.0.0.0\nport = 5984\nadmin_user = couchadmin\nadmin_password = Long-Random-9431\nrequire_valid_user = true",
    [("an admin exists", "c.get('admin_user') and len(c.get('admin_password', '')) >= 12"), ("clients can reach it", "c['bind_address'] == '0.0.0.0' and num('port') == 5984"),
     ("anonymous requests are refused", "c['require_valid_user'] == 'true'")],
    ["CouchDB 3 will not start in 'admin party' mode.", "Set an admin with a long password, bind the address clients use, and require a valid user.", "admin_user/admin_password set, bind_address = 0.0.0.0, require_valid_user = true."],
    "bootstrap CouchDB securely")
svc("db-elasticsearch-down", "Single-node Elasticsearch fails the bootstrap checks", "It waits for a master that does not exist; the heap is larger than half the 8 GB host.",
    "Start a single node with a sane heap, reachable on the network",
    "discovery.type: multi-node\nnetwork.host: 0.0.0.0\nheap_min: 1g\nheap_max: 7g",
    "discovery.type: single-node\nnetwork.host: 0.0.0.0\nheap_min: 4g\nheap_max: 4g",
    [("it can elect itself", "c['discovery.type'] == 'single-node'"), ("min and max heap are equal", "size('heap_min') == size('heap_max')"),
     ("the heap leaves half the RAM for the page cache", "GB <= size('heap_max') <= 4 * GB"), ("it stays reachable", "c['network.host'] == '0.0.0.0'")],
    ["The log mentions master not discovered and heap size checks.", "single-node discovery; equal Xms and Xmx, at most half of RAM.", "discovery.type: single-node, heap_min = heap_max = 4g."],
    "satisfy Elasticsearch bootstrap requirements")
svc("db-etcd-down", "etcd member will not start after the rename of the host", "Member etcd-2 (10.0.0.22) points at the old name and would bootstrap a new cluster.",
    "Rejoin etcd-2 to the existing cluster with its data",
    "name: etcd-old\ndata-dir: /tmp/etcd\nlisten-peer-urls: http://127.0.0.1:2380\ninitial-cluster-state: new",
    "name: etcd-2\ndata-dir: /var/lib/etcd\nlisten-peer-urls: http://10.0.0.22:2380\ninitial-cluster-state: existing",
    [("the member name matches the cluster list", "c['name'] == 'etcd-2'"), ("it joins, not bootstraps", "c['initial-cluster-state'] == 'existing'"),
     ("peers can reach it", "c['listen-peer-urls'] == 'http://10.0.0.22:2380'"), ("the data survives reboots", "not c['data-dir'].startswith('/tmp')")],
    ["A member is identified by name and data directory.", "Rejoining uses initial-cluster-state existing, the right peer URL and persistent data.", "name: etcd-2, initial-cluster-state: existing, data-dir outside /tmp."],
    "rejoin an etcd member safely")
svc("db-influxdb-down", "InfluxDB stops: disk paths and retention are wrong", "Data is written to the small root volume and kept for ever.",
    "Store data on /data, listen on 8086 and keep 30 days",
    "engine-path = /var/tmp/influx\nhttp-bind-address = :9999\nretention = 0",
    "engine-path = /data/influxdb\nhttp-bind-address = :8086\nretention = 30d",
    [("data lives on the data volume", "c['engine-path'].startswith('/data/')"), ("the API port is the expected one", "c['http-bind-address'].endswith(':8086')"), ("old data expires after 30 days", "secs('retention') == 30 * 86400")],
    ["Which volume is filling?", "Point the engine at the data volume and set a finite retention.", "engine-path = /data/influxdb, retention = 30d, port 8086."],
    "control where time series live and for how long")
svc("db-mariadb-down", "MariaDB exits at startup after a config edit", "The log says the buffer pool cannot be allocated on a 4 GB host and the port is already taken by another service on 3307.",
    "Start MariaDB on port 3306 with a buffer pool that fits",
    "[mysqld]\nport = 3307\ninnodb_buffer_pool_size = 16G\nskip_grant_tables = ON",
    "[mysqld]\nport = 3306\ninnodb_buffer_pool_size = 2G\nskip_grant_tables = OFF",
    [("the buffer pool fits in 4 GB", "128 * MB <= size('innodb_buffer_pool_size') <= 3 * GB"), ("it listens on 3306", "num('port') == 3306"), ("authentication is not disabled", "c.get('skip_grant_tables', 'OFF').upper() in ('OFF', '0')")],
    ["mysqld allocates the buffer pool at startup.", "Fit the pool in RAM, use the right port, and remove the emergency option that disables grants.", "innodb_buffer_pool_size = 2G, port = 3306, skip_grant_tables = OFF."],
    "recover a MariaDB server that cannot start")
svc("db-mariadb-galera-config", "Galera node stays non-Primary", "Node 10.0.0.32 has wsrep off, only lists itself and uses statement binlogging.",
    "Join node 10.0.0.32 to the cluster 10.0.0.31-33",
    "[galera]\nwsrep_on = OFF\nbinlog_format = STATEMENT\nwsrep_cluster_address = gcomm://\nwsrep_node_address = 10.0.0.32\ninnodb_autoinc_lock_mode = 1",
    "[galera]\nwsrep_on = ON\nbinlog_format = ROW\nwsrep_cluster_address = gcomm://10.0.0.31,10.0.0.32,10.0.0.33\nwsrep_node_address = 10.0.0.32\ninnodb_autoinc_lock_mode = 2",
    [("replication is on", "c['wsrep_on'] == 'ON'"), ("rows are replicated", "c['binlog_format'] == 'ROW'"),
     ("it knows its peers", "c['wsrep_cluster_address'].startswith('gcomm://') and '10.0.0.31' in c['wsrep_cluster_address'] and '10.0.0.33' in c['wsrep_cluster_address']"),
     ("interleaved auto-increment is allowed", "num('innodb_autoinc_lock_mode') == 2")],
    ["An empty gcomm:// bootstraps a new cluster.", "Galera needs wsrep_on, ROW format, peer addresses and autoinc lock mode 2.", "wsrep_cluster_address = gcomm://10.0.0.31,10.0.0.32,10.0.0.33."],
    "configure a Galera cluster member")
svc("db-mongodb-down", "mongod will not start: data path and replica set", "mongod exits: dbPath is missing and it must be a member of replica set rs0 on port 27017.",
    "Start mongod on the real data directory as a member of rs0",
    "storage.dbPath: /data/missing\nnet.port: 27018\nnet.bindIp: 127.0.0.1\nreplication.replSetName:",
    "storage.dbPath: /var/lib/mongodb\nnet.port: 27017\nnet.bindIp: 127.0.0.1,10.0.0.40\nreplication.replSetName: rs0",
    [("the data directory exists", "c['storage.dbPath'] == '/var/lib/mongodb'"), ("on the standard port", "num('net.port') == 27017"),
     ("members can reach 10.0.0.40", "'10.0.0.40' in c['net.bindIp'] and '0.0.0.0' not in c['net.bindIp']"), ("it belongs to rs0", "c.get('replication.replSetName') == 'rs0'")],
    ["The existing data is in /var/lib/mongodb; the host address is 10.0.0.40.", "Fix dbPath, port, bindIp and replSetName.", "storage.dbPath: /var/lib/mongodb and replication.replSetName: rs0."],
    "start a MongoDB replica set member")
svc("db-mongodb-no-auth", "MongoDB is open to the network without authentication", "Anyone who reaches port 27017 can read and drop every database.",
    "Require authentication and listen only on the private address 10.0.0.41",
    "net.bindIp: 0.0.0.0\nsecurity.authorization: disabled\nadmin_user_created: false",
    "net.bindIp: 127.0.0.1,10.0.0.41\nsecurity.authorization: enabled\nadmin_user_created: true",
    [("authorization is enforced", "c['security.authorization'] == 'enabled'"), ("an admin user exists before it is enforced", "c['admin_user_created'] == 'true'"),
     ("not exposed on every interface", "'0.0.0.0' not in c['net.bindIp']"), ("the application can still connect", "'10.0.0.41' in c['net.bindIp']")],
    ["Try to think like a scanner on the internet.", "Create the admin, then enable authorization, and bind to the private address.", "security.authorization: enabled; net.bindIp: 127.0.0.1,10.0.0.41."],
    "secure a MongoDB server")
svc("db-mongodb-oplog-too-small", "Secondaries fall off the oplog during maintenance", "The oplog holds 20 minutes; writes are 2 GB per hour and maintenance windows are 6 hours.",
    "Size the oplog to cover a 24 hour outage",
    "replication.oplogSizeMB: 700\nstorage_free_gb: 200",
    "replication.oplogSizeMB: 61440\nstorage_free_gb: 200",
    [("24 hours of writes fit", "num('replication.oplogSizeMB') >= 24 * 2 * 1024"), ("it does not eat the disk", "num('replication.oplogSizeMB') <= 100 * 1024"), ("the disk figure was not edited", "num('storage_free_gb') == 200")],
    ["How much oplog is written during the outage you must survive?", "size = hourly write volume x hours, with head room.", "At least 49152 MB; for example 61440."],
    "size the oplog from the write rate and outage window")
svc("db-mysql-bind-address", "Application servers cannot connect to MySQL", "MySQL listens on loopback only; the app hosts are in 10.0.1.0/24 and the database is 10.0.0.50.",
    "Listen on the private address without exposing the public one",
    "[mysqld]\nbind-address = 127.0.0.1\nskip_networking = ON\nport = 3306",
    "[mysqld]\nbind-address = 10.0.0.50\nskip_networking = OFF\nport = 3306",
    [("TCP is enabled", "c['skip_networking'].upper() in ('OFF', '0')"), ("the private address is served", "c['bind-address'] == '10.0.0.50'"), ("the port is unchanged", "num('port') == 3306")],
    ["ss -lnt shows 127.0.0.1:3306.", "bind-address decides the interface; skip_networking disables TCP completely.", "bind-address = 10.0.0.50 and skip_networking = OFF."],
    "expose MySQL only where clients need it")
svc("db-mysql-binlog-disabled", "Point-in-time recovery is impossible: binary log off", "skip-log-bin is set; recovery and replicas need the binary log with 7 days retention.",
    "Enable row-based binary logging with 7 days of retention",
    "[mysqld]\nskip_log_bin = ON\nserver_id = 0\nbinlog_format = STATEMENT\nbinlog_expire_logs_seconds = 0",
    "[mysqld]\nskip_log_bin = OFF\nserver_id = 7\nbinlog_format = ROW\nbinlog_expire_logs_seconds = 604800",
    [("the binary log is written", "c.get('skip_log_bin', 'OFF').upper() in ('OFF', '0')"), ("the server has an id", "num('server_id') >= 1"),
     ("rows are logged", "c['binlog_format'] == 'ROW'"), ("logs are kept 7 days, then purged", "num('binlog_expire_logs_seconds') == 7 * 86400")],
    ["SHOW VARIABLES LIKE 'log_bin' would say OFF.", "Remove skip-log-bin, set a server_id, ROW format and an expiry in seconds.", "binlog_expire_logs_seconds = 604800."],
    "enable binary logging for recovery")
svc("db-mysql-innodb-buffer-pool", "MySQL reads everything from disk: tiny buffer pool", "A dedicated 32 GB server runs a 128M buffer pool; the hit rate is 62%.",
    "Give the buffer pool 50-75% of the RAM, in multiple instances",
    "[mysqld]\ninnodb_buffer_pool_size = 128M\ninnodb_buffer_pool_instances = 1",
    "[mysqld]\ninnodb_buffer_pool_size = 22G\ninnodb_buffer_pool_instances = 8",
    [("at least half of RAM", "size('innodb_buffer_pool_size') >= 16 * GB"), ("at most three quarters", "size('innodb_buffer_pool_size') <= 24 * GB"), ("split into instances", "4 <= num('innodb_buffer_pool_instances') <= 16")],
    ["The data does not fit in 128M.", "On a dedicated server use 50-75% of RAM and several instances for concurrency.", "innodb_buffer_pool_size = 22G, instances = 8."],
    "size the InnoDB buffer pool on a dedicated server")
svc("db-mysql-max-allowed-packet", "Large uploads fail: 'Got a packet bigger than max_allowed_packet'", "Documents up to 40 MB are stored; the server and the dump client allow 4M.",
    "Allow 40 MB packets on the server and in backups, without going to the 1G maximum",
    "[mysqld]\nmax_allowed_packet = 4M\n[mysqldump]\ndump_max_allowed_packet = 4M",
    "[mysqld]\nmax_allowed_packet = 64M\n[mysqldump]\ndump_max_allowed_packet = 64M",
    [("the server accepts the document", "size('max_allowed_packet') >= 41 * MB"), ("backups can read it back", "size('dump_max_allowed_packet') >= size('max_allowed_packet')"), ("the limit stays bounded", "size('max_allowed_packet') <= 256 * MB")],
    ["Both ends of the connection have a packet limit.", "Raise it above the largest row on the server and on mysqldump.", "64M in both sections."],
    "size packet limits for large rows and their backups")
svc("db-mysql-replica-stopped", "MySQL replica is stopped and silently stale", "The replica has server_id equal to the primary, the wrong source port and will not start on boot.",
    "Fix the replica settings so it connects, stays read-only and resumes after reboot",
    "server_id = 1\nprimary_server_id = 1\nsource_port = 3307\nskip_replica_start = ON\nsuper_read_only = OFF",
    "server_id = 2\nprimary_server_id = 1\nsource_port = 3306\nskip_replica_start = OFF\nsuper_read_only = ON",
    [("server ids are unique", "num('server_id') != num('primary_server_id') and num('primary_server_id') == 1"), ("it connects to the primary port", "num('source_port') == 3306"),
     ("replication starts with the server", "c['skip_replica_start'].upper() == 'OFF'"), ("nobody can write to the replica", "c['super_read_only'].upper() == 'ON'")],
    ["SHOW REPLICA STATUS would report the reason for the IO thread.", "Unique server_id, correct source port, automatic start, super_read_only.", "server_id = 2, source_port = 3306."],
    "repair basic replica settings")
svc("db-mysql-replication-network-firewall", "Replica IO thread cannot connect: firewall", "The primary 10.0.0.60 blocks 3306 from the replica 10.0.0.61 (Replica_IO_Running: Connecting).",
    "Open 3306 to the replica only",
    "# firewall of the primary: allow_PORT = source, default is deny\nallow_22 = 10.0.0.0/24\nallow_3306 = 127.0.0.1/32\ndefault_policy = deny",
    "allow_22 = 10.0.0.0/24\nallow_3306 = 10.0.0.61/32\ndefault_policy = deny",
    [("the replica may connect", "__import__('ipaddress').ip_address('10.0.0.61') in __import__('ipaddress').ip_network(c['allow_3306'], strict=False)"),
     ("the whole world may not", "__import__('ipaddress').ip_network(c['allow_3306'], strict=False).num_addresses <= 2"), ("the default stays deny", "c['default_policy'] == 'deny'"), ("SSH is untouched", "c['allow_22'] == '10.0.0.0/24'")],
    ["The IO thread needs TCP to the primary.", "Allow exactly the replica's address on 3306 and keep the default deny.", "allow_3306 = 10.0.0.61/32"],
    "open a replication port narrowly")
svc("db-mysql-skip-name-resolve", "Connections stall for seconds: DNS lookups at login", "Each new connection does a reverse DNS lookup against a broken resolver; grants use IP addresses.",
    "Disable name resolution without breaking the accounts",
    "[mysqld]\nskip_name_resolve = OFF\napp_account_host = app01.internal\nhost_cache_size = 0",
    "[mysqld]\nskip_name_resolve = ON\napp_account_host = 10.0.1.%\nhost_cache_size = 512",
    [("no DNS at login", "c['skip_name_resolve'].upper() in ('ON', '1')"), ("the app account still matches by address", "__import__('re').fullmatch(r'[0-9.%]+', c['app_account_host']) and c['app_account_host'] != '%'"), ("the host cache is back", "num('host_cache_size') >= 128")],
    ["With skip_name_resolve, host names in accounts can no longer match.", "Turn it on and express the account host as an address pattern.", "skip_name_resolve = ON, app_account_host = 10.0.1.%"],
    "remove DNS from the MySQL login path")
svc("db-mysql-slow-query-log-off", "Nobody can see which queries are slow", "The slow query log is disabled and the threshold is 10 seconds.",
    "Log statements slower than one second to a file",
    "[mysqld]\nslow_query_log = OFF\nslow_query_log_file =\nlong_query_time = 10\ngeneral_log = ON",
    "[mysqld]\nslow_query_log = ON\nslow_query_log_file = /var/log/mysql/slow.log\nlong_query_time = 1\ngeneral_log = OFF",
    [("the slow log is on", "c['slow_query_log'].upper() in ('ON', '1')"), ("it has a file", "c.get('slow_query_log_file', '').startswith('/')"), ("the threshold catches 1s statements", "0 < num('long_query_time') <= 1"),
     ("the expensive general log is off", "c.get('general_log', 'OFF').upper() in ('OFF', '0')")],
    ["Which log records only slow statements?", "Enable it, set the file and a realistic threshold; the general log records everything.", "long_query_time = 1, slow_query_log = ON."],
    "capture slow queries")
svc("db-mysql-sql-mode-loose", "Bad data is silently truncated and zero dates stored", "sql_mode is empty, so out-of-range values are clipped and '0000-00-00' accepted.",
    "Use strict mode so invalid data is an error",
    "[mysqld]\nsql_mode =",
    "[mysqld]\nsql_mode = STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,ONLY_FULL_GROUP_BY,NO_ENGINE_SUBSTITUTION",
    [("truncation becomes an error", "'STRICT_TRANS_TABLES' in c['sql_mode'].split(',') or 'STRICT_ALL_TABLES' in c['sql_mode'].split(',')"),
     ("zero dates are refused", "{'NO_ZERO_DATE', 'NO_ZERO_IN_DATE'} <= set(c['sql_mode'].split(','))"), ("ambiguous GROUP BY is refused", "'ONLY_FULL_GROUP_BY' in c['sql_mode'].split(',')")],
    ["SELECT @@sql_mode is empty.", "Strict mode plus zero-date and group-by checks.", "sql_mode = STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ONLY_FULL_GROUP_BY"],
    "protect data quality with sql_mode")
svc("db-mysql-table-crashed", "Table is marked as crashed", "A MyISAM table is marked crashed after a power cut. Data must be preserved.",
    "Plan the repair: back up first, repair, then move to InnoDB",
    "step1 = drop_table\nstep2 =\nstep3 =\nstep4 =",
    "step1 = backup_files\nstep2 = repair_table\nstep3 = check_table\nstep4 = alter_engine_innodb",
    [("a copy is taken before anything changes", "c['step1'] == 'backup_files'"), ("repair then verify", "(c['step2'], c['step3']) == ('repair_table', 'check_table')"), ("then make it crash safe", "c['step4'] == 'alter_engine_innodb'")],
    ["What if the repair makes it worse?", "Steps: backup_files, repair_table, check_table, alter_engine_innodb.", "Never start with anything destructive."],
    "order a table repair safely")
svc("db-mysql-tmp-table-disk", "Reports create temporary tables on disk", "tmp_table_size is 256M but max_heap_table_size is 16M, so the smaller one rules.",
    "Let temporary tables up to 64 MB stay in memory without overcommitting",
    "[mysqld]\ntmp_table_size = 256M\nmax_heap_table_size = 16M\nmax_connections = 200",
    "[mysqld]\ntmp_table_size = 64M\nmax_heap_table_size = 64M\nmax_connections = 200",
    [("the effective limit is at least 64M", "min(size('tmp_table_size'), size('max_heap_table_size')) >= 64 * MB"), ("200 sessions cannot use more than 26 GB", "min(size('tmp_table_size'), size('max_heap_table_size')) * num('max_connections') <= 26 * GB"), ("connections unchanged", "num('max_connections') == 200")],
    ["The limit that applies is the minimum of two variables.", "Set both, and multiply by the connections to check the worst case.", "tmp_table_size = max_heap_table_size = 64M."],
    "size in-memory temporary tables")
svc("db-neo4j-down", "Neo4j will not start", "Heap plus page cache exceed the 8 GB host and Bolt listens on localhost.",
    "Start Neo4j with memory that fits and Bolt reachable",
    "server.memory.heap.max_size = 8G\nserver.memory.pagecache.size = 6G\nserver.bolt.listen_address = localhost:7687",
    "server.memory.heap.max_size = 3G\nserver.memory.pagecache.size = 3G\nserver.bolt.listen_address = 0.0.0.0:7687",
    [("memory fits with room for the OS", "size('server.memory.heap.max_size') + size('server.memory.pagecache.size') <= 7 * GB"), ("neither is starved", "size('server.memory.heap.max_size') >= GB and size('server.memory.pagecache.size') >= GB"), ("drivers can connect", "c['server.bolt.listen_address'] == '0.0.0.0:7687'")],
    ["Add up what the two settings ask for.", "Heap + page cache must leave at least 1 GB; Bolt must listen on the network.", "3G + 3G, listen 0.0.0.0:7687."],
    "budget Neo4j memory")
svc("db-pgbouncer-down", "PgBouncer refuses every client", "It listens on localhost, trusts anyone and its pool is larger than PostgreSQL's 100 connections.",
    "Serve the app network with password authentication and a pool PostgreSQL can hold",
    "listen_addr = 127.0.0.1\nlisten_port = 6432\nauth_type = trust\npool_mode = session\ndefault_pool_size = 500\nmax_client_conn = 100",
    "listen_addr = 0.0.0.0\nlisten_port = 6432\nauth_type = scram-sha-256\npool_mode = transaction\ndefault_pool_size = 40\nmax_client_conn = 1000",
    [("clients on the network can connect", "c['listen_addr'] in ('0.0.0.0', '*') and num('listen_port') == 6432"), ("passwords are required", "c['auth_type'] == 'scram-sha-256'"),
     ("the pool fits the server", "0 < num('default_pool_size') <= 90"), ("many clients share it", "c['pool_mode'] == 'transaction' and num('max_client_conn') >= 500")],
    ["Compare default_pool_size with PostgreSQL's max_connections.", "Transaction pooling lets many clients share a small server pool.", "pool_mode = transaction, default_pool_size = 40."],
    "configure PgBouncer")
svc("db-postgres-autovacuum-off", "Tables bloat: autovacuum was switched off", "Someone disabled autovacuum to 'save I/O'; transaction ids are aging.",
    "Enable autovacuum with tracking and enough workers",
    "autovacuum = off\ntrack_counts = off\nautovacuum_max_workers = 1\nautovacuum_vacuum_scale_factor = 0.5",
    "autovacuum = on\ntrack_counts = on\nautovacuum_max_workers = 3\nautovacuum_vacuum_scale_factor = 0.05",
    [("autovacuum runs", "c['autovacuum'] == 'on'"), ("it has statistics to decide with", "c['track_counts'] == 'on'"), ("several tables can be vacuumed at once", "num('autovacuum_max_workers') >= 3"), ("large tables are not left until half dead", "0 < num('autovacuum_vacuum_scale_factor') <= 0.1")],
    ["autovacuum relies on the statistics collector.", "Turn both on, keep at least 3 workers and a small scale factor.", "autovacuum = on, track_counts = on."],
    "restore automatic maintenance")
svc("db-postgres-checkpoint-spikes", "Latency spikes every few minutes during checkpoints", "max_wal_size is 1GB and checkpoints write everything at once.",
    "Space checkpoints and spread their writes",
    "checkpoint_timeout = 5min\nmax_wal_size = 1GB\ncheckpoint_completion_target = 0.1\nlog_checkpoints = off",
    "checkpoint_timeout = 15min\nmax_wal_size = 16GB\ncheckpoint_completion_target = 0.9\nlog_checkpoints = on",
    [("checkpoints are at least 15 minutes apart", "secs('checkpoint_timeout') >= 900"), ("WAL volume does not force them early", "size('max_wal_size') >= 8 * GB"), ("writes are spread", "0.7 <= num('checkpoint_completion_target') <= 0.9"), ("they are logged for review", "c['log_checkpoints'] == 'on'")],
    ["Enable log_checkpoints and read why they start.", "Longer timeout, bigger max_wal_size, completion target near 0.9.", "15min, 16GB, 0.9."],
    "smooth checkpoint I/O")
svc("db-postgres-connection-leak", "Connections leak until the server is full", "Sessions sit idle in transaction for hours; nothing closes them.",
    "Make the server end leaked transactions without killing healthy work",
    "idle_in_transaction_session_timeout = 0\nmax_connections = 100\nsuperuser_reserved_connections = 0",
    "idle_in_transaction_session_timeout = 60s\nmax_connections = 100\nsuperuser_reserved_connections = 3",
    [("leaked transactions are ended within 5 minutes", "0 < secs('idle_in_transaction_session_timeout') <= 300"), ("short transactions survive", "secs('idle_in_transaction_session_timeout') >= 10"), ("an operator can always log in", "num('superuser_reserved_connections') >= 3"), ("the leak is not hidden by more connections", "num('max_connections') == 100")],
    ["Raising max_connections only delays the outage.", "idle_in_transaction_session_timeout ends the leak; keep reserved slots for operators.", "60s and 3 reserved."],
    "bound idle transactions")
svc("db-postgres-disk-full-archive", "pg_wal fills the disk: archiving fails", "archive_command writes to a directory that does not exist, so WAL is never recycled.",
    "Point archiving at /backup/wal, safely",
    "archive_mode = on\narchive_command = cp %p /mnt/gone/%f",
    "archive_mode = on\narchive_command = test ! -f /backup/wal/%f && cp %p /backup/wal/%f",
    [("segments are copied to the archive", "c['archive_command'].split('&&')[-1].split() == ['cp', '%p', '/backup/wal/%f']"), ("existing files are not overwritten", "c['archive_command'].split('&&')[0].split() == ['test', '!', '-f', '/backup/wal/%f']"), ("archiving stays on", "c['archive_mode'] == 'on'")],
    ["A failing archive_command keeps every segment.", "Fix the destination; do not delete files in pg_wal and do not turn archiving off.", "archive_command = test ! -f /backup/wal/%f && cp %p /backup/wal/%f"],
    "fix a failing WAL archive without losing recovery")
svc("db-postgres-effective-cache-size", "The planner avoids indexes: effective_cache_size too low", "A 64 GB server tells the planner it has 128MB of cache.",
    "Tell the planner about the real cache",
    "effective_cache_size = 128MB\nrandom_page_cost = 4\nshared_buffers = 16GB",
    "effective_cache_size = 48GB\nrandom_page_cost = 1.1\nshared_buffers = 16GB",
    [("it reflects most of RAM", "32 * GB <= size('effective_cache_size') <= 56 * GB"), ("random reads on SSD are cheap", "1 <= num('random_page_cost') <= 1.5"), ("shared_buffers unchanged", "size('shared_buffers') == 16 * GB")],
    ["effective_cache_size allocates nothing; it is a planner hint.", "About 50-75% of RAM; on SSD lower random_page_cost.", "48GB and 1.1."],
    "give the planner realistic cost inputs")
svc("db-postgres-fsync-off", "Corruption risk: fsync is off", "fsync and full_page_writes were disabled for a bulk load and never re-enabled.",
    "Restore crash safety",
    "fsync = off\nfull_page_writes = off\nsynchronous_commit = off",
    "fsync = on\nfull_page_writes = on\nsynchronous_commit = on",
    [("data is flushed to disk", "c['fsync'] == 'on'"), ("torn pages can be repaired", "c['full_page_writes'] == 'on'"), ("commits are durable", "c['synchronous_commit'] == 'on'")],
    ["Which of these protects against a corrupted cluster after power loss?", "All three belong on in production.", "fsync = on, full_page_writes = on, synchronous_commit = on."],
    "understand durability settings")
svc("db-postgres-hot-standby-off", "The standby rejects read queries", "'the database system is not accepting connections' on the standby used for reports.",
    "Allow read-only queries on the standby without cancelling reports at once",
    "hot_standby = off\nhot_standby_feedback = off\nmax_standby_streaming_delay = 0",
    "hot_standby = on\nhot_standby_feedback = on\nmax_standby_streaming_delay = 30s",
    [("reads are accepted", "c['hot_standby'] == 'on'"), ("the primary keeps rows reports still need", "c['hot_standby_feedback'] == 'on'"), ("replay waits a bounded time for queries", "0 < secs('max_standby_streaming_delay') <= 300")],
    ["hot_standby controls connections during recovery.", "Feedback and a standby delay avoid query cancellations.", "hot_standby = on, max_standby_streaming_delay = 30s."],
    "serve reads from a standby")
svc("db-postgres-log-min-duration", "Slow statements are not logged", "log_min_duration_statement is -1 and every statement is logged instead.",
    "Log statements slower than 500 ms with context, not everything",
    "log_min_duration_statement = -1\nlog_statement = all\nlog_line_prefix = %m",
    "log_min_duration_statement = 500ms\nlog_statement = ddl\nlog_line_prefix = %m [%p] %u@%d",
    [("statements over 500 ms are logged", "0 < secs('log_min_duration_statement') <= 0.5 or c['log_min_duration_statement'] == '500'"), ("not every statement", "c['log_statement'] in ('none', 'ddl')"), ("lines say who and where", "'%u' in c['log_line_prefix'] and '%d' in c['log_line_prefix']")],
    ["-1 disables duration logging.", "Set a threshold, reduce log_statement and add user and database to the prefix.", "500ms, ddl, %m [%p] %u@%d."],
    "log slow statements usefully")
svc("db-postgres-max-connections", "'too many clients already'", "max_connections is 20 while the applications open 180; each backend's work_mem is 64MB on a 32GB server.",
    "Accept the load within memory",
    "max_connections = 20\nwork_mem = 64MB\nshared_buffers = 8GB\nsuperuser_reserved_connections = 3",
    "max_connections = 200\nwork_mem = 32MB\nshared_buffers = 8GB\nsuperuser_reserved_connections = 3",
    [("180 clients plus operators fit", "num('max_connections') - num('superuser_reserved_connections') >= 180"), ("worst-case memory fits", "size('shared_buffers') + num('max_connections') * size('work_mem') * 2 <= 28 * GB"), ("operator slots are kept", "num('superuser_reserved_connections') >= 3")],
    ["Multiply connections by work_mem.", "Raise max_connections and lower work_mem so two sorts per backend still fit.", "200 connections, 32MB."],
    "raise connection limits without running out of memory")
svc("db-postgres-pg-hba-deny", "Clients get 'no pg_hba.conf entry'", "The application at 10.0.2.15 connects to database shop as shop_app; the only rule covers localhost.",
    "Allow exactly that client with a password",
    "# one rule: type database user address method\nrule1 = host shop shop_app 127.0.0.1/32 md5",
    "rule1 = host shop shop_app 10.0.2.15/32 scram-sha-256",
    [("the client address is covered", "__import__('ipaddress').ip_address('10.0.2.15') in __import__('ipaddress').ip_network(c['rule1'].split()[3])"), ("only that host", "__import__('ipaddress').ip_network(c['rule1'].split()[3]).num_addresses <= 256"),
     ("the right database and user", "c['rule1'].split()[:3] == ['host', 'shop', 'shop_app']"), ("with scram passwords", "c['rule1'].split()[4] == 'scram-sha-256'")],
    ["The error names the host, user and database that had no rule.", "host database user address method.", "rule1 = host shop shop_app 10.0.2.15/32 scram-sha-256"],
    "read a pg_hba rejection")
svc("db-postgres-shared-buffers-low", "PostgreSQL uses 128MB of a 32GB server", "shared_buffers was never tuned.",
    "Set shared_buffers to about a quarter of RAM and reserve huge pages",
    "shared_buffers = 128MB\nhuge_pages = off",
    "shared_buffers = 8GB\nhuge_pages = try",
    [("about a quarter of RAM", "6 * GB <= size('shared_buffers') <= 12 * GB"), ("huge pages are used when available", "c['huge_pages'] in ('try', 'on')")],
    ["The default is meant for tiny machines.", "25% of RAM is the usual starting point.", "shared_buffers = 8GB, huge_pages = try."],
    "size shared_buffers")
svc("db-postgres-ssl-disabled", "Connections are not encrypted", "ssl is off and the key file is world readable.",
    "Enable TLS with a protected key and modern protocol",
    "ssl = off\nssl_cert_file = server.crt\nssl_key_file = server.key\nssl_key_mode = 0644\nssl_min_protocol_version = TLSv1",
    "ssl = on\nssl_cert_file = server.crt\nssl_key_file = server.key\nssl_key_mode = 0600\nssl_min_protocol_version = TLSv1.2",
    [("TLS is on", "c['ssl'] == 'on'"), ("only the server can read the key", "c['ssl_key_mode'] in ('0600', '600', '0400', '0640')"), ("old protocols are refused", "c['ssl_min_protocol_version'] in ('TLSv1.2', 'TLSv1.3')"), ("certificate and key stay configured", "c['ssl_cert_file'] == 'server.crt' and c['ssl_key_file'] == 'server.key'")],
    ["PostgreSQL refuses a group or world readable key.", "ssl on, key mode 0600, minimum TLSv1.2.", "ssl = on, ssl_key_mode = 0600."],
    "enable TLS on PostgreSQL")
svc("db-postgres-standby-stopped", "Streaming standby is not receiving WAL", "The standby's primary_conninfo points at the wrong host and it has no replication slot, so the primary recycled WAL.",
    "Reconnect the standby to 10.0.0.70 with a slot",
    "standby_signal = absent\nprimary_conninfo = host=10.0.0.99 port=5432 user=replicator\nprimary_slot_name =",
    "standby_signal = present\nprimary_conninfo = host=10.0.0.70 port=5432 user=replicator\nprimary_slot_name = standby1",
    [("it starts as a standby", "c['standby_signal'] == 'present'"), ("it follows the primary", "'host=10.0.0.70' in c['primary_conninfo'].split() and 'user=replicator' in c['primary_conninfo'].split()"), ("the primary keeps WAL for it", "c.get('primary_slot_name', '') != ''")],
    ["Without standby.signal the server starts as a normal primary.", "Correct the conninfo and name a replication slot.", "host=10.0.0.70, primary_slot_name = standby1."],
    "reconnect a streaming standby")
svc("db-postgres-statement-timeout", "Runaway queries block the OLTP workload", "statement_timeout is 0; reports run for hours, migrations need more time.",
    "Limit application statements while keeping migrations possible",
    "statement_timeout = 0\nlock_timeout = 0\nrole_app_statement_timeout = 0\nrole_migrator_statement_timeout = 0",
    "statement_timeout = 0\nlock_timeout = 5s\nrole_app_statement_timeout = 30s\nrole_migrator_statement_timeout = 2h",
    [("app statements are capped", "0 < secs('role_app_statement_timeout') <= 60"), ("migrations are not cut off early", "secs('role_migrator_statement_timeout') >= 3600 or c['role_migrator_statement_timeout'] == '0'"), ("lock waits are bounded", "0 < secs('lock_timeout') <= 30")],
    ["Timeouts can be set per role.", "A short limit for the app, a long one for migrations, and a lock_timeout.", "30s, 2h, 5s."],
    "scope statement timeouts by role")
svc("db-postgres-tablespace-new-disk", "Root disk is full: move indexes to the new volume", "A new 500 GB disk is mounted at /data2; nothing uses it.",
    "Define a tablespace on /data2 owned by postgres and use it for new indexes",
    "tablespace_location =\ndirectory_owner = root\ndefault_tablespace =\ntablespace_name = fast",
    "tablespace_location = /data2/pg_fast\ndirectory_owner = postgres\ndefault_tablespace = fast\ntablespace_name = fast",
    [("the location is on the new disk", "c['tablespace_location'].startswith('/data2/')"), ("postgres owns the directory", "c['directory_owner'] == 'postgres'"), ("new objects use it", "c['default_tablespace'] == c['tablespace_name'] != ''")],
    ["CREATE TABLESPACE needs an empty directory owned by postgres.", "Set the location, the owner and default_tablespace.", "/data2/pg_fast, owner postgres, default_tablespace = fast."],
    "add a PostgreSQL tablespace")
svc("db-postgres-wal-level-minimal", "Replication and archiving cannot be enabled: wal_level = minimal", "A standby is planned but wal_level is minimal and no WAL senders exist.",
    "Raise WAL detail for physical replication",
    "wal_level = minimal\nmax_wal_senders = 0\nmax_replication_slots = 0",
    "wal_level = replica\nmax_wal_senders = 10\nmax_replication_slots = 10",
    [("WAL carries enough for replicas", "c['wal_level'] in ('replica', 'logical')"), ("senders are available", "num('max_wal_senders') >= 2"), ("slots can be created", "num('max_replication_slots') >= 1")],
    ["minimal logs only what crash recovery needs.", "replica level plus WAL senders and slots; restart required.", "wal_level = replica, max_wal_senders = 10."],
    "choose wal_level for replication")
svc("db-postgres-work-mem-low", "Sorts spill to disk", "Reports write temporary files with work_mem 1MB; 50 report sessions, 16 GB free.",
    "Raise work_mem for the report role only",
    "work_mem = 1MB\nrole_report_work_mem = 1MB\nreport_sessions = 50",
    "work_mem = 4MB\nrole_report_work_mem = 128MB\nreport_sessions = 50",
    [("report sorts fit in memory", "size('role_report_work_mem') >= 64 * MB"), ("50 sessions with two sorts fit in 16 GB", "num('report_sessions') * 2 * size('role_report_work_mem') <= 16 * GB"), ("everyone else stays modest", "size('work_mem') <= 16 * MB")],
    ["work_mem is per sort, per session.", "Set it on the role that needs it and multiply for the worst case.", "role_report_work_mem = 128MB."],
    "tune work_mem per role")
svc("db-redis-down", "Redis will not start", "The port is taken by 6380's instance, the data directory is read only and memory is unlimited.",
    "Start Redis on 6379 with a writable directory and a memory limit",
    "port 6380\ndir /usr/share\nmaxmemory 0\ndaemonize no",
    "port 6379\ndir /var/lib/redis\nmaxmemory 2gb\ndaemonize yes",
    [("on port 6379", "num('port') == 6379"), ("the data directory is writable", "c['dir'] == '/var/lib/redis'"), ("memory is bounded", "size('maxmemory') > 0"), ("it runs as a daemon", "c['daemonize'] == 'yes'")],
    ["The log names the port and the directory.", "Use the standard port, the redis data directory and a limit.", "port 6379, dir /var/lib/redis."],
    "start Redis correctly")
svc("db-redis-maxmemory-noevict", "Redis cache returns OOM errors", "The cache is full and maxmemory-policy noeviction rejects writes. All keys are cache entries.",
    "Let the cache evict old keys",
    "maxmemory 4gb\nmaxmemory-policy noeviction",
    "maxmemory 4gb\nmaxmemory-policy allkeys-lru",
    [("old entries are evicted", "c['maxmemory-policy'] in ('allkeys-lru', 'allkeys-lfu')"), ("the limit is kept", "0 < size('maxmemory') <= 6 * GB")],
    ["noeviction means writes fail at the limit.", "For a pure cache evict across all keys; volatile-* needs TTLs.", "maxmemory-policy allkeys-lru"],
    "choose an eviction policy")
svc("db-redis-no-password", "Redis is exposed without a password", "It listens on every interface with protected-mode off.",
    "Require a password and limit exposure",
    "bind 0.0.0.0\nprotected-mode no\nrequirepass\nrename-command",
    "bind 127.0.0.1 10.0.0.80\nprotected-mode yes\nrequirepass Very-Long-Random-Secret-771\nrename-command FLUSHALL \"\"",
    [("a long password is required", "len(c.get('requirepass', '')) >= 16"), ("not bound to everything", "'0.0.0.0' not in c['bind']"), ("protected mode is on", "c['protected-mode'] == 'yes'"), ("FLUSHALL is disabled", "c.get('rename-command', '').startswith('FLUSHALL')")],
    ["An open Redis is remote code execution waiting to happen.", "requirepass, a specific bind, protected-mode and disabling dangerous commands.", "rename-command FLUSHALL \"\""],
    "harden Redis")
svc("db-redis-rdb-aof-conflict", "Redis loses hours of writes on restart", "Only an hourly snapshot is configured; AOF is off and writes are ignored when saving fails.",
    "Lose at most one second of writes",
    "appendonly no\nappendfsync no\nsave 3600 1\nstop-writes-on-bgsave-error no",
    "appendonly yes\nappendfsync everysec\nsave 3600 1\nstop-writes-on-bgsave-error yes",
    [("writes are appended to a log", "c['appendonly'] == 'yes'"), ("it is synced every second or better", "c['appendfsync'] in ('everysec', 'always')"), ("snapshots are still taken", "c.get('save', '') != ''"), ("failed saves stop writes", "c['stop-writes-on-bgsave-error'] == 'yes'")],
    ["RDB is a point-in-time copy.", "AOF with appendfsync everysec bounds the loss.", "appendonly yes, appendfsync everysec."],
    "combine RDB and AOF")
svc("db-redis-sentinel-down", "Sentinel does not fail over", "Three sentinels run but quorum is 3, the master address is wrong and down detection takes 10 minutes.",
    "Let two of three sentinels fail over in under a minute",
    "monitor_address 127.0.0.1\nquorum 3\ndown-after-milliseconds 600000\nsentinel_count 3",
    "monitor_address 10.0.0.90\nquorum 2\ndown-after-milliseconds 5000\nsentinel_count 3",
    [("it watches the real master", "c['monitor_address'] == '10.0.0.90'"), ("a majority can decide", "num('quorum') == 2"), ("failure is seen within a minute but not instantly", "1000 <= num('down-after-milliseconds') <= 60000"), ("still three sentinels", "num('sentinel_count') == 3")],
    ["The master runs on 10.0.0.90.", "Quorum 2 of 3 tolerates one dead sentinel.", "quorum 2, down-after-milliseconds 5000."],
    "configure Sentinel quorum")
svc("db-redis-thp-warning", "Latency spikes and THP warning", "Redis logs that Transparent Huge Pages is enabled and fork fails for lack of overcommit.",
    "Set the kernel parameters Redis asks for",
    "transparent_hugepage always\nvm.overcommit_memory 0\nnet.core.somaxconn 128\ntcp-backlog 511",
    "transparent_hugepage never\nvm.overcommit_memory 1\nnet.core.somaxconn 1024\ntcp-backlog 511",
    [("huge pages are off", "c['transparent_hugepage'] in ('never', 'madvise')"), ("fork for snapshots cannot fail spuriously", "num('vm.overcommit_memory') == 1"), ("the listen backlog is honoured", "num('net.core.somaxconn') >= num('tcp-backlog')")],
    ["Read the three warnings Redis prints at startup.", "THP off, overcommit 1, somaxconn at least tcp-backlog.", "transparent_hugepage never, vm.overcommit_memory 1."],
    "apply Redis host tuning")
svc("sim-mysql-wont-start", "MySQL will not start: the datadir is not writable and the log disk path is wrong", "mysqld aborts: cannot write to the data directory, cannot open the error log.",
    "Start mysqld again without touching the data",
    "datadir = /var/lib/mysql\ndatadir_owner = root\ndatadir_mode = 0500\nlog_error = /var/log/missing/error.log",
    "datadir = /var/lib/mysql\ndatadir_owner = mysql\ndatadir_mode = 0750\nlog_error = /var/log/mysql/error.log",
    [("mysqld can write its data", "c['datadir_owner'] == 'mysql' and c['datadir_mode'] in ('0700', '0750', '700', '750')"), ("the error log directory exists", "c['log_error'].startswith('/var/log/mysql/')"), ("the data directory was not moved", "c['datadir'] == '/var/lib/mysql'")],
    ["Which user runs mysqld?", "Owner mysql, mode 0750, and a log path in an existing directory.", "datadir_owner = mysql."],
    "fix startup permission errors")
svc("sim-postgres-refused", "Connection refused to PostgreSQL", "The server listens on localhost only and on port 5433; clients use db:5432.",
    "Accept TCP connections on the expected port",
    "listen_addresses = localhost\nport = 5433\nssl = on",
    "listen_addresses = *\nport = 5432\nssl = on",
    [("clients use port 5432", "num('port') == 5432"), ("it listens on the network", "c['listen_addresses'] in ('*', '0.0.0.0') or '10.' in c['listen_addresses']"), ("TLS stays on", "c['ssl'] == 'on'")],
    ["'Refused' means nothing listens at that address and port.", "listen_addresses and port; authentication comes later in pg_hba.conf.", "port = 5432, listen_addresses = *"],
    "tell 'connection refused' from an authentication failure")
