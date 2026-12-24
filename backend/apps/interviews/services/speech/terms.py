"""English technical words as they are written in Telugu and Devanagari.

Used two ways: the Telugu voice cannot read Latin script, so words are transliterated before synthesis; and the Hindi and
Telugu recognisers write English terms in their own script, so they are mapped back before keyword grading.
(The Hindi voice reads Latin script itself.)
"""

from __future__ import annotations

import re

# english:telugu:hindi  (alternative spellings after "/")
_TABLE = """
access:యాక్సెస్:एक्सेस
address:అడ్రస్:एड्रेस
admin:అడ్మిన్:एडमिन
alert:అలర్ట్:अलर्ट
alerts:అలర్ట్స్:अलर्ट्स
all:ఆల్:ऑल
ansible:యాన్సిబుల్:ऐनसिबल/एंसिबल
application:అప్లికేషన్:एप्लीकेशन/एप्लिकेशन
artifact:ఆర్టిఫాక్ట్:आर्टिफैक्ट
audit:ఆడిట్:ऑडिट
auto:ఆటో:ऑटो
aws:ఏ డబ్ల్యూ ఎస్:ए डब्ल्यू एस
azure:అజూర్:अज़्योर/एज़्योर
backend:బ్యాకెండ్:बैकएंड
backup:బ్యాకప్:बैकअप
balancer:బ్యాలెన్సర్:बैलेंसर
bash:బాష్:बैश
best:బెస్ట్:बेस्ट
bill:బిల్:बिल
boot:బూట్:बूट
branch:బ్రాంచ్:ब्रांच
browser:బ్రౌజర్:ब्राउज़र
build:బిల్డ్:बिल्ड
cache:క్యాష్:कैश
capture:క్యాప్చర్:कैप्चर
chmod:సీహెచ్ మోడ్:सीएच मोड
chown:సీహెచ్ ఓన్:सीएच ओन
ci/cd:సీఐ సీడీ:सीआई सीडी
cloud:క్లౌడ్:क्लाउड
cluster:క్లస్టర్:क्लस्टर
code:కోడ్:कोड
command:కమాండ్:कमांड
commit:కమిట్:कमिट
config:కాన్ఫిగ్:कॉन्फिग
conflict:కాన్‌ఫ్లిక్ట్:कॉन्फ्लिक्ट
connection:కనెక్షన్:कनेक्शन
console:కన్సోల్:कंसोल
container:కంటైనర్:कंटेनर
containers:కంటైనర్లు:कंटेनर्स
copy:కాపీ:कॉपी
cpu:సీపీయూ:सीपीयू
crashloopbackoff:క్రాష్ లూప్ బ్యాక్ ఆఫ్:क्रैश लूप बैक ऑफ
create:క్రియేట్:क्रिएट
data:డేటా:डेटा
database:డేటాబేస్:डेटाबेस
debug:డీబగ్:डीबग
delete:డిలీట్:डिलीट
dependency:డిపెండెన్సీ:डिपेंडेंसी
deploy:డిప్లాయ్:डिप्लॉय
deployment:డిప్లాయ్‌మెంట్:डिप्लॉयमेंट
describe:డిస్క్రైబ్:डिस्क्राइब
design:డిజైన్:डिज़ाइन
destroy:డిస్ట్రాయ్:डिस्ट्रॉय
devops:డెవ్ ఆప్స్:डेवऑप्स/डेव ऑप्स
df:డీ ఎఫ్:डी एफ
dictionary:డిక్షనరీ:डिक्शनरी
dig:డిగ్:डिग
disk:డిస్క్:डिस्क
dmesg:డీ మెస్గ్:डी मेस्ग
dns:డీఎన్ఎస్:डीएनएस
docker:డాకర్:डॉकर/डोकर
dockerfile:డాకర్ ఫైల్:डॉकरफाइल/डॉकर फाइल
download:డౌన్‌లోడ్:डाउनलोड
downtime:డౌన్‌టైమ్:डाउनटाइम
du:డీ యూ:डी यू
encrypt:ఎన్‌క్రిప్ట్:एन्क्रिप्ट
endpoints:ఎండ్‌పాయింట్స్:एंडपॉइंट्स
enter:ఎంటర్:एंटर
environment:ఎన్విరాన్‌మెంట్:एनवायरनमेंट
error:ఎర్రర్:एरर
errors:ఎర్రర్స్:एरर्स
events:ఈవెంట్స్:इवेंट्स
evidence:ఎవిడెన్స్:एविडेंस
example:ఎగ్జాంపుల్:एग्ज़ाम्पल
exit:ఎగ్జిట్:एग्ज़िट
fail:ఫెయిల్:फेल
failure:ఫెయిల్యూర్:फेलियर
feedback:ఫీడ్‌బ్యాక్:फीडबैक
file:ఫైల్:फाइल/फ़ाइल
firewall:ఫైర్‌వాల్:फायरवॉल
full:ఫుల్:फुल
gateway:గేట్‌వే:गेटवे
gb:జీబీ:जीबी
git:గిట్:गिट
grafana:గ్రఫానా:ग्राफाना
group:గ్రూప్:ग्रुप
handle:హ్యాండిల్:हैंडल
history:హిస్టరీ:हिस्ट्री
idempotent:ఐడెంపోటెంట్:आइडेमपोटेंट
image:ఇమేజ్:इमेज
import:ఇంపోర్ట్:इम्पोर्ट
index:ఇండెక్స్:इंडेक्स
infrastructure:ఇన్‌ఫ్రాస్ట్రక్చర్:इंफ्रास्ट्रक्चर
inode:ఐనోడ్:आइनोड
inspect:ఇన్‌స్పెక్ట్:इंस्पेक्ट
instructions:ఇన్‌స్ట్రక్షన్స్:इंस्ट्रक्शंस
internet:ఇంటర్నెట్:इंटरनेट
interview:ఇంటర్వ్యూ:इंटरव्यू
ip:ఐపీ:आईपी
item:ఐటమ్:आइटम
jenkins:జెంకిన్స్:जेनकिंस
journalctl:జర్నల్ సీటీఎల్:जर्नल सीटीएल
kernel:కెర్నల్:कर्नल
key:కీ:की
kill:కిల్:किल
kubernetes:కుబర్నెటీస్:कुबेरनेटीज़/कुबरनेटीज/कुबेरनेट्स
latency:లేటెన్సీ:लेटेंसी
least:లీస్ట్:लीस्ट
limits:లిమిట్స్:लिमिट्स
linux:లినక్స్:लिनक्स
list:లిస్ట్:लिस्ट
load:లోడ్:लोड
lock:లాక్:लॉक
log:లాగ్:लॉग
logs:లాగ్స్:लॉग्स
lsof:ఎల్ ఎస్ ఓ ఎఫ్:एल एस ओ एफ
machine:మెషీన్:मशीन
main:మెయిన్:मेन
manage:మేనేజ్:मैनेज
memory:మెమరీ:मेमोरी
merge:మెర్జ్:मर्ज
metric:మెట్రిక్:मेट्रिक
module:మాడ్యూల్:मॉड्यूल
monitor:మానిటర్:मॉनिटर
monitoring:మానిటరింగ్:मॉनिटरिंग
nat:నాట్:नैट
network:నెట్‌వర్క్:नेटवर्क
node:నోడ్:नोड
office:ఆఫీస్:ऑफिस
organize:ఆర్గనైజ్:ऑर्गनाइज़
packet:ప్యాకెట్:पैकेट
page:పేజ్:पेज
passwords:పాస్‌వర్డ్స్:पासवर्ड्स
password:పాస్‌వర్డ్:पासवर्ड
pending:పెండింగ్:पेंडिंग
permission:పర్మిషన్:परमिशन
permissions:పర్మిషన్స్:परमिशंस
ping:పింగ్:पिंग
pipeline:పైప్‌లైన్:पाइपलाइन
plan:ప్లాన్:प्लान
playbook:ప్లేబుక్:प्लेबुक
playbooks:ప్లేబుక్స్:प्लेबुक्स
pod:పాడ్:पॉड/पोड
pods:పాడ్స్:पॉड्स
port:పోర్ట్:पोर्ट
postgres:పోస్ట్‌గ్రెస్:पोस्टग्रेस
practice:ప్రాక్టీస్:प्रैक्टिस
print:ప్రింట్:प्रिंट
private:ప్రైవేట్:प्राइवेट
privilege:ప్రివిలేజ్:प्रिविलेज
probe:ప్రోబ్:प्रोब
process:ప్రాసెస్:प्रोसेस
production:ప్రొడక్షన్:प्रोडक्शन
prometheus:ప్రోమీథియస్:प्रोमेथियस
public:పబ్లిక్:पब्लिक
push:పుష్:पुश
python:పైథాన్:पाइथन/पायथन
query:క్వెరీ:क्वेरी
readiness:రెడీనెస్:रेडीनेस
rebase:రీబేస్:रीबेस
reboot:రీబూట్:रीबूट
recover:రికవర్:रिकवर
refused:రిఫ్యూజ్డ్:रिफ्यूज़्ड
release:రిలీజ్:रिलीज़
replica:రెప్లికా:रेप्लिका
report:రిపోర్ట్:रिपोर्ट
requests:రిక్వెస్ట్స్:रिक्वेस्ट्स
resolve:రిజాల్వ్:रिज़ॉल्व
resource:రిసోర్స్:रिसोर्स
resources:రిసోర్సెస్:रिसोर्सेज
response:రెస్పాన్స్:रिस्पॉन्स
responses:రెస్పాన్సెస్:रिस्पॉन्सेज़
restart:రీస్టార్ట్:रीस्टार्ट
restore:రీస్టోర్:रिस्टोर
retry:రీట్రై:रीट्राई
revert:రివర్ట్:रिवर्ट
rewrite:రీరైట్:रीराइट
role:రోల్:रोल
rollback:రోల్‌బ్యాక్:रोलबैक
rollout:రోల్ అవుట్:रोलआउट
rotate:రొటేట్:रोटेट
route:రూట్:रूट
rules:రూల్స్:रूल्स
scan:స్కాన్:स्कैन
scheduling:షెడ్యూలింగ్:शेड्यूलिंग
script:స్క్రిప్ట్:स्क्रिप्ट
secret:సీక్రెట్:सीक्रेट
secrets:సీక్రెట్స్:सीक्रेट्स
secure:సెక్యూర్:सिक्योर
security:సెక్యూరిటీ:सिक्योरिटी
selector:సెలెక్టర్:सिलेक्टर
selinux:ఎస్ ఈ లినక్స్:एस ई लिनक्स
server:సర్వర్:सर्वर
servers:సర్వర్లు:सर्वर्स
service:సర్వీస్:सर्विस
setup:సెటప్:सेटअप
shared:షేర్డ్:शेयर्ड
shell:షెల్:शेल
site:సైట్:साइट
sql:ఎస్ క్యూ ఎల్:एस क्यू एल
ssh:ఎస్ ఎస్ హెచ్:एसएसएच
start:స్టార్ట్:स्टार्ट
state:స్టేట్:स्टेट
status:స్టేటస్:स्टेटस
subnet:సబ్‌నెట్:सबनेट
sudo:సూడో:सूडो
swap:స్వాప్:स्वैप
systemctl:సిస్టమ్ సీటీఎల్:सिस्टम सीटीएल
table:టేబుల్:टेबल
task:టాస్క్:टास्क
tcp:టీసీపీ:टीसीपी
team:టీమ్:टीम
terraform:టెర్రాఫార్మ్:टेराफॉर्म
test:టెస్ట్:टेस्ट
the:ద:द
threshold:థ్రెషోల్డ్:थ्रेशोल्ड
time:టైమ్:टाइम
timeout:టైమ్ అవుట్:टाइमआउट
tls:టీఎల్ఎస్:टीएलएस
tokens:టోకెన్స్:टोकन्स
traffic:ట్రాఫిక్:ट्रैफिक/ट्रैफ़िक
udp:యూడీపీ:यूडीपी
undo:అన్‌డూ:अनडू
update:అప్‌డేట్:अपडेट
updates:అప్‌డేట్స్:अपडेट्स
urgent:అర్జెంట్:अर्जेंट
user:యూజర్:यूज़र/यूजर
users:యూజర్స్:यूज़र्स
values:వాల్యూస్:वैल्यूज़
vault:వాల్ట్:वॉल्ट
version:వెర్షన్:वर्शन/वर्जन
virtual:వర్చువల్:वर्चुअल
volume:వాల్యూమ్:वॉल्यूम
web:వెబ్:वेब
website:వెబ్‌సైట్:वेबसाइट
"""

