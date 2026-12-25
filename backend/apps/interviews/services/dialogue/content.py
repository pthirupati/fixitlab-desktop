"""Questions and spoken phrases for the desktop interviewer in English, Hindi and Telugu.

Technical entries are (id, level 1-3, {lang: (question, follow-up)}, keywords). Hindi and Telugu
keep technical terms in English, the way technical interviews are spoken in India; keywords are
English and are matched against transliterated speech too (see speech/terms.py). English rounds
also draw on the larger v2 question bank.
"""

from . import content_tech, talk

# topic -> entries
TECH = {
    "linux": [
        ("lx-disk", 1, {
            "en": ("A server's disk is full and an application has stopped. How do you find out what is using the space?",
                   "Suppose df says the disk is full but du shows much less. What could explain that?"),
            "hi": ("अगर Linux server की disk भर जाए और application बंद हो जाए, तो आप कैसे पता करेंगे कि जगह कहाँ जा रही है?",
                   "अगर df में disk full दिखे लेकिन du में बहुत कम जगह दिखे, तो वजह क्या हो सकती है?"),
            "te": ("Linux server లో disk నిండిపోయి application ఆగిపోతే, స్థలం ఎక్కడ వాడబడుతోందో మీరు ఎలా కనుక్కుంటారు?",
                   "df లో disk full అని చూపిస్తూ du లో తక్కువ చూపిస్తే, కారణం ఏమై ఉండవచ్చు?"),
        }, "df du inode lsof deleted log"),
        ("lx-perm", 1, {
            "en": ("A user says they cannot read a file that exists on the server. How do you work out why?",
                   "The permissions on the file look correct. What else could be blocking them?"),
            "hi": ("एक user कहता है कि server पर file मौजूद है, पर वह उसे पढ़ नहीं पा रहा। आप वजह कैसे ढूँढेंगे?",
                   "अगर file की permissions सही दिख रही हैं, तो और क्या रोक सकता है?"),
            "te": ("server లో file ఉంది కానీ దాన్ని చదవలేకపోతున్నానని ఒక user అంటున్నారు. కారణం ఎలా కనుక్కుంటారు?",
                   "file permissions సరిగ్గానే ఉంటే, ఇంకా ఏది అడ్డుపడవచ్చు?"),
        }, "permission ls chmod chown group acl directory selinux"),
        ("lx-service", 2, {
            "en": ("A service fails to start after a reboot. Walk me through how you investigate it.",
                   "It starts fine by hand but fails at boot. What would you suspect?"),
            "hi": ("Reboot के बाद एक service start नहीं हो रही। आप इसकी जाँच कैसे करेंगे, step by step बताइए।",
                   "अगर हाथ से start हो जाती है पर boot पर fail होती है, तो आपको किस पर शक होगा?"),
            "te": ("reboot తర్వాత ఒక service start అవ్వడం లేదు. మీరు దీన్ని ఎలా పరిశీలిస్తారో వరుసగా చెప్పండి.",
                   "చేతితో start చేస్తే పని చేస్తుంది కానీ boot లో fail అవుతోంది. మీ అనుమానం దేని మీద?"),
        }, "systemctl status journalctl logs dependency enable unit"),
        ("lx-memory", 3, {
            "en": ("A Linux server has become very slow and is swapping heavily. How do you find the cause?",
                   "The kernel killed a process overnight. How do you find out which one and why?"),
            "hi": ("एक Linux server बहुत slow हो गया है और लगातार swap कर रहा है। आप वजह कैसे पता करेंगे?",
                   "रात में kernel ने किसी process को kill कर दिया। कौन सा process और क्यों, यह कैसे पता करेंगे?"),
            "te": ("ఒక Linux server చాలా నెమ్మదిగా అయ్యి, ఎక్కువగా swap చేస్తోంది. కారణం ఎలా కనుక్కుంటారు?",
                   "రాత్రి kernel ఒక process ని kill చేసింది. ఏ process, ఎందుకు అని ఎలా తెలుసుకుంటారు?"),
        }, "free vmstat top memory cache oom dmesg"),
    ],
    "docker": [
        ("dk-vm", 1, {
            "en": ("How would you explain the difference between a container and a virtual machine?",
                   "So when would you still choose a virtual machine over a container?"),
            "hi": ("Container और virtual machine में क्या फ़र्क है? अपने शब्दों में समझाइए।",
                   "तो आप container की जगह virtual machine कब चुनेंगे?"),
            "te": ("Container కి virtual machine కి తేడా ఏమిటి? మీ మాటల్లో వివరించండి.",
                   "అయితే container బదులు virtual machine ని ఎప్పుడు ఎంచుకుంటారు?"),
        }, "kernel isolation image lightweight hypervisor namespace"),
        ("dk-exit", 1, {
            "en": ("A container exits immediately after you start it. What do you check?",
                   "The logs are empty. What would you try next?"),
            "hi": ("आपने container start किया और वह तुरंत बंद हो गया। आप क्या check करेंगे?",
                   "अगर logs खाली हैं, तो आगे क्या करेंगे?"),
            "te": ("container start చేయగానే వెంటనే ఆగిపోతోంది. మీరు ఏమి check చేస్తారు?",
                   "logs ఖాళీగా ఉంటే, తర్వాత ఏమి ప్రయత్నిస్తారు?"),
        }, "logs exit code inspect entrypoint command"),
        ("dk-image", 2, {
            "en": ("Your image is well over a gigabyte. How do you make it smaller?",
                   "How does the order of instructions in a Dockerfile affect build time?"),
            "hi": ("आपकी Docker image एक GB से भी बड़ी है। आप उसे छोटा कैसे करेंगे?",
                   "Dockerfile में instructions का क्रम build time पर कैसे असर डालता है?"),
            "te": ("మీ Docker image ఒక GB కంటే పెద్దగా ఉంది. దాన్ని ఎలా చిన్నది చేస్తారు?",
                   "Dockerfile లో instructions వరుస build time పై ఎలా ప్రభావం చూపుతుంది?"),
        }, "multi stage alpine layer cache base dockerignore"),
        ("dk-net", 3, {
            "en": ("Two containers need to talk to each other and the connection fails. How do you debug it?",
                   "How would you keep a database container reachable only by the application?"),
            "hi": ("दो containers को आपस में बात करनी है पर connection fail हो रहा है। आप debug कैसे करेंगे?",
                   "Database container तक सिर्फ़ application पहुँच सके, यह आप कैसे करेंगे?"),
            "te": ("రెండు containers ఒకదానితో ఒకటి మాట్లాడాలి కానీ connection fail అవుతోంది. ఎలా debug చేస్తారు?",
                   "database container ని application మాత్రమే చేరగలిగేలా ఎలా చేస్తారు?"),
        }, "network bridge dns port inspect"),
    ],
    "kubernetes": [
        ("k8-crash", 1, {
            "en": ("A pod keeps restarting with CrashLoopBackOff. What do you check, and in what order?",
                   "The logs look normal just before each restart. What else would you look at?"),
            "hi": ("एक pod बार बार restart हो रहा है, CrashLoopBackOff दिखा रहा है। आप किस क्रम में क्या check करेंगे?",
                   "अगर restart से पहले logs ठीक दिख रहे हैं, तो और क्या देखेंगे?"),
            "te": ("ఒక pod మళ్ళీ మళ్ళీ restart అవుతూ CrashLoopBackOff చూపిస్తోంది. మీరు ఏ వరుసలో ఏమి check చేస్తారు?",
                   "restart ముందు logs మామూలుగానే ఉంటే, ఇంకా ఏమి చూస్తారు?"),
        }, "describe logs events probe oom config previous"),
        ("k8-service", 1, {
            "en": ("Why do we need a Service in Kubernetes when pods already have IP addresses?",
                   "A Service exists but returns no response. How do you check it?"),
            "hi": ("जब pods के पास पहले से IP address होता है, तो Kubernetes में Service की ज़रूरत क्यों पड़ती है?",
                   "Service बनी हुई है पर response नहीं आ रहा। आप कैसे check करेंगे?"),
            "te": ("pods కి ఇప్పటికే IP address ఉన్నప్పుడు, Kubernetes లో Service ఎందుకు కావాలి?",
                   "Service ఉంది కానీ response రావడం లేదు. ఎలా check చేస్తారు?"),
        }, "stable ip selector label endpoints load balance"),
        ("k8-rollout", 2, {
            "en": ("How do you release a new version of an application without downtime?",
                   "The new version is unhealthy after the rollout. What do you do?"),
            "hi": ("बिना downtime के application का नया version कैसे release करेंगे?",
                   "Rollout के बाद नया version ठीक से काम नहीं कर रहा। आप क्या करेंगे?"),
            "te": ("downtime లేకుండా application కొత్త version ని ఎలా release చేస్తారు?",
                   "rollout తర్వాత కొత్త version సరిగ్గా పని చేయడం లేదు. మీరు ఏమి చేస్తారు?"),
        }, "rolling update readiness rollback deployment canary"),
        ("k8-pending", 3, {
            "en": ("A pod stays in Pending for a long time. What could be the reasons?",
                   "How do requests and limits affect where a pod is scheduled?"),
            "hi": ("एक pod काफ़ी देर से Pending में है। इसके क्या कारण हो सकते हैं?",
                   "Requests और limits का pod की scheduling पर क्या असर होता है?"),
            "te": ("ఒక pod చాలా సేపటి నుండి Pending లో ఉంది. కారణాలు ఏమై ఉండవచ్చు?",
                   "requests మరియు limits, pod scheduling పై ఎలా ప్రభావం చూపుతాయి?"),
        }, "scheduler resources node taint affinity volume request"),
    ],
    "devops": [
        ("ci-pipe", 1, {
            "en": ("Describe a build and deployment pipeline you have worked with, from commit to production.",
                   "Where did it usually fail, and what did you do about it?"),
            "hi": ("आपने जिस CI/CD pipeline पर काम किया है, commit से production तक उसके बारे में बताइए।",
                   "वह अक्सर कहाँ fail होती थी, और आपने उसके लिए क्या किया?"),
            "te": ("మీరు పని చేసిన CI/CD pipeline గురించి, commit నుండి production వరకు చెప్పండి.",
                   "అది ఎక్కువగా ఎక్కడ fail అయ్యేది, దాని కోసం మీరు ఏమి చేశారు?"),
        }, "build test deploy stage artifact jenkins rollback"),
        ("ci-secret", 2, {
            "en": ("How do you handle passwords and tokens that a pipeline needs?",
                   "A secret was printed in a build log. What do you do first?"),
            "hi": ("Pipeline को जो passwords और tokens चाहिए, उन्हें आप कैसे संभालते हैं?",
                   "एक secret build log में print हो गया। आप सबसे पहले क्या करेंगे?"),
            "te": ("pipeline కి కావలసిన passwords, tokens ని మీరు ఎలా నిర్వహిస్తారు?",
                   "ఒక secret build log లో print అయిపోయింది. మీరు ముందుగా ఏమి చేస్తారు?"),
        }, "secret vault environment rotate mask"),
        ("ci-bad", 2, {
            "en": ("A release broke production. Talk me through the next fifteen minutes.",
                   "After things are stable, how do you stop it happening again?"),
            "hi": ("एक release के बाद production टूट गया। अगले पंद्रह मिनट में आप क्या करेंगे?",
                   "सब ठीक होने के बाद, ऐसा दोबारा न हो, इसके लिए क्या करेंगे?"),
            "te": ("ఒక release తర్వాత production ఆగిపోయింది. తర్వాతి పదిహేను నిమిషాల్లో మీరు ఏమి చేస్తారు?",
                   "అంతా సర్దుకున్నాక, మళ్ళీ ఇలా జరగకుండా ఏమి చేస్తారు?"),
        }, "rollback communicate logs monitoring postmortem test"),
        ("ci-slow", 3, {
            "en": ("A build that took five minutes now takes forty. How do you approach it?",
                   "Which changes would give you the biggest improvement first?"),
            "hi": ("जो build पाँच मिनट में होता था, अब चालीस मिनट लेता है। आप इसे कैसे सुलझाएँगे?",
                   "कौन सा बदलाव सबसे ज़्यादा फ़ायदा देगा?"),
            "te": ("ఐదు నిమిషాల్లో అయ్యే build ఇప్పుడు నలభై నిమిషాలు పడుతోంది. దీన్ని ఎలా పరిష్కరిస్తారు?",
                   "ఏ మార్పు వల్ల ఎక్కువ లాభం వస్తుంది?"),
        }, "cache parallel measure stage dependency runner"),
    ],
    "cloud": [
        ("cl-public", 1, {
            "en": ("What is the difference between a public and a private subnet?",
                   "How does a server in a private subnet download updates?"),
            "hi": ("Public subnet और private subnet में क्या फ़र्क है?",
                   "Private subnet का server updates कैसे download करता है?"),
            "te": ("public subnet కి private subnet కి తేడా ఏమిటి?",
                   "private subnet లోని server updates ఎలా download చేస్తుంది?"),
        }, "internet gateway route nat"),
        ("cl-connect", 1, {
            "en": ("You cannot SSH into a cloud server you just created. What do you check?",
                   "The security rules look right. What next?"),
            "hi": ("आपने नया cloud server बनाया पर SSH नहीं हो रहा। आप क्या check करेंगे?",
                   "अगर security rules सही हैं, तो आगे क्या देखेंगे?"),
            "te": ("కొత్తగా create చేసిన cloud server కి SSH అవ్వడం లేదు. మీరు ఏమి check చేస్తారు?",
                   "security rules సరిగ్గా ఉంటే, తర్వాత ఏమి చూస్తారు?"),
        }, "security group port key public ip route firewall"),
        ("cl-scale", 2, {
            "en": ("Traffic to your application triples for a few hours every day. How do you handle that?",
                   "What has to be true about the application before adding servers helps?"),
            "hi": ("हर दिन कुछ घंटों के लिए traffic तीन गुना हो जाता है। आप इसे कैसे संभालेंगे?",
                   "और servers जोड़ने से फ़ायदा हो, इसके लिए application में क्या होना चाहिए?"),
            "te": ("ప్రతి రోజు కొన్ని గంటలు traffic మూడు రెట్లు పెరుగుతోంది. దీన్ని ఎలా నిర్వహిస్తారు?",
                   "servers పెంచడం ఉపయోగపడాలంటే application లో ఏమి ఉండాలి?"),
        }, "auto scaling load balancer stateless metric cache"),
        ("cl-cost", 3, {
            "en": ("The monthly cloud bill has doubled. How do you find out why and bring it down?",
                   "How would you stop it creeping up again?"),
            "hi": ("महीने का cloud bill दोगुना हो गया है। आप वजह कैसे ढूँढेंगे और उसे कम कैसे करेंगे?",
                   "वह दोबारा न बढ़े, इसके लिए क्या करेंगे?"),
            "te": ("నెలవారీ cloud bill రెట్టింపు అయ్యింది. కారణం ఎలా కనుక్కుని తగ్గిస్తారు?",
                   "అది మళ్ళీ పెరగకుండా ఏమి చేస్తారు?"),
        }, "cost explorer tag idle reserved rightsize budget alert"),
    ],
    "terraform": [
        ("tf-state", 1, {
            "en": ("What is the Terraform state file, and why does it matter?",
                   "How do you keep it safe when a whole team works on the same infrastructure?"),
            "hi": ("Terraform state file क्या होती है और वह क्यों ज़रूरी है?",
                   "जब पूरी team एक ही infrastructure पर काम करे, तो आप state को सुरक्षित कैसे रखेंगे?"),
            "te": ("Terraform state file అంటే ఏమిటి, అది ఎందుకు ముఖ్యం?",
                   "team అంతా ఒకే infrastructure పై పని చేసేటప్పుడు state ని ఎలా భద్రంగా ఉంచుతారు?"),
        }, "state remote backend lock s3 encrypt"),
        ("tf-drift", 2, {
            "en": ("Someone changed a resource by hand in the console. What happens at the next plan?",
                   "How would you bring an existing resource under Terraform management?"),
            "hi": ("किसी ने console से हाथ से resource बदल दिया। अगली बार terraform plan चलाने पर क्या होगा?",
                   "पहले से बने resource को आप Terraform में कैसे लाएँगे?"),
            "te": ("ఎవరో console లో చేతితో resource మార్చారు. తర్వాత terraform plan నడిపితే ఏమవుతుంది?",
                   "ఇప్పటికే ఉన్న resource ని Terraform లోకి ఎలా తీసుకొస్తారు?"),
        }, "drift plan refresh import revert"),
        ("tf-module", 2, {
            "en": ("How do you avoid copying the same Terraform code for every environment?",
                   "How do you release a change to a shared module safely?"),
            "hi": ("हर environment के लिए वही Terraform code copy करने से आप कैसे बचते हैं?",
                   "Shared module में बदलाव को आप सुरक्षित तरीके से कैसे release करेंगे?"),
            "te": ("ప్రతి environment కోసం అదే Terraform code copy చేయకుండా ఎలా చూస్తారు?",
                   "shared module లో మార్పును భద్రంగా ఎలా release చేస్తారు?"),
        }, "module variable workspace version"),
        ("tf-destroy", 3, {
            "en": ("A plan shows that the production database will be destroyed and recreated. What do you do?",
                   "How would you protect important resources from that in future?"),
            "hi": ("Plan में दिख रहा है कि production database destroy होकर दोबारा बनेगा। आप क्या करेंगे?",
                   "आगे से ज़रूरी resources को इससे कैसे बचाएँगे?"),
            "te": ("production database destroy అయ్యి మళ్ళీ create అవుతుందని plan చూపిస్తోంది. మీరు ఏమి చేస్తారు?",
                   "భవిష్యత్తులో ముఖ్యమైన resources ని దీని నుండి ఎలా కాపాడతారు?"),
        }, "prevent destroy lifecycle backup review state move"),
    ],
    "ansible": [
        ("an-what", 1, {
            "en": ("What does it mean for an Ansible task to be idempotent, and why should you care?",
                   "How do you handle a shell command that is not idempotent on its own?"),
            "hi": ("Ansible task के idempotent होने का क्या मतलब है, और यह क्यों ज़रूरी है?",
                   "जो shell command खुद idempotent नहीं है, उसे आप कैसे संभालेंगे?"),
            "te": ("Ansible task idempotent అంటే అర్థం ఏమిటి, అది ఎందుకు ముఖ్యం?",
                   "తానంతట తాను idempotent కాని shell command ని ఎలా నిర్వహిస్తారు?"),
        }, "same result changed module creates when"),
        ("an-fail", 2, {
            "en": ("A playbook fails on three servers out of fifty. How do you investigate?",
                   "How do you rerun it only where it failed?"),
            "hi": ("पचास में से तीन servers पर playbook fail हो गया। आप जाँच कैसे करेंगे?",
                   "आप उसे सिर्फ़ failed servers पर दोबारा कैसे चलाएँगे?"),
            "te": ("యాభై servers లో మూడింటిపై playbook fail అయ్యింది. ఎలా పరిశీలిస్తారు?",
                   "fail అయిన వాటిపైనే మళ్ళీ ఎలా నడుపుతారు?"),
        }, "verbose limit retry inventory facts check"),
        ("an-roles", 2, {
            "en": ("How do you organise playbooks once they grow large?",
                   "How do you manage values that differ between environments, including secrets?"),
            "hi": ("जब playbooks बहुत बड़े हो जाएँ, तो आप उन्हें कैसे organize करते हैं?",
                   "अलग अलग environments की values और secrets आप कैसे manage करेंगे?"),
            "te": ("playbooks పెద్దవి అయినప్పుడు వాటిని ఎలా organize చేస్తారు?",
                   "environment ని బట్టి మారే values, secrets ని ఎలా manage చేస్తారు?"),
        }, "roles group vars vault template"),
    ],
    "networking": [
        ("nw-url", 1, {
            "en": ("What happens, step by step, when you type a web address and press enter?",
                   "The page does not load. How do you find which step is failing?"),
            "hi": ("Browser में website का address लिखकर enter दबाने पर step by step क्या होता है?",
                   "अगर page load नहीं हो रहा, तो कैसे पता करेंगे कि कौन सा step fail हो रहा है?"),
            "te": ("browser లో website address రాసి enter నొక్కితే వరుసగా ఏమి జరుగుతుంది?",
                   "page load అవ్వకపోతే, ఏ దశలో సమస్య ఉందో ఎలా కనుక్కుంటారు?"),
        }, "dns tcp handshake tls http curl ping"),
        ("nw-tcp", 1, {
            "en": ("What is the difference between TCP and UDP, and when would you use each?",
                   "What does it mean if a connection is refused compared with timing out?"),
            "hi": ("TCP और UDP में क्या फ़र्क है, और आप किसे कब इस्तेमाल करेंगे?",
                   "Connection refused और connection timeout में क्या फ़र्क है?"),
            "te": ("TCP కి UDP కి తేడా ఏమిటి, దేన్ని ఎప్పుడు వాడతారు?",
                   "connection refused కి connection timeout కి తేడా ఏమిటి?"),
        }, "reliable handshake order connectionless firewall port listening"),
        ("nw-dns", 2, {
            "en": ("Users in one office cannot reach a site that works everywhere else. How do you debug it?",
                   "DNS returns an old address. Why might that happen?"),
            "hi": ("एक office के users site नहीं खोल पा रहे, बाकी सब जगह चल रही है। आप कैसे debug करेंगे?",
                   "DNS पुराना address दे रहा है। ऐसा क्यों हो सकता है?"),
            "te": ("ఒక office users site తెరవలేకపోతున్నారు, మిగతా చోట్ల పని చేస్తోంది. ఎలా debug చేస్తారు?",
                   "DNS పాత address ఇస్తోంది. అలా ఎందుకు జరగవచ్చు?"),
        }, "dns dig traceroute route firewall cache ttl"),
        ("nw-slow", 3, {
            "en": ("An application is slow only for large responses. What network causes would you consider?",
                   "How would a packet capture help you here?"),
            "hi": ("Application सिर्फ़ बड़े responses पर slow है। Network में क्या क्या कारण हो सकते हैं?",
                   "यहाँ packet capture आपकी कैसे मदद करेगा?"),
            "te": ("పెద్ద responses కి మాత్రమే application నెమ్మదిగా ఉంది. network పరంగా కారణాలు ఏమై ఉండవచ్చు?",
                   "ఇక్కడ packet capture ఎలా సహాయపడుతుంది?"),
        }, "mtu bandwidth latency retransmission window tcpdump wireshark"),
    ],
    "security": [
        ("se-harden", 1, {
            "en": ("You are given a new internet-facing server. What do you do to secure it?",
                   "Which of those would you do first, and why?"),
            "hi": ("आपको internet से जुड़ा एक नया server मिला है। उसे secure करने के लिए क्या करेंगे?",
                   "इनमें से सबसे पहले क्या करेंगे, और क्यों?"),
            "te": ("internet కి అనుసంధానమైన కొత్త server మీకు ఇచ్చారు. దాన్ని secure చేయడానికి ఏమి చేస్తారు?",
                   "వాటిలో ముందుగా ఏది చేస్తారు, ఎందుకు?"),
        }, "update firewall ssh key password port least privilege"),
        ("se-breach", 2, {
            "en": ("You notice an unknown process sending data out of a server. What do you do?",
                   "How do you keep evidence while limiting the damage?"),
            "hi": ("आपने देखा कि एक अनजान process server से बाहर data भेज रहा है। आप क्या करेंगे?",
                   "नुकसान रोकते हुए आप evidence कैसे बचाएँगे?"),
            "te": ("ఒక తెలియని process, server నుండి బయటికి data పంపుతోందని గమనించారు. మీరు ఏమి చేస్తారు?",
                   "నష్టాన్ని ఆపుతూ evidence ని ఎలా భద్రపరుస్తారు?"),
        }, "isolate logs forensics escalate rotate network"),
        ("se-least", 2, {
            "en": ("What does least privilege mean, and how have you applied it?",
                   "How do you handle someone who needs admin access only occasionally?"),
            "hi": ("Least privilege का क्या मतलब है, और आपने इसे कैसे लागू किया है?",
                   "जिसे कभी कभी ही admin access चाहिए, उसके लिए क्या करेंगे?"),
            "te": ("least privilege అంటే ఏమిటి, మీరు దాన్ని ఎలా అమలు చేశారు?",
                   "అప్పుడప్పుడు మాత్రమే admin access కావలసిన వారికి ఏమి చేస్తారు?"),
        }, "role rbac sudo temporary audit access"),
    ],
    "python": [
        ("py-list", 1, {
            "en": ("What is the difference between a list and a dictionary in Python, and when do you use each?",
                   "Why is looking something up in a dictionary usually faster?"),
            "hi": ("Python में list और dictionary में क्या फ़र्क है, और आप किसे कब इस्तेमाल करते हैं?",
                   "Dictionary में कोई चीज़ ढूँढना आम तौर पर तेज़ क्यों होता है?"),
            "te": ("Python లో list కి dictionary కి తేడా ఏమిటి, దేన్ని ఎప్పుడు వాడతారు?",
                   "dictionary లో వెతకడం సాధారణంగా ఎందుకు వేగంగా ఉంటుంది?"),
        }, "key value order index hash"),
        ("py-error", 1, {
            "en": ("How do you handle errors in a script that runs unattended every night?",
                   "What should the script do when one item out of a thousand fails?"),
            "hi": ("जो script हर रात अपने आप चलती है, उसमें errors को आप कैसे handle करेंगे?",
                   "हज़ार में से एक item fail हो जाए, तो script को क्या करना चाहिए?"),
            "te": ("ప్రతి రాత్రి దానంతట అదే నడిచే script లో errors ని ఎలా handle చేస్తారు?",
                   "వెయ్యిలో ఒక item fail అయితే script ఏమి చేయాలి?"),
        }, "try except log exit code retry alert"),
        ("py-large", 2, {
            "en": ("You need to process a log file larger than the machine's memory. How do you do it?",
                   "How would you make it faster?"),
            "hi": ("आपको memory से बड़ी log file process करनी है। कैसे करेंगे?",
                   "इसे तेज़ कैसे बनाएँगे?"),
            "te": ("memory కంటే పెద్ద log file ని process చేయాలి. ఎలా చేస్తారు?",
                   "దాన్ని ఇంకా వేగంగా ఎలా చేస్తారు?"),
        }, "stream line by line generator chunk multiprocessing"),
    ],
    "database": [
        ("db-index", 1, {
            "en": ("What is an index in a database, and when does it help?",
                   "Can an index ever make things worse?"),
            "hi": ("Database में index क्या होता है, और वह कब मदद करता है?",
                   "क्या index कभी नुकसान भी कर सकता है?"),
            "te": ("database లో index అంటే ఏమిటి, అది ఎప్పుడు ఉపయోగపడుతుంది?",
                   "index వల్ల ఎప్పుడైనా నష్టం జరగవచ్చా?"),
        }, "lookup scan faster write slow storage"),
        ("db-slow", 2, {
            "en": ("A query that used to be fast is now very slow. How do you investigate?",
                   "The query plan shows a full table scan. What might have changed?"),
            "hi": ("जो query पहले तेज़ चलती थी, अब बहुत slow है। आप जाँच कैसे करेंगे?",
                   "Query plan में full table scan दिख रहा है। क्या बदला होगा?"),
            "te": ("ముందు వేగంగా నడిచే query ఇప్పుడు చాలా నెమ్మదిగా ఉంది. ఎలా పరిశీలిస్తారు?",
                   "query plan లో full table scan కనిపిస్తోంది. ఏమి మారి ఉండవచ్చు?"),
        }, "explain plan index statistics lock data growth"),
        ("db-backup", 2, {
            "en": ("How do you make sure a database can actually be restored after a failure?",
                   "Someone deleted a table an hour ago. How do you recover it?"),
            "hi": ("आप कैसे पक्का करेंगे कि failure के बाद database सच में restore हो जाएगा?",
                   "किसी ने एक घंटे पहले table delete कर दी। आप उसे कैसे recover करेंगे?"),
            "te": ("failure తర్వాత database నిజంగా restore అవుతుందని ఎలా నిర్ధారించుకుంటారు?",
                   "ఎవరో గంట క్రితం ఒక table delete చేశారు. దాన్ని ఎలా recover చేస్తారు?"),
        }, "backup restore test point in time replica log"),
    ],
    "git": [
        ("gt-conflict", 1, {
            "en": ("What is a merge conflict, and how do you resolve one?",
                   "How is rebasing different from merging?"),
            "hi": ("Merge conflict क्या होता है, और आप उसे कैसे resolve करते हैं?",
                   "Rebase और merge में क्या फ़र्क है?"),
            "te": ("merge conflict అంటే ఏమిటి, దాన్ని ఎలా resolve చేస్తారు?",
                   "rebase కి merge కి తేడా ఏమిటి?"),
        }, "same lines edit commit history rebase"),
        ("gt-undo", 2, {
            "en": ("You pushed a bad commit to the main branch. How do you undo it?",
                   "Why is rewriting shared history risky?"),
            "hi": ("आपने main branch पर गलत commit push कर दिया। उसे कैसे undo करेंगे?",
                   "Shared history को rewrite करना खतरनाक क्यों है?"),
            "te": ("main branch లోకి తప్పు commit push చేశారు. దాన్ని ఎలా undo చేస్తారు?",
                   "shared history ని rewrite చేయడం ఎందుకు ప్రమాదకరం?"),
        }, "revert reset force push team history"),
    ],
    "monitoring": [
        ("mo-what", 1, {
            "en": ("What would you monitor first for a new web application, and why?",
                   "Which of those deserve an alert that wakes someone up?"),
            "hi": ("नई web application में आप सबसे पहले क्या monitor करेंगे, और क्यों?",
                   "इनमें से किस पर ऐसा alert होना चाहिए जो रात में भी जगा दे?"),
            "te": ("కొత్త web application లో ముందుగా ఏమి monitor చేస్తారు, ఎందుకు?",
                   "వాటిలో ఎవరినైనా నిద్ర లేపేంత alert దేనికి ఉండాలి?"),
        }, "latency error rate traffic saturation cpu memory"),
        ("mo-noise", 2, {
            "en": ("Your team receives hundreds of alerts a day and ignores most of them. How do you fix that?",
                   "How do you decide the threshold for an alert?"),
            "hi": ("आपकी team को रोज़ सैकड़ों alerts आते हैं और ज़्यादातर ignore हो जाते हैं। आप इसे कैसे ठीक करेंगे?",
                   "Alert का threshold आप कैसे तय करते हैं?"),
            "te": ("మీ team కి రోజూ వందల alerts వస్తున్నాయి, చాలావరకు పట్టించుకోవడం లేదు. దీన్ని ఎలా సరిచేస్తారు?",
                   "alert threshold ని ఎలా నిర్ణయిస్తారు?"),
        }, "actionable threshold symptom slo group silence"),
    ],
}

