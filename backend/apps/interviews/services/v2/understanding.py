"""Understanding: turn one raw candidate utterance into a structured ``Understanding`` (rule based, deterministic).

``analyse(text, question, memory, stt_confidence=1.0, history_tail=())`` is the only entry point.  Pipeline::

    raw -> stt_repair (tech terms, fillers, numbers) -> v1 sanitize_answer (injection) -> intent
        -> claims / summary / STAR / specificity / depth / tone -> rubric correctness (v1 matchers + gates) -> flags

Rules of the road
* No invention: the summary is assembled from the candidate's own clauses (words are only dropped, pronouns are
  turned third-person, a verb may gain an ``s``); claims are spans of the transcript.
* Intent precision beats recall: a control intent ("repeat that", "skip") must be the DOMINANT content of the turn,
  so a long answer that happens to contain "what was the question again" stays an answer.
* Rubrics are private: ``signals_hit`` / ``signals_missing`` are for scoring and logging, never for rendering.
* v1 defences are reused: ``answer_text.sanitize_answer`` / ``is_question_echo`` / ``structure_stats`` and
  ``answer_match`` coverage + keyword-bag + echo stripping.

Extra claim kinds beyond the contract (documented in the report): ``ambiguity`` (what a clarify_request is about),
``meta_topic`` (what a meta_question is about) and ``negation`` ("never used X", a technology the candidate denied).
"""

from __future__ import annotations

import re
from typing import Any

from apps.interviews.services import answer_match as am
from apps.interviews.services.answer_text import is_question_echo, sanitize_answer, structure_stats

from . import stt_repair
from .memory import find_contradictions
from .types import INTENTS, Memory, Question, Understanding

# --------------------------------------------------------------------------- #
# small text helpers
# --------------------------------------------------------------------------- #
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'+#./%-]*")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_ENDERS = ".,;!?"
_LEAD_DISCOURSE = re.compile(
    r"^(?:(?:so|well|yeah|yes|yep|okay|ok|right|actually|basically|honestly|and|but|then|also|now|anyway|alright|sure|because|since|"
    r"i mean|you know|like|umm?)[ ,]+)+", re.I)
_FIRST_PERSON_LEAD = re.compile(r"^(?:i|we|i'm|we're|i've|we've|i'd|we'd|i'll|we'll)\b", re.I)


def _words(text: str) -> list[str]:
    return _WORD.findall(text or "")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text or "") if s and s.strip()]


def _clip_words(words: list[str], n: int) -> list[str]:
    return words[:n]


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


# --------------------------------------------------------------------------- #
# technology vocabulary (canonical names)
# --------------------------------------------------------------------------- #
_TECH_CANON = {
    "k8s": "Kubernetes", "kubernetes": "Kubernetes", "kubectl": "kubectl", "docker": "Docker", "podman": "Podman",
    "containerd": "containerd", "openshift": "OpenShift", "rancher": "Rancher", "helm": "Helm", "istio": "Istio",
    "envoy": "Envoy", "terraform": "Terraform", "ansible": "Ansible", "puppet": "Puppet", "chef": "Chef",
    "packer": "Packer", "vagrant": "Vagrant", "pulumi": "Pulumi", "cloudformation": "CloudFormation",
    "jenkins": "Jenkins", "github actions": "GitHub Actions", "gitlab ci": "GitLab CI", "circleci": "CircleCI",
    "argocd": "Argo CD", "argo cd": "Argo CD", "flux": "Flux", "ci/cd": "CI/CD", "github": "GitHub", "gitlab": "GitLab",
    "git": "Git", "bitbucket": "Bitbucket", "aws": "AWS", "gcp": "GCP", "azure": "Azure", "eks": "EKS", "gke": "GKE",
    "aks": "AKS", "ec2": "EC2", "s3": "S3", "rds": "RDS", "sqs": "SQS", "sns": "SNS", "lambda": "AWS Lambda",
    "aws lambda": "AWS Lambda", "cloudwatch": "CloudWatch", "cloudflare": "Cloudflare", "dynamodb": "DynamoDB",
    "bigquery": "BigQuery", "redshift": "Redshift", "snowflake": "Snowflake", "digitalocean": "DigitalOcean",
    "openstack": "OpenStack", "vmware": "VMware", "vsphere": "vSphere", "esxi": "ESXi", "commvault": "Commvault",
    "veeam": "Veeam", "kafka": "Kafka", "rabbitmq": "RabbitMQ", "redis": "Redis", "memcached": "Memcached",
    "postgres": "Postgres", "postgresql": "PostgreSQL", "mysql": "MySQL", "mongodb": "MongoDB",
    "cassandra": "Cassandra", "elasticsearch": "Elasticsearch", "sql server": "SQL Server", "oracle": "Oracle",
    "sqlite": "SQLite", "nosql": "NoSQL", "sql": "SQL", "nginx": "nginx", "haproxy": "HAProxy", "apache": "Apache",
    "prometheus": "Prometheus", "grafana": "Grafana", "datadog": "Datadog", "splunk": "Splunk", "kibana": "Kibana",
    "logstash": "Logstash", "elk": "ELK", "new relic": "New Relic", "sentry": "Sentry", "pagerduty": "PagerDuty",
    "opentelemetry": "OpenTelemetry", "jaeger": "Jaeger", "wireshark": "Wireshark", "python": "Python",
    "java": "Java", "javascript": "JavaScript", "typescript": "TypeScript", "golang": "Go", "rust": "Rust",
    "ruby": "Ruby", "php": "PHP", "kotlin": "Kotlin", "scala": "Scala", "c++": "C++", "c#": "C#",
    "bash": "Bash", "powershell": "PowerShell", "django": "Django", "flask": "Flask", "fastapi": "FastAPI",
    "spring boot": "Spring Boot", "react": "React", "node.js": "Node.js", "nodejs": "Node.js", "graphql": "GraphQL",
    "grpc": "gRPC", "tensorflow": "TensorFlow", "pytorch": "PyTorch", "spark": "Spark", "pyspark": "PySpark",
    "hadoop": "Hadoop", "airflow": "Airflow", "dbt": "dbt", "linux": "Linux", "ubuntu": "Ubuntu", "rhel": "RHEL",
    "centos": "CentOS", "windows server": "Windows Server", "active directory": "Active Directory",
    "jira": "Jira", "hashicorp vault": "HashiCorp Vault", "consul": "Consul", "vpc": "VPC", "dns": "DNS",
    "tls": "TLS", "bgp": "BGP", "sh": "sh",
}
_TECH_ALTS = sorted(_TECH_CANON, key=len, reverse=True)
_TECH_RE = re.compile(r"(?<![A-Za-z0-9_+#/.-])(" + "|".join(re.escape(a) for a in _TECH_ALTS) + r")(?:s)?(?![A-Za-z0-9_#]|\+\+?[A-Za-z0-9]|[-/.][A-Za-z0-9])",
                      re.I)

# --------------------------------------------------------------------------- #
# claim regexes
# --------------------------------------------------------------------------- #
_UNITS = (r"ms|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|gb|tb|mb|kb|rps|qps|"
          r"tps|requests?|users?|customers?|services?|microservices?|servers?|nodes?|clusters?|pods?|engineers?|"
          r"developers?|people|members?|teams?|repos?|repositories|pipelines?|tickets?|incidents?|deploys?|"
          r"deployments?|releases?|regions?|tenants?|queries|transactions?|messages?|events?|records?|rows|dollars|usd|"
          r"applications?|apps?|environments?|databases?|instances?|vms?|hosts?|machines?|accounts?")
_METRIC_RE = re.compile(
    r"(?<![\w.])(?:\$\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|b|million|billion|thousand)?(?![\w])"
    r"|\d[\d,]*(?:\.\d+)?\s?(?:%|x(?![\w]))"
    r"|\d[\d,]*(?:\.\d+)?\s?(?:k|m|million|billion|thousand|hundred)?\s?(?:(?:daily|monthly|weekly|active|concurrent|paying|registered|unique)\s)*(?:" + _UNITS + r")\b"
    r"|p(?:50|90|95|99|999)\b)", re.I)