_TE: dict[str, str] = {}
_BACK: dict[str, str] = {}


def _fold(text: str) -> str:
    """Ignore spelling differences the recognisers commonly make."""
    return (text.replace("\u200c", "").replace("\u200d", "").replace("\u093c", "").replace("\u0901", "\u0902")
            .replace("ॉ", "ो").replace("ऑ", "ओ"))


for _line in _TABLE.strip().splitlines():
    _en, _te, _hi = _line.split(":")
    _TE[_en] = _te.split("/")[0]
    for _form in (*_te.split("/"), *_hi.split("/")):
        if len(_form) > 1 and _en not in ("the", "all", "key"):  # these collide with everyday words
            _BACK.setdefault(_fold(_form), _en)
_BACK_RE = re.compile("|".join(sorted(map(re.escape, _BACK), key=len, reverse=True)))


def to_latin(text: str) -> str:
    """Replace transliterated technical words with their English spelling."""
    return _BACK_RE.sub(lambda m: f" {_BACK[m.group()]} ", _fold(text or ""))


_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "ఏ బీ సీ డీ ఈ ఎఫ్ జీ హెచ్ ఐ జే కే ఎల్ ఎమ్ ఎన్ ఓ పీ క్యూ ఆర్ ఎస్ టీ యూ వీ డబ్ల్యూ ఎక్స్ వై జెడ్").split()))

