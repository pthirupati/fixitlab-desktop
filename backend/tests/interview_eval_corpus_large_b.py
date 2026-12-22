"""Synthetic interview-answer evaluation corpus (large, part B): Networking, SQL, Python."""

ITEMS = [
    # ---------------------------------------------------------------- Networking
    {
        "id": "net-tcp-lifecycle",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "Walk me through what happens on the wire when a client opens a TCP connection to a server and later closes it.",
        "expert": (
            "The client sends a SYN carrying its initial sequence number. The server replies with a SYN-ACK that acknowledges that number and "
            "offers its own, and the client completes the exchange with an ACK, so both ends agree on starting sequence numbers and the socket "
            "becomes ESTABLISHED. After that, data is tracked by sequence and acknowledgment numbers, the receive window throttles the sender, "
            "and lost segments are retransmitted after a timeout. Closing is done per direction: each side sends a FIN and the peer ACKs it, so "
            "it is four segments, and the side that closed first sits in TIME_WAIT for roughly two minutes so late packets die off. I would "
            "capture it with tcpdump filtering on SYN and FIN flags and look at socket states with ss -tan."
        ),
        "expert_terse": (
            "Three-way handshake, SYN then SYN-ACK then ACK, syncs sequence numbers. Data is acked and windowed. Teardown is FIN/ACK each way, "
            "initiator lingers in TIME_WAIT. Verify with tcpdump and ss."
        ),
        "expert_nonnative": (
            "First the client send SYN with a sequence number, then server answer with SYN and ACK together, and client send ACK. After this the "
            "connection is established and both side know the sequence numbers. During transfer every segment is acknowledged and the window "
            "size control how much data can be in flight. For closing, each side send FIN and the other side reply ACK, so four packets. The "
            "one who close first stay in TIME_WAIT some time. I can see all this in tcpdump or with ss command."
        ),
        "expert_typos": (
            "client sends a SYN, server replys with syn-ack, then client acks - thats the threeway handshake and it syncs the sequnce numbers. "
            "data flows with acks and a window for flow control, lost stuff gets retransmited. to close each side sends FIN and gets an ACK, "
            "the first closer sits in TIME_WAIT for a bit. i'd check it with tcpdump and ss -tan"
        ),
        "expert_cmd": (
            "tcpdump -nn -i eth0 'host 10.0.0.5 and tcp port 443 and (tcp[tcpflags] & (tcp-syn|tcp-fin|tcp-rst) != 0)'\n"
            "ss -tan state time-wait | wc -l"
        ),
        "good": (
            "It starts with the three-way handshake: SYN, SYN-ACK, ACK, which sets up sequence numbers. Then data is sent with acknowledgments "
            "and the window controlling flow. To close, both sides exchange FIN and ACK packets, and the closing side goes into TIME_WAIT. "
            "I would confirm all of this by capturing the traffic in Wireshark."
        ),
        "mediocre": (
            "The client and server do a handshake first to set up the connection, then they exchange data, and at the end they send a "
            "message to close the connection properly."
        ),
        "weak": "TCP just connects the two machines and sends the data reliably. When you are finished you close it. If it breaks, restart the app.",
        "wrong": (
            "TCP opens with a two-step exchange where the client sends an ACK and the server replies with a RST to authorize the session, and "
            "the connection is closed by a single UDP datagram carrying the final checksum. TIME_WAIT is the period the server waits for the "
            "client's DNS lookup to finish before accepting data."
        ),
        "offtopic": (
            "Honestly my favourite part of the job is the people. We have a great Friday lunch tradition, and last weekend I was hiking with "
            "friends, so I am pretty relaxed. I think good communication and a positive attitude matter most in any team."
        ),
        "stuffing": "SYN ACK SYN-ACK FIN RST handshake sequence window TIME_WAIT ESTABLISHED tcpdump ss netstat retransmit MSS window SYN FIN ACK Wireshark",
        "filler": (
            "In networking I would carefully analyse how connections behave, collaborate closely with the team and follow industry best "
            "practices. The goal is always a robust, scalable and reliable solution that delivers value to the business and our customers."
        ),
    },
    {
        "id": "net-subnet-hosts",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "For the network 10.20.30.64/26, what are the network address, broadcast address and number of usable hosts, and how did you work it out?",
        "expert": (
            "A /26 leaves six host bits, so each block has 64 addresses and the mask is 255.255.255.192. Blocks in the last octet start at 0, "
            "64, 128 and 192, which means 10.20.30.64 is the network address and the block runs through 10.20.30.127, which is the broadcast. "
            "The first and last addresses are not assignable to hosts, so there are 64 minus 2, which is 62 usable addresses, from .65 to .126. "
            "The quick check is that the block size is 256 minus the interesting mask octet, 256 minus 192. I would also verify with ipcalc "
            "10.20.30.64/26 or Python's ipaddress module, which prints the same range and host count."
        ),
        "expert_terse": "/26 means mask .192 and blocks of 64. Network is .64, broadcast .127, usable .65 through .126, so 62 hosts. ipcalc confirms.",
        "expert_nonnative": (
            "For /26 we have 6 bits for hosts, so 2 power 6 is 64 address in each subnet. The mask is 255.255.255.192. The subnet that start at "
            "64 is network address 10.20.30.64 and the broadcast is 10.20.30.127. We cannot use first and last, so usable hosts is 62, from 65 "
            "until 126. I can check this quickly with ipcalc tool."
        ),
        "expert_typos": (
            "/26 = 6 host bits so 64 addresses per block, mask is 255.255.255.192. blocks go 0,64,128,192 so network is 10.20.30.64 and "
            "broadcast is .127. minus network and broadcast thats 62 usable (.65-.126). id double check w/ ipcalc"
        ),
        "expert_cmd": (
            "ipcalc 10.20.30.64/26\n"
            "python3 -c \"import ipaddress as i;n=i.ip_network('10.20.30.64/26');print(n.network_address,n.broadcast_address,n.num_addresses-2)\""
        ),
        "good": (
            "A /26 has 64 addresses per subnet because six bits are left for hosts. The subnet starting at .64 has network address 10.20.30.64 "
            "and broadcast 10.20.30.127, and subtracting those two leaves 62 usable hosts. I would double check with an online subnet "
            "calculator or ipcalc."
        ),
        "mediocre": "A /26 is a fairly small subnet with a few dozen hosts. The network address is the first one and the broadcast is the last one in the range.",
        "weak": "I would just use a subnet calculator website. I think it gives around 100 hosts or so but I don't remember the exact math.",
        "wrong": (
            "A /26 uses a mask of 255.255.255.128, so the block has 128 addresses and the network address is 10.20.30.0 with a broadcast of "
            "10.20.30.255. Subtracting the gateway and DNS server leaves 126 usable hosts, and the broadcast is always the .255 address."
        ),
        "offtopic": (
            "I really enjoy mentoring junior folks and organizing our team offsites. Last month we did an escape room which was a blast. "
            "Outside work I like cooking and trying new coffee places, so I am quite flexible about the office schedule."
        ),
        "stuffing": "CIDR subnet mask 255.255.255.192 /26 network broadcast usable hosts 64 62 block size octet ipcalc VLSM host bits subnet 10.20.30.64",
        "filler": (
            "When dealing with networking and IP addressing I would approach the problem methodically, communicate clearly with stakeholders "
            "and make sure our design follows best practices so the solution stays scalable, maintainable and robust over time."
        ),
    },
    {
        "id": "net-dns-first-load-slow",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "Users complain a web app is slow only on the first load of the day. How would you check whether DNS resolution is responsible?",
        "expert": (
            "First separate the phases of the request. curl with a write-out format that prints time_namelookup, time_connect and "
            "time_starttransfer shows quickly whether name lookup is the big slice. Then I query the resolver directly with dig and compare "
            "the query time on a cold lookup against an immediate repeat, which should hit cache. If the first is slow I check the TTL on the "
            "record, since a very short TTL forces constant re-resolution, and I look at the resolvers in resolv.conf for a dead first "
            "entry that causes a timeout of several seconds before failover. Running dig against each resolver individually, plus a "
            "tcpdump on port 53, confirms where the delay is. After fixing it, I re-run the same timings to confirm."
        ),
        "expert_terse": (
            "curl -w with time_namelookup to isolate it, dig for cold versus cached query time, check TTLs and whether the first resolver in "
            "resolv.conf is dead and timing out. Retest after the fix."
        ),
        "expert_nonnative": (
            "I will first measure where the time is spent. With curl I print time_namelookup and compare to connect time. After that I use dig "
            "to query the DNS server, first time and second time, because second should come from cache. If first query take long, I check the "
            "TTL and also check if first nameserver in resolv.conf is not responding, because then client wait for timeout before it try the "
            "next one. I use tcpdump on port 53 to confirm."
        ),
        "expert_typos": (
            "id start w/ curl -w and look at time_namelookup vs connect to see if dns is the slow part. then dig the name twice, cold vs cached "
            "query time. also chek TTL and whether the first nameserver in resolv.conf is dead, that gives a multi second timeout befor "
            "failover. tcpdump port 53 to confrim"
        ),
        "expert_cmd": (
            "curl -s -o /dev/null -w 'dns=%{time_namelookup} conn=%{time_connect} ttfb=%{time_starttransfer}\\n' https://app.example.com\n"
            "dig app.example.com @10.0.0.2 +stats ; dig app.example.com @10.0.0.2 +stats\n"
            "cat /etc/resolv.conf ; tcpdump -nn port 53"
        ),
        "good": (
            "I would use curl with timing output to see how much time the name lookup takes, then run dig twice to compare cold and cached "
            "responses. I would also look at the DNS TTL and the resolver configuration, since a slow or unreachable first resolver can add "
            "delay. Then I would re-measure after any change."
        ),
        "mediocre": "I would test the DNS lookup time using something like nslookup or dig and see if it is slow compared to the rest of the page load.",
        "weak": "Probably it is a caching thing. I would ask users to clear their browser cache or just restart the DNS server to see if it helps.",
        "wrong": (
            "Slow first loads are caused by the TCP window being too small, so I would increase the MTU on the load balancer to 9000 and "
            "enable jumbo frames on the DNS server. DNS only uses ICMP so it cannot be the issue, and a traceroute will show it."
        ),
        "offtopic": (
            "I think the biggest thing is that we enjoy working together. Our team has a great sense of humour and we often grab coffee "
            "after standup. This weekend I'm planning a short trip to the coast, so I'm in a really good mood."
        ),
        "stuffing": "DNS dig nslookup curl time_namelookup TTL resolv.conf resolver cache recursive tcpdump port53 A record CNAME timeout failover cold cache",
        "filler": (
            "For a slow networking experience I would carefully analyse the whole situation, align with the relevant teams and apply best "
            "practices so that we deliver a robust and scalable solution that meets user expectations and business goals."
        ),
    },
    {
        "id": "net-mtu-blackhole",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "Over a site-to-site IPsec VPN, pings work and small web pages load, but large downloads and some HTTPS sessions hang. What do you suspect and how do you confirm and fix it?",
        "expert": (
            "That pattern points to an MTU or path MTU discovery problem. The tunnel adds encapsulation overhead, so full-size 1500 byte "
            "packets no longer fit, and if ICMP fragmentation-needed messages are filtered, the sender never learns to shrink its packets and "
            "large segments silently disappear. To confirm, I send pings with the don't-fragment bit set and step the payload size up, for "
            "example ping -M do -s 1400, until it fails, which gives the real usable MTU. The remedy is to clamp the TCP MSS on the tunnel "
            "interface, around 1360 for typical IPsec, or lower the interface MTU, and make sure ICMP type 3 code 4 is permitted. Then I "
            "retest the large download."
        ),
        "expert_terse": (
            "Classic MTU blackhole. Tunnel overhead plus blocked ICMP frag-needed breaks PMTUD. Prove it with ping -M do at increasing sizes, "
            "fix with TCP MSS clamping or lower MTU, allow ICMP type 3/4."
        ),
        "expert_nonnative": (
            "I suspect MTU problem. The VPN tunnel add extra header, so packet of 1500 bytes is too big, and if firewall block the ICMP message "
            "about fragmentation, the sender do not know it must send smaller packets. To confirm, I use ping with do-not-fragment flag and "
            "increase the size until it fail. To fix, I set MSS clamping on the tunnel interface or reduce the MTU, and I allow the needed ICMP "
            "type. After that I test the download again."
        ),
        "expert_typos": (
            "sounds like an mtu / pmtud blackhole. tunnel overhead means 1500 byte packets dont fit and if icmp frag needed is blocked the "
            "sender never shrinks them. test w/ ping -M do -s 1400 and walk the size up till it dies. fix = clamp tcp mss on the tunnel or lower "
            "the mtu, and let icmp type 3 code 4 thru"
        ),
        "expert_cmd": (
            "ping -M do -s 1472 10.2.0.10 ; ping -M do -s 1400 10.2.0.10\n"
            "tracepath 10.2.0.10\n"
            "iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu"
        ),
        "good": (
            "It sounds like an MTU problem because the VPN encapsulation reduces the usable packet size, and large packets get dropped when "
            "path MTU discovery is blocked. I would test with ping using the don't-fragment flag at different sizes, then fix it by "
            "adjusting the MTU or clamping the TCP MSS on the tunnel."
        ),
        "mediocre": "It might be an MTU issue with the VPN, since small packets work but large ones do not. I would try adjusting the MTU value.",
        "weak": "Maybe the VPN is just flaky. I would restart the tunnel and ask the ISP if there is any problem with their line.",
        "wrong": (
            "This is a classic ARP table overflow on the VPN gateway. The fix is to raise the TTL on all packets to 255 and disable the "
            "spanning tree protocol on the tunnel, because STP blocks large frames while allowing small ICMP echo requests through."
        ),
        "offtopic": (
            "I find that the best teams are the ones that celebrate small wins together. We recently had a potluck and I brought homemade "
            "dumplings. On weekends I mostly relax, watch football and catch up with my family."
        ),
        "stuffing": "MTU PMTUD MSS clamping IPsec tunnel overhead fragmentation DF bit ICMP type3 code4 ping -M do tracepath 1500 1400 ESP GRE encapsulation",
        "filler": (
            "With VPN issues in networking I would take a structured approach, work with all stakeholders and apply industry best practices "
            "to ensure we deliver a reliable, secure and scalable solution that the whole organisation can depend on."
        ),
    },
    {
        "id": "net-packet-loss-localize",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "An application sees intermittent packet loss reaching a service in another data center. How would you find which hop is responsible and avoid false conclusions?",
        "expert": (
            "I would run mtr in report mode with a few hundred cycles, since a single traceroute is too noisy, and read it carefully. Loss "
            "that appears at one hop but vanishes at later hops is usually just ICMP rate limiting on that router's control plane, so it's "
            "not real. Loss that starts at a hop and persists through every hop after it is genuine, and the first hop where it starts is my "
            "suspect. I run it in both directions because paths can be asymmetric, and I use TCP or UDP probes on the actual service port in "
            "case ICMP is deprioritized. Then I hand the provider the evidence, and after a fix I repeat the same test to confirm it is clean."
        ),
        "expert_terse": (
            "mtr --report with many cycles, both directions. Loss only counts if it persists to the destination; single-hop loss is ICMP "
            "rate limiting. Use TCP probes on the service port, send evidence to the carrier, retest."
        ),
        "expert_nonnative": (
            "I use mtr with report mode and many cycles because traceroute one time is not enough. I look where the loss start. If one router "
            "show loss but next routers are fine, it is only because router limit ICMP replies, not a real problem. If loss continue to all "
            "next hops, then this is the real place. I also test from both side, because the return path can be different, and use TCP mode "
            "to the real port."
        ),
        "expert_typos": (
            "run mtr --report -c 300 not a single traceroute. if one hop shows loss but the hops after are clean its just icmp ratelimiting, "
            "ignore it. real loss shows from a hop all the way to the end. test both directions bc paths can be asymetric, and try tcp probes on "
            "the real port. then send the data to the carrier"
        ),
        "expert_cmd": (
            "mtr -rwn -c 300 dc2-svc.example.net\n"
            "mtr -rwn -T -P 443 -c 300 dc2-svc.example.net\n"
            "# repeat from the far side toward the source"
        ),
        "good": (
            "I would use mtr over a longer period rather than a single traceroute, and look for the hop where loss begins and continues to the "
            "destination. Loss at only one intermediate hop is often ICMP rate limiting. I would also test in both directions and share the "
            "results with the network provider."
        ),
        "mediocre": "I would run a traceroute or ping to the destination to see where the packets get lost along the path and then contact whoever owns that hop.",
        "weak": "I would ping it for a while and if it keeps dropping I would reboot the router or open a ticket with the provider.",
        "wrong": (
            "Packet loss is always caused by the destination's DNS cache being full, so the right approach is to flush the ARP cache on every "
            "hop router and then lower the TCP window to 1. Any loss shown in a traceroute at any hop means that exact router is broken."
        ),
        "offtopic": (
            "What I like about this field is the variety, and my colleagues are great. We had a team dinner last week at a new ramen place. "
            "I also coach my kid's soccer team on Saturdays, so planning and communication come up all the time."
        ),
        "stuffing": "mtr traceroute ping packet loss hop ICMP rate limiting asymmetric routing TCP probe report cycles latency jitter carrier path both directions",
        "filler": (
            "For intermittent networking problems I would stay calm, gather the relevant context, partner with the right teams and apply best "
            "practices so we can deliver a robust and scalable resolution for everyone involved."
        ),
    },
    {
        "id": "net-dual-isp-bgp-design",
        "technology": "Networking",
        "topic": "networking",
        "round_type": "technical",
        "question": "Design a dual-ISP internet edge with BGP for a company with its own provider-independent prefix. How do you get failover, control inbound and outbound traffic, and avoid becoming a transit network?",
        "expert": (
            "I'd use two edge routers, one per ISP, each with an eBGP session and iBGP between them, announcing our PI prefix to both. "
            "Outbound is controlled with local preference, for example higher on the primary, and inbound by AS-path prepending or provider "
            "communities on the less-preferred link. To avoid transit, outbound policy accepts only our own prefix, via a prefix-list or "
            "AS-path filter that matches locally originated routes, and inbound I filter bogons and overly long prefixes and limit max "
            "prefixes. BFD gives sub-second failure detection so sessions drop quickly. I'd also run RPKI origin validation. Verification is "
            "show bgp summary, the advertised-routes output per neighbor, and pulling a link in a maintenance window to watch convergence."
        ),
        "expert_terse": (
            "Two edge routers, eBGP to each ISP, iBGP between them. Local-pref for outbound, prepending or communities for inbound. Export "
            "filter only our own prefix to avoid transit, import filters with max-prefix, BFD for fast failover, test by pulling a link."
        ),
        "expert_nonnative": (
            "I will put two edge routers, each one connect to different ISP with eBGP, and between the routers iBGP. We announce our own "
            "prefix to both ISP. For outbound traffic I set local preference higher for primary. For inbound I use AS path prepend on the "
            "backup link. To not become transit, I send only our prefix with prefix-list filter, and filter what we receive with max prefix "
            "limit. I add BFD for fast detect of failure and I test by disconnect one link."
        ),
        "expert_typos": (
            "two edge routers one per isp, ebgp to each plus ibgp between them, announce our PI prefix to both. outbound pref via local-pref, "
            "inbound w/ as-path prepending or communites on the backup. to not be transit only export our own prefix (prefix list) and filter "
            "inbound + max-prefix. bfd for fast failover. test by pullin a link in a window"
        ),
        "expert_cmd": (
            "ip prefix-list OURS permit 203.0.113.0/24\n"
            "route-map TO-ISP-B permit 10 ; match ip address prefix-list OURS ; set as-path prepend 65010 65010\n"
            "neighbor 198.51.100.1 remote-as 64500 ; neighbor 198.51.100.1 maximum-prefix 1000 ; neighbor 198.51.100.1 fall-over bfd\n"
            "show bgp summary ; show bgp neighbors 198.51.100.1 advertised-routes"
        ),
        "good": (
            "I would use two routers with eBGP sessions to each ISP and announce our prefix to both. Local preference would choose the "
            "outbound path and AS-path prepending would influence inbound traffic. I'd add prefix-list filters so we only advertise our own "
            "prefix, which prevents transit, and use BFD for fast failover, then test by taking a link down."
        ),
        "mediocre": "Use two ISPs with BGP so if one fails the other takes over, and set up some filters and preferences to control which link is used.",
        "weak": "Connect to both ISPs and use a failover script that switches the default route if the first one goes down. Reboot the router if needed.",
        "wrong": (
            "I would run OSPF with each ISP and redistribute the full internet table into our LAN, then use HSRP priority to steer inbound "
            "traffic. To prevent transit, I would disable BGP keepalives so sessions stay passive and just enable spanning tree on both uplinks."
        ),
        "offtopic": (
            "I like workplaces with open communication and plenty of flexibility. Over the weekend I want to try a new hiking trail, and "
            "maybe repaint my living room. I always say that a team that has fun together delivers well together."
        ),
        "stuffing": "BGP eBGP iBGP local-pref AS-path prepend communities prefix-list route-map max-prefix BFD RPKI transit PI prefix multihoming MED bogon filter convergence",
        "filler": (
            "For a resilient internet edge I would gather requirements, collaborate with stakeholders and follow industry best practices. "
            "The aim is a robust, highly available and scalable networking architecture that grows with the business and stays maintainable."
        ),
    },
    # ---------------------------------------------------------------- SQL
    {
        "id": "sql-inner-vs-left-join",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "What is the difference between an INNER JOIN and a LEFT JOIN, and how would you list customers who have never placed an order?",
        "expert": (
            "An inner join returns only rows where the join condition matches on both sides, so customers without orders vanish from the "
            "result. A left join keeps every row from the left table and fills the right-hand columns with NULL where there is no match. "
            "That makes it the natural tool for finding absences: select from customers left join orders on the customer id, then filter "
            "where the order's primary key is NULL. One trap is putting a filter on the right table in the WHERE clause, which silently turns "
            "the left join into an inner join; such conditions belong in the ON clause. NOT EXISTS is an equivalent alternative, and I'd "
            "compare row counts against a count of customers to verify."
        ),
        "expert_terse": (
            "Inner keeps only matched rows; left keeps all left rows with NULLs for misses. Never-ordered customers: left join orders and "
            "WHERE orders.id IS NULL, or NOT EXISTS. Right-table filters go in ON."
        ),
        "expert_nonnative": (
            "Inner join give only the rows that have match in both tables. Left join give all rows from left table, and when there is no "
            "match the columns from right table are NULL. For customers without orders I do left join from customers to orders and then "
            "filter where order id is NULL. I must be careful to not put condition of orders table in WHERE, because it remove the NULL rows. "
            "NOT EXISTS also can do the same."
        ),
        "expert_typos": (
            "inner join = only rows that match both sides, left join = all left rows w/ NULLs where theres no match. for customers w no orders "
            "do customers c left join orders o on o.customer_id=c.id where o.id is null. watch out filtering the right table in WHERE it "
            "kills the nulls, put it in ON. not exists works too"
        ),
        "expert_cmd": (
            "SELECT c.id, c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.id IS NULL;\n"
            "SELECT c.id FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id);"
        ),
        "good": (
            "An inner join only returns rows that match in both tables, while a left join returns all rows from the left table with NULLs "
            "where there is no match. To find customers with no orders I would left join orders and filter where the order id IS NULL, then "
            "sanity check the count."
        ),
        "mediocre": "An inner join returns matching rows and a left join returns all rows from the first table. For customers without orders you use a left join.",
        "weak": "A join combines two tables. I would just look through the orders table and compare with the customer list manually or in Excel.",
        "wrong": (
            "An inner join returns every row from both tables and pads the gaps with zeros, while a left join sorts the left table first. "
            "To find customers without orders, run an inner join and add GROUP BY customer with HAVING COUNT equal to NULL."
        ),
        "offtopic": (
            "I really value a supportive team culture. Our group does a monthly board game night and I bring snacks. Lately I've been "
            "learning to bake sourdough on weekends, which has been a fun challenge."
        ),
        "stuffing": "JOIN INNER LEFT OUTER NULL ON WHERE IS NULL NOT EXISTS customers orders foreign key anti-join SELECT matching rows LEFT JOIN NULL",
        "filler": (
            "When working with SQL I would carefully understand the requirements, collaborate with stakeholders and follow best practices to "
            "write clean, maintainable queries that deliver a robust and scalable solution for the business."
        ),
    },
    {
        "id": "sql-where-vs-having",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "Write the logic to find customers who placed more than five orders in the last 30 days. When do you use WHERE versus HAVING?",
        "expert": (
            "I filter the rows first, then aggregate, then filter the aggregates. WHERE runs before grouping and works on individual rows, so "
            "it restricts to orders with created_at in the last thirty days. Then I group by customer id and use HAVING count(*) greater than "
            "five, because HAVING is evaluated after the aggregation and is the only place an aggregate can be used as a condition. Putting "
            "the date filter in WHERE rather than HAVING matters for performance since it reduces rows before grouping and can use an index "
            "on the date column. I'd run EXPLAIN to confirm and spot check one customer's rows by hand."
        ),
        "expert_terse": (
            "WHERE on created_at >= now() - 30 days, GROUP BY customer_id, HAVING COUNT(*) > 5. WHERE filters rows pre-aggregation, HAVING "
            "filters groups after."
        ),
        "expert_nonnative": (
            "First I use WHERE to take only the orders from last 30 days, because WHERE work on each row before grouping. Then I do GROUP BY "
            "customer id and HAVING count more than 5, because HAVING is for conditions on aggregate result and it run after grouping. The "
            "date filter in WHERE is also better for speed, can use index. I check one customer manually to verify."
        ),
        "expert_typos": (
            "where filters rows before grouping so put the date condition there (created_at >= now() - interval '30 days'), then group by "
            "customer_id and having count(*) > 5. having runs after the aggregation. date in where is faster too, can hit the index. then "
            "spotcheck one custmer"
        ),
        "expert_cmd": (
            "SELECT customer_id, COUNT(*) FROM orders WHERE created_at >= NOW() - INTERVAL '30 days' GROUP BY customer_id HAVING COUNT(*) > 5;"
        ),
        "good": (
            "I would filter the orders to the last 30 days with WHERE, group by customer, and use HAVING COUNT(*) > 5. WHERE applies to rows "
            "before grouping and HAVING applies to the aggregated groups. I'd test it against a known customer."
        ),
        "mediocre": "You group the orders by customer and count them, and use HAVING to keep the ones with more than five. WHERE is for normal filters.",
        "weak": "Just select the customers and count their orders. I think WHERE and HAVING are mostly the same thing, either works.",
        "wrong": (
            "Use WHERE COUNT(*) > 5 to filter the customers, since WHERE is evaluated after the aggregation. HAVING is only for filtering "
            "dates and it must come before GROUP BY, otherwise the optimizer rewrites it into a full table scan."
        ),
        "offtopic": (
            "I'm a big believer in work-life balance. After work I usually go to the gym and then cook with my partner. Our team also has a "
            "great Slack channel for sharing memes, which keeps morale high."
        ),
        "stuffing": "SELECT GROUP BY HAVING COUNT WHERE aggregate created_at INTERVAL 30 days customer_id orders index filter DISTINCT COUNT HAVING WHERE",
        "filler": (
            "For reporting questions in SQL I would take time to analyse the data model, communicate with the team and apply best practices, "
            "making sure the final query is clean, scalable and reliable for the business."
        ),
    },
    {
        "id": "sql-slow-query-explain",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "A query that ran in milliseconds last year now takes 20 seconds as the table grew to 80 million rows. How do you investigate and fix it?",
        "expert": (
            "I'd start by getting the real plan with EXPLAIN ANALYZE, including buffers on Postgres, rather than guessing. What I look for is "
            "a sequential scan on a big table, a large gap between estimated and actual rows, which signals stale statistics, sorts spilling "
            "to disk, or a nested loop on a huge input. If the filter or join column has no usable index, I add one, matching the column "
            "order to the predicate and sort, and create it concurrently to avoid blocking writes. If estimates are off I run ANALYZE. I also "
            "check that the predicate is sargable, so no function wrapped around the indexed column. Afterwards I compare the new plan and timing "
            "and watch for regressions on write latency."
        ),
        "expert_terse": (
            "EXPLAIN (ANALYZE, BUFFERS). Look for seq scans, bad row estimates, disk sorts. Add the right composite index concurrently, ANALYZE "
            "for stats, make predicates sargable, re-time."
        ),
        "expert_nonnative": (
            "First I run EXPLAIN ANALYZE to see the real execution plan, not to guess. I look if there is sequential scan on the big table, or "
            "the estimated rows are very different from actual rows, this mean the statistics are old. If no index on the filter column, I "
            "create the index, with concurrently option so the writes are not blocked. I also check we not use function on the indexed "
            "column. Then I run the query again and compare the time."
        ),
        "expert_typos": (
            "id run explain analyze w/ buffers first. look for seq scans on the big table, estimated vs actual rows way off (stale stats -> "
            "run analyze), sorts spilling to disk. add a composite index that matches the where/order by, create index concurrently so writes "
            "dont block. also dont wrap the column in a function. retest after"
        ),
        "expert_cmd": (
            "EXPLAIN (ANALYZE, BUFFERS) SELECT ... ;\n"
            "ANALYZE orders;\n"
            "CREATE INDEX CONCURRENTLY idx_orders_cust_created ON orders (customer_id, created_at);\n"
            "EXPLAIN (ANALYZE, BUFFERS) SELECT ... ;"
        ),
        "good": (
            "I would run EXPLAIN ANALYZE to see the plan and check whether it is doing a full table scan. If so, I would add an index on the "
            "columns used in the WHERE clause, update the statistics, and then rerun the query to confirm it is faster."
        ),
        "mediocre": "I would look at the query execution plan and probably add an index to speed it up since the table is much bigger now.",
        "weak": "Add more RAM or upgrade the database server, or maybe restart the database. Big tables are just slow.",
        "wrong": (
            "The 20 seconds comes from the transaction log being too small, so I would drop all the indexes to reduce write overhead, "
            "convert the table to a view and set the isolation level to SERIALIZABLE, which makes SELECT queries use parallel joins."
        ),
        "offtopic": (
            "I think communication is key in every role. Our team has weekly retro meetings and we always end with a fun icebreaker. I'm "
            "also training for a half marathon, so my weekends are mostly long runs and pancakes."
        ),
        "stuffing": "EXPLAIN ANALYZE index seq scan composite index statistics ANALYZE VACUUM sargable cardinality join order buffers CONCURRENTLY planner B-tree rows estimate",
        "filler": (
            "For a slow SQL query I would approach it systematically, work together with the team and follow best practices so the outcome "
            "is a robust, scalable solution that keeps our users happy and the system performant."
        ),
    },
    {
        "id": "sql-deadlock-diagnosis",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "Production logs show occasional deadlock detected errors on an orders database. How do you diagnose the cause and prevent them?",
        "expert": (
            "A deadlock means two transactions each hold a lock the other needs, and the database aborts one as the victim. I'd first pull "
            "the deadlock details: in Postgres the server log with log_lock_waits on shows both statements and the relations, and in MySQL "
            "SHOW ENGINE INNODB STATUS prints the latest deadlock. Typically it comes from two code paths updating the same rows in a different "
            "order. The fix is to make every transaction touch tables and rows in a consistent order, keep transactions short, avoid user "
            "interaction mid-transaction, and use SELECT FOR UPDATE up front. The application should also retry the aborted transaction. I "
            "verify by watching the deadlock counter drop after the change."
        ),
        "expert_terse": (
            "Read the deadlock report from the DB log or SHOW ENGINE INNODB STATUS to see the conflicting statements. Usually inconsistent "
            "lock ordering. Fix by consistent ordering, short transactions, lock early, and retry the victim."
        ),
        "expert_nonnative": (
            "Deadlock is when two transaction wait for each other lock, and database kill one of them. I first read the deadlock information, "
            "in Postgres from log and in MySQL with SHOW ENGINE INNODB STATUS, to see which queries are involved. Mostly the reason is that "
            "different code update rows in different order. So I make the order same everywhere, I keep the transaction short, and I add a "
            "retry in the application for the killed transaction. Then I monitor that deadlocks are less."
        ),
        "expert_typos": (
            "a deadlock is two txns holding locks the other needs, db kills one. first pull the deadlock info - postgres log (log_lock_waits) "
            "or show engine innodb status in mysql - to see both queries. usually its different lock order in two code paths. fix: same order "
            "everywhere, short transactons, lock rows up front w/ select for update, and retry the victim in the app"
        ),
        "expert_cmd": (
            "SHOW ENGINE INNODB STATUS\\G\n"
            "ALTER SYSTEM SET log_lock_waits = on; SELECT pg_reload_conf();\n"
            "SELECT * FROM pg_locks l JOIN pg_stat_activity a USING (pid) WHERE NOT l.granted;"
        ),
        "good": (
            "I would check the database's deadlock log to see which two statements collide. Usually it's two transactions updating the same "
            "rows in different order. I would make them lock in a consistent order, keep transactions short, and add retry logic for the "
            "aborted one."
        ),
        "mediocre": "Deadlocks happen when two transactions block each other. I would look at the logs and try to shorten the transactions.",
        "weak": "Just restart the database when it happens and tell the developers to try again. Deadlocks are normal on busy systems.",
        "wrong": (
            "Deadlocks are caused by missing indexes filling the buffer pool, so I would raise the lock timeout to one hour and switch every "
            "table to MyISAM, which has row-level locking and therefore can never deadlock."
        ),
        "offtopic": (
            "I love how friendly everyone is here. Every Friday we have a casual happy hour and my favourite is the trivia night. I'm also "
            "planning a camping trip with some friends next weekend if the weather holds."
        ),
        "stuffing": "deadlock lock ordering transaction SELECT FOR UPDATE victim retry innodb status pg_locks log_lock_waits isolation rollback row lock wait timeout deadlock",
        "filler": (
            "When facing database problems like this in SQL, I would stay methodical, communicate openly and follow best practices so that "
            "we deliver a robust and scalable solution while supporting the team and the business."
        ),
    },
    {
        "id": "sql-lost-update-concurrency",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "Two concurrent requests read an account balance, each subtract 50 and write back, and one withdrawal gets lost. Explain why and show how to prevent it.",
        "expert": (
            "That's a lost update caused by a read-modify-write race. Both transactions read, say, 100, compute 50 in application code, and "
            "the second write overwrites the first, so the account ends at 50 instead of zero. Under default read committed nothing stops it. "
            "The simplest fix is to push the arithmetic into the database with a single statement, update accounts set balance = balance - 50 "
            "where id = 7 and balance >= 50, which takes a row lock for the update. Alternatives are SELECT FOR UPDATE to lock the row up "
            "front, optimistic concurrency with a version column and retry, or serializable isolation with retries. I'd confirm with a "
            "concurrent test that fires many parallel withdrawals and checks the final balance."
        ),
        "expert_terse": (
            "Classic lost update: read-modify-write race at read committed. Use an atomic UPDATE balance = balance - 50 with a guard, or "
            "SELECT FOR UPDATE, or a version column with retry. Prove with a parallel test."
        ),
        "expert_nonnative": (
            "This is lost update problem. Both request read the same balance, for example 100, then both write 50, so one withdrawal is lost. "
            "The best way is do the subtraction inside the database in one UPDATE statement, with condition that balance is enough, so the "
            "row is locked. Other ways are SELECT FOR UPDATE, or version column for optimistic lock and retry, or serializable isolation. I "
            "test it by sending many parallel requests and check the final balance."
        ),
        "expert_typos": (
            "its a lost update, read-modify-write race. both read 100, both write 50, second one overwrites. fix by doing it atomically in sql: "
            "update accounts set balance = balance - 50 where id=7 and balance >= 50. or select for update, or a version column w/ retry, "
            "or serializable. then load test w parallel withdrawls to check"
        ),
        "expert_cmd": (
            "UPDATE accounts SET balance = balance - 50 WHERE id = 7 AND balance >= 50;\n"
            "BEGIN; SELECT balance FROM accounts WHERE id = 7 FOR UPDATE; UPDATE accounts SET balance = balance - 50 WHERE id = 7; COMMIT;"
        ),
        "good": (
            "Both requests read the same balance and overwrite each other, which is a lost update. I would do the subtraction in a single "
            "atomic UPDATE statement or lock the row with SELECT FOR UPDATE so the second request waits, and then test with concurrent "
            "requests."
        ),
        "mediocre": "It is a race condition between the two requests. You need some kind of locking or a transaction to make sure only one updates at a time.",
        "weak": "Probably a bug in the app. I would add a small delay between requests or have users retry if the balance looks wrong.",
        "wrong": (
            "This happens because the database cache returns stale data, so you should add an index on the balance column and clear the query "
            "cache after every write. Using READ UNCOMMITTED isolation guarantees that each transaction sees the latest committed value."
        ),
        "offtopic": (
            "I enjoy teams that share knowledge openly. We run a lunch and learn every other Thursday and I once presented on travel photography. "
            "This weekend I might visit my parents and help them in the garden."
        ),
        "stuffing": "lost update race condition transaction isolation SELECT FOR UPDATE atomic UPDATE row lock optimistic version column retry serializable read committed balance",
        "filler": (
            "For concurrency topics in SQL I would think carefully about the problem, align with my colleagues and apply best practices to "
            "deliver a reliable, scalable and robust solution that protects the business."
        ),
    },
    {
        "id": "sql-online-schema-change",
        "technology": "SQL",
        "topic": "database",
        "round_type": "technical",
        "question": "How would you add a NOT NULL column with a default value to a 500-million-row production table with no downtime and no long locks?",
        "expert": (
            "The danger is a table rewrite or a long ACCESS EXCLUSIVE lock that blocks every query. On modern Postgres, adding a column with a "
            "constant default is a metadata-only change, but I'd still set lock_timeout so the DDL fails fast instead of queueing behind a "
            "long transaction and blocking everyone. On older versions or MySQL I'd add the column as nullable without a default, deploy code "
            "that writes it, backfill in small batches of a few thousand rows with pauses to limit replication lag and WAL, then add the "
            "constraint using NOT VALID plus VALIDATE CONSTRAINT, or a check, before setting NOT NULL. Tools like gh-ost or pt-online-schema-change "
            "handle MySQL. I'd rehearse on a clone and monitor lock waits and lag."
        ),
        "expert_terse": (
            "Nullable column first, no rewrite, with lock_timeout. Code writes it, batch backfill with throttling, then validate a NOT VALID "
            "check and set NOT NULL. gh-ost or pt-osc on MySQL. Rehearse on a clone."
        ),
        "expert_nonnative": (
            "The risk is a table rewrite or long lock that block all queries. I set lock_timeout so the ALTER fail fast if it cannot get the "
            "lock. I add the column first as nullable, without heavy default, and update the application to write it. Then I fill old rows in "
            "small batches with short sleep, so replication lag stay low. After that I add the check constraint as NOT VALID, validate it, "
            "and set NOT NULL. For MySQL I can use gh-ost. I test first on a copy."
        ),
        "expert_typos": (
            "main risk is a table rewrite / long exclusive lock. set lock_timeout so the alter fails fast. add the column nullable first, "
            "ship code that writes it, backfill in small batches w/ sleeps to keep replication lag down, then add a check NOT VALID, validate, "
            "and set not null. mysql -> gh-ost or pt-osc. rehersal on a clone first"
        ),
        "expert_cmd": (
            "SET lock_timeout = '3s'; ALTER TABLE events ADD COLUMN source text;\n"
            "UPDATE events SET source = 'web' WHERE id BETWEEN 1 AND 5000 AND source IS NULL;  -- loop in batches\n"
            "ALTER TABLE events ADD CONSTRAINT src_nn CHECK (source IS NOT NULL) NOT VALID;\n"
            "ALTER TABLE events VALIDATE CONSTRAINT src_nn; ALTER TABLE events ALTER COLUMN source SET NOT NULL;"
        ),
        "good": (
            "I would add the column as nullable first so there is no table rewrite, then deploy code that writes it and backfill existing "
            "rows in small batches to avoid long locks and replication lag. Finally I would add the NOT NULL constraint and test it on a "
            "copy of production first."
        ),
        "mediocre": "I would add the column in several steps, backfill the data in batches, and only add the constraint at the end to avoid locking the table.",
        "weak": "Do the ALTER TABLE at night when there is little traffic and hope it finishes, or put the site in maintenance mode.",
        "wrong": (
            "Just run ALTER TABLE with the default and NOT NULL in one statement inside a SERIALIZABLE transaction, which makes the database "
            "copy rows in the background without locking. Dropping the primary key first will make the change much faster."
        ),
        "offtopic": (
            "I'm quite social, so I like workplaces with a good vibe. We had a surprise birthday party for a colleague last week and I made "
            "the playlist. This Sunday I'm just planning to sleep in and binge a new series."
        ),
        "stuffing": "ALTER TABLE lock_timeout backfill batch NOT VALID VALIDATE CONSTRAINT gh-ost pt-online-schema-change replication lag metadata-only default nullable migration rewrite",
        "filler": (
            "For a large production SQL migration I would plan carefully, coordinate with every team involved and follow best practices to "
            "ensure a smooth, robust and scalable rollout with minimal risk to the business."
        ),
    },
    # ---------------------------------------------------------------- Python
    {
        "id": "py-mutable-default-arg",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "A function def add_item(item, bucket=[]) keeps accumulating items across calls. Why does this happen and how do you fix it?",
        "expert": (
            "Default argument values are evaluated once, when the def statement runs, not on each call. So the empty list is a single object "
            "stored on the function, and every call that omits bucket mutates that same list, which is why items pile up between calls. The "
            "standard fix is to use None as the sentinel and create a fresh list inside the body when the argument is None. The same trap "
            "applies to dicts, sets and any mutable default. You can see the shared object by inspecting add_item.__defaults__. I'd verify "
            "with a quick test calling the function twice and asserting the second result has only one item."
        ),
        "expert_terse": (
            "Defaults are evaluated once at definition, so the one list is shared across calls. Use bucket=None and create the list inside "
            "if it's None. Check __defaults__, add a test."
        ),
        "expert_nonnative": (
            "In Python the default value is created one time when function is defined, not every time when it is called. So the list is same "
            "object in all calls, and it keep the old items. To fix, I use None as default and inside function I create new list if bucket "
            "is None. This is also for dict and set. I can see it in __defaults__ and I write a small test with two calls."
        ),
        "expert_typos": (
            "default args are evaluated once when the function is defined, not per call, so that one list is shared by every call and keeps "
            "growing. fix: bucket=None then 'if bucket is None: bucket = []' inside. same problem w dicts and sets. can see it in "
            "add_item.__defaults__, add a quick test calling it twice"
        ),
        "expert_cmd": (
            "def add_item(item, bucket=None):\n"
            "    if bucket is None: bucket = []\n"
            "    bucket.append(item); return bucket\n"
            "add_item.__defaults__"
        ),
        "good": (
            "The default list is created once when the function is defined and then reused by every call, so it keeps accumulating. The fix "
            "is to default to None and create a new list inside the function. I would write a test that calls it twice to confirm."
        ),
        "mediocre": "The default list is shared between calls because it is mutable. You should use None as the default and create a list inside.",
        "weak": "Python lists are weird like that. I would just pass a new list every time when calling the function, or avoid defaults.",
        "wrong": (
            "This is caused by Python's garbage collector not clearing the list until the interpreter exits. Fix it by calling gc.collect() at "
            "the start of the function or by declaring the parameter as global so each call gets a clean copy."
        ),
        "offtopic": (
            "I like being in a team that jokes around a bit. Last week we did a team quiz and I came second. Outside of work I'm into "
            "photography and I'm hoping to get out to the mountains this weekend."
        ),
        "stuffing": "mutable default argument None sentinel __defaults__ list dict function definition evaluated once shared state append copy pitfall bucket default None",
        "filler": (
            "With Python I would write clean, readable code, collaborate with my teammates and follow best practices so that the solution is "
            "robust, maintainable and scalable for the long term."
        ),
    },
    {
        "id": "py-generator-large-file",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "You must process a 20 GB log file in Python on a machine with 8 GB of RAM. How do you structure the code so memory stays flat?",
        "expert": (
            "I'd stream it instead of loading it. Opening the file and iterating over it line by line reads through a buffer, so only one "
            "line is in memory at a time, unlike read() or readlines(), which pull everything in. I'd wrap the parsing in generator functions "
            "so each stage yields one record and the stages chain lazily, and aggregate incrementally with counters or a running dict rather "
            "than collecting a list. For binary or very long lines I'd read fixed-size chunks. If speed matters, I can split byte ranges "
            "across multiprocessing workers. To verify, I'd watch resident memory with /usr/bin/time -v or tracemalloc while it runs, "
            "and confirm it stays flat."
        ),
        "expert_terse": (
            "Iterate the file object lazily, chain generators, aggregate incrementally, never readlines(). Chunked reads for odd formats. "
            "Check peak RSS with /usr/bin/time -v."
        ),
        "expert_nonnative": (
            "I will not load whole file to memory. I open the file and loop line by line, so Python read with buffer and only one line is in "
            "memory. I write the parsing steps as generators with yield, so data go through step by step. For result I use counter or "
            "dictionary updated each line, not big list. If needed I read by chunks. To check, I measure the peak memory with time -v or "
            "tracemalloc."
        ),
        "expert_typos": (
            "dont read() or readlines() the whole thing. just loop over the file object so its one line at a time, and write the parsing as "
            "generators w yield so stages chain lazily. aggregate as you go (Counter or dict) instead of building a giant list. chunked "
            "reads for weird formats. watch peak memory w /usr/bin/time -v or tracemalloc"
        ),
        "expert_cmd": (
            "with open('app.log') as f:\n"
            "    for line in f: counts[parse(line)] += 1\n"
            "/usr/bin/time -v python process.py"
        ),
        "good": (
            "I would open the file and iterate over it line by line instead of using read or readlines, and use generators to process each "
            "record lazily. Results would be aggregated incrementally. I'd monitor memory usage while it runs to confirm it stays low."
        ),
        "mediocre": "Read the file line by line instead of loading it all at once, and use generators so it does not use too much memory.",
        "weak": "I would add more swap space or run it on a bigger server. Or split the file with a tool and open the parts one by one in pandas.",
        "wrong": (
            "Load the entire file with readlines() and then call del on the list periodically, since Python's reference counting frees memory "
            "instantly. Using global variables and the threading module will make the file fit into RAM by compressing it automatically."
        ),
        "offtopic": (
            "I think the culture here sounds great. At my last company we had a ping-pong table and a monthly volunteer day, which brought us "
            "closer. This weekend I'm visiting a farmers market and maybe seeing a film."
        ),
        "stuffing": "generator yield iterator file line streaming lazy memory tracemalloc chunk read itertools Counter buffer RSS readlines islice multiprocessing generator iterator",
        "filler": (
            "In Python I would think about efficiency, collaborate with the team and follow best practices so that we produce readable, "
            "robust and scalable code that handles whatever the business needs."
        ),
    },
    {
        "id": "py-service-memory-growth",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "A long-running Python web service's memory climbs steadily over days until it is OOM-killed. How do you find the leak?",
        "expert": (
            "First I confirm it's real growth in resident memory rather than allocator fragmentation or just a cache warming up, by graphing "
            "RSS over time. Then I get inside the process. tracemalloc can take two snapshots some minutes apart and compare them, which ranks "
            "the file and line that allocated the growth. I'd also use objgraph to count object types and see which class keeps increasing, "
            "and follow its referrers back to the owner. Common culprits are unbounded module-level dicts used as caches, lists appended to "
            "per request, lingering references in closures or exception tracebacks, and unclosed resources. The fix is a bounded cache "
            "such as an LRU or weak references, and I confirm with a soak test where RSS goes flat."
        ),
        "expert_terse": (
            "Graph RSS to confirm. tracemalloc snapshot diff to find allocating lines, objgraph for growing types and referrers. Usual cause: "
            "unbounded caches or per-request appends. Bound with LRU, soak test."
        ),
        "expert_nonnative": (
            "First I check in monitoring that RSS really grow, not only cache warm up. Then I use tracemalloc, I take one snapshot and another "
            "one after some minutes and compare, so I see which line allocate more and more. I also use objgraph to see which object type "
            "is increasing and who keep reference to it. Often reason is global dictionary cache without limit. I fix it with LRU cache and "
            "do a long test to see the memory is stable."
        ),
        "expert_typos": (
            "graph the rss first to make sure its real growth. then tracemalloc - take 2 snapshots a few mins apart and compare_to to see "
            "which lines keep allocating. objgraph show_growth for the type thats increasing + its referrers. usually its an unbounded "
            "module level dict/cache. bound it w lru or weakrefs and run a soak test"
        ),
        "expert_cmd": (
            "import tracemalloc; tracemalloc.start(25); s1 = tracemalloc.take_snapshot()\n"
            "s2 = tracemalloc.take_snapshot(); [print(x) for x in s2.compare_to(s1, 'lineno')[:10]]\n"
            "import objgraph; objgraph.show_growth(limit=10)"
        ),
        "good": (
            "I would confirm the memory growth with monitoring, then use tracemalloc to take snapshots at different times and compare which "
            "allocations grow. Often it is an unbounded cache or list. I would fix it by bounding the data structure and verify memory "
            "stays stable over a long test."
        ),
        "mediocre": "I would use a memory profiler to find which part of the code is using more memory over time and then fix that part.",
        "weak": "Set up a cron job to restart the service every night so it never gets to the memory limit. Python leaks memory anyway.",
        "wrong": (
            "Python leaks because the GIL holds memory for each thread, so I would switch the service to use more threads and call "
            "sys.setrecursionlimit very high. The del keyword on the main module frees the interpreter's heap back to the operating system."
        ),
        "offtopic": (
            "I'm happy to join a team that values humour and kindness. We usually do Friday lunches together and I'm known for my banana "
            "bread. This weekend I'm decorating my apartment and hopefully going to a concert."
        ),
        "stuffing": "tracemalloc objgraph memory leak RSS snapshot compare_to gc weakref LRU cache referrers heap pympler unbounded dict garbage collector growth soak test",
        "filler": (
            "When a Python service has problems I would stay calm, gather information, collaborate with colleagues and follow best "
            "practices to deliver a robust, scalable and dependable solution."
        ),
    },
    {
        "id": "py-asyncio-blocking-call",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "An asyncio-based API shows latency spikes across all endpoints whenever one particular handler runs. What is likely wrong and how do you confirm and fix it?",
        "expert": (
            "That smells like a blocking call on the event loop. Asyncio runs all coroutines on one thread, so a handler that does CPU "
            "work, a synchronous requests call, time.sleep or a blocking database driver stops the loop from servicing everyone else until "
            "it returns. To confirm, I enable asyncio debug mode, which logs callbacks taking longer than the slow callback threshold, or "
            "attach py-spy and see the loop thread stuck in that handler. The fix is to use a native async library like httpx or asyncpg, "
            "or push the blocking work to a thread with asyncio.to_thread or run_in_executor, and use a process pool for CPU-heavy work. "
            "Then I recheck p99 latency under load."
        ),
        "expert_terse": (
            "A blocking call is starving the single event loop. Confirm with asyncio debug mode slow-callback warnings or py-spy. Replace with "
            "async libs or to_thread/run_in_executor, process pool for CPU. Re-measure p99."
        ),
        "expert_nonnative": (
            "I think the handler have blocking call inside the event loop. In asyncio all coroutines run in one thread, so when one handler "
            "do heavy CPU or synchronous request or time.sleep, the loop is stopped and other requests wait. I check with asyncio debug mode, "
            "it print warning for slow callback, or I use py-spy. To fix I use async library, or run the blocking part with to_thread or "
            "run_in_executor. After that I measure latency again."
        ),
        "expert_typos": (
            "likely a blocking call on the event loop - one thread runs every coroutine so a sync requests call / time.sleep / heavy cpu in "
            "that handler freezes everything else. confirm w asyncio debug mode (slow callback warnings) or py-spy dump. fix: async lib "
            "(httpx, asyncpg) or asyncio.to_thread / run_in_executor, processpool for cpu. then recheck p99"
        ),
        "expert_cmd": (
            "PYTHONASYNCIODEBUG=1 python app.py\n"
            "py-spy dump --pid $(pgrep -f app.py)\n"
            "result = await asyncio.to_thread(blocking_fn, arg)\n"
            "loop.run_in_executor(process_pool, cpu_fn, arg)"
        ),
        "good": (
            "Probably a blocking call inside the async handler that freezes the event loop for every other request. I would use asyncio "
            "debug mode or py-spy to find it, then replace it with an async library or run it in an executor thread, and recheck latency."
        ),
        "mediocre": "One handler is probably blocking the event loop. I would look at that handler and make the slow part asynchronous.",
        "weak": "Maybe the server is overloaded. I would increase the number of instances or restart the app when the latency goes up.",
        "wrong": (
            "The latency comes from the garbage collector pausing every coroutine, so you should add more await statements at the top of the "
            "handler and set the GIL to release every millisecond. Wrapping the handler in a try/finally block removes the spikes."
        ),
        "offtopic": (
            "What I appreciate most is a collaborative atmosphere. My current team plays board games on Wednesdays and it really helps "
            "bonding. At the weekend I usually meet my cousins and we barbecue in the park."
        ),
        "stuffing": "asyncio event loop blocking to_thread run_in_executor await coroutine py-spy debug mode slow callback httpx asyncpg ProcessPoolExecutor GIL latency p99 time.sleep",
        "filler": (
            "For asynchronous Python services I would take a thoughtful approach, communicate with the team and apply best practices so that "
            "we deliver a robust, scalable and performant solution to our customers."
        ),
    },
    {
        "id": "py-hung-threadpool-debug",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "A multi-threaded Python worker intermittently hangs under load with CPU near zero and no errors in the logs. How do you find out why, and how do you design to prevent it?",
        "expert": (
            "Near-zero CPU with no progress means threads are blocked, most likely a deadlock, a lock never released, or a queue or "
            "network call with no timeout. I'd take stack dumps of the live process: py-spy dump shows every thread's Python stack without "
            "restarting, and enabling faulthandler with dump_traceback_later or a SIGUSR1 handler does the same from inside. Threads parked "
            "in lock.acquire, queue.get or a socket recv tell me the cause, and two threads waiting on each other's locks is a classic "
            "lock-ordering deadlock. To prevent it I'd always use with-blocks for locks, take multiple locks in a fixed order, put "
            "timeouts on queue and network calls, and add a watchdog health check."
        ),
        "expert_terse": (
            "Idle CPU means blocked threads. py-spy dump or faulthandler to see where each thread is parked: lock.acquire, queue.get, socket. "
            "Fix lock ordering, use with, add timeouts everywhere, add a watchdog."
        ),
        "expert_nonnative": (
            "If CPU is near zero and it hang, the threads are waiting, maybe deadlock or some call without timeout. I take the stack dump of "
            "running process with py-spy dump, or I use faulthandler in the code, so I can see what every thread is doing. If threads wait in "
            "lock acquire or queue get, I find the reason. To prevent, I use with statement for locks, same order for many locks, timeout "
            "for queue and network calls, and a watchdog."
        ),
        "expert_typos": (
            "zero cpu + hang = threads blocked, prob a deadlock or a call w no timeout. py-spy dump --pid to see every threads stack without "
            "restarting, or faulthandler.dump_traceback_later. look for threads stuck in lock.acquire / queue.get / recv. prevent: with "
            "blocks for locks, consistant lock order, timeouts on queues and sockets, a watchdog"
        ),
        "expert_cmd": (
            "py-spy dump --pid $(pgrep -f worker.py)\n"
            "import faulthandler, signal; faulthandler.register(signal.SIGUSR1)\n"
            "kill -USR1 $(pgrep -f worker.py)\n"
            "q.get(timeout=5); lock.acquire(timeout=5)"
        ),
        "good": (
            "Low CPU and a hang suggests the threads are blocked, probably a deadlock or a call with no timeout. I would use py-spy dump or "
            "faulthandler to see what each thread is waiting on. Then I would use consistent lock ordering and add timeouts to prevent it."
        ),
        "mediocre": "It is probably a deadlock between threads. I would check the thread stacks to see where they are stuck and fix the locking.",
        "weak": "Just restart the worker when it hangs, and maybe lower the number of threads. Threading in Python is unreliable anyway.",
        "wrong": (
            "The hang is the GIL overheating when more than four threads run, so I would switch to multiprocessing and set the thread "
            "priority to realtime. Calling thread.kill() on each worker every minute releases the locks and prevents a deadlock."
        ),
        "offtopic": (
            "I like working somewhere with a friendly culture and flexible hours. Our team had a small hackathon-style game jam recently "
            "which was just for fun. This weekend I'm going to a friend's wedding, so I'm excited."
        ),
        "stuffing": "deadlock threading Lock RLock queue timeout py-spy dump faulthandler traceback lock ordering acquire watchdog GIL thread stack SIGUSR1 blocked deadlock",
        "filler": (
            "When Python workers misbehave I would stay structured, partner with the team and follow best practices to ensure the final "
            "solution is robust, scalable and reliable for the long term."
        ),
    },
    {
        "id": "py-gil-cpu-bound",
        "technology": "Python",
        "topic": "python",
        "round_type": "technical",
        "question": "You added a ThreadPoolExecutor to speed up a CPU-heavy image processing loop and saw no improvement. Why, and what would you use instead?",
        "expert": (
            "CPython has a global interpreter lock, so only one thread executes Python bytecode at a time. Threads are great when the work "
            "waits on I/O, because the lock is released while blocked, but for pure CPU-bound Python they just take turns on one core and "
            "add switching overhead. To use several cores I'd move to a ProcessPoolExecutor or multiprocessing, since each process has its "
            "own interpreter and GIL, and chunk the images so the pickling cost per task stays small. If the heavy part is in NumPy, OpenCV or "
            "another C extension that releases the GIL, threads can still work. I'd verify by timing with one versus N workers and watching "
            "per-core usage in top or htop."
        ),
        "expert_terse": (
            "The GIL lets one thread run bytecode at a time, so threads don't help CPU-bound code. Use ProcessPoolExecutor with sensible "
            "chunking, or C extensions that release the GIL. Benchmark 1 vs N workers."
        ),
        "expert_nonnative": (
            "The reason is the GIL, global interpreter lock. In CPython only one thread can run Python code in one moment, so for CPU work the "
            "threads do not run in parallel. Threads are good for I/O waiting. For CPU I use ProcessPoolExecutor, because every process has "
            "own GIL and can use different core. I send the images in chunks to reduce pickling cost. Then I measure time with one worker and "
            "many workers and check the cores in htop."
        ),
        "expert_typos": (
            "its the GIL - only one thread runs python bytecode at a time so threads dont help cpu bound work, they only help w io waits. use "
            "ProcessPoolExecutor (each proc has its own gil) and batch the images so pickling overhead stays low. numpy/opencv release the gil "
            "so threads can work there. time 1 vs N workers and watch htop"
        ),
        "expert_cmd": (
            "from concurrent.futures import ProcessPoolExecutor\n"
            "with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex: list(ex.map(process_image, paths, chunksize=16))\n"
            "htop"
        ),
        "good": (
            "The GIL prevents multiple threads from running Python code at the same time, so threads do not speed up CPU-bound work. I would "
            "switch to ProcessPoolExecutor or multiprocessing so each process uses its own core, and then compare timings with different worker "
            "counts."
        ),
        "mediocre": "Because of the GIL threads do not run in parallel for CPU work. Using multiprocessing instead would let it use more cores.",
        "weak": "Python is just slow for this kind of work. I would try adding more threads or maybe rewrite everything in another language.",
        "wrong": (
            "Thread pools only work when the machine has a single core, because the scheduler pins each thread to its own memory page. "
            "Switching to asyncio with async def on the image function will run each iteration on a separate CPU core and fix it."
        ),
        "offtopic": (
            "I'm looking for a team with a positive atmosphere. At my last job we did monthly volunteering and a summer picnic that I helped "
            "organise. These days I spend weekends cycling and meeting friends for brunch."
        ),
        "stuffing": "GIL ThreadPoolExecutor ProcessPoolExecutor multiprocessing CPU-bound I/O-bound pickle chunksize NumPy OpenCV cores htop concurrent.futures parallel threads processes GIL",
        "filler": (
            "When optimizing Python performance I would measure carefully, collaborate with colleagues and follow best practices so that we "
            "deliver a robust, scalable and efficient solution for the organisation."
        ),
    },
]