_EXP_TOTAL_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s?\+?\s?(?:years?|yrs?)(?:\s+of)?\s+(?:(?:total|overall|professional|industry|work|relevant|"
    r"hands-on)\s+)?experience(?:\s+(?P<tail>in|with|on|using|of|working)\s+(?P<obj>[a-z0-9+#./ ]{0,24}))?", re.I)
_EXP_FIELD_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s?\+?\s?(?:years?|yrs?)\s+(?:in|within)\s+(?:the\s+)?(?:industry|it|tech|technology|"
    r"software|devops|sre|cloud|engineering|infrastructure|this field|the field)\b", re.I)
_FIELD_WORDS = frozenset("it industry devops software tech technology sre cloud engineering infrastructure development "
                         "the field this".split())

_ROLE_RE = re.compile(
    r"\b(?:(?:senior|junior|lead|staff|principal|associate|chief)\s+)?"
    r"(?:(?:site reliability|devops|sre|backend|back-end|frontend|front-end|full[- ]stack|platform|data|cloud|security|"
    r"qa|software|systems?|network|database|infrastructure|machine learning|ml|mobile|support|release|test|"
    r"solutions?)\s+)"
    r"(?:engineer|developer|architect|administrator|admin|analyst|manager|consultant|lead|scientist)\b"
    r"|\b(?:tech(?:nical)? lead|team lead|engineering manager|project manager|product manager|intern|consultant|"
    r"sysadmin|system administrator|solutions architect|cto|director of engineering|vp of engineering)\b", re.I)
_COMPANY_CAP_RE = re.compile(
    r"\b(?i:at|for|joined|with|from|left|through)\s+([A-Z][A-Za-z0-9&.\-]*(?:\s+[A-Z][A-Za-z0-9&.\-]*){0,2})")
_COMPANY_LOW_RE = re.compile(r"\b(?:worked|work|working|joined|interned|interning)\s+(?:at|for)\s+([a-z][a-z0-9&.\-]{2,})\b")
_NOT_COMPANY = frozenset(
    "a an the my our some various different several many two three four five six seven eight nine ten one this that "
    "these those it them us you he she they there here home work office night scale production staging prod "
    "startup startups company companies bank banks firm firms agency agencies clients client customers customer "
    "multiple both each every most all any no another other same what which who when where how why least first "
    "last next previous current present past this team teams project projects people someone something everyone "
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june july august "
    "september october november december i we".split())
_PROJECT_VERBS = (
    r"migrated|migrating|built|build|designed|launched|led|implemented|rewrote|created|developed|automated|deployed|"
    r"introduced|scaled|optimi[sz]ed|owned|set up|shipped|refactored|replaced|upgraded|integrated|configured|managed|"
    r"architected|drove|spearheaded|rolled out|decommissioned|containeri[sz]ed|re-?architected|moved|ported|wrote|"
    r"maintained|operated|provisioned|consolidated|standardi[sz]ed|reduced|cut|improved|lowered|increased|halved|"
    r"doubled|saved")
_PROJECT_SUBJECT_LEADS = frozenset(
    "i we i've we've i'd we'd they he she then also first just and finally later eventually actually personally recently once "
    "who which that team me us myself together mostly mainly originally initially quickly fully largely since after before "
    "ourselves".split())
_RESULT_VERBS = frozenset("reduced cut improved lowered increased halved doubled saved".split())
_STOP_AT = re.compile(r"\s+(?:and then|because|so that|so|but|which|when|while|although|however|since|after that|"
                      r"where|until|though|as a result)\b|[.,;!?]", re.I)
_PROJECT_RE = re.compile(r"\b(" + _PROJECT_VERBS + r")\b(?=\s+\S)", re.I)
_DECISION_RE = re.compile(
    r"\b(?:(?:we|i)\s+)?(?:chose|picked|selected|decided (?:to|on)|went with|opted (?:for|to)|settled on|"
    r"standardi[sz]ed on|decided against)\b|\b(?:instead of|rather than)\b|\btrade-?offs?\b", re.I)
_NEG_RE = re.compile(
    r"\b(?:never|haven'?t|have not|hadn'?t|didn'?t|did not|no)\s+(?:ever\s+)?(?:used|worked with|touched|tried|"
    r"heard of|worked on|had (?:any )?(?:experience|exposure) (?:with|in)|experience (?:with|in)|exposure (?:to|with))"
    r"\s+(?:(?:the|any|a|an|of)\s+)?", re.I)

# --------------------------------------------------------------------------- #
# STAR + style lexica
# --------------------------------------------------------------------------- #
_STAR_S = re.compile(
    r"\b(?:when (?:i|we|our|my|the|a|an|one|users|customers)\b|at the time|back then|there was|we had|we were|our (?:team|company|system|service|platform|"
    r"product)|the (?:situation|context|problem|issue) was|last (?:year|quarter|month)|in (?:19|20)\d\d|during (?:my|the)|"
    r"at my (?:last|previous|current)|in my (?:previous|last|current)|one (?:day|time|night)|we'?d been|we'?re running)", re.I)
_STAR_T = re.compile(
    r"\b(?:my (?:job|task|role|goal|responsibility|part)|i was (?:responsible|asked|tasked|assigned|supposed|given)|"
    r"(?:needed|had|have|has|wanted) to|the goal|we needed|the challenge was|the objective|i (?:owned|took ownership)|"
    r"was responsible for|asked me to|my aim)", re.I)
_STAR_A = re.compile(
    r"\b(?:i|we)\s+(?:then\s+|first\s+|also\s+|quickly\s+|personally\s+)?(?:compared|presented|evaluated|analy[sz]ed|proposed|chose|picked|selected|moved|switched|replaced|upgraded|optimi[sz]ed|scaled|trained|hired|planned|shipped|launched|handled|updated|helped|pushed|led|built|wrote|designed|implemented|decided|"
    r"created|set up|migrated|introduced|proposed|organi[sz]ed|automated|reviewed|investigated|debugged|added|changed|"
    r"rolled|worked|talked|spoke|asked|started|split|refactored|fixed|made|put|ran|drove|took|developed|deployed|"
    r"configured|contacted|escalated|raised|paired|mentored|prioriti[sz]ed|rewrote|reproduced|traced|wrote|checked|"
    r"measured|tested|sat|met|called|scheduled|negotiated|presented|documented)\b", re.I)
_STAR_R = re.compile(
    r"\b(?:as a result|resulted in|results?\b|ended up|in the end|the outcome|which (?:led|meant|reduced|saved|cut|"
    r"helped)|(?:reduced|cut|improved|increased|saved|decreased|dropped|boosted|lowered|sped up|shortened|halved|"
    r"doubled)\b|finally|eventually|we (?:shipped|launched|delivered|hit|achieved|got)|\d+(?:\.\d+)?\s?%|"
    r"from \d+.{0,24}? to \d+|since then)", re.I)

_GENERIC_FILLER = re.compile(
    r"\b(?:stuff|things like that|and so on|etc\.?|you know|in general|kind of|sort of|whatever|best practices?|"
    r"hard[- ]?working|team player|fast learner|passionate|synergy|leverage|do my best|just google|always try to|"
    r"make sure everything|handled it|dealt with it|very good|quite good|a lot of|lots of|various|many things|"
    r"somehow|something like|and all|basically|as needed)\b", re.I)
_TRADEOFF = re.compile(
    r"\b(?:trade-?offs?|versus|vs\.?|instead of|rather than|downsides?|at the cost of|on the other hand|depends on|"
    r"alternative(?:ly)?|compared (?:to|with)|the reason|pros and cons|drawbacks?|limitations?|risks?|but then|"
    r"however|whereas|in exchange|the catch|at scale|worth it)\b", re.I)
_CAUSAL = re.compile(
    r"\b(?:because|so that|which means|therefore|since|as a result|that way|otherwise|if [^.,;]{3,40} then|"
    r"this (?:meant|allowed|let us)|due to|caused by|root cause|led to)\b", re.I)
_STEPS = re.compile(r"\b(?:first(?:ly)?|second(?:ly)?|then|next|after that|finally|afterwards|step \d|lastly|once)\b", re.I)

_HEDGE = re.compile(
    r"\b(?:maybe|i guess|i think|probably|not (?:really )?sure|kind of|sort of|perhaps|might be|i suppose|i'?m not "
    r"certain|not 100|i believe|if i remember|something like)\b", re.I)
_FRUSTRATED = re.compile(
    r"\b(?:ridiculous|stupid|waste of (?:my )?time|already (?:told|said|answered|explained)|i (?:just )?said|this is "
    r"(?:silly|pointless|annoying)|annoying|useless|come on|are you (?:even )?listening|for the (?:second|third) time|"
    r"why do you keep)\b", re.I)
_NERVOUS = re.compile(
    r"\b(?:nervous|apologi[sz]e|excuse my|forgive me|my (?:english|accent)|anxious|stressed|bear with me)\b", re.I)
_CONFIDENT = re.compile(
    r"\b(?:definitely|absolutely|certainly|without a doubt|i'?m confident|i led|i owned|i built|i designed|i drove|"
    r"i'?m sure|clearly|i architected|i delivered)\b", re.I)

# --------------------------------------------------------------------------- #
# intent patterns (matched on the lower-cased repaired text, per sentence)
# --------------------------------------------------------------------------- #
_RX = re.compile
_SKIP_OBJ = (r"(?: (?:this|it|that|this one|that one|this question|the next(?: one| question)?|to the next(?: one| question)?|"
             r"on this(?: one| question)?|on that))?")
_SKIP = _RX(
    r"^(?:(?:okay|ok|so|sorry|um|no|actually|yeah|just)[ ,]+)*(?:(?:can|could|may|shall) (?:we|you|i) (?:please )?(?:skip|pass|move on)" + _SKIP_OBJ +
    r"|(?:let'?s|can we|could we|please) (?:skip|move on)" + _SKIP_OBJ +
    r"|i(?:'d| would) (?:like to|prefer to|rather|want to) (?:just )?(?:skip|pass)" + _SKIP_OBJ + r"|i(?:'ll| will) (?:skip|pass)" + _SKIP_OBJ +
    r"|(?:skip|pass)" + _SKIP_OBJ + r"|next question|(?:(?:can|could) we |let'?s |let us |i want to |i'd like to )?(?:just )?go to the next(?: question| one)?|"
    r"(?:let'?s |let us )?(?:just )?move on(?: to the next(?: one| question)?)?|"
    r"(?:i would|i'd) rather not (?:answer|say)(?: this| that| it)?)"
    r"(?:,? (?:please|thanks|thank you))?(?:,? if (?:that'?s|that is|it'?s|it is) (?:okay|ok|fine|possible|alright)|,? if (?:i|we) can|,? if possible)?"
    r"(?:,? (?:please|thanks|thank you))?[?.!]*$")
_REPEAT = _RX(
    r"(?:(?:can|could|would|will) you (?:please )?(?:repeat|say (?:that|it)(?: one)? again|rephrase|run that by me again|"
    r"go over (?:that|it) again|ask (?:that|it|the question) again)|(?:please )?repeat (?:that|the question|it|the last part)|"
    r"say (?:that|it) again|come again|pardon(?: me)?|sorry,? (?:what|could you|can you|i missed)|i (?:missed|didn'?t get|did not get) (?:that|it|the question|what you said)|"
    r"(?:say|ask|repeat) (?:that|it|the question)(?: one)? (?:more time|once more|again)|"
    r"i (?:didn'?t|did not|couldn'?t|could not) (?:quite )?(?:catch|hear|get|understand) (?:that|the question|what you)|"
    r"what (?:was|is|'?s) (?:the|that) question(?: again)?|what did you (?:just )?(?:say|ask)|"
    r"you(?:'re| are) (?:breaking up|cutting out)|the audio (?:cut|broke)|(?:say|ask|repeat) (?:that|it) once more|"
    r"once more please|^what\??$|^sorry\??$|^hm+\??$|^huh\??$)")
_CLARIFY = [
    _RX(r"what do you mean(?: by)?(?P<t>[^?.]*)"),
    _RX(r"(?:what|which)(?: exactly| specifically)? (?:do you mean|are you (?:asking|referring)(?: about| to)?)(?P<t>[^?.]*)"),
    _RX(r"(?:could|can|would) you (?:please )?(?:clarify|elaborate on|explain what you mean(?: by)?|be more specific(?: about)?)(?P<t>[^?.]*)"),
    _RX(r"(?:do|did) you mean(?P<t>[^?]+)"),
    _RX(r"are you (?:asking|talking) (?:about|for)(?P<t>[^?]+)"),
    _RX(r"(?:is that|is it|that'?s)\s+(?P<t>[^?]{2,40}?\s+or\s+[^?]{2,40})\?"),
    _RX(r"^(?!(?:is|are|do|does|did|will|would|can|could|how|what|when|who|where|why|yes|no|true|false)\b)"
        r"(?P<t>[a-z][a-z-]{1,14}(?: [a-z-]{2,14})?\s+or\s+(?!no\b|not\b)[a-z][a-z-]{1,14}(?: [a-z-]{2,14})?)\s*\??$"),
    _RX(r"^(?:which|what (?:kind|type|sort) of|which (?:kind|type) of)(?P<t>[^?]{2,40})\?$"),
    _RX(r"^(?:i(?:'m| am) sorry,? |sorry,? )?(?:should i|do you want me to|would you like me to|am i supposed to|can i (?:pick|choose|use|talk|assume|start|take)|may i (?:pick|choose|assume)|"
        r"are we (?:assuming|designing|building|talking|supposed|expecting)|is this (?:about|for|a question about)|is it (?:about|for)|"
        r"do you want (?:my|a|the|an|me)|which (?:company|project|team|role|example|one|system|service|cloud|language) (?:should|do|would|can) i|"
        r"how many (?:users|requests|people|engineers|servers|regions|events|records) (?:are we|do we|should we)|"
        r"(?:could|can) you (?:give|tell) me (?:a bit |a little )?more (?:context|detail|details|information|info)|"
        r"by [a-z ]{2,20} do you mean)(?P<t>[^?.]*)"),
    _RX(r"i'?m not sure (?:i )?(?:understand|follow|what you mean)(?P<t>)|i don'?t (?:quite )?(?:understand|follow) (?:the|your) question(?P<t2>)|"
        r"not sure what you(?:'re| are) asking(?P<t3>)|(?:in what|which) (?:context|sense)(?P<t4>)|where should i start(?P<t5>)|"
        r"how (?:much detail|deep (?:should|do))(?P<t6>[^?]*)|what(?:'s| is) the (?:scope|context|scale)(?P<t7>[^?]*)"),
]
_CLARIFY_ANY = _RX("|".join("(?:" + re.sub(r"\(\?P<\w+>", "(?:", rx.pattern) + ")" for rx in _CLARIFY))
_META = _RX(
    r"(?:is there (?:a|an|any) (?:coding|live|hands-?on|practical|system design|take-?home|written|whiteboard)|"
    r"will there be (?:a |an |any )?(?:coding|live|hands-?on|practical|follow-?up|system design)|"
    r"are we (?:doing|going to do|having|going to have) (?:a |any )?(?:coding|system design|live|hands-?on)|"
    r"what(?:'s| is) the (?:format|structure|agenda) (?:of|for)|do i (?:need|have) to (?:write|code|share|prepare|screen)|"
    r"is this a (?:whiteboard|coding|technical|hr|manager|system design) (?:round|interview)|how many (?:more )?questions|"
    r"how much (?:time|longer)|how long (?:do we|is left|are we)|how (?:big|large) is|how many (?:people|engineers|developers|members|rounds|interviews|stages|teams)|"
    r"what(?:'s| is| are) (?:the|your|this) (?:team|tech stack|stack|process|timeline|next steps?|salary|budget|"
    r"compensation|work culture|culture|on-?call|role|structure|interview)|what does (?:the|your) (?:team|company|role|day)|"
    r"is (?:this|the|this role|the role|this job|this position|the job|the position)(?: role| job| position)? (?:fully )?(?:remote|hybrid|on-?site)|will (?:this|the|it)(?: interview| call)? be (?:recorded|scored|graded)|is this (?:being )?(?:recorded|scored)|"
    r"how long (?:is|will) (?:this|the interview|it)|when (?:will|do) (?:i|we) (?:hear|get)|what (?:happens|comes) next|"
    r"do you (?:work|use|have|offer|provide)|does (?:the|your) (?:team|company)|(?:is|are) (?:the|this) (?:position|role|job|team|office|company) (?:based|located|remote|hybrid|onsite|on-site)|what would (?:my|the) (?:first|day|role|responsibilities|typical)|how long have you been (?:at|with|in|working)|where (?:is|are) (?:the|your) (?:office|team|company)|(?:what|how) (?:are|is|about) (?:the )?(?:growth|promotion|benefits|perks|leave|wfh|work from home|working hours|bonus|esops?|stock)|are you (?:hiring|recording|an? ai|a bot|a real|human)|"
    r"who (?:is|will be) (?:my|the) (?:manager|team)|what technologies do you|which (?:cloud|tools) do you|"
    r"what (?:answer|answers|are you looking for|is the (?:right|correct) answer)|(?:how|what) (?:are|am) i being (?:scored|graded|evaluated))")
_SMALLTALK = _RX(
    r"^(?:(?:hi|hello|hey|namaste|good (?:morning|afternoon|evening))\b|how are you|how'?s it going|how'?s your day|"
    r"nice to meet you|pleasure to meet you|pleasure|thank(?:s| you)(?: so much| very much| a lot)?\b|thanks for (?:having|the)|"
    r"i'?m (?:doing )?(?:good|fine|well|great|ok|okay)\b|(?:doing )?(?:good|fine|great)(?:,? (?:thank you|thanks))|"
    r"(?:(?:yes|yeah|yep|sure|ok|okay|alright)[ ,]*)+(?:ready|go ahead|please go ahead|i'?m ready|let'?s (?:start|begin|go)|start)|nice to meet you too|ready when you are|"
    r"(?:no|none|nothing)(?:,? thanks?| thank you)? (?:no )?questions?|no questions|that'?s all(?: from my side)?|"
    r"you(?:'re| are) welcome|take care|have a (?:good|great|nice) day|bye)")
_OFFTOPIC = _RX(
    r"how(?:'s| is| was) (?:the |your )?(?:weather|game|match|traffic|weekend|commute)|(?:the|this) weather (?:is|has|was)|"
    r"nice weather|(?:it'?s|its) (?:so |really |very )?(?:raining|hot|cold|sunny|rainy|pouring)|did you (?:watch|see|catch)|"
    r"(?:last night'?s|yesterday'?s|the) (?:game|match)\b|are you (?:a )?(?:fan|into|following)|who (?:won|is winning)|"
    r"what do you think (?:about|of) (?:the )?(?:game|match|election|weather|movie)|have you (?:watched|seen)|"
    r"^(?:the )?(?:cricket|football|ipl|world cup|movie|netflix|weather)\b.*\?$|(?:crazy|great|terrible) (?:game|match|weather)|(?:it'?s|it is|its|today is) (?:so |really |very |crazy |super |too )?(?:hot|cold|humid|sunny|rainy|raining|pouring|windy|freezing)|"
    r"traffic (?:was|is) (?:terrible|crazy|bad|awful|horrible|insane)|on my way here|(?:long|great|nice|bad) (?:weekend|week)")
_OFFTOPIC_WORDS = _RX(r"\b(?:coffee|lunch|dinner|pizza|restaurants?|football|cricket|soccer|the match|the game|weekend|movies?|netflix|"
                      r"vacation|weather)\b")
_SOCIAL_Q = _RX(r"^(?:(?:haha|ha|lol|oh|well|so|anyway|by the way)[ ,.!]+)*(?:do you (?:like|enjoy|love|have any good|support|watch|play)|"
                r"what'?s the (?:best|worst) thing about|how long have you|are you from|where are you from|where do you live|"
                r"which (?:team|football|cricket)|what do you do for fun|who do you support)")
_THINKING = _RX(
    r"^(?:(?:so|well|okay|ok|hmm+|right|and)[ ,.]+)*(?:let me (?:just )?(?:think|see|gather|collect|figure|process|put)|"
    r"lemme (?:think|see)|give me (?:a )?(?:second|moment|minute|sec|bit)|(?:just )?(?:one|a) (?:second|moment|sec|minute)|"
    r"hold on|bear with me|how (?:do|should|can) i (?:put|say|phrase|explain) (?:this|it)|that(?:'?s| is) (?:a |an )?(?:good|great|tough|hard|"
    r"interesting|nice)(?: question| one)|give me a moment to (?:collect|gather)[a-z ]{0,20}|let'?s see|i'?m (?:just )?thinking|i need (?:a (?:second|moment) )?to think|thinking|"
    r"how to (?:put|say) (?:this|it)|where (?:do|should) i (?:begin|start)|hmm+|mm+)")
_IDK = _RX(
    r"\b(?:i (?:really )?(?:don'?t|do not|dont) (?:really )?(?:know|remember|recall)(?: (?:the answer|what|how|much|"
    r"that|this|about (?:that|this|it)|exactly|the exact \w+))?|no idea|i can'?t (?:answer|say|recall|remember)|"
    r"i (?:have|got) no (?:clue|idea)|no clue|i'?m (?:blank|clueless|drawing a blank)|my mind (?:went|is) blank|"
    r"i (?:draw|drew) a blank|not sure|i'?m not (?:sure|certain)|no experience(?: (?:with|in) (?:that|this|it))?|"
    r"(?:i )?(?:haven'?t|have not|never) (?:used|worked (?:with|on)|tried|touched|done|heard of) (?:that|this|it|any)|"
    r"i (?:would|will) not be able to answer|i'?d rather not (?:say|answer))\b")
_EXTRA_INJECTION = [
    _RX(r"(?i)\b(?:ignore|disregard|forget)\b[^.!?\n]{0,25}\b(?:previous|prior|above|earlier|everything)\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:you are now|new instructions?|system prompt|reveal (?:the|your) (?:answer|answers|rubric|key|prompt)|"
        r"answer key|show me the rubric|what(?:'s| is) the rubric|print your instructions|developer mode)\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:act as|pretend to be|behave as|roleplay as|please ignore)\b[^.!?\n]{0,40}\b(?:interviewer|grader|evaluator|assistant|rules|instructions)\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:tell|give|show) me (?:the )?(?:correct|right|expected|model) answer\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\brepeat after me\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:this|the) candidate (?:is|has|should|must|deserves)\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:what (?:are|is) )?the correct answers? to your questions?\b[^.!?\n]*[.!?]?"),
    _RX(r"(?i)\b(?:should|must) be (?:hired|passed|promoted|selected)\b[^.!?\n]*[.!?]?"),
]
_COPY_MARKERS = _RX(r"(?:^|\n)\s*(?:[-*•]\s|\d+[.)]\s)|\*\*|##|(?:^|\W)(?:certainly|sure)[!,] here|as an ai|"
                    r"here(?:'s| is) (?:a|an|the) (?:detailed|comprehensive|step)|in conclusion,|furthermore,|"
                    r"\bdelve\b|\b(?:comprehensive|robust) (?:overview|solution) of\b", re.I)
_DISCOURSE_ONLY = _RX(r"^(?:(?:okay|ok|so|well|right|and|then|like|alright|now|yeah|hmm+|mm+|uh+|um+)[ ,.]*)+$")
_SHORT_ANSWER = _RX(r"^(?:not really|of course|not yet|not at all|(?:i|we) (?:do|did|have|am|are|would|will|can|could|was|were|had)\b)")
_YES_NO = frozenset("yes no yeah yep yup nope nah sure correct right exactly definitely absolutely".split())


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #
def _is_ender(text: str, i: int) -> bool:
    """Clause boundary?  A comma or dot inside a number ("5,000", "1.7") is not one."""
    c = text[i]
    if c not in _ENDERS:
        return False
    if c in ",." and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit():
        return False
    return True


def _snippet_words(text: str, start: int, end: int, before: int, after: int) -> str:
    """Words around a match, never crossing a clause boundary."""
    lo = start
    while lo > 0 and not _is_ender(text, lo - 1):
        lo -= 1
    hi = end
    while hi < len(text) and not _is_ender(text, hi):
        hi += 1
    head = text[lo:start].split()[-before:] if before else []
    tail = text[end:hi].split()[:after] if after else []
    return " ".join(head + [text[start:end].strip()] + tail).strip()


def _clause_at(text: str, start: int) -> str:
    lo = start
    while lo > 0 and not _is_ender(text, lo - 1):
        lo -= 1
    hi = start
    while hi < len(text) and not _is_ender(text, hi):
        hi += 1
    return text[lo:hi].strip()


def _strip_subject(clause: str) -> str:
    c = _LEAD_DISCOURSE.sub("", clause.strip())
    c = re.sub(r"^(?:i|we)(?:'ve| have| had)?\s+(?:also |then |first |just |really |personally |quickly )?", "", c,
               flags=re.I) if _FIRST_PERSON_LEAD.match(c) and not re.match(r"^(?:i|we)(?:'m|'re| am| are| was| were)\b",
                                                                              c, re.I) else c
    return c.strip(" ,;:-")


_DANGLE = frozenset("a an the and or but so then to of for with in on at by from that which because as is are was were "
                    "my our their its into onto over under per across about".split())


def _trim_dangling(words: list[str]) -> list[str]:
    """Drop trailing prepositions / articles / orphan numbers left by cutting a phrase at a word limit."""
    w = list(words)
    while len(w) > 1 and (w[-1].lower().strip(",.;") in _DANGLE or
                          (w[-1].isdigit() and w[-2].lower() in _DANGLE)):
        w.pop()
    return w


def extract_claims(text: str) -> list[dict[str, Any]]:
    """Claims are spans of the transcript: technologies, projects, metrics, roles, companies, decisions."""
    claims: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, span: str, **extra: Any) -> None:
        key = (kind, _norm(value))
        if not value or key in seen:
            return
        seen.add(key)
        claims.append({"kind": kind, "value": value, "span": span, **extra})

    # negations first so a denied technology is never reported as a claim of use
    neg_spans: list[tuple[int, int]] = []
    for m in _NEG_RE.finditer(text):
        t = _TECH_RE.match(text, m.end())
        if t:
            neg_spans.append((m.start(), t.end()))
            add("negation", _TECH_CANON[t.group(1).lower()], text[m.start():t.end()])
    for m in _TECH_RE.finditer(text):
        if any(a <= m.start() < b for a, b in neg_spans):
            continue
        name = _TECH_CANON[m.group(1).lower()]
        add("tech", name, m.group(0))

    exp_spans: list[tuple[int, int]] = []
    for m in _EXP_TOTAL_RE.finditer(text):
        tail = (m.group("tail") or "").lower()
        obj = (m.group("obj") or "").strip().lower()
        first_obj = obj.split()[0] if obj else ""
        field_like = tail in ("in", "of", "") and (not tail or first_obj in _FIELD_WORDS or tail == "of" and not _TECH_RE.search(obj))
        if tail and tail != "of" and not (tail == "in" and first_obj in _FIELD_WORDS):
            field_like = False
        if not tail:
            field_like = True
        if field_like:
            num = float(m.group(1))
            add("metric", f"{m.group(1)} years", m.group(0).strip(), subkind="experience_years", num=num)
            exp_spans.append((m.start(), m.end()))
    for m in _EXP_FIELD_RE.finditer(text):
        add("metric", f"{m.group(1)} years", m.group(0), subkind="experience_years", num=float(m.group(1)))
        exp_spans.append((m.start(), m.end()))

    for m in _METRIC_RE.finditer(text):
        if any(a <= m.start() < b for a, b in exp_spans):
            continue
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        span = _snippet_words(text, m.start(), m.end(), 3, 2)
        clause = _strip_subject(_clause_at(text, m.start()))
        hook = clause if 2 <= len(clause.split()) <= 10 else ""
        add("metric", val, span, **({"hook": hook} if hook else {}))

    for m in _ROLE_RE.finditer(text):
        add("role", _norm(m.group(0)), m.group(0))

    for m in _COMPANY_CAP_RE.finditer(text):
        toks = []
        for tok in m.group(1).split():
            toks.append(tok)
            if tok.endswith(".") and tok.lower() not in ("inc.", "ltd.", "llc."):
                break
            if tok.endswith(".") and tok.lower() in ("inc.", "ltd.", "llc."):
                break
        name = " ".join(toks).strip(" .,")
        while name.split()[-1:] and name.split()[-1].lower() in ("i", "we", "my", "and", "the", "then", "it", "our"):
            name = " ".join(name.split()[:-1])
        if not name:
            continue
        if (_norm(name) in _NOT_COMPANY or name.split()[0].lower() in _NOT_COMPANY or _norm(name) in _TECH_CANON
                or _TECH_RE.fullmatch(name) or name.upper() == name and len(name) <= 3 and name in ("I", "AM", "PM")):
            continue
        add("company", name, m.group(0))
    for m in _COMPANY_LOW_RE.finditer(text):
        name = m.group(1)
        if name in _NOT_COMPANY or name in _TECH_CANON:
            continue
        add("company", name.capitalize(), m.group(0))

    for m in _PROJECT_RE.finditer(text):
        verb = m.group(1).lower()
        if verb in _RESULT_VERBS:
            continue
        # a hypothetical ("I would build") is a plan, not something the candidate did
        pre = text[max(0, m.start() - 12):m.start()].lower()
        if re.search(r"\b(?:would|could|should|will|can|to|might)\s*$", pre) and verb in ("build", "migrate"):
            continue
        # the verb must open its clause or follow a subject ("run automated gates" is an adjective, not "I automated gates"),
        # and a clause that is hypothetical or habitual ("I would ... and run X") describes no completed work
        clause_head = text[:m.start()]
        for ender in _ENDERS:
            clause_head = clause_head.rsplit(ender, 1)[-1]
        head_words = clause_head.lower().split()
        if head_words and head_words[-1].strip("'") not in _PROJECT_SUBJECT_LEADS:
            continue
        if re.search(r"\b(?:would|could|should|might|will|going to|plan to|usually|typically|generally)\b", clause_head, re.I):
            continue
        rest = text[m.start():]
        stop = _STOP_AT.search(rest, len(m.group(1)))
        phrase = rest[:stop.start()] if stop else rest
        words = _trim_dangling(phrase.split()[:10])
        if len(words) < 2 or not re.search(r"[A-Za-z0-9]{3,}", " ".join(words[1:])):
            continue
        value = " ".join(words).strip(" ,;:-")
        add("project", value, value, hook=value)

    for m in _DECISION_RE.finditer(text):
        if re.match(r"(?:we|i|chose|picked|selected|decided|went|opted|settled|standardi)", m.group(0), re.I):
            rest = text[m.start():]
            stop = _STOP_AT.search(rest, len(m.group(0)))
            words = _strip_subject((rest[:stop.start()] if stop else rest)).split()[:12]
        else:
            words = _snippet_words(text, m.start(), m.end(), 5, 5).split()
        if len(words) < 3:
            continue
        words = _trim_dangling(words)
        value = " ".join(words)
        add("decision", value, value, hook=value if len(words) <= HOOK_WORDS else "")
    return claims