# Any technology without its own entries. {tech} is the name the candidate chose.
GENERIC = [
    ("gen-use", 1, {
        "en": ("How have you used {tech}, and what did you build or run with it?",
               "What part of it did you find hardest, and why?"),
        "hi": ("आपने {tech} का इस्तेमाल कैसे किया है, और उससे क्या बनाया या चलाया है?",
               "उसमें सबसे मुश्किल हिस्सा कौन सा लगा, और क्यों?"),
        "te": ("మీరు {tech} ని ఎలా వాడారు, దానితో ఏమి తయారు చేశారు లేదా నడిపారు?",
               "అందులో మీకు అన్నింటికంటే కష్టమైన భాగం ఏది, ఎందుకు?"),
    }, "project built production team problem"),
    ("gen-debug", 2, {
        "en": ("Tell me about a real problem you had with {tech}. How did you track down the cause?",
               "What would you do differently if it happened again?"),
        "hi": ("{tech} में आई किसी असली problem के बारे में बताइए। आपने उसकी वजह कैसे ढूँढी?",
               "अगर वह दोबारा हो, तो आप क्या अलग करेंगे?"),
        "te": ("{tech} లో మీరు ఎదుర్కొన్న ఒక నిజమైన సమస్య గురించి చెప్పండి. కారణం ఎలా కనుక్కున్నారు?",
               "అది మళ్ళీ జరిగితే మీరు ఏమి వేరుగా చేస్తారు?"),
    }, "logs error check reproduce root cause fix"),
    ("gen-secure", 2, {
        "en": ("What are the main things you would check to keep a {tech} setup secure?",
               "Which of those is most often forgotten?"),
        "hi": ("{tech} setup को secure रखने के लिए आप मुख्य रूप से क्या check करेंगे?",
               "इनमें से लोग सबसे ज़्यादा क्या भूल जाते हैं?"),
        "te": ("{tech} setup ని secure గా ఉంచడానికి ముఖ్యంగా ఏమి check చేస్తారు?",
               "వాటిలో ఎక్కువగా మర్చిపోయేది ఏది?"),
    }, "access update password permission audit encrypt"),
    ("gen-scale", 3, {
        "en": ("How would you design a {tech} setup so that one failure does not take everything down?",
               "How would you test that it really works?"),
        "hi": ("{tech} setup को आप कैसे design करेंगे कि एक failure से सब कुछ बंद न हो?",
               "आप कैसे test करेंगे कि यह सच में काम करता है?"),
        "te": ("ఒక failure వల్ల అంతా ఆగిపోకుండా {tech} setup ని ఎలా design చేస్తారు?",
               "అది నిజంగా పని చేస్తుందని ఎలా test చేస్తారు?"),
    }, "redundancy backup failover monitoring test replica"),
]

