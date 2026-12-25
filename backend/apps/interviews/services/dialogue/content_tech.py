"""Questions for the technologies that had none of their own, in English, Hindi and Telugu.

Each entry is (id, level 1-3, {lang: (question, follow-up)}, keywords); SIMPLE holds the plainer wording used when the
candidate asks for the question to be put differently. The Hindi and Telugu wording needs a native speaker's review.
"""
from __future__ import annotations

TECH: dict[str, list] = {}
SIMPLE: dict[str, tuple[str, str, str]] = {}


def _q(topic, qid, level, keywords, en, hi, te, simple):
    TECH.setdefault(topic, []).append((qid, level, {"en": en, "hi": hi, "te": te}, keywords))
    SIMPLE[qid] = simple


# --- GPU and AI infrastructure ------------------------------------------------------------------ #
_q("gpu", "gpu-missing", 1, "nvidia-smi driver lspci dmesg xid reseat module",
   ("A server should have eight GPUs but only seven show up. How do you troubleshoot it?", "The missing card is visible in lspci but not in nvidia-smi. What does that suggest?"),
   ("Server में आठ GPU होने चाहिए पर सात ही दिख रहे हैं। आप कैसे troubleshoot करेंगे?", "गायब card lspci में दिखता है पर nvidia-smi में नहीं। इससे क्या पता चलता है?"),
   ("server లో ఎనిమిది GPU లు ఉండాలి కానీ ఏడే కనిపిస్తున్నాయి. ఎలా troubleshoot చేస్తారు?", "కనిపించని card lspci లో ఉంది కానీ nvidia-smi లో లేదు. దాని అర్థం ఏమిటి?"),
   ("One graphics card is not being detected. What would you check first?",
    "एक GPU पहचाना नहीं जा रहा। आप सबसे पहले क्या check करेंगे?",
    "ఒక GPU గుర్తించబడటం లేదు. ముందుగా ఏం check చేస్తారు?"))
_q("gpu", "gpu-slow", 2, "utilization data loader cpu io profile memory throttle",
   ("A training job is running but GPU utilisation stays low. How do you find the bottleneck?", "How would you tell whether the data loading or the network is holding it back?"),
   ("Training job चल रहा है पर GPU utilisation कम है। Bottleneck कैसे ढूँढेंगे?", "Data loading रोक रहा है या network, यह कैसे पता करेंगे?"),
   ("training job నడుస్తోంది కానీ GPU utilisation తక్కువగా ఉంది. bottleneck ఎలా కనుక్కుంటారు?", "data loading ఆపుతోందా లేక network ఆపుతోందా అని ఎలా తెలుసుకుంటారు?"),
   ("The GPU is sitting idle while a job runs. What could be slowing it down?",
    "Job चल रहा है पर GPU खाली बैठा है। उसे क्या धीमा कर सकता है?",
    "job నడుస్తున్నా GPU ఖాళీగా ఉంది. ఏది నెమ్మదిస్తూ ఉండవచ్చు?"))
_q("gpu", "gpu-thermal", 2, "temperature throttling power cooling fan airflow dcgm ecc",
   ("GPU performance drops after twenty minutes of load. What do you check?", "Which readings would tell you it is thermal or power throttling?"),
   ("बीस मिनट load के बाद GPU की performance गिर जाती है। आप क्या check करेंगे?", "Thermal या power throttling है, यह किन readings से पता चलेगा?"),
   ("ఇరవై నిమిషాల load తర్వాత GPU performance పడిపోతోంది. ఏం check చేస్తారు?", "thermal లేదా power throttling అని ఏ readings చెబుతాయి?"),
   ("The card gets slower once it is busy for a while. Why might that be?",
    "कुछ देर काम करने के बाद card धीमा हो जाता है। क्यों हो सकता है?",
    "కాసేపు పని చేశాక card నెమ్మదిస్తోంది. ఎందుకు కావచ్చు?"))
_q("gpu", "gpu-nccl", 3, "nccl infiniband rdma nvlink topology timeout collective fabric",
   ("A multi-node training job hangs during a collective operation. How do you debug it?", "How would you rule out the network fabric?"),
   ("Multi-node training job collective operation पर अटक जाता है। आप debug कैसे करेंगे?", "Network fabric की गलती नहीं है, यह कैसे पक्का करेंगे?"),
   ("multi-node training job collective operation దగ్గర ఆగిపోతోంది. ఎలా debug చేస్తారు?", "network fabric సమస్య కాదని ఎలా నిర్ధారిస్తారు?"),
   ("Several servers train together and they all freeze. Where do you look?",
    "कई servers साथ train कर रहे हैं और सब रुक जाते हैं। आप कहाँ देखेंगे?",
    "అనేక servers కలిసి train చేస్తూ అన్నీ ఆగిపోతున్నాయి. ఎక్కడ చూస్తారు?"))

# --- Bare metal --------------------------------------------------------------------------------- #
_q("baremetal", "bm-bmc", 1, "bmc ipmi idrac ilo console power sensor log",
   ("A physical server is unreachable on the network. How can you find out what is wrong without going to it?", "What would you do if the management controller is unreachable too?"),
   ("एक physical server network पर नहीं मिल रहा। उसके पास गए बिना आप कैसे पता करेंगे कि क्या गड़बड़ है?", "अगर management controller भी नहीं मिल रहा, तो क्या करेंगे?"),
   ("ఒక physical server network లో అందడం లేదు. దాని దగ్గరికి వెళ్ళకుండా సమస్య ఎలా తెలుసుకుంటారు?", "management controller కూడా అందకపోతే ఏం చేస్తారు?"),
   ("A real server has stopped answering. How do you look at it from your desk?",
    "एक असली server जवाब नहीं दे रहा। अपनी desk से उसे कैसे देखेंगे?",
    "ఒక server స్పందించడం లేదు. మీ desk నుంచే దాన్ని ఎలా చూస్తారు?"))
_q("baremetal", "bm-disk", 1, "raid degraded disk controller hot swap rebuild backup",
   ("A RAID array is reporting a degraded state. Walk me through what you do.", "What could go wrong while it is rebuilding?"),
   ("RAID array degraded दिखा रहा है। बताइए आप क्या करेंगे।", "Rebuild के दौरान क्या गड़बड़ हो सकती है?"),
   ("RAID array degraded అని చూపిస్తోంది. మీరు ఏం చేస్తారో చెప్పండి.", "rebuild జరుగుతున్నప్పుడు ఏం తప్పు జరగవచ్చు?"),
   ("One disk in a RAID set has failed. What are your next steps?",
    "RAID की एक disk fail हो गई है। अब आप क्या करेंगे?",
    "RAID లో ఒక disk పాడైంది. తర్వాత ఏం చేస్తారు?"))
_q("baremetal", "bm-pxe", 2, "pxe dhcp tftp boot image kickstart preseed bios uefi",
   ("A new server does not network boot to install its operating system. What do you check?", "It gets an address but no boot file. Where do you look?"),
   ("नया server operating system install करने के लिए network boot नहीं हो रहा। आप क्या check करेंगे?", "उसे address मिल रहा है पर boot file नहीं। कहाँ देखेंगे?"),
   ("కొత్త server operating system install కోసం network boot అవ్వడం లేదు. ఏం check చేస్తారు?", "address వస్తోంది కానీ boot file రావడం లేదు. ఎక్కడ చూస్తారు?"),
   ("A new server will not start its installation over the network. Why?",
    "नया server network से installation शुरू नहीं कर रहा। क्यों?",
    "కొత్త server network ద్వారా installation మొదలుపెట్టడం లేదు. ఎందుకు?"))