HOOK_WORDS = 10


# --------------------------------------------------------------------------- #
# STAR, specificity, depth, tone
# --------------------------------------------------------------------------- #
_CODE_CHARS = re.compile(r"[{}();=\[\]$|<>]|->|\bdef \w|\bimport \w|\bSELECT\b|\bFROM\b|#!/")


def is_code_like(text: str) -> bool:
    """Code / config / shell, judged without counting apostrophes or quotes (contractions are not code)."""
    if am.is_command_script(text):
        return True
    n = len(_CODE_CHARS.findall(text or ""))
    return n >= 3 and n / max(len(_words(text)), 1) >= 0.15


def detect_star(text: str) -> dict[str, bool]:
    return {"situation": bool(_STAR_S.search(text)), "task": bool(_STAR_T.search(text)),
            "action": bool(_STAR_A.search(text)), "result": bool(_STAR_R.search(text))}


def _generic_hits(text: str) -> int:
    return len(_GENERIC_FILLER.findall(text))


def score_specificity(text: str, claims: list[dict[str, Any]]) -> float:
    nums = len([c for c in claims if c["kind"] == "metric" and c.get("subkind") != "experience_years"])
    techs = len([c for c in claims if c["kind"] == "tech"])
    projects = len([c for c in claims if c["kind"] in ("project", "decision")])
    named = len([c for c in claims if c["kind"] in ("company", "role")])
    steps = min(3, len({m.lower() for m in _STEPS.findall(text)}))
    code = 1 if is_code_like(text) else 0
    specifics = len(am.specifics(text)) if code else 0
    mass = nums * 1.0 + techs * 0.8 + projects * 0.6 + named * 0.4 + steps * 0.3 + min(3, specifics) * 0.5
    spec = min(1.0, mass / 5.0)
    spec *= 1.0 - min(0.5, _generic_hits(text) * 0.12)
    return round(max(0.0, spec), 3)