BEHAVIOURAL = [
    ("bh-why", 1, {
        "en": ("What made you choose this line of work, and what do you enjoy about it?",
               "What would you like to be doing two years from now?"),
        "hi": ("आपने यह field क्यों चुनी, और इसमें आपको क्या अच्छा लगता है?",
               "दो साल बाद आप खुद को क्या करते हुए देखना चाहते हैं?"),
        "te": ("మీరు ఈ రంగాన్ని ఎందుకు ఎంచుకున్నారు, ఇందులో మీకు ఏది నచ్చుతుంది?",
               "రెండేళ్ళ తర్వాత మీరు ఏమి చేస్తూ ఉండాలనుకుంటున్నారు?"),
    }, "learn enjoy solve grow"),
    ("bh-conflict", 1, {
        "en": ("Tell me about a time you disagreed with someone on your team. What did you do?",
               "How did it turn out, and what did you take from it?"),
        "hi": ("कोई ऐसा समय बताइए जब team में किसी से आपकी राय नहीं मिली। तब आपने क्या किया?",
               "उसका नतीजा क्या रहा, और आपने उससे क्या सीखा?"),
        "te": ("team లో ఎవరితోనైనా మీ అభిప్రాయం కలవని సందర్భం చెప్పండి. అప్పుడు మీరు ఏమి చేశారు?",
               "చివరికి ఏమైంది, దాని నుండి ఏమి నేర్చుకున్నారు?"),
    }, "listen discuss data agree result"),
    ("bh-mistake", 1, {
        "en": ("Tell me about a mistake you made at work. How did you handle it?",
               "What changed afterwards because of it?"),
        "hi": ("काम में आपसे हुई किसी गलती के बारे में बताइए। आपने उसे कैसे संभाला?",
               "उसके बाद आपने क्या बदला?"),
        "te": ("పనిలో మీరు చేసిన ఒక పొరపాటు గురించి చెప్పండి. దాన్ని ఎలా సరిదిద్దారు?",
               "ఆ తర్వాత దాని వల్ల ఏమి మారింది?"),
    }, "own fix tell learn prevent"),
    ("bh-pressure", 2, {
        "en": ("Describe a time you had to deliver something under real time pressure.",
               "What did you decide to leave out, and how did you communicate that?"),
        "hi": ("कोई ऐसा समय बताइए जब आपको बहुत कम समय में काम पूरा करना पड़ा।",
               "आपने क्या छोड़ने का फ़ैसला किया, और यह कैसे बताया?"),
        "te": ("చాలా తక్కువ సమయంలో పని పూర్తి చేయాల్సి వచ్చిన సందర్భం చెప్పండి.",
               "ఏది వదిలేయాలని నిర్ణయించారు, అది ఎలా తెలియజేశారు?"),
    }, "priority plan communicate deadline deliver"),
    ("bh-help", 2, {
        "en": ("Tell me about a time you helped a colleague who was stuck.",
               "How did you make sure they could do it on their own next time?"),
        "hi": ("कोई ऐसा मौका बताइए जब आपने किसी अटके हुए साथी की मदद की।",
               "आपने कैसे पक्का किया कि अगली बार वे खुद कर सकें?"),
        "te": ("ఇరుక్కుపోయిన ఒక సహోద్యోగికి మీరు సహాయం చేసిన సందర్భం చెప్పండి.",
               "తర్వాతిసారి వారే చేయగలిగేలా ఎలా చూశారు?"),
    }, "explain pair document teach"),
    ("bh-own", 3, {
        "en": ("Tell me about something you improved without being asked.",
               "How did you know it had actually helped?"),
        "hi": ("कोई ऐसी चीज़ बताइए जिसे आपने बिना कहे सुधारा।",
               "आपको कैसे पता चला कि उससे सच में फ़ायदा हुआ?"),
        "te": ("ఎవరూ అడగకుండా మీరు మెరుగుపరిచిన ఒక విషయం చెప్పండి.",
               "అది నిజంగా ఉపయోగపడిందని ఎలా తెలిసింది?"),
    }, "automate reduce measure time saved result"),
    ("bh-priority", 3, {
        "en": ("Two people need urgent work from you at the same time. How do you decide?",
               "How do you tell the person who has to wait?"),
        "hi": ("एक ही समय पर दो लोगों को आपसे urgent काम चाहिए। आप कैसे तय करेंगे?",
               "जिसे इंतज़ार करना है, उसे आप कैसे बताएँगे?"),
        "te": ("ఒకే సమయంలో ఇద్దరికి మీ నుండి urgent పని కావాలి. ఎలా నిర్ణయిస్తారు?",
               "వేచి ఉండాల్సిన వారికి ఎలా చెబుతారు?"),
    }, "impact priority manager communicate"),
    ("bh-learn", 2, {
        "en": ("Tell me about something you had to learn quickly. How did you go about it?",
               "What would you do the same way again?"),
        "hi": ("कोई ऐसी चीज़ बताइए जो आपको जल्दी सीखनी पड़ी। आपने कैसे सीखी?",
               "अगली बार भी आप क्या वैसे ही करेंगे?"),
        "te": ("మీరు త్వరగా నేర్చుకోవాల్సి వచ్చిన ఒక విషయం చెప్పండి. ఎలా నేర్చుకున్నారు?",
               "మళ్ళీ అయితే ఏది అదే విధంగా చేస్తారు?"),
    }, "read practice ask lab document"),
]

