"""System design: open prompt -> requirements -> estimates -> API and data model -> scale -> failure modes -> trade-offs.

Six prompts.  Numbers in ``clarifications`` are exercise assumptions the interviewer may state, not facts about any company.
Stage order is fixed (entries are not flexible); estimates, scale and trade-offs are trimmed first when time is short.
"""

from __future__ import annotations

from ..types import Question
from ._common import Ctx, entry, make_question

AGENDA = "work through one system design problem together, from requirements through to failure modes"

STAGES = ("open", "requirements", "estimates", "api_data", "scale", "failure", "tradeoffs")

_PROMPTS: dict[str, dict] = {
    "url_shortener": {
        "difficulty": 2,
        "open": ("Let's design a URL shortening service, the kind that turns a long link into a short one. Take a moment, then tell me how you'd approach it.",
                 {"scope": "A public service: users create short links, and anyone can follow them.",
                  "users": "Assume tens of millions of users, so scale is a real concern.",
                  "custom aliases": "Custom aliases and link expiry are nice to have, not essential."},
                 ["structures the problem=requirement/scope/high level", "starts with users and use cases=user/use case/redirect"], ["jumps straight to a database brand"],
                 ["What would you want to settle before drawing any boxes?"]),
        "requirements": ("Before drawing anything, which requirements and constraints would you pin down, functional and non-functional?",
                         {"read write": "Reads dominate, roughly a hundred reads for every write.", "latency": "Redirects should feel instant, tens of milliseconds.",
                          "availability": "Redirects should stay up even if link creation is degraded.", "analytics": "Click counts are nice to have, not core."},
                         ["asks about read write ratio=ratio/read/write/scale", "states latency and availability goals=latency/availab", "sets scope boundaries=scope/out of scope/analytics"],
                         ["starts with technology choices"],
                         ["Which of those would change your design the most?", "What would you deliberately leave out of version one?"]),
        "estimates": ("Using those numbers, roughly how much traffic and storage are we talking about? Back-of-envelope is fine.",
                      {"numbers": "Assume a hundred million new links a month, a hundred to one read ratio, kept for five years."},
                      ["converts monthly to per second=per second/qps", "sizes storage per record and in total=bytes/storage/terabyte", "allows for peaks=peak/burst"], ["refuses to estimate"],
                      ["How would that change if reads were a thousand to one?", "What do you do with the estimate once you have it?"]),
        "api_data": ("Sketch the API and the core data model. How do you generate the short code, and how do you store the mapping?",
                     {"scope": "Just the main create and redirect paths for now."},
                     ["create and redirect endpoints=post/get/redirect/301/302", "code generation approach=hash/counter/base62/random", "collision handling=collision/unique/retry"], ["exposes a raw sequential id with no thought"],
                     ["What are the trade-offs between hashing the URL and using a counter?", "Should the redirect be a three-oh-one or a three-oh-two, and why?"]),
        "scale": ("Traffic grows tenfold. Where does the design strain first, and how do you scale it?",
                  {"scope": "Think about both the redirect path and the creation path."},
                  ["caches hot links=cache/hot/cdn", "partitions the store=shard/partition/replica", "keeps the web tier stateless=stateless/horizontal/load balancer"], ["only scales vertically"],
                  ["How would you cache, and how do you size and evict that cache?", "How do you shard the mapping, and what is the hot-key risk?"]),
        "failure": ("What can fail in this system, and what would a user experience in each case?",
                    {"scope": "Think components first: web tier, cache, database, id generation."},
                    ["finds single points of failure=single point/spof/replica", "describes degraded modes=degrad/fallback/read only", "covers data loss and recovery=backup/durab/recover"], ["assumes components never fail"],
                    ["The primary database goes down. What happens to redirects, and to creation?", "How would you detect and handle abusive links such as phishing?"]),
        "tradeoffs": ("Looking back at your design, which trade-off are you least comfortable with, and what would you revisit with more time?",
                      {}, ["names a real weakness=weakness/risk/limitation", "considers alternatives=alternativ/instead", "ties back to requirements=requirement/priorit"], ["claims the design has no weaknesses"],
                      ["What would you measure after launch to find out if you were right?", "If the team were only two engineers, what would you simplify?"]),
    },
    "rate_limiter": {
        "difficulty": 2,
        "open": ("Let's design a rate limiter that protects an API from being overwhelmed by any one client. How would you approach it?",
                 {"scope": "One service behind a gateway, with several instances of the gateway.", "users": "Think of paying API customers on different pricing tiers."},
                 ["structures the problem=requirement/scope/high level", "identifies who is limited=key/client/tier"], ["jumps straight to an algorithm"],
                 ["What would you want to settle before choosing an approach?"]),
        "requirements": ("What would you want to know first about who is being limited, and what should happen when someone exceeds the limit?",
                         {"who": "Limit per API key, with a different limit per pricing tier.", "over limit": "Return an error with a retry hint; no queueing.",
                          "accuracy": "Roughly right is fine; a few percent over the limit is acceptable.", "latency": "The limiter may add only a millisecond or two per request."},
                         ["asks who is limited=key/user/ip/tier", "asks about behaviour when over limit=reject/429/retry/queue", "asks about accuracy and latency=accura/latency"], ["assumes requirements"],
                         ["Which of those would change the design the most?", "Would you limit by key, by IP, or both, and why?"]),
        "estimates": ("Assume ten thousand requests per second at peak across a million keys. What does that mean for state and memory?",
                      {"numbers": "Ten thousand requests per second at peak, a million active keys, limits measured per minute."},
                      ["sizes counters per key=bytes/per key/memory", "reasons about operations per second=ops/qps/throughput", "allows for headroom=peak/headroom"], ["refuses to estimate"],
                      ["How does the number of rules per key change the memory estimate?", "What would you do if the estimate shows one node isn't enough?"]),
        "api_data": ("Which algorithm would you use, and where does the counter state live? Walk me through a single request.",
                     {"scope": "Walk through one request that is allowed and one that is rejected."},
                     ["names an algorithm=token bucket/leaky/sliding window/fixed window", "uses shared state=redis/central/shared", "updates atomically=atomic/lua/race"], ["keeps counters per instance only"],
                     ["What goes wrong with a race between two instances updating the same key?", "What response headers would you return to the client?"]),
        "scale": ("The limiter itself becomes a bottleneck at ten times the traffic. How do you scale it without losing too much accuracy?",
                  {"scope": "Assume the limiter must stay in the request path."},
                  ["shards state by key=shard/partition/hash", "uses local approximation=local/batch/sync", "protects the store=replica/cache/pipeline"], ["calls the shared store on every request without thought"],
                  ["How would local counters with periodic sync change accuracy?", "How do you deal with one very hot key?"]),
        "failure": ("What should happen if the limiter's state store is unavailable: fail open or fail closed, and why?",
                    {"scope": "Consider both the protected API and the paying customers."},
                    ["reasons about fail open vs closed=fail open/fail closed", "ties it to the protected system=protect/overload/backend", "adds monitoring for the limiter=alert/monitor/metric"], ["says it can't fail"],
                    ["Would your answer differ for a login endpoint and a read-only endpoint?", "How would you detect that the limiter is silently failing open?"]),
        "tradeoffs": ("Compare a fixed window with a sliding window or a token bucket for this use case. Which would you ship, and why?",
                      {}, ["compares algorithms=burst/boundary/smooth/memory", "ties choice to requirements=requirement/accura/cost", "names a downside=downside/drawback/cost"], ["claims one is always best"],
                      ["How would you let customers burst briefly and still protect the backend?", "How would you roll this out safely to existing customers?"]),
    },
    "log_pipeline": {
        "difficulty": 3,
        "open": ("Let's design a pipeline that collects logs from thousands of servers and makes them searchable. Where would you start?",
                 {"scope": "Application and system logs from a few thousand hosts, searched by engineers during incidents.", "users": "Mostly engineers; a security team also needs audit logs."},
                 ["structures the problem=requirement/scope/high level", "identifies consumers=engineer/security/incident"], ["jumps to a product name"],
                 ["Who uses this, and what do they need from it?"]),
        "requirements": ("What requirements would you pin down, especially around volume, freshness, retention and what loss is acceptable?",
                         {"volume": "Assume a few terabytes a day across several thousand hosts.", "retention": "Hot search for seven days, cheaper storage for a year.",
                          "latency": "New logs should be searchable within about a minute.", "loss": "Occasional loss of debug logs is tolerable; audit logs must not be lost."},
                         ["asks about volume and retention=volume/retention/terabyte", "asks about freshness=latency/fresh/real-time", "asks about loss tolerance=loss/durab/audit"], ["assumes everything is equally important"],
                         ["Which requirement is hardest to meet at this volume?", "How would audit logs differ from debug logs in your design?"]),
        "estimates": ("With those numbers, roughly how much ingest throughput, storage and index capacity do we need to plan for?",
                      {"numbers": "A few terabytes a day, seven days hot, one year cold, replication factor of two for hot data."},
                      ["converts to per second=per second/mb/s", "hot and cold storage sizing=hot/cold/terabyte", "accounts for replication and indexing overhead=replica/overhead/index"], ["refuses to estimate"],
                      ["How much extra does indexing add on top of raw size?", "What happens to the estimate if log volume doubles?"]),
        "api_data": ("Describe the path from an application writing a log line to it being searchable, and the format you'd standardise on.",
                     {"scope": "Cover collection, transport, processing and storage at a high level."},
                     ["collection and buffering=agent/collector/buffer/queue", "structured format=json/structured/schema/field", "processing and indexing=parse/enrich/index/ingest"], ["ships directly from apps to the index with no buffer"],
                     ["Why put a durable buffer such as a queue in the middle?", "How do you handle a team that logs unstructured text?"]),
        "scale": ("Volume doubles, and one noisy service floods the pipeline. How do you cope?",
                  {"scope": "Think about protecting other teams from one bad actor."},
                  ["quotas and rate limits per source=quota/rate limit/per service", "backpressure and sampling=backpressure/sampling/drop", "scales ingest horizontally=partition/shard/horizontal"], ["buys a bigger cluster only"],
                  ["How would you decide which logs to drop first?", "How do you give each team visibility of their own volume and cost?"]),
        "failure": ("A downstream indexer is down for an hour. What happens to the logs, and how do you recover?",
                    {"scope": "Assume the applications themselves keep running."},
                    ["buffers and replays=buffer/replay/backlog/offset", "avoids blocking applications=non-blocking/drop/disk", "catch-up without overload=throttle/catch up/backfill"], ["applications block on log shipping"],
                    ["How do you stop the recovery backlog overwhelming the indexer?", "How would you know that no audit logs were lost?"]),
        "tradeoffs": ("Search everything versus sampling, hot versus cold tiers: where do you spend money and where do you save?",
                      {}, ["explicit cost versus value reasoning=cost/value/trade", "tiering decisions=hot/cold/tier", "names what they would sacrifice=sacrific/drop/lose"], ["says keep everything forever"],
                      ["How would you check that engineers really can find what they need?", "What would you cut first if the budget halved?"]),
    },
    "cicd_platform": {
        "difficulty": 3,
        "open": ("Let's design a CI/CD platform that hundreds of engineers use to build and deploy services. How would you begin?",
                 {"scope": "Builds, tests and deployments for many teams, including some that deploy many times a day.", "users": "Around five hundred engineers across many teams."},
                 ["structures the problem=requirement/scope/high level", "identifies users and workloads=team/engineer/workload"], ["jumps to a product name"],
                 ["What would you want to understand about the teams first?"]),
        "requirements": ("What requirements would you gather, and which would you treat as non-negotiable?",
                         {"scale": "Around five hundred engineers and a few thousand builds a day.", "workloads": "Mostly container builds and test suites, with some long integration tests.",
                          "isolation": "Builds from different teams must not be able to see each other's secrets.", "speed": "Most builds should start within a minute or two."},
                         ["asks about scale and workloads=scale/workload/builds", "security and isolation=isolat/secret/tenant", "start-time and speed goals=queue/wait/latency/speed"], ["only lists features"],
                         ["Which of those would drive your architecture the most?", "What would you push back on if a team asked for it?"]),
        "estimates": ("Roughly how many concurrent builds, how much compute and how much artifact storage should we plan for?",
                      {"numbers": "A few thousand builds a day, average ten minutes, with a morning peak three times the daily average; artifacts kept thirty days."},
                      ["derives concurrency=concurrent/peak/little", "compute sizing=cpu/core/worker/runner", "sizes artifact retention=artifact/storage/retention"], ["refuses to estimate"],
                      ["How would the morning peak change your capacity plan?", "How would you keep artifact storage from growing forever?"]),
        "api_data": ("How do jobs get defined, scheduled onto workers and isolated from each other, and where do artifacts and logs go?",
                     {"scope": "Cover the pipeline definition, scheduler, workers, and storage at a high level."},
                     ["pipeline as code=yaml/as code/definition/config", "scheduler and workers=scheduler/queue/runner/worker", "isolation and artifact storage=container/vm/sandbox/artifact"], ["shared workers with shared credentials"],
                     ["How do you give a job the credentials it needs without exposing them to others?", "How do you cache dependencies safely between builds?"]),
        "scale": ("Builds queue for twenty minutes every morning. How do you fix wait times without simply buying more machines?",
                  {"scope": "Assume budget is limited."},
                  ["autoscaling runners=autoscal/ephemeral/elastic", "caching and parallelism=cache/parallel/split", "fair scheduling and priorities=fair/priority/quota"], ["only adds permanent machines"],
                  ["How would you scale runners up quickly without wasting money overnight?", "How would you stop one team starving everyone else?"]),
        "failure": ("A worker pool dies mid-build, or the artifact store becomes unreachable. What happens to running and queued jobs?",
                    {"scope": "Think about both the developers' experience and deployments in flight."},
                    ["retries and idempotent steps=retry/idempotent/resume", "protects in-flight deployments=deploy/rollback/in-flight", "clear status for users=status/notify/visibility"], ["assumes workers never die"],
                    ["How do you stop a half-finished deployment leaving production inconsistent?", "How would developers find out what failed and why?"]),
        "tradeoffs": ("Shared long-lived runners versus ephemeral ones: which would you choose, and what do you sacrifice?",
                      {}, ["compares speed and isolation=isolat/speed/cache/clean", "cost and operations=cost/operat/maintenance", "ties choice to requirements=requirement/security/priorit"], ["claims one is simply better"],
                      ["How would you get the benefits of the other option?", "What would make you change your mind later?"]),
    },
    "multi_region": {
        "difficulty": 4,
        "open": ("Design the failover for a customer-facing service so it survives losing an entire cloud region. How do you think about the problem?",
                 {"scope": "A web service with a database, serving global users.", "users": "Global users, mostly reading, with some writes."},
                 ["structures the problem=requirement/scope/high level", "starts from recovery goals=rto/rpo/recovery"], ["jumps to a vendor feature"],
                 ["What would you ask the business before designing anything?"]),
        "requirements": ("Which requirements would you pin down first, and how would you turn them into recovery targets?",
                         {"targets": "Recovery within a few minutes and at most a few seconds of data loss.", "traffic": "Global users, mostly reads with some writes.",
                          "budget": "Cost matters, so full duplication needs justification.", "consistency": "Orders and payments need strong consistency; profile reads can be slightly stale."},
                         ["asks for rto and rpo=rto/rpo", "distinguishes data classes=consistency/payment/stale", "cost constraints=cost/budget"], ["assumes zero downtime is free"],
                         ["Which target is the most expensive to meet?", "How would you challenge a requirement you think is excessive?"]),
        "estimates": ("What capacity do you need in the second region, and what does that cost you in steady state?",
                      {"numbers": "Assume the primary region runs at sixty percent of capacity at peak, and replication traffic is about ten percent of write volume."},
                      ["sizes failover capacity=capacity/headroom/n+1", "accounts for replication cost=replication/bandwidth/egress", "steady state versus failover cost=steady/standby/cost"], ["refuses to estimate"],
                      ["Could the second region run smaller and scale up on failover, and what's the risk?", "What are the cross-region data transfer costs likely to look like?"]),
        "api_data": ("How do traffic routing and data replication work across regions? Be specific about writes.",
                     {"scope": "Cover global routing, the application tier and the database."},
                     ["explains global routing=dns/anycast/global load balancer/health check", "replication model=async/sync/replica/leader", "write handling=write/primary/conflict"], ["ignores write handling"],
                     ["What happens to writes accepted in the failed region but not yet replicated?", "How does the routing layer decide a region is unhealthy?"]),
        "scale": ("Traffic is global and growing. How do you decide between active-active and active-passive as it grows?",
                  {"scope": "Think about data, cost and operational complexity."},
                  ["compares the models=active-active/active-passive", "data conflict implications=conflict/consisten/partition", "weighs the operating burden=complex/operat/team"], ["picks active-active as always better"],
                  ["How would you partition users by region to avoid write conflicts?", "What changes in your on-call model with active-active?"]),
        "failure": ("During failover, what can go wrong, and how do you avoid making the outage worse? Think split brain or a thundering herd.",
                    {"scope": "Assume the primary region partially fails rather than failing cleanly."},
                    ["split brain and fencing=split brain/fencing/quorum", "thundering herd and warm-up=herd/warm/ramp/cache", "tested failover and rollback=drill/test/failback"], ["assumes failover just works"],
                    ["How do you fail back once the region recovers?", "How often would you rehearse this, and how?"]),
        "tradeoffs": ("What are you choosing to make less consistent or less available, and how would you explain that to the business?",
                      {}, ["names explicit sacrifices=sacrific/stale/lose/consisten", "business communication=business/explain/stakeholder", "cost versus risk=cost/risk"], ["claims there are no trade-offs"],
                      ["What would you do differently with half the budget?", "What would convince you to revisit this design in a year?"]),
    },
    "metrics_alerting": {
        "difficulty": 3,
        "open": ("Let's design a monitoring and alerting system for a few hundred services. Tell me how you'd approach it.",
                 {"scope": "Collect metrics from services, store them, and notify the right on-call engineer.", "users": "Several hundred services owned by dozens of teams."},
                 ["structures the problem=requirement/scope/high level", "identifies users and uses=on-call/dashboard/alert"], ["jumps to a product name"],
                 ["What do the on-call engineers actually need from it?"]),
        "requirements": ("Which requirements matter most, for the data pipeline and for the people being paged?",
                         {"volume": "Assume tens of millions of active time series.", "latency": "An alert should fire within a minute of a problem starting.",
                          "reliability": "The alerting system must keep working during a wider outage.", "ownership": "Each alert must route to exactly one owning team."},
                         ["data volume and freshness=series/latency/fresh", "alerting reliability=reliab/availab/independent", "routing and ownership=route/owner/escalat"], ["only talks about dashboards"],
                         ["Which of those is hardest, and why?", "How would you make sure the alerting path doesn't share fate with what it monitors?"]),
        "estimates": ("With tens of millions of series, roughly how much ingest rate and storage are we looking at?",
                      {"numbers": "Tens of millions of series, one sample every fifteen seconds, retention fifteen days at full resolution."},
                      ["computes samples per second=per second/samples/rate", "bytes per sample and total=bytes/compress/terabyte", "downsampling or retention tiers=downsampl/retention/tier"], ["refuses to estimate"],
                      ["How does cardinality growth affect this estimate?", "What would downsampling save you, and what would you lose?"]),
        "api_data": ("Describe how metrics get from services into storage and how an alert rule gets evaluated and delivered. What data model do you use?",
                     {"scope": "Cover collection, storage, rule evaluation and notification."},
                     ["pull or push collection=pull/push/scrape/agent", "time series storage model=time series/label/tag/tsdb", "explains how rules fire=rule/evaluat/notify/route"], ["no separation between collection and alerting"],
                     ["What's the trade-off between pull and push collection?", "How do you de-duplicate alerts and avoid paging three people for one problem?"]),
        "scale": ("A team accidentally adds a high-cardinality label and series count explodes. How does your system cope?",
                  {"scope": "Assume it happens during business hours."},
                  ["limits and protections=limit/quota/cardinality/drop", "isolation of tenants=tenant/isolat/shard", "detection and feedback=detect/alert/notify the team"], ["lets it hit the whole system"],
                  ["How do you tell the owning team without paging them at night?", "How would you shard the storage layer as it grows?"]),
        "failure": ("Part of the monitoring system itself fails during a real outage. What should still work, and how would you know it's broken?",
                    {"scope": "Think about who monitors the monitors."},
                    ["independent path for critical alerts=independent/separate/fallback", "dead man's switch or heartbeat=heartbeat/dead man/watchdog", "degraded behaviour=degrad/stale/partial"], ["assumes monitoring never fails"],
                    ["How would a heartbeat alert work in practice?", "What would you rather lose first: dashboards, history, or paging?"]),
        "tradeoffs": ("Which trade-offs did you make between cost, resolution and reliability, and which would you revisit first?",
                      {}, ["names explicit trade-offs=trade/cost/resolution/retention", "ties them to users=on-call/user/need", "prioritises revisits=revisit/first/priorit"], ["says nothing was compromised"],
                      ["What would you measure to know if your alerts are any good?", "How would you reduce noisy alerts over time?"]),
    },
}