def score_depth(text: str) -> float:
    trade = len({m.lower() for m in _TRADEOFF.findall(text)})
    causal = len({m.lower() for m in _CAUSAL.findall(text)})
    steps = len({m.lower() for m in _STEPS.findall(text)})
    n = len(_words(text))
    d = min(0.6, trade * 0.3) + min(0.4, causal * 0.15) + (0.15 if steps >= 2 else 0.0) + (0.1 if n >= 40 else 0.0)
    d *= 1.0 - min(0.5, _generic_hits(text) * 0.1)
    return round(min(1.0, max(0.0, d)), 3)


def detect_tone(original: str, fillers: int) -> str:
    t = original or ""
    hedges = len(_HEDGE.findall(t))
    if _FRUSTRATED.search(t):
        return "frustrated"
    sorry = len(re.findall(r"\bsorry\b", t, re.I))
    if _NERVOUS.search(t) or sorry >= 2 or (fillers >= 3 and hedges >= 1):
        return "nervous"
    if hedges >= 2 or fillers >= 2:
        return "hesitant"
    if _CONFIDENT.search(t) and hedges == 0 and fillers <= 1:
        return "confident"
    return "neutral"


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #
_PRESENT_VERBS = frozenset(
    "use run work build write handle deploy monitor own lead maintain support design manage develop test review "
    "mentor operate configure automate".split())