_q("baremetal", "bm-firmware", 3, "firmware bios update rollback maintenance batch test vendor",
   ("You have to update firmware on two hundred servers. How do you plan it?", "One server does not come back after the update. What do you do?"),
   ("दो सौ servers पर firmware update करना है। आप इसकी योजना कैसे बनाएँगे?", "Update के बाद एक server वापस नहीं आया। अब क्या करेंगे?"),
   ("రెండు వందల servers లో firmware update చేయాలి. ఎలా plan చేస్తారు?", "update తర్వాత ఒక server తిరిగి రాలేదు. ఏం చేస్తారు?"),
   ("How would you safely update the firmware on many machines?",
    "बहुत सारी machines का firmware सुरक्षित तरीके से कैसे update करेंगे?",
    "చాలా machines లో firmware ని భద్రంగా ఎలా update చేస్తారు?"))

# --- Data center -------------------------------------------------------------------------------- #
_q("datacenter", "dc-ticket", 1, "asset rack label verify serial ticket change",
   ("You are asked to replace a part in a server in the data center. What do you verify before you touch it?", "How do you make sure you are working on the right machine?"),
   ("आपको data center के एक server में part बदलना है। हाथ लगाने से पहले आप क्या verify करेंगे?", "आप कैसे पक्का करेंगे कि सही machine पर काम कर रहे हैं?"),
   ("data center లో ఒక server లో part మార్చాలి. ముట్టుకునే ముందు ఏం verify చేస్తారు?", "సరైన machine మీదే పని చేస్తున్నారని ఎలా నిర్ధారిస్తారు?"),
   ("Before replacing hardware, what do you check?",
    "Hardware बदलने से पहले आप क्या check करते हैं?",
    "hardware మార్చే ముందు ఏం check చేస్తారు?"))
_q("datacenter", "dc-power", 2, "power pdu redundant feed load capacity breaker ups",
   ("How do you make sure a rack survives the loss of one power feed?", "What happens if each feed is loaded to seventy percent?"),
   ("एक power feed चली जाए तब भी rack चलता रहे, यह आप कैसे पक्का करेंगे?", "अगर दोनों feeds पर सत्तर प्रतिशत load हो, तो क्या होगा?"),
   ("ఒక power feed పోయినా rack నడవాలంటే ఎలా చూసుకుంటారు?", "రెండు feeds మీద డెబ్బై శాతం load ఉంటే ఏమవుతుంది?"),
   ("How is a rack protected against a power failure?",
    "Power fail होने पर rack कैसे बचा रहता है?",
    "power పోతే rack ఎలా రక్షించబడుతుంది?"))
_q("datacenter", "dc-hot", 2, "temperature airflow hot aisle cold blanking crac cooling",
   ("Servers in one rack are running much hotter than the rest. What do you check?", "Why do blanking panels matter?"),
   ("एक rack के servers बाकी से बहुत ज़्यादा गर्म चल रहे हैं। आप क्या check करेंगे?", "Blanking panels क्यों ज़रूरी हैं?"),
   ("ఒక rack లో servers మిగతావాటి కన్నా చాలా వేడిగా ఉన్నాయి. ఏం check చేస్తారు?", "blanking panels ఎందుకు ముఖ్యం?"),
   ("One rack is overheating. Why could that be?",
    "एक rack ज़्यादा गर्म हो रहा है। क्यों हो सकता है?",
    "ఒక rack వేడెక్కుతోంది. ఎందుకు కావచ్చు?"))
_q("datacenter", "dc-link", 3, "cable fiber transceiver light port switch swap crc",
   ("A newly cabled server has no link light. How do you find the fault?", "The link is up but shows errors. What do you suspect?"),
   ("नए cable लगाए server पर link light नहीं आ रही। आप fault कैसे ढूँढेंगे?", "Link up है पर errors दिख रहे हैं। किस पर शक करेंगे?"),
   ("కొత్తగా cable వేసిన server కి link light రావడం లేదు. fault ఎలా కనుక్కుంటారు?", "link up ఉంది కానీ errors వస్తున్నాయి. దేన్ని అనుమానిస్తారు?"),
   ("A network port shows no connection. What do you try, one thing at a time?",
    "Network port पर connection नहीं दिख रहा। एक-एक करके क्या try करेंगे?",
    "network port లో connection లేదు. ఒక్కొక్కటిగా ఏం ప్రయత్నిస్తారు?"))

# --- Storage ------------------------------------------------------------------------------------ #
_q("storage", "st-types", 1, "block file object lun nfs smb iscsi fibre",
   ("What is the difference between block, file and object storage, and when would you use each?", "Which would you choose for a database, and why?"),
   ("Block, file और object storage में क्या फ़र्क है, और कौन सा कब इस्तेमाल करेंगे?", "Database के लिए कौन सा चुनेंगे, और क्यों?"),
   ("block, file, object storage మధ్య తేడా ఏమిటి, ఏది ఎప్పుడు వాడతారు?", "database కి ఏది ఎంచుకుంటారు, ఎందుకు?"),
   ("Name the kinds of storage you know and say what each is good for.",
    "आप जिन तरह की storage को जानते हैं, बताइए और हर एक किस काम की है।",
    "మీకు తెలిసిన storage రకాలు, ఒక్కొక్కటి దేనికి పనికొస్తుందో చెప్పండి."))
_q("storage", "st-full", 1, "volume aggregate capacity snapshot autogrow quota thin",
   ("A volume is almost full and users are complaining. What do you do, in order?", "Deleting files did not free any space. What could be holding it?"),
   ("Volume लगभग भर गया है और users शिकायत कर रहे हैं। आप क्रम से क्या करेंगे?", "Files delete करने पर भी जगह खाली नहीं हुई। जगह कहाँ अटकी हो सकती है?"),
   ("volume దాదాపు నిండిపోయింది, users ఫిర్యాదు చేస్తున్నారు. వరుసగా ఏం చేస్తారు?", "files delete చేసినా స్థలం ఖాళీ కాలేదు. ఏది పట్టుకుని ఉండవచ్చు?"),
   ("The storage is running out of space. What is your first step?",
    "Storage में जगह खत्म हो रही है। आपका पहला कदम क्या होगा?",
    "storage లో స్థలం అయిపోతోంది. మీ మొదటి అడుగు ఏమిటి?"))
_q("storage", "st-slow", 2, "latency iops throughput queue path cache disk host",
   ("An application team says storage is slow. How do you prove whether it is or not?", "Which latency figure would worry you, and where would you measure it?"),
   ("Application team कहती है storage धीमी है। सच है या नहीं, आप कैसे साबित करेंगे?", "कितनी latency आपको चिंता में डालेगी, और उसे कहाँ measure करेंगे?"),
   ("application team storage నెమ్మదిగా ఉందంటోంది. నిజమో కాదో ఎలా నిరూపిస్తారు?", "ఎంత latency ఆందోళన కలిగిస్తుంది, ఎక్కడ కొలుస్తారు?"),
   ("Someone blames the storage for a slow application. What do you measure?",
    "किसी ने slow application का दोष storage पर डाला है। आप क्या measure करेंगे?",
    "application నెమ్మదికి storage కారణమంటున్నారు. ఏం కొలుస్తారు?"))