# Spoken lines. Lists are rotated so the same wording does not come twice in a row.
PHRASES = {
    "en": {
        "greeting": ["Hi {name}, I'm {persona}. It's good to meet you. We'll talk for about {minutes} minutes. "
                     "Answer out loud, take your time, and ask me to repeat anything you miss."],
        "greeting_again": ["Hi {name}, {persona} here again. Good to have you back. We have about {minutes} minutes."],
        "from_intro": ["You mentioned {term}, so let's start there."],
        "warmup": ["To start us off, could you tell me a little about yourself and what you've been working on?"],
        "warmup_again": ["Before we start, what have you been working on most recently?"],
        "warm_reply": ["Thanks, that's a helpful picture.", "Good, thank you for that.", "Nice, thanks for the introduction."],
        "good": ["Good, that makes sense.", "Okay, that's a clear answer.", "Right, I follow your approach.",
                 "Thanks, that was well explained."],
        "okay": ["Okay, thank you.", "Alright.", "I see.", "Okay, got that."],
        "mentioned": ["You mentioned {term}, good.", "I noted the point about {term}.", "Okay, you'd use {term}."],
        "unsure": ["That's completely fine.", "No problem at all.", "That's okay, it happens."],
        "next": ["Let's move on.", "Next one.", "Here's another.", "Let me ask you something different."],
        "about_term": ["You mentioned {term}. What would you look for there, and what would you do next?", "Tell me more about {term}. How have you used it to narrow a problem down?"],
        "probe": ["Let me dig a little deeper.", "A follow-up on that.", "Staying with that for a moment."],
        "more": ["Could you say a bit more? Walk me through what you would actually do.",
                 "Tell me a little more. An example would help."],
        "take_time": ["Sure, take your time.", "Of course, no rush.", "Take a moment, I'm here."],
        "repeat": ["Sure, here it is again.", "Of course."],
        "rephrase": ["Let me put it another way. Just tell me what you would check first, and why."],
        "unclear": ["Sorry, I didn't catch that. Could you say it again?"],
        "skip": ["Okay, we'll leave that one.", "No worries, let's keep going."],
        "practical": ["Let's try something hands-on. I've put a short task on your screen. Work through it, then tell me what you did."],
        "cq": ["That's all my questions. Is there anything you'd like to ask me?"],
        "cq_answer": ["That's a fair question. I'm a practice interviewer, so I can't speak for a real team, but it is a good thing to ask in a real interview."],
        "cq_more": ["Is there anything else?"],
        "closing": ["That brings us to the end. Thank you for your time, {name}. You'll find the feedback in your report. All the best."],
    },
    "hi": {
        "greeting": ["नमस्ते {name}, मेरा नाम {persona} है। आपसे मिलकर अच्छा लगा। हम लगभग {minutes} मिनट बात करेंगे। "
                     "आराम से बोलकर जवाब दीजिए, और कुछ समझ न आए तो दोबारा पूछ लीजिए।"],
        "greeting_again": ["नमस्ते {name}, मैं {persona}। आपका फिर से स्वागत है। हमारे पास लगभग {minutes} मिनट हैं।"],
        "from_intro": ["आपने {term} की बात की, तो वहीं से शुरू करते हैं।"],
        "warmup": ["शुरुआत में, अपने बारे में और आजकल आप किस काम पर हैं, इसके बारे में थोड़ा बताइए।"],
        "warmup_again": ["शुरू करने से पहले बताइए, हाल में आप किस काम पर रहे हैं?"],
        "warm_reply": ["शुक्रिया, इससे अच्छा अंदाज़ा हो गया।", "बहुत अच्छा, धन्यवाद।"],
        "good": ["ठीक है, बात समझ में आती है।", "अच्छा, साफ़ जवाब था।", "हाँ, आपका तरीका समझ में आया।", "बढ़िया, अच्छे से समझाया।"],
        "okay": ["ठीक है, धन्यवाद।", "अच्छा।", "हम्म, समझ में आ गया।", "ठीक है।"],
        "mentioned": ["आपने {term} का ज़िक्र किया, अच्छा।", "{term} वाली बात ठीक लगी।"],
        "unsure": ["कोई बात नहीं।", "बिल्कुल ठीक है।", "कोई problem नहीं।"],
        "next": ["चलिए आगे बढ़ते हैं।", "अगला सवाल।", "अब एक और।", "अब कुछ अलग पूछते हैं।"],
        "about_term": ["आपने {term} की बात की। वहाँ आप क्या देखेंगे, और उसके बाद क्या करेंगे?", "{term} के बारे में थोड़ा और बताइए। इससे आप problem कैसे पकड़ते हैं?"],
        "probe": ["इसी पर थोड़ा और।", "इसी से जुड़ा एक सवाल।", "थोड़ा गहराई में चलते हैं।"],
        "more": ["थोड़ा और बताइए। आप असल में क्या क्या करेंगे?", "इसे थोड़ा खुलकर समझाइए, कोई example दीजिए।"],
        "take_time": ["जी, आराम से सोच लीजिए।", "कोई जल्दी नहीं है।", "ज़रूर, समय लीजिए।"],
        "repeat": ["ज़रूर, दोबारा सुनिए।", "जी, फिर से सुनिए।"],
        "rephrase": ["आसान शब्दों में कहें तो, बस बताइए कि आप सबसे पहले क्या check करेंगे, और क्यों।"],
        "unclear": ["माफ़ कीजिए, साफ़ सुनाई नहीं दिया। एक बार फिर बोलेंगे?"],
        "skip": ["ठीक है, इसे छोड़ देते हैं।", "कोई बात नहीं, आगे चलते हैं।"],
        "cq": ["मेरे सवाल पूरे हुए। क्या आप मुझसे कुछ पूछना चाहेंगे?"],
        "cq_answer": ["अच्छा सवाल है। यह practice interview है, इसलिए किसी असली team की तरफ़ से जवाब देना मुश्किल है, पर असली interview में यह ज़रूर पूछिए।"],
        "cq_more": ["और कुछ पूछना है?"],
        "closing": ["बस, interview यहीं पूरा होता है। आपके समय के लिए धन्यवाद, {name}। feedback आपको report में मिलेगा। शुभकामनाएँ।"],
    },
    "te": {
        "greeting": ["నమస్కారం {name}, నా పేరు {persona}. మిమ్మల్ని కలవడం సంతోషంగా ఉంది. మనం దాదాపు {minutes} నిమిషాలు మాట్లాడుకుందాం. "
                     "నిదానంగా, బయటికి మాట్లాడి సమాధానం చెప్పండి. ఏదైనా అర్థం కాకపోతే మళ్ళీ అడగండి."],
        "greeting_again": ["నమస్కారం {name}, నేను {persona}. మీకు మళ్ళీ స్వాగతం. మనకు దాదాపు {minutes} నిమిషాలు ఉన్నాయి."],
        "from_intro": ["మీరు {term} గురించి చెప్పారు కాబట్టి, అక్కడి నుండే మొదలుపెడదాం."],
        "warmup": ["ముందుగా, మీ గురించి, ఇప్పుడు మీరు చేస్తున్న పని గురించి కొంచెం చెప్పండి."],
        "warmup_again": ["మొదలుపెట్టే ముందు, ఇటీవల మీరు ఏ పని చేశారో చెప్పండి."],
        "warm_reply": ["ధన్యవాదాలు, మంచి అవగాహన వచ్చింది.", "చాలా బాగుంది, ధన్యవాదాలు."],
        "good": ["సరే, అర్థవంతంగా ఉంది.", "బాగుంది, స్పష్టంగా చెప్పారు.", "అవును, మీ పద్ధతి అర్థమైంది.", "చక్కగా వివరించారు."],
        "okay": ["సరే, ధన్యవాదాలు.", "అలాగే.", "అర్థమైంది.", "సరే."],
        "mentioned": ["మీరు {term} గురించి చెప్పారు, బాగుంది.", "{term} గురించి చెప్పిన విషయం బాగుంది."],
        "unsure": ["ఫరవాలేదు.", "పర్వాలేదు, అది సహజమే.", "ఏమీ ఇబ్బంది లేదు."],
        "next": ["ముందుకు వెళ్దాం.", "తర్వాతి ప్రశ్న.", "ఇంకొక ప్రశ్న.", "ఇప్పుడు వేరే విషయం అడుగుతాను."],
        "about_term": ["మీరు {term} గురించి చెప్పారు. అక్కడ ఏమి చూస్తారు, తర్వాత ఏమి చేస్తారు?", "{term} గురించి ఇంకొంచెం చెప్పండి. దానితో సమస్యను ఎలా పట్టుకుంటారు?"],
        "probe": ["దీనిపైనే ఇంకొంచెం.", "దీనికి సంబంధించిన ఒక ప్రశ్న.", "కొంచెం లోతుగా చూద్దాం."],
        "more": ["ఇంకొంచెం వివరంగా చెప్పండి. నిజంగా మీరు ఏమేమి చేస్తారు?", "ఒక example తో ఇంకొంచెం చెప్పండి."],
        "take_time": ["సరే, నిదానంగా ఆలోచించండి.", "తొందర ఏమీ లేదు.", "తప్పకుండా, సమయం తీసుకోండి."],
        "repeat": ["తప్పకుండా, మళ్ళీ చెబుతాను.", "సరే, మళ్ళీ వినండి."],
        "rephrase": ["సులభంగా అడుగుతాను. మీరు ముందుగా ఏమి check చేస్తారో, ఎందుకో మాత్రం చెప్పండి."],
        "unclear": ["క్షమించండి, స్పష్టంగా వినిపించలేదు. మళ్ళీ ఒకసారి చెబుతారా?"],
        "skip": ["సరే, దీన్ని వదిలేద్దాం.", "పర్వాలేదు, ముందుకు వెళ్దాం."],
        "cq": ["నా ప్రశ్నలు అయిపోయాయి. మీరు నన్ను ఏమైనా అడగాలనుకుంటున్నారా?"],
        "cq_answer": ["మంచి ప్రశ్న. ఇది practice interview కాబట్టి ఒక నిజమైన team తరఫున చెప్పలేను, కానీ నిజమైన interview లో తప్పకుండా అడగండి."],
        "cq_more": ["ఇంకేమైనా అడగాలా?"],
        "closing": ["interview ఇంతటితో పూర్తయింది. మీ సమయానికి ధన్యవాదాలు, {name}. feedback మీ report లో ఉంటుంది. All the best."],
    },
}