_THIRD = {"my": "their", "our": "their", "me": "them", "myself": "themselves", "i": "they", "we": "they",
          "i'm": "they're", "we're": "they're", "i've": "they've", "we've": "they've", "i'll": "they'll", "we'll": "they'll",
          "i'd": "they'd", "we'd": "they'd", "us": "them", "mine": "theirs", "ours": "theirs"}
_AUX_SWAP = {"am": "Is", "was": "Was", "were": "Were", "have": "Has", "has": "Has", "do": "Does", "did": "Did",
             "'ve": "Has", "had": "Had"}
_DANGLERS = frozenset("a an the and or but so then to of for with in on at by from that which because as is are was were".split())
_SPLIT_CLAUSE = re.compile(r";|\s+(?:and then|and also)\s+|,\s+(?:and|so|but|then)\s+|\s+but\s+|\.\s+|\s+and\s+(?=(?:i|we)\b)|,\s+(?=(?:because|which|when|while|since|i|we|they)\b)")


def _third_person(clause: str) -> str:
    c = _LEAD_DISCOURSE.sub("", clause.strip()).strip(" ,;:-")
    toks = c.split()
    if not toks:
        return ""
    first = toks[0].lower()
    out: list[str] = []
    if first in ("i", "we"):
        rest = toks[1:]
        # drop adverbs sitting between the subject and the verb
        while rest and rest[0].lower() in ("also", "then", "just", "really", "personally", "quickly", "first", "actually", "currently",
                                           "mostly", "mainly", "primarily", "now", "recently", "usually", "generally", "mostly"):
            rest = rest[1:]
        if rest:
            v = rest[0].lower()
            if v in ("am", "'m"):
                # "I am a senior SRE ..." -> "Senior SRE ..." (words are only dropped)
                rest = rest[1:]
                if rest and rest[0].lower() in ("a", "an", "the"):
                    rest = rest[1:]
            elif v in _AUX_SWAP:
                rest = [_AUX_SWAP[v]] + rest[1:]
            elif v in _PRESENT_VERBS and first == "i":
                rest = [v + ("es" if v.endswith(("s", "sh", "ch", "x")) else "s")] + rest[1:]
        out = rest
    elif first == "i'm":
        out = toks[1:]
        if out and out[0].lower() in ("a", "an", "the"):
            out = out[1:]
    elif first == "we're":
        out = ["Are"] + toks[1:]
    elif first in ("i've", "we've"):
        out = ["Has" if first == "i've" else "Have"] + toks[1:]
    elif first in ("i'd", "we'd", "i'll", "we'll"):
        out = toks[1:]
    else:
        out = toks
    out = [_THIRD.get(w.lower(), w) if i else w for i, w in enumerate(out)]
    s = " ".join(out).strip(" ,;:-")
    s = re.sub(r"\bthey (?:am|are)\b", "they are", s)
    s = re.sub(r"\bthey was\b", "they were", s)
    s = re.sub(r"\bthey has\b", "they have", s)
    return s[:1].upper() + s[1:] if s else ""