_q("storage", "st-dr", 3, "replication snapshot failover rpo rto snapmirror srdf test",
   ("How would you design replication so that a site failure does not lose data?", "How do you know the failover will work before you need it?"),
   ("Site fail होने पर data न खोए, इसके लिए replication कैसे design करेंगे?", "ज़रूरत पड़ने से पहले आप कैसे जानेंगे कि failover काम करेगा?"),
   ("ఒక site పోయినా data పోకుండా replication ఎలా design చేస్తారు?", "అవసరం రాకముందే failover పని చేస్తుందని ఎలా తెలుసుకుంటారు?"),
   ("How do you keep a second copy of data at another site?",
    "Data की दूसरी copy दूसरी जगह कैसे रखेंगे?",
    "data రెండో copy ని వేరే చోట ఎలా ఉంచుతారు?"))

# --- Backup ------------------------------------------------------------------------------------- #
_q("backup", "bk-types", 1, "full incremental differential synthetic retention restore",
   ("What is the difference between a full, incremental and differential backup?", "How does that choice change the time a restore takes?"),
   ("Full, incremental और differential backup में क्या फ़र्क है?", "इस चुनाव से restore का समय कैसे बदलता है?"),
   ("full, incremental, differential backup మధ్య తేడా ఏమిటి?", "ఈ ఎంపిక restore సమయాన్ని ఎలా మారుస్తుంది?"),
   ("What kinds of backup are there?",
    "Backup कितने तरह के होते हैं?",
    "backup లో ఏ రకాలు ఉన్నాయి?"))
_q("backup", "bk-fail", 1, "job log agent network space permission retry report",
   ("A nightly backup job has been failing for three days. How do you investigate it?", "How do you make sure a failure like that is noticed on day one?"),
   ("रात का backup job तीन दिन से fail हो रहा है। आप जाँच कैसे करेंगे?", "ऐसी failure पहले ही दिन पकड़ में आए, इसके लिए क्या करेंगे?"),
   ("రాత్రి backup job మూడు రోజులుగా fail అవుతోంది. ఎలా పరిశీలిస్తారు?", "అలాంటి failure మొదటి రోజే తెలిసేలా ఏం చేస్తారు?"),
   ("A backup is failing. Where do you look for the reason?",
    "Backup fail हो रहा है। वजह कहाँ ढूँढेंगे?",
    "backup fail అవుతోంది. కారణం ఎక్కడ వెతుకుతారు?"))
_q("backup", "bk-restore", 2, "restore test verify point recovery application consistent",
   ("Someone needs a server restored to how it was last Tuesday. Walk me through it.", "How do you check the restored data is actually good?"),
   ("किसी को server पिछले मंगलवार जैसा restore चाहिए। बताइए आप कैसे करेंगे।", "Restore हुआ data सही है, यह कैसे check करेंगे?"),
   ("ఒక server ని గత మంగళవారం ఉన్నట్టు restore చేయాలి. ఎలా చేస్తారో చెప్పండి.", "restore అయిన data సరిగ్గా ఉందని ఎలా check చేస్తారు?"),
   ("How do you bring back a server from a backup?",
    "Backup से server वापस कैसे लाएँगे?",
    "backup నుంచి server ని ఎలా తిరిగి తెస్తారు?"))
_q("backup", "bk-ransom", 3, "immutable air gap offline copy encryption retention isolate",
   ("How would you protect your backups against ransomware?", "Attackers have admin access to the backup server. What still saves you?"),
   ("Backups को ransomware से आप कैसे बचाएँगे?", "Attacker के पास backup server का admin access है। तब भी क्या बचा सकता है?"),
   ("backups ని ransomware నుంచి ఎలా కాపాడతారు?", "attacker కి backup server admin access ఉంది. అప్పుడూ ఏది కాపాడుతుంది?"),
   ("How do you make sure an attacker cannot destroy the backups?",
    "Attacker backups को मिटा न सके, इसके लिए क्या करेंगे?",
    "attacker backups ని నాశనం చేయకుండా ఏం చేస్తారు?"))

# --- VMware ------------------------------------------------------------------------------------- #
_q("vmware", "vm-slow", 1, "cpu ready memory ballooning datastore latency esxtop snapshot",
   ("A virtual machine is slow but looks fine inside the guest. What do you check on the host?", "What does high CPU ready time tell you?"),
   ("एक virtual machine धीमी है पर guest के अंदर सब ठीक दिखता है। Host पर आप क्या check करेंगे?", "CPU ready time ज़्यादा हो तो उससे क्या पता चलता है?"),
   ("ఒక virtual machine నెమ్మదిగా ఉంది కానీ guest లోపల బాగానే ఉంది. host లో ఏం check చేస్తారు?", "CPU ready time ఎక్కువగా ఉంటే ఏం తెలుస్తుంది?"),
   ("A virtual machine is slow. What would you look at outside it?",
    "Virtual machine धीमी है। उसके बाहर क्या देखेंगे?",
    "virtual machine నెమ్మదిగా ఉంది. దాని బయట ఏం చూస్తారు?"))
_q("vmware", "vm-snapshot", 1, "snapshot datastore delta consolidate backup space",
   ("Why is it risky to keep snapshots for a long time?", "A datastore is filling up because of one. What do you do?"),
   ("Snapshots को लंबे समय तक रखना risky क्यों है?", "एक snapshot की वजह से datastore भर रहा है। आप क्या करेंगे?"),
   ("snapshots ని ఎక్కువ కాలం ఉంచడం ఎందుకు ప్రమాదం?", "ఒక snapshot వల్ల datastore నిండిపోతోంది. ఏం చేస్తారు?"),
   ("What problems can old snapshots cause?",
    "पुराने snapshots से क्या problems हो सकती हैं?",
    "పాత snapshots వల్ల ఏ సమస్యలు రావచ్చు?"))
_q("vmware", "vm-vmotion", 2, "vmotion vmkernel network shared storage cpu compatibility drs",
   ("A vMotion fails partway. What are the usual causes, and how do you check them?", "What does the cluster need before vMotion can work at all?"),
   ("vMotion बीच में fail हो जाता है। आम वजहें क्या हैं, और आप उन्हें कैसे check करेंगे?", "vMotion चलने के लिए cluster में पहले क्या होना चाहिए?"),
   ("vMotion మధ్యలో fail అవుతోంది. సాధారణ కారణాలు ఏమిటి, ఎలా check చేస్తారు?", "vMotion పని చేయాలంటే cluster లో ముందుగా ఏం ఉండాలి?"),
   ("Moving a running virtual machine to another host fails. Why?",
    "चालू virtual machine को दूसरे host पर ले जाना fail हो रहा है। क्यों?",
    "నడుస్తున్న virtual machine ని మరో host కి మార్చడం fail అవుతోంది. ఎందుకు?"))