# What the candidate says when they are not answering. Matched in short utterances only.
INTENTS = {
    "repeat": r"(can|could|would) you (please )?repeat|repeat (the |that |your )?(question|that\b|please|it again)|^\W*(please )?repeat\b|"
              r"say (that|it) again|come again|pardon|one more time|didn'?t (catch|hear)|दोबारा|फिर से (बोल|पूछ|कह|बता)|रिपीट|"
              r"మళ్ళీ|మళ్లీ|రిపీట్|వినపడలేదు|వినిపించలేదు",
    "rephrase": r"rephrase|what do you mean|don'?t (understand|follow|get)|another way|simpler|clarify|"
                r"समझ (नहीं|में नहीं)|क्या मतलब|आसान|అర్థం కాలేదు|అర్థం కాలే|అంటే ఏమిటి|సులభంగా",
    "think": r"let me think|give me (a )?(moment|minute|second)|one (moment|second|minute)|hold on|thinking|"
             r"सोचने|सोचता|सोचती|एक मिनट|एक सेकंड|रुकिए|ఆలోచి|ఒక్క నిమిషం|ఒక నిమిషం|ఆగండి",
    "unsure": r"don'?t know|do not know|no idea|not sure|never (used|worked)|^\W*(please )?skip\b|skip (this|it|the question)|"
              r"^\W*(i'?ll |i will )?pass\b|next question|"
              r"पता नहीं|नहीं पता|मालूम नहीं|अगला सवाल|छोड़|తెలియదు|తెలీదు|ఐడియా లేదు|తర్వాతి ప్రశ్న|వదిలేయ",
    "no": r"^\W*(no\b|nope|nothing|that'?s all|that is all|i'?m good|नहीं|बस|కాదు|లేదు|లేవు|వద్దు|అంతే)",
}


def _extend() -> None:
    """Add the wider bank and the extra spoken lines (content_more.py, content_tech.py, talk.py)."""
    from . import content_more as more

    for topic, entries in content_tech.TECH.items():
        TECH.setdefault(topic, []).extend(entries)
    for lang, lines in talk.LINES.items():
        for key, options in lines.items():
            PHRASES[lang][key] = options if isinstance(options, list) else [options]

    for topic, entries in more.TECH.items():
        TECH[topic].extend(entries)
    GENERIC.extend(more.GENERIC)
    BEHAVIOURAL.extend(more.BEHAVIOURAL)
    for lang, lines in more.PHRASES.items():
        for key, options in lines.items():
            have = PHRASES[lang].get(key, [])
            # new wording first where a line must fit a template; otherwise added to the rotation
            PHRASES[lang][key] = options if key == "about_term" else have + [o for o in options if o not in have]


_extend()