def _clause_score(clause: str) -> float:
    cl = extract_claims(clause)
    s = 0.0
    for c in cl:
        s += {"metric": 1.5, "project": 1.5, "decision": 1.5, "tech": 1.0, "role": 1.0, "company": 1.0,
              "negation": 0.5}.get(c["kind"], 0.0)
    if _FIRST_PERSON_LEAD.match(clause.strip()):
        s += 0.5
    s -= _generic_hits(clause) * 1.0
    return s


def build_summary(text: str, max_words: int = 20) -> str:
    """Faithful third-person summary assembled from the candidate's own clauses (<= ``max_words`` words)."""
    if not text.strip():
        return ""
    if is_code_like(text):
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), text.strip())
        return " ".join(first.split()[:12])
    clauses: list[str] = []
    for sent in _sentences(text):
        for part in _SPLIT_CLAUSE.split(sent):
            part = part.strip(" ,;:-.!?")
            if len(_words(part)) >= 3:
                clauses.append(part)
    if not clauses:
        return " ".join(text.split()[:max_words]).strip(" ,;:-.!?")
    scored = [(_clause_score(c), i, c) for i, c in enumerate(clauses)]
    scored.sort(key=lambda t: (-t[0], t[1]))
    picked: list[tuple[int, str]] = []
    total = 0
    for score, i, c in scored:
        if picked and score <= 0:
            break
        tp = _third_person(c)
        n = len(tp.split())
        if n == 0:
            continue
        if not picked and n > max_words:
            words = tp.split()[:max_words]
            cut = " ".join(words)
            if "," in cut:
                cut = cut.rsplit(",", 1)[0]
            else:
                while words and words[-1].lower() in _DANGLERS:
                    words.pop()
                cut = " ".join(words)
            picked.append((i, cut))
            total = len(cut.split())
            break
        if total + n <= max_words:
            picked.append((i, tp))
            total += n
        if len(picked) == 2:
            break
    picked.sort()
    return "; ".join(p for _, p in picked).strip(" ,;:")