_q("vmware", "vm-ha", 3, "ha cluster isolation heartbeat admission control restart vcenter",
   ("A host fails. What should vSphere HA do, and why might some machines not restart?", "What is admission control protecting you from?"),
   ("एक host fail हो गया। vSphere HA को क्या करना चाहिए, और कुछ machines restart क्यों नहीं होतीं?", "Admission control आपको किस चीज़ से बचाता है?"),
   ("ఒక host fail అయ్యింది. vSphere HA ఏం చేయాలి, కొన్ని machines ఎందుకు restart కాకపోవచ్చు?", "admission control దేని నుంచి కాపాడుతుంది?"),
   ("What happens to the virtual machines when a host dies?",
    "Host बंद हो जाए तो virtual machines का क्या होता है?",
    "host పడిపోతే virtual machines కి ఏమవుతుంది?"))

# --- Windows Server ----------------------------------------------------------------------------- #
_q("windows", "wn-service", 1, "event viewer service log account dependency powershell",
   ("A Windows service fails to start after a reboot. How do you investigate?", "It starts manually but not automatically. What would you suspect?"),
   ("Reboot के बाद एक Windows service start नहीं होती। आप जाँच कैसे करेंगे?", "हाथ से start होती है पर अपने आप नहीं। किस पर शक करेंगे?"),
   ("reboot తర్వాత ఒక Windows service start అవ్వడం లేదు. ఎలా పరిశీలిస్తారు?", "చేతితో start అవుతుంది కానీ దానంతట అదే కాదు. దేన్ని అనుమానిస్తారు?"),
   ("A program that should run in the background does not start. Where do you look?",
    "Background में चलने वाला program start नहीं हो रहा। कहाँ देखेंगे?",
    "background లో నడవాల్సిన program start కావడం లేదు. ఎక్కడ చూస్తారు?"))
_q("windows", "wn-login", 1, "active directory account lockout password dns time domain controller",
   ("A user cannot log in to the domain. What do you check, in order?", "The account keeps locking itself. How do you find the source?"),
   ("एक user domain में login नहीं कर पा रहा। आप क्रम से क्या check करेंगे?", "Account बार-बार lock हो रहा है। Source कैसे पता करेंगे?"),
   ("ఒక user domain లో login కాలేకపోతున్నారు. వరుసగా ఏం check చేస్తారు?", "account మళ్ళీ మళ్ళీ lock అవుతోంది. మూలం ఎలా కనుక్కుంటారు?"),
   ("Someone cannot sign in at work. What are your first checks?",
    "कोई office में sign in नहीं कर पा रहा। आपके पहले checks क्या होंगे?",
    "ఒకరు sign in కాలేకపోతున్నారు. ముందుగా ఏం check చేస్తారు?"))
_q("windows", "wn-gpo", 2, "group policy gpresult gpupdate ou link filtering replication",
   ("A Group Policy is not applying to some computers. How do you debug it?", "What can stop a linked policy from taking effect?"),
   ("Group Policy कुछ computers पर apply नहीं हो रही। आप debug कैसे करेंगे?", "Linked policy को लागू होने से क्या रोक सकता है?"),
   ("Group Policy కొన్ని computers కి apply కావడం లేదు. ఎలా debug చేస్తారు?", "linked policy అమలు కాకుండా ఏది ఆపగలదు?"),
   ("A setting pushed to all computers is missing on a few. Why?",
    "सब computers को भेजी setting कुछ पर नहीं है। क्यों?",
    "అన్ని computers కి పంపిన setting కొన్నింటిలో లేదు. ఎందుకు?"))
_q("windows", "wn-slow", 3, "performance monitor memory leak cpu disk queue process counter",
   ("A Windows server becomes slow every afternoon. How do you find the cause?", "Which counters would you collect over the day?"),
   ("एक Windows server हर दोपहर धीमा हो जाता है। वजह कैसे ढूँढेंगे?", "दिन भर में कौन से counters इकट्ठा करेंगे?"),
   ("ఒక Windows server రోజూ మధ్యాహ్నం నెమ్మదిస్తోంది. కారణం ఎలా కనుక్కుంటారు?", "రోజంతా ఏ counters సేకరిస్తారు?"),
   ("The server slows down at the same time every day. What do you record?",
    "Server रोज़ एक ही समय धीमा होता है। आप क्या record करेंगे?",
    "server రోజూ ఒకే సమయంలో నెమ్మదిస్తోంది. ఏం record చేస్తారు?"))

# --- Java --------------------------------------------------------------------------------------- #
_q("java", "jv-equals", 1, "equals hashcode reference value hashmap object",
   ("What is the difference between == and equals in Java?", "Why must hashCode change when you override equals?"),
   ("Java में == और equals में क्या फ़र्क है?", "equals override करने पर hashCode भी क्यों बदलना पड़ता है?"),
   ("Java లో == మరియు equals మధ్య తేడా ఏమిటి?", "equals override చేస్తే hashCode ఎందుకు మార్చాలి?"),
   ("How do you compare two objects in Java?",
    "Java में दो objects की तुलना कैसे करते हैं?",
    "Java లో రెండు objects ని ఎలా పోలుస్తారు?"))
_q("java", "jv-exception", 1, "checked unchecked exception try catch finally log resource",
   ("How do you handle exceptions in a service so that problems are not hidden?", "When would you let an exception travel up instead of catching it?"),
   ("Service में exceptions कैसे handle करेंगे कि problems छिपें नहीं?", "Exception को catch करने के बजाय ऊपर कब जाने देंगे?"),
   ("service లో సమస్యలు దాగకుండా exceptions ని ఎలా handle చేస్తారు?", "exception ని catch చేయకుండా పైకి ఎప్పుడు పంపుతారు?"),
   ("What do you do when your Java code hits an error?",
    "Java code में error आए तो क्या करते हैं?",
    "Java code లో error వస్తే ఏం చేస్తారు?"))
_q("java", "jv-memory", 2, "heap garbage collection outofmemory dump leak thread reference",
   ("A Java application throws OutOfMemoryError after a few days. How do you find the cause?", "What would you look for in a heap dump?"),
   ("Java application कुछ दिन बाद OutOfMemoryError देती है। वजह कैसे ढूँढेंगे?", "Heap dump में आप क्या देखेंगे?"),
   ("Java application కొన్ని రోజుల తర్వాత OutOfMemoryError ఇస్తోంది. కారణం ఎలా కనుక్కుంటారు?", "heap dump లో ఏం చూస్తారు?"),
   ("The program runs out of memory. How would you investigate?",
    "Program की memory खत्म हो जाती है। कैसे जाँचेंगे?",
    "program memory అయిపోతోంది. ఎలా పరిశీలిస్తారు?"))
_q("java", "jv-concurrency", 3, "thread synchronized lock deadlock concurrent volatile executor dump",
   ("Requests to a Java service hang and CPU is low. How do you diagnose it?", "How do you prevent two threads from corrupting shared data?"),
   ("Java service की requests अटक जाती हैं और CPU कम है। आप diagnose कैसे करेंगे?", "दो threads shared data खराब न करें, इसके लिए क्या करेंगे?"),
   ("Java service requests ఆగిపోతున్నాయి, CPU తక్కువగా ఉంది. ఎలా diagnose చేస్తారు?", "రెండు threads shared data ని పాడు చేయకుండా ఎలా ఆపుతారు?"),
   ("A service is stuck although the machine is idle. What could it be waiting for?",
    "Machine खाली है फिर भी service अटकी है। वह किसका इंतज़ार कर सकती है?",
    "machine ఖాళీగా ఉన్నా service ఆగిపోయింది. దేని కోసం ఎదురుచూస్తూ ఉండవచ్చు?"))