_CONS = {"ch": "చ", "sh": "ష", "th": "థ", "ph": "ఫ", "kh": "ఖ", "gh": "ఘ", "dh": "ధ", "bh": "భ", "jh": "ఝ", "ck": "క", "ng": "ంగ",
         "b": "బ", "c": "క", "d": "డ", "f": "ఫ", "g": "గ", "h": "హ", "j": "జ", "k": "క", "l": "ల", "m": "మ", "n": "న", "p": "ప",
         "q": "క", "r": "ర", "s": "స", "t": "ట", "v": "వ", "w": "వ", "x": "క్స", "y": "య", "z": "జ"}
_VOWELS = {"aa": ("ఆ", "ా"), "ee": ("ఈ", "ీ"), "ii": ("ఈ", "ీ"), "oo": ("ఊ", "ూ"), "ai": ("ఐ", "ై"), "au": ("ఔ", "ౌ"),
           "a": ("అ", ""), "e": ("ఎ", "ె"), "i": ("ఇ", "ి"), "o": ("ఒ", "ొ"), "u": ("ఉ", "ు")}
_PART = re.compile("|".join(sorted([*_VOWELS, *_CONS], key=len, reverse=True)))


def _sound_out(word: str) -> str:
    """Rough Telugu spelling of a name or a word that is not in the table."""
    out, pending = [], False  # pending: the last thing written was a consonant awaiting its vowel
    for part in _PART.findall(word.lower()):
        if part in _VOWELS:
            out.append(_VOWELS[part][1 if pending else 0])
            pending = False
        else:
            if pending:
                out.append("్")
            out.append(_CONS[part])
            pending = True
    if pending:
        out.append("్")
    return "".join(out)