_STAGE_META = {  # stage -> (tier, est minutes, kind)
    "open": (1, 3.0, "design_open"),
    "requirements": (1, 4.0, "design_requirements"),
    "estimates": (3, 3.0, "design_estimates"),
    "api_data": (1, 6.0, "design_api_data"),
    "scale": (2, 5.0, "design_scale"),
    "failure": (1, 5.0, "design_failure"),
    "tradeoffs": (2, 3.0, "design_tradeoffs"),
}


def _questions_for(prompt: str) -> list[tuple[str, Question]]:
    spec = _PROMPTS[prompt]
    base = spec["difficulty"]
    out = []
    for stage in STAGES:
        text, clar, sigs, anti, probes = spec[stage]
        diff = min(4, base + (1 if stage in ("scale", "failure") else 0))
        q = make_question(
            f"sd.{prompt}.{stage}", text, _STAGE_META[stage][2], prompt, diff, signals=sigs, anti=anti,
            probes=[("shallow", probes[0])] + ([("strong", probes[1])] if len(probes) > 1 else []),
            clarifications=clar, extra_rubric={"stage": stage},
        )
        out.append((stage, q))
    return out


def all_questions() -> list[Question]:
    return [q for p in _PROMPTS for _, q in _questions_for(p)]


def prompt_ids() -> list[str]:
    return list(_PROMPTS)


def choose_prompt(ctx: Ctx) -> str:
    """Closest prompt difficulty to the candidate's level, seeded tie-break; respects an explicit profile hint."""
    hint = str((ctx.profile or {}).get("design_prompt") or "")
    if hint in _PROMPTS:
        return hint
    order = sorted(_PROMPTS, key=lambda p: (abs(_PROMPTS[p]["difficulty"] - ctx.level), ctx.rng("design-prompt", p).random()))
    return order[0]


def build(ctx: Ctx) -> dict:
    prompt = choose_prompt(ctx)
    core = []
    for stage, q in _questions_for(prompt):
        tier, est, _ = _STAGE_META[stage]
        if stage == "estimates" and ctx.level >= 3:
            tier = 2  # seniors are expected to size things
        core.append(entry(q, tier, est, flex=False))
    return {"warmup": [], "core": core, "prompt": prompt}