# --- JavaScript and Node.js --------------------------------------------------------------------- #
_q("javascript", "js-async", 1, "promise async await callback event loop error",
   ("What is the difference between a callback, a promise and async await?", "What happens to an error that nobody catches in an async function?"),
   ("Callback, promise और async await में क्या फ़र्क है?", "async function में कोई error catch न करे तो उसका क्या होता है?"),
   ("callback, promise, async await మధ్య తేడా ఏమిటి?", "async function లో ఎవరూ catch చేయని error కి ఏమవుతుంది?"),
   ("How do you wait for something slow in JavaScript?",
    "JavaScript में किसी धीमे काम का इंतज़ार कैसे करते हैं?",
    "JavaScript లో నెమ్మదైన పని కోసం ఎలా ఎదురుచూస్తారు?"))
_q("javascript", "js-scope", 1, "closure scope var let const hoisting this",
   ("What is a closure, and where have you used one?", "How do let and var behave differently inside a loop?"),
   ("Closure क्या होता है, और आपने इसे कहाँ इस्तेमाल किया है?", "Loop के अंदर let और var का व्यवहार कैसे अलग है?"),
   ("closure అంటే ఏమిటి, దాన్ని ఎక్కడ వాడారు?", "loop లోపల let, var ప్రవర్తన ఎలా వేరుగా ఉంటుంది?"),
   ("How can a function remember a value after it has finished?",
    "Function खत्म होने के बाद भी कोई value कैसे याद रख सकता है?",
    "function పూర్తయ్యాక కూడా ఒక value ని ఎలా గుర్తుంచుకుంటుంది?"))
_q("javascript", "js-block", 2, "event loop blocking cpu worker stream profile latency",
   ("A Node.js server stops responding under load although memory is fine. What could be wrong?", "How would you move heavy work off the event loop?"),
   ("Node.js server load पर जवाब देना बंद कर देता है, memory ठीक है। क्या गड़बड़ हो सकती है?", "भारी काम को event loop से कैसे हटाएँगे?"),
   ("Node.js server load లో స్పందించడం ఆగిపోతోంది, memory బాగానే ఉంది. ఏం తప్పు కావచ్చు?", "బరువైన పనిని event loop నుంచి ఎలా తీస్తారు?"),
   ("Why would a Node.js server freeze when it is busy?",
    "व्यस्त होने पर Node.js server क्यों अटक जाता है?",
    "బిజీగా ఉన్నప్పుడు Node.js server ఎందుకు ఆగిపోతుంది?"))
_q("javascript", "js-leak", 3, "memory leak heap snapshot listener timer cache closure",
   ("A Node.js process uses more memory every hour. How do you find the leak?", "Which everyday coding mistakes cause this?"),
   ("Node.js process हर घंटे ज़्यादा memory लेता जा रहा है। Leak कैसे ढूँढेंगे?", "किन आम coding गलतियों से ऐसा होता है?"),
   ("Node.js process ప్రతి గంటకీ ఎక్కువ memory వాడుతోంది. leak ఎలా కనుక్కుంటారు?", "ఏ సాధారణ coding తప్పుల వల్ల ఇలా జరుగుతుంది?"),
   ("Memory keeps growing. How would you find what is holding it?",
    "Memory बढ़ती जा रही है। कौन पकड़े बैठा है, कैसे पता करेंगे?",
    "memory పెరుగుతూనే ఉంది. ఏది పట్టుకుందో ఎలా కనుక్కుంటారు?"))

# --- Web: React, HTML and web servers ----------------------------------------------------------- #
_q("web", "web-status", 1, "status code 404 500 log browser network tab server",
   ("A web page shows an error to users. How do you find out whether the problem is in the browser or on the server?", "What is the difference between a 500 and a 502?"),
   ("Web page users को error दिखा रहा है। Problem browser में है या server पर, कैसे पता करेंगे?", "500 और 502 में क्या फ़र्क है?"),
   ("web page users కి error చూపిస్తోంది. సమస్య browser లో ఉందా server లో ఉందా ఎలా తెలుసుకుంటారు?", "500, 502 మధ్య తేడా ఏమిటి?"),
   ("A website is broken. Where do you look first?",
    "Website टूटी हुई है। सबसे पहले कहाँ देखेंगे?",
    "website పని చేయడం లేదు. ముందుగా ఎక్కడ చూస్తారు?"))
_q("web", "web-state", 1, "component state props render hook key",
   ("How does data move between components in a front end you have built?", "Why might a component render again when you did not expect it?"),
   ("आपने जो front end बनाया, उसमें components के बीच data कैसे जाता है?", "Component बिना उम्मीद के दोबारा render क्यों हो सकता है?"),
   ("మీరు కట్టిన front end లో components మధ్య data ఎలా వెళ్తుంది?", "component అనుకోకుండా మళ్ళీ ఎందుకు render కావచ్చు?"),
   ("How does one part of a page share information with another?",
    "Page का एक हिस्सा दूसरे से जानकारी कैसे बाँटता है?",
    "page లో ఒక భాగం మరో భాగానికి సమాచారం ఎలా ఇస్తుంది?"))
_q("web", "web-slow", 2, "cache compress image bundle lazy cdn request",
   ("A page takes ten seconds to load. How do you make it faster?", "What would you measure before changing anything?"),
   ("Page load होने में दस सेकंड लगते हैं। आप उसे तेज़ कैसे करेंगे?", "कुछ बदलने से पहले आप क्या measure करेंगे?"),
   ("page load కావడానికి పది సెకన్లు పడుతోంది. ఎలా వేగం చేస్తారు?", "ఏదైనా మార్చే ముందు ఏం కొలుస్తారు?"),
   ("A website feels slow. What would you try?",
    "Website धीमी लगती है। क्या try करेंगे?",
    "website నెమ్మదిగా ఉంది. ఏం ప్రయత్నిస్తారు?"))
_q("web", "web-secure", 3, "xss csrf https header input escape cookie",
   ("How do you protect a web application against cross-site scripting and request forgery?", "Where should a session token be kept, and why?"),
   ("Web application को cross-site scripting और request forgery से कैसे बचाएँगे?", "Session token कहाँ रखना चाहिए, और क्यों?"),
   ("web application ని cross-site scripting, request forgery నుంచి ఎలా కాపాడతారు?", "session token ఎక్కడ ఉంచాలి, ఎందుకు?"),
   ("What are common ways a website gets attacked, and how do you stop them?",
    "Website पर आम हमले कौन से हैं, और उन्हें कैसे रोकेंगे?",
    "website పై సాధారణ దాడులు ఏవి, ఎలా ఆపుతారు?"))