def _latin_word(match: re.Match) -> str:
    word = match.group()
    low = word.lower()
    if low in _TE:
        return _TE[low]
    if low.endswith("s") and low[:-1] in _TE:
        return _TE[low[:-1]] + "స్"
    if word.isupper() and len(word) <= 5:
        return " ".join(_LETTERS[c] for c in low if c in _LETTERS)
    return " ".join(_sound_out(p) for p in re.split(r"[^a-z]+", low) if p)


_ONES = "సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు పదమూడు పద్నాలుగు పదిహేను పదహారు పదిహేడు పద్దెనిమిది పంతొమ్మిది".split()
_TENS = {2: "ఇరవై", 3: "ముప్పై", 4: "నలభై", 5: "యాభై", 6: "అరవై", 7: "డెబ్బై", 8: "ఎనభై", 9: "తొంభై"}


def _number(match: re.Match) -> str:
    n = int(match.group())
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    return " ".join(_ONES[int(d)] for d in match.group())


def speakable(text: str, language: str) -> str:
    """Text the voice for ``language`` can actually pronounce."""
    if language != "te":
        return text
    text = re.sub(r"\bci\s*/\s*cd\b", "సీఐ సీడీ", text, flags=re.I)
    text = re.sub(r"\d{1,9}", _number, text)
    return re.sub(r"[A-Za-z]+", _latin_word, text)