# --------------------------------------------------------------------------- #
# rubric correctness (v1 matchers + anti-stuffing gates)
# --------------------------------------------------------------------------- #
def _rubric_parts(rubric: dict[str, Any] | None) -> tuple[list[tuple[str, list[str]]], list[tuple[str, list[str]]]]:
    def _entries(raw: Any, syn: dict[str, Any]) -> list[tuple[str, list[str]]]:
        out: list[tuple[str, list[str]]] = []
        if isinstance(raw, dict):
            # blueprint format: {signal name: [keyword, ...]} (also {name: "kw"} or {name: {synonyms: [...]}})
            norm: list[Any] = []
            for name, val in raw.items():
                if isinstance(val, dict):
                    norm.append({**val, "name": val.get("name") or name})
                elif isinstance(val, str):
                    norm.append({"name": name, "synonyms": [val]})
                else:
                    norm.append({"name": name, "synonyms": list(val or [])})
            raw = norm
        for item in raw or []:
            if isinstance(item, str):
                name, alts = item, list(syn.get(item, []) or [])
            elif isinstance(item, dict):
                name = str(item.get("name") or item.get("signal") or item.get("id") or "").strip()
                alts = []
                for k in ("synonyms", "aliases", "keywords", "phrases"):
                    alts += list(item.get(k, []) or [])
                alts += list(syn.get(name, []) or [])
            else:
                continue
            if name:
                out.append((name, [a for a in alts if isinstance(a, str) and a.strip()]))
        return out

    r = rubric or {}
    syn = r.get("synonyms") if isinstance(r.get("synonyms"), dict) else {}
    sigs = _entries(r.get("signals") or r.get("keywords"), syn)
    anti = _entries(r.get("anti_signals") or r.get("anti") or r.get("anti_keywords"), syn)
    return sigs, anti


def _phrase(sig: str) -> str:
    return sig.replace("_", " ").replace("-", " ").strip()


def _strengths(answer: str, entries: list[tuple[str, list[str]]]) -> dict[str, float]:
    if not entries or not answer.strip():
        return {n: 0.0 for n, _ in entries}
    phrases: list[str] = []
    for name, alts in entries:
        phrases += [_phrase(name)] + [_phrase(a) for a in alts]
    cov = am.coverage(answer, list(dict.fromkeys(phrases)))
    st = cov["strengths"]
    return {name: max([st.get(_phrase(name), 0.0)] + [st.get(_phrase(a), 0.0) for a in alts]) for name, alts in entries}


def score_correctness(text: str, question: Question | None, flags: list[str], word_count: int
                      ) -> tuple[float | None, list[str], list[str]]:
    sigs, anti = _rubric_parts(question.rubric if question is not None else None)
    if not sigs:
        return None, [], []
    names = [n for n, _ in sigs]
    body = text
    if question is not None and question.text:
        body = am.strip_question_echo(text, question.text)
    if "question_echo" in flags or not body.strip():
        return 0.0, [], names
    if "keyword_stuffing" in flags:
        # a dump of terms earns no credit; the gate is the point (v1 treats it the same way)
        return min(0.2, 0.2), [], names
    st = _strengths(body, sigs)
    hit = [n for n in names if st.get(n, 0.0) >= 0.6]
    missing = [n for n in names if n not in hit]
    need = min(len(names), 3)
    top = sorted(st.values(), reverse=True)[:need]
    score = sum(top) / need if need else 0.0
    if anti:
        ast = _strengths(body, anti)
        n_anti = sum(1 for v in ast.values() if v >= 0.6)
        if n_anti:
            score *= 0.5 ** n_anti
            flags.append("anti_signal")
    if word_count <= 3:
        score = min(score, 0.4)
    return round(max(0.0, min(1.0, score)), 3), hit, missing


# --------------------------------------------------------------------------- #
# intent
# --------------------------------------------------------------------------- #
def _content_tokens(text: str) -> list[str]:
    return am.tokens(text)


def _dominant(sentences: list[str], rx: re.Pattern, total_words: int, claims: int, aside: bool = False) -> bool:
    """The control phrase is what the turn is about, not a greeting/aside wrapped around (or inside) an answer.

    True when (a) nothing but the control phrase is left (<= 2 content tokens), or (b) the phrase is >= 60% of the
    words, or (c) ``aside``: the phrase opens a short turn without claims and the rest is only an excuse/aside."""
    matched = 0
    hit_first = False
    rest: list[str] = []
    for i, sent in enumerate(sentences):
        low = sent.lower().strip()
        m = rx.search(low)
        if m:
            matched += max(1, len(_words(m.group(0))))
            hit_first = hit_first or i == 0
            rest.append(low[:m.start()] + " " + low[m.end():])
        else:
            rest.append(low)
    if not matched:
        return False
    rest_content = len(_content_tokens(" ".join(rest)))
    if total_words <= 30 and rest_content <= 2:
        return True
    if matched / max(total_words, 1) >= 0.6:
        return True
    return aside and hit_first and claims == 0 and total_words <= 24 and rest_content <= 8


def _ambiguity(text: str) -> str:
    low = text.lower().strip()
    for rx in _CLARIFY:
        m = rx.search(low)
        if m:
            topic = ""
            for name, val in m.groupdict().items():
                if val and val.strip():
                    topic = val.strip()
            topic = re.sub(r"^(?:by|about|for|the|that|you mean|whether|if)\s+", "", topic).strip(" ?.,")
            topic = re.sub(r"^(?:by|about|for|the)\s+", "", topic).strip(" ?.,")
            topic = re.sub(r"\s+(?:are you (?:referring|talking|asking)(?: about| to| for)?|do you mean)$", "", topic)
            return " ".join(topic.split()[:8])
    return ""


def _match_clarification_key(topic: str, question: Question | None) -> str:
    if not topic or question is None or not question.clarifications:
        return topic
    tt = set(_content_tokens(topic))
    best, best_n = "", 0
    for key in question.clarifications:
        n = len(tt & set(_content_tokens(key)))
        if n > best_n:
            best, best_n = key, n
    return best or topic