# --- AI, ML and prompts ------------------------------------------------------------------------- #
_q("aiml", "ai-overfit", 1, "overfitting training validation data regularization split",
   ("A model does very well in training and badly on new data. What is happening, and what do you do?", "How do you split data so the test result can be trusted?"),
   ("Model training में बहुत अच्छा है और नए data पर खराब। क्या हो रहा है, और आप क्या करेंगे?", "Data कैसे बाँटेंगे कि test result पर भरोसा हो?"),
   ("model training లో బాగా, కొత్త data మీద పేలవంగా ఉంది. ఏం జరుగుతోంది, ఏం చేస్తారు?", "test ఫలితాన్ని నమ్మాలంటే data ని ఎలా విభజిస్తారు?"),
   ("The model only works on data it has already seen. Why?",
    "Model सिर्फ़ देखे हुए data पर काम करता है। क्यों?",
    "model చూసిన data మీద మాత్రమే పని చేస్తోంది. ఎందుకు?"))
_q("aiml", "ai-prompt", 1, "prompt context example format instruction test output",
   ("A language model gives inconsistent answers for your task. How do you improve the prompt?", "How do you know the new prompt is actually better?"),
   ("Language model आपके काम पर अलग-अलग तरह के जवाब देता है। Prompt कैसे सुधारेंगे?", "नया prompt सच में बेहतर है, यह कैसे जानेंगे?"),
   ("language model మీ పనికి ఒక్కోసారి ఒక్కోలా జవాబిస్తోంది. prompt ని ఎలా మెరుగుపరుస్తారు?", "కొత్త prompt నిజంగా మెరుగని ఎలా తెలుసుకుంటారు?"),
   ("How do you write instructions so a model answers the way you want?",
    "Model आपकी तरह जवाब दे, इसके लिए instructions कैसे लिखेंगे?",
    "model మీరు కోరినట్టు జవాబివ్వాలంటే instructions ఎలా రాస్తారు?"))
_q("aiml", "ai-rag", 2, "retrieval embedding vector chunk grounding hallucination source",
   ("How would you build an assistant that answers from your company's own documents?", "It still makes things up sometimes. What do you change?"),
   ("Company के अपने documents से जवाब देने वाला assistant आप कैसे बनाएँगे?", "वह कभी-कभी अब भी मनगढ़ंत बोलता है। आप क्या बदलेंगे?"),
   ("company సొంత documents నుంచి జవాబిచ్చే assistant ని ఎలా కడతారు?", "అది ఇంకా అప్పుడప్పుడు కల్పించి చెబుతోంది. ఏం మారుస్తారు?"),
   ("How can a model answer questions about documents it was not trained on?",
    "जिन documents पर train नहीं हुआ, उन पर model कैसे जवाब दे सकता है?",
    "train కాని documents గురించి model ఎలా జవాబివ్వగలదు?"))
_q("aiml", "ai-drift", 3, "monitor drift accuracy retrain pipeline latency feedback rollback",
   ("A model in production slowly gets worse. How do you notice it and what do you do?", "What would make you roll back to the older model?"),
   ("Production का model धीरे-धीरे खराब हो रहा है। आप इसे कैसे पकड़ेंगे और क्या करेंगे?", "पुराने model पर वापस कब जाएँगे?"),
   ("production లో model క్రమంగా క్షీణిస్తోంది. ఎలా గమనిస్తారు, ఏం చేస్తారు?", "పాత model కి ఎప్పుడు తిరిగి వెళ్తారు?"),
   ("How do you keep checking that a live model is still good?",
    "चालू model अब भी अच्छा है, यह कैसे जाँचते रहेंगे?",
    "నడుస్తున్న model ఇంకా బాగుందని ఎలా చూస్తూ ఉంటారు?"))

# --- Data science and analytics ----------------------------------------------------------------- #
_q("datascience", "ds-clean", 1, "missing outlier duplicate clean distribution check",
   ("You receive a new dataset with gaps and odd values. What do you do before analysing it?", "When is it right to remove an outlier?"),
   ("आपको नया dataset मिला जिसमें खाली जगहें और अजीब values हैं। Analysis से पहले क्या करेंगे?", "Outlier को हटाना कब सही है?"),
   ("ఖాళీలు, వింత values ఉన్న కొత్త dataset వచ్చింది. analysis ముందు ఏం చేస్తారు?", "outlier ని తీసేయడం ఎప్పుడు సరైనది?"),
   ("How do you clean up messy data?",
    "गंदे data को कैसे साफ़ करते हैं?",
    "చిందరవందర data ని ఎలా శుభ్రం చేస్తారు?"))
_q("datascience", "ds-average", 1, "mean median distribution skew percentile",
   ("When would you report the median rather than the average?", "Which chart would show that the data is skewed?"),
   ("आप average की जगह median कब बताएँगे?", "Data skewed है, यह कौन सा chart दिखाएगा?"),
   ("average బదులు median ఎప్పుడు చెబుతారు?", "data skewed గా ఉందని ఏ chart చూపిస్తుంది?"),
   ("What is the difference between the mean and the median?",
    "Mean और median में क्या फ़र्क है?",
    "mean, median మధ్య తేడా ఏమిటి?"))
_q("datascience", "ds-cause", 2, "correlation causation experiment ab test confounder sample",
   ("Sales went up after a change. How do you tell whether the change caused it?", "What would make an experiment's result untrustworthy?"),
   ("एक बदलाव के बाद sales बढ़ी। बदलाव की वजह से बढ़ी या नहीं, कैसे पता करेंगे?", "किस वजह से experiment के result पर भरोसा नहीं किया जा सकता?"),
   ("ఒక మార్పు తర్వాత sales పెరిగాయి. ఆ మార్పు వల్లేనా అని ఎలా తెలుసుకుంటారు?", "experiment ఫలితాన్ని ఏది నమ్మలేనిదిగా చేస్తుంది?"),
   ("Two things changed together. Does one cause the other? How would you check?",
    "दो चीज़ें साथ बदलीं। क्या एक की वजह से दूसरी? कैसे check करेंगे?",
    "రెండు విషయాలు కలిసి మారాయి. ఒకటి మరోదానికి కారణమా? ఎలా check చేస్తారు?"))
_q("datascience", "ds-explain", 3, "stakeholder dashboard metric explain decision uncertainty",
   ("Your analysis contradicts what a manager expected. How do you present it?", "How do you show how uncertain the result is?"),
   ("आपका analysis manager की उम्मीद के उलट है। आप इसे कैसे रखेंगे?", "Result कितना पक्का नहीं है, यह कैसे दिखाएँगे?"),
   ("మీ analysis manager ఊహించిన దానికి వ్యతిరేకంగా ఉంది. ఎలా చెబుతారు?", "ఫలితంలో ఎంత అనిశ్చితి ఉందో ఎలా చూపిస్తారు?"),
   ("How do you explain an unwelcome result?",
    "न पसंद आने वाला result कैसे समझाएँगे?",
    "నచ్చని ఫలితాన్ని ఎలా వివరిస్తారు?"))

# --- Oracle PeopleSoft -------------------------------------------------------------------------- #
_q("peoplesoft", "ps-arch", 1, "web server application server process scheduler database pia",
   ("Can you describe the parts of a PeopleSoft system and what each one does?", "A page does not load. Which part do you check first?"),
   ("PeopleSoft system के हिस्से और हर हिस्से का काम बताइए।", "कोई page load नहीं हो रहा। पहले कौन सा हिस्सा check करेंगे?"),
   ("PeopleSoft system లోని భాగాలు, ఒక్కొక్కటి ఏం చేస్తుందో చెప్పండి.", "ఒక page load కావడం లేదు. ముందుగా ఏ భాగం check చేస్తారు?"),
   ("What are the main servers in PeopleSoft?",
    "PeopleSoft के मुख्य servers कौन से हैं?",
    "PeopleSoft లో ముఖ్యమైన servers ఏవి?"))
_q("peoplesoft", "ps-process", 1, "process scheduler queued log trace app engine",
   ("A batch process stays in Queued status. How do you troubleshoot it?", "It runs but ends in No Success. Where do you look?"),
   ("Batch process Queued status में अटका है। आप troubleshoot कैसे करेंगे?", "वह चलता है पर No Success पर खत्म होता है। कहाँ देखेंगे?"),
   ("batch process Queued status లో ఆగిపోయింది. ఎలా troubleshoot చేస్తారు?", "అది నడుస్తుంది కానీ No Success తో ముగుస్తోంది. ఎక్కడ చూస్తారు?"),
   ("A scheduled job does not run. What do you check?",
    "Scheduled job नहीं चल रहा। क्या check करेंगे?",
    "scheduled job నడవడం లేదు. ఏం check చేస్తారు?"))
_q("peoplesoft", "ps-security", 2, "role permission list user profile access",
   ("A user cannot see a page they need. How does PeopleSoft security decide that, and how do you fix it?", "Why not simply give them an administrator role?"),
   ("User को ज़रूरी page नहीं दिख रहा। PeopleSoft security यह कैसे तय करती है, और आप कैसे ठीक करेंगे?", "उसे सीधे administrator role क्यों न दे दें?"),
   ("user కి కావలసిన page కనిపించడం లేదు. PeopleSoft security దాన్ని ఎలా నిర్ణయిస్తుంది, ఎలా సరిచేస్తారు?", "నేరుగా administrator role ఎందుకు ఇవ్వకూడదు?"),
   ("How is access to a PeopleSoft page given?",
    "PeopleSoft page का access कैसे दिया जाता है?",
    "PeopleSoft page access ఎలా ఇస్తారు?"))
_q("peoplesoft", "ps-migrate", 3, "app designer project migration patch test backup compare",
   ("How do you move a customisation from development to production safely?", "A patch overwrites a customisation. How do you prevent that?"),
   ("Customisation को development से production में सुरक्षित कैसे ले जाएँगे?", "Patch से customisation overwrite न हो, इसके लिए क्या करेंगे?"),
   ("customisation ని development నుంచి production కి భద్రంగా ఎలా తీసుకెళ్తారు?", "patch customisation ని overwrite చేయకుండా ఎలా ఆపుతారు?"),
   ("How do you release a change in PeopleSoft?",
    "PeopleSoft में change कैसे release करेंगे?",
    "PeopleSoft లో మార్పును ఎలా release చేస్తారు?"))

# --- SQLite ------------------------------------------------------------------------------------- #
_q("sqlite", "sl-fit", 1, "file embedded server library concurrency writer local",
   ("When is SQLite a good choice, and when would you move to a database server?", "What is the first sign that an application has outgrown SQLite?"),
   ("SQLite कब अच्छा विकल्प है, और कब आप database server पर जाएँगे?", "Application SQLite से बड़ा हो गया है, इसका पहला संकेत क्या होता है?"),
   ("SQLite ఎప్పుడు మంచి ఎంపిక, ఎప్పుడు database server కి మారతారు?", "application కి SQLite సరిపోవడం లేదని మొదట ఎలా తెలుస్తుంది?"),
   ("How is SQLite different from a database server?",
    "SQLite और database server में क्या फ़र्क है?",
    "SQLite కి database server కి తేడా ఏమిటి?"))
_q("sqlite", "sl-locked", 1, "lock writer transaction wal busy timeout commit",
   ("An application reports that the database is locked. What causes that, and how do you fix it?", "How would a busy timeout help, and when would it not?"),
   ("Application कहती है database is locked. ऐसा क्यों होता है, और आप कैसे ठीक करेंगे?", "Busy timeout से कब मदद मिलेगी, और कब नहीं?"),
   ("application database is locked అని చెబుతోంది. ఎందుకు జరుగుతుంది, ఎలా సరిచేస్తారు?", "busy timeout ఎప్పుడు సహాయపడుతుంది, ఎప్పుడు పడదు?"),
   ("Why can a write be blocked in SQLite?",
    "SQLite में write क्यों रुक जाता है?",
    "SQLite లో write ఎందుకు ఆగిపోతుంది?"))
_q("sqlite", "sl-wal", 2, "wal journal reader writer checkpoint file",
   ("What changes when you turn on write-ahead logging in SQLite?", "The WAL file keeps growing. What would you look for?"),
   ("SQLite में write-ahead logging चालू करने से क्या बदलता है?", "WAL file बढ़ती ही जा रही है। आप क्या देखेंगे?"),
   ("SQLite లో write-ahead logging ఆన్ చేస్తే ఏం మారుతుంది?", "WAL file పెరుగుతూనే ఉంది. ఏం చూస్తారు?"),
   ("What is the WAL mode for?",
    "WAL mode किस काम का है?",
    "WAL mode దేనికి?"))
_q("sqlite", "sl-index", 2, "index explain query plan scan column search",
   ("A query on a large SQLite table is slow. How do you find out why and fix it?", "How would you confirm that the query really uses your index?"),
   ("SQLite की बड़ी table पर query धीमी है। वजह कैसे ढूँढेंगे और कैसे ठीक करेंगे?", "Query सच में आपका index इस्तेमाल कर रही है, यह कैसे पक्का करेंगे?"),
   ("SQLite లో పెద్ద table పై query నెమ్మదిగా ఉంది. కారణం ఎలా కనుక్కుని సరిచేస్తారు?", "query నిజంగా మీ index ని వాడుతోందని ఎలా నిర్ధారిస్తారు?"),
   ("How do you make a slow query faster?",
    "धीमी query को तेज़ कैसे करेंगे?",
    "నెమ్మదైన query ని ఎలా వేగం చేస్తారు?"))
_q("sqlite", "sl-backup", 2, "backup vacuum copy snapshot transaction consistent restore",
   ("How do you back up a SQLite database while the application is still writing to it?", "Why can simply copying the file give you a broken backup?"),
   ("Application लिख रही हो तब भी SQLite database का backup कैसे लेंगे?", "सिर्फ़ file copy करने से backup खराब क्यों हो सकता है?"),
   ("application రాస్తుండగానే SQLite database backup ఎలా తీస్తారు?", "file ని కేవలం copy చేస్తే backup ఎందుకు పాడవవచ్చు?"),
   ("How do you take a safe copy of a SQLite database?",
    "SQLite database की सुरक्षित copy कैसे लेंगे?",
    "SQLite database భద్రమైన copy ఎలా తీస్తారు?"))