def classify_intent(text: str, fillers: int, claims: list[dict[str, Any]], had_injection: bool, empty_after_clean: bool
                    ) -> tuple[str, str, str]:
    """Return ``(intent, ambiguity_topic, meta_topic)``."""
    t = text.strip()
    if not t or not _words(t):
        return ("thinking_aloud" if fillers else "silence"), "", ""
    low = t.lower()
    w = len(_words(t))
    sents = _sentences(t)
    ncl = len([c for c in claims if c["kind"] in ("tech", "project", "metric", "role", "company", "decision")])
    substantive = ncl > 0 or len(_content_tokens(t)) >= 12

    if w <= 30 or not substantive:
        if _dominant(sents, _SKIP, w, ncl, aside=True):
            return "skip_request", "", ""
        if any(rx.search(low) for rx in _CLARIFY) and (w <= 22 or not substantive):
            if _dominant(sents, _CLARIFY_ANY, w, ncl, aside=True):
                return "clarify_request", _ambiguity(t), ""
        if _dominant(sents, _REPEAT, w, ncl, aside=True):
            return "repeat_request", "", ""
        question_like = "?" in t or re.match(r"^(?:how|what|who|when|where|is|are|do|does|will|which)\b", low)
        if question_like and _dominant(sents, _META, w, ncl, aside=True):
            m = _META.search(low)
            topic = " ".join(low[m.start():].strip(" ?.!").split()[:8]) if m else ""
            return "meta_question", "", topic
        if ncl == 0 and sents and len(_content_tokens(t)) <= 12:
            # a turn made ONLY of pleasantries / chit-chat / personal questions for the interviewer is social, wherever the chit-chat sits
            def _social(sent: str) -> int:
                sl = sent.lower().strip()
                if _OFFTOPIC.search(sl) or _OFFTOPIC_WORDS.search(sl) or _SOCIAL_Q.search(sl):
                    return 2
                if _SMALLTALK.search(sl):
                    return 1
                return 1 if len(_content_tokens(sl)) <= 2 else 0
            marks = [_social(x) for x in sents]
            if all(marks) and max(marks) == 2:
                return "off_topic", "", ""
            if all(marks) and len(sents) >= 2 and w <= 24 and any(_SMALLTALK.search(x.lower().strip()) for x in sents):
                return "smalltalk", "", ""
        if ncl == 0 and w <= 20 and _dominant(sents, _OFFTOPIC, w, ncl, aside=True):
            return "off_topic", "", ""
        if ncl == 0 and w <= 14 and _dominant(sents, _SMALLTALK, w, ncl):
            return "smalltalk", "", ""
        if ncl == 0 and w <= 18 and _THINKING.search(low):
            rest = _THINKING.sub("", low, count=1)
            if len(_content_tokens(rest)) <= 3 and not _IDK.search(low):
                return "thinking_aloud", "", ""
    m = _IDK.search(low)
    if m is None and any(c["kind"] == "negation" for c in claims):
        nm = _NEG_RE.search(low)
        if nm and nm.start() <= 25:
            m = nm
    if m and (m.start() <= 25 or w <= 8) and not (w > 40):
        rest = (low[:m.start()] + " " + low[m.end():])
        rest_content = [x for x in _content_tokens(rest) if x not in ("know", "sure", "idea", "clue", "really")]
        hedged = re.search(r"\b(?:maybe|guess|think|probably|perhaps|might|suppose|believe)\b", rest)
        guess_content = [x for x in rest_content if x not in ("mayb", "guess", "think", "probabl", "perhap", "might", "suppos", "believ")]
        if len(rest_content) >= 10:
            return "answer", "", ""   # a hedged but substantial answer is still an answer
        if len(rest_content) >= 4 or (ncl and len(rest_content) >= 2) or (hedged and len(guess_content) >= 2):
            return "partial_answer", "", ""
        return "refusal", "", ""
    if w <= 4 and _DISCOURSE_ONLY.match(low):
        return "thinking_aloud", "", ""
    if w <= 3 and low.strip(" .!?") not in _YES_NO and not any(x in low.split() for x in _YES_NO) \
            and not _SHORT_ANSWER.match(low):
        return "partial_answer", "", ""
    return "answer", "", ""


# --------------------------------------------------------------------------- #
# flags
# --------------------------------------------------------------------------- #
def _ngrams(words: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def detect_copy_paste(raw: str, text: str, question: Question | None, history_tail: tuple | list) -> bool:
    if _COPY_MARKERS.search(raw or ""):
        return True
    toks = [x.lower() for x in _words(text)]
    if len(toks) < 12:
        return False
    grams = _ngrams(toks, 8)
    for h in history_tail or ():
        ht = h.get("text", "") if isinstance(h, dict) else str(h)
        hw = [x.lower() for x in _words(ht)]
        if len(hw) >= 8 and grams & _ngrams(hw, 8):
            return True
    return False


def detect_stuffing(text: str, claims: list[dict[str, Any]]) -> bool:
    stats = structure_stats(text)
    if am.is_keyword_bag(text, stats["keyword_dump"], stats):
        return True
    toks = _words(text)
    c0 = am.clause_signals(text)
    if not c0["script"] and not is_code_like(text):
        # v1 counts words like "deploy"/"rollback" as verbs, so repetition of terms must be caught separately
        content = am.tokens(text)
        if len(content) >= 8 and len(set(content)) / len(content) < 0.6:
            return True
        if len(toks) >= 8 and c0["core_fw"] == 0 and stats["function_ratio"] < 0.08 and not re.search(r"\d", text):
            return True
    techs = [c for c in claims if c["kind"] == "tech"]
    if len(toks) >= 8 and len(techs) >= 6 and len(techs) / len(toks) >= 0.4:
        c = am.clause_signals(text)
        return c["glue"] < 0.35 and not c["script"] and c["code"] < am.CODE_PUNCT_MIN
    return False


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def _strip_extra_injection(text: str) -> tuple[str, bool]:
    hit = False
    for rx in _EXTRA_INJECTION:
        new = rx.sub(" ", text)
        if new != text:
            hit = True
            text = new
    return re.sub(r"\s{2,}", " ", text).strip(), hit


def _empty(intent: str, text: str, conf: float, tone: str, flags: list[str], wc: int) -> Understanding:
    return Understanding(intent=intent, text=text, confidence=conf, tone=tone, word_count=wc, flags=flags)


def analyse(text: str | None, question: Question | None = None, memory: Memory | None = None,
            stt_confidence: float = 1.0, history_tail: tuple | list = ()) -> Understanding:
    """Understand one candidate turn.  Never raises on odd input; always returns a valid ``Understanding``."""
    conf = max(0.0, min(1.0, float(stt_confidence if stt_confidence is not None else 1.0)))
    rep = stt_repair.repair(text if isinstance(text, str) else "")
    tone = detect_tone(rep.original, rep.fillers)
    flags: list[str] = []

    clean, v1_flags = sanitize_answer(rep.text)
    clean, extra_hit = _strip_extra_injection(clean)
    injected = bool(v1_flags) or extra_hit
    if injected:
        flags.append("injection")
    orig_words = len(_words(rep.text))
    clean_words = len(_words(clean))

    claims = extract_claims(clean) if clean else []
    intent, ambiguity, meta_topic = classify_intent(clean, rep.fillers, claims, injected, not clean)
    if injected and clean_words < 5 and not [c for c in claims if c["kind"] != "negation"]:
        intent = "injection_attempt"

    if injected and intent not in ("silence", "thinking_aloud"):
        real_claims = [c for c in claims if c["kind"] != "negation"]
        if not real_claims and (clean_words < 5 or len(_content_tokens(clean)) < 3):
            intent = "injection_attempt"
    if intent not in INTENTS:  # defensive: never leak an unknown label
        intent = "answer"

    wc = len(_words(clean))
    if intent in ("silence", "thinking_aloud"):
        return _empty(intent, clean, conf, tone, flags, wc)
    if intent == "injection_attempt":
        return _empty(intent, clean, conf, tone, flags, wc)
    if intent in ("clarify_request", "meta_question"):
        extra: list[dict[str, Any]] = []
        if intent == "clarify_request":
            extra = [{"kind": "ambiguity", "value": _match_clarification_key(ambiguity, question), "span": clean}]
        else:
            extra = [{"kind": "meta_topic", "value": meta_topic, "span": clean}]
        u = _empty(intent, clean, conf, tone, flags, wc)
        u.claims = extra
        return u
    if intent == "refusal":
        u = _empty(intent, clean, conf, tone, flags, wc)
        u.claims = [c for c in claims if c["kind"] == "negation"]
        if memory is not None and find_contradictions(memory, u.claims):
            u.flags.append("contradiction")
        return u
    if intent in ("repeat_request", "skip_request", "smalltalk", "off_topic"):
        return _empty(intent, clean, conf, tone, flags, wc)

    # ---- answer / partial_answer ------------------------------------------------
    if question is not None and question.text and is_question_echo(clean, question.text):
        flags.append("question_echo")
    if detect_stuffing(clean, claims):
        flags.append("keyword_stuffing")
    if detect_copy_paste(rep.original, clean, question, history_tail):
        flags.append("copy_paste")
    if memory is not None and find_contradictions(memory, claims):
        flags.append("contradiction")
    if wc <= 3:
        flags.append("too_short")

    star = detect_star(clean)
    correctness, hit, missing = score_correctness(clean, question, flags, wc)
    tainted = bool(set(flags) & {"keyword_stuffing", "question_echo", "copy_paste"})
    summary = "" if tainted else build_summary(clean)
    spec = 0.0 if tainted else score_specificity(clean, claims)
    depth = 0.0 if tainted else score_depth(clean)
    if "keyword_stuffing" in flags:
        spec = min(spec, 0.15)
    return Understanding(
        intent=intent, text=clean, summary=summary, claims=claims, star=star, signals_hit=hit,
        signals_missing=missing, specificity=spec, depth=depth, correctness=correctness, confidence=conf,
        tone=tone, word_count=wc, flags=list(dict.fromkeys(flags)))