_q("sqlite", "sl-types", 1, "type affinity integer text constraint foreign key strict pragma",
   ("How does SQLite treat column types, and how can that surprise you?", "Foreign keys are declared but bad rows still get in. Why?"),
   ("SQLite column types को कैसे मानता है, और इससे क्या हैरानी हो सकती है?", "Foreign keys लिखी हैं, फिर भी गलत rows आ जाती हैं। क्यों?"),
   ("SQLite column types ని ఎలా చూస్తుంది, దాని వల్ల ఏ ఆశ్చర్యం రావచ్చు?", "foreign keys ఉన్నా తప్పు rows వస్తున్నాయి. ఎందుకు?"),
   ("Can you put text into a number column in SQLite?",
    "SQLite में number वाले column में text डाल सकते हैं?",
    "SQLite లో number column లో text పెట్టవచ్చా?"))
_q("sqlite", "sl-corrupt", 3, "corrupt integrity check recover backup journal disk",
   ("A SQLite database reports that its disk image is malformed. What do you do?", "What kinds of things corrupt a SQLite file in the first place?"),
   ("SQLite database disk image is malformed बता रहा है। आप क्या करेंगे?", "SQLite file किन वजहों से corrupt होती है?"),
   ("SQLite database disk image is malformed అంటోంది. ఏం చేస్తారు?", "SQLite file అసలు ఏ కారణాల వల్ల corrupt అవుతుంది?"),
   ("The database file is damaged. What is your first step?",
    "Database file खराब हो गई है। पहला कदम क्या होगा?",
    "database file పాడైంది. మొదటి అడుగు ఏమిటి?"))

# --- OpenStack ---------------------------------------------------------------------------------- #
_q("openstack", "os-services", 1, "nova neutron cinder glance keystone swift service api",
   ("Which OpenStack services are involved when you launch an instance, and what does each one do?", "If the launch fails, how do you find which service failed?"),
   ("Instance launch करते समय OpenStack की कौन सी services काम करती हैं, और हर एक क्या करती है?", "Launch fail हो जाए, तो कौन सी service fail हुई, यह कैसे पता करेंगे?"),
   ("instance launch చేసేటప్పుడు OpenStack లో ఏ services పని చేస్తాయి, ఒక్కొక్కటి ఏం చేస్తుంది?", "launch fail అయితే ఏ service fail అయిందో ఎలా కనుక్కుంటారు?"),
   ("What do Nova and Neutron do?",
    "Nova और Neutron क्या करते हैं?",
    "Nova, Neutron ఏం చేస్తాయి?"))
_q("openstack", "os-error", 1, "nova scheduler compute log host quota flavor show",
   ("An instance goes into the error state right after you create it. How do you troubleshoot it?", "The message says no valid host was found. What do you check?"),
   ("Instance बनते ही error state में चला जाता है। आप troubleshoot कैसे करेंगे?", "Message में no valid host लिखा है। क्या check करेंगे?"),
   ("instance create చేయగానే error state లోకి వెళ్తోంది. ఎలా troubleshoot చేస్తారు?", "no valid host అని message వస్తోంది. ఏం check చేస్తారు?"),
   ("A new virtual machine fails to start. Where do you look?",
    "नई virtual machine start नहीं हो रही। कहाँ देखेंगे?",
    "కొత్త virtual machine start కావడం లేదు. ఎక్కడ చూస్తారు?"))
_q("openstack", "os-net", 2, "neutron security group floating ip router port subnet metadata",
   ("An instance is running but you cannot reach it over SSH. What do you check in OpenStack?", "It has a floating address and still does not answer. What next?"),
   ("Instance चल रहा है पर SSH से नहीं पहुँच पा रहे। OpenStack में क्या check करेंगे?", "Floating address होने पर भी जवाब नहीं मिलता। आगे क्या?"),
   ("instance నడుస్తోంది కానీ SSH తో చేరలేకపోతున్నారు. OpenStack లో ఏం check చేస్తారు?", "floating address ఉన్నా స్పందన లేదు. తర్వాత ఏమిటి?"),
   ("You cannot log in to a new instance. Why?",
    "नए instance में login नहीं हो रहा। क्यों?",
    "కొత్త instance కి login కావడం లేదు. ఎందుకు?"))
_q("openstack", "os-volume", 2, "cinder volume attach detach backend iscsi ceph state log",
   ("A volume is stuck in attaching. How do you work out what went wrong?", "Why is it risky to reset the volume's state by hand?"),
   ("Volume attaching पर अटका है। क्या गड़बड़ हुई, कैसे पता करेंगे?", "Volume की state हाथ से reset करना जोखिम भरा क्यों है?"),
   ("volume attaching లో ఆగిపోయింది. ఏం తప్పు జరిగిందో ఎలా కనుక్కుంటారు?", "volume state ని చేతితో reset చేయడం ఎందుకు ప్రమాదకరం?"),
   ("A disk will not attach to an instance. What do you check?",
    "Disk instance से attach नहीं हो रही। क्या check करेंगे?",
    "disk instance కి attach కావడం లేదు. ఏం check చేస్తారు?"))
_q("openstack", "os-keystone", 1, "keystone project role user token policy quota endpoint",
   ("How do projects, users and roles fit together in OpenStack?", "A user gets a permission error in one project only. What do you check?"),
   ("OpenStack में projects, users और roles आपस में कैसे जुड़ते हैं?", "User को सिर्फ़ एक project में permission error आता है। क्या check करेंगे?"),
   ("OpenStack లో projects, users, roles ఒకదానితో ఒకటి ఎలా కలుస్తాయి?", "user కి ఒక project లో మాత్రమే permission error వస్తోంది. ఏం check చేస్తారు?"),
   ("How do you give someone access to a project?",
    "किसी को project का access कैसे देंगे?",
    "ఒకరికి project access ఎలా ఇస్తారు?"))
_q("openstack", "os-migrate", 2, "live migrate evacuate compute host maintenance shared storage disable",
   ("You need to take a compute host down for maintenance. How do you move its instances safely?", "How is evacuating a dead host different from a live migration?"),
   ("Maintenance के लिए एक compute host बंद करना है। उसके instances सुरक्षित कैसे हटाएँगे?", "बंद पड़े host को evacuate करना live migration से कैसे अलग है?"),
   ("maintenance కోసం ఒక compute host ఆపాలి. దాని instances ని భద్రంగా ఎలా తరలిస్తారు?", "పడిపోయిన host ని evacuate చేయడం live migration కంటే ఎలా వేరు?"),
   ("How do you empty a host before repairing it?",
    "Repair से पहले host खाली कैसे करेंगे?",
    "repair కి ముందు host ని ఎలా ఖాళీ చేస్తారు?"))
_q("openstack", "os-control", 3, "rabbitmq database galera haproxy api cluster quorum log",
   ("The OpenStack APIs have become slow and some requests time out. Where do you look on the control plane?", "How would a problem in the message queue show itself?"),
   ("OpenStack APIs धीमी हो गई हैं और कुछ requests time out हो रही हैं। Control plane पर कहाँ देखेंगे?", "Message queue की problem कैसे नज़र आएगी?"),
   ("OpenStack APIs నెమ్మదిగా అయ్యాయి, కొన్ని requests time out అవుతున్నాయి. control plane లో ఎక్కడ చూస్తారు?", "message queue సమస్య ఎలా బయటపడుతుంది?"),
   ("The cloud's own services are slow. What do you check first?",
    "Cloud की अपनी services धीमी हैं। सबसे पहले क्या check करेंगे?",
    "cloud స్వంత services నెమ్మదిగా ఉన్నాయి. ముందుగా ఏం check చేస్తారు?"))
