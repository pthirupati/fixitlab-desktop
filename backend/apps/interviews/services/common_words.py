"""Ordinary English (and office-speak) words: NOT evidence of technical knowledge.

Used by ``answer_match.rare_terms`` to find the words of an answer that are neither everyday
English nor in the question: those are the candidate's technical vocabulary, whatever the
technology, so a correct answer that uses words the topic lexicon has never seen still shows
specificity.  Words that are ordinary English but also technical (server, thread, cache, memory,
network, request, process, disk) are listed on purpose: they carry no signal on their own.

Plain data, stored as base words; ``answer_match.stem`` folds inflections.
"""

from __future__ import annotations

_RAW = """
able about above accept access accident accord account across act action active actual add address adjust admit adult
advance advantage advice affect afford after again against age agency agent ago agree ahead aim air all allow almost
alone along already also alter although always among amount analyse analyze and angry animal another answer any anyone
anything anyway apart appear apply approach area argue arm around arrange arrive art as ask asleep aspect assume at
attach attack attempt attend attention audience available average avoid aware away baby back bad bag balance ball bar
base basic basis be bear beat beautiful because become bed before begin behave behind believe belong below benefit
best better between beyond big bill bit black blame block blood blue board boat body book border born boss both bother
bottom box boy brain branch break bring broad brother brown budget build building burn business busy but buy by call
calm can cap car card care career careful carry case cash catch cause cell centre center certain chain chair chance
change channel chapter character charge cheap check child choice choose city claim class clean clear clearly clever
client close clothes cloud club coffee cold collect college colour color come comfort comment common company compare
complete complex concern condition confident connect consider constant contact contain content continue control cook
cool copy corner cost could count country couple course cover crazy create credit crew cross crowd cry culture cup
current customer cut daily damage dark data date day dead deal dear death decide deep defend degree delay deliver
demand depend describe design desk detail develop die difference different difficult dinner direct direction dirty
discuss disease distance do doctor document dog door double doubt down draft draw dream dress drink drive drop dry
due during duty each early earn earth ease easy eat edge education effect effort either else email employ empty end
enemy energy engage engine enjoy enough enter entire environment equal escape especially even evening event ever every
everyone everything exact exactly example excellent except exchange excited excuse exist expect expensive experience
explain express extra eye face fact fail fair fall false familiar family famous far farm fast fat father fault fear
feature feed feel few field fight figure file fill film final finally find fine finger finish fire firm first fish fit
fix flat floor flow fly focus follow food foot for force foreign forget form formal former forward free fresh friday
friend from front full fun function funny further future gain game gap garden gather general gentle get gift girl give
glad glass go goal gold good government grade great green ground group grow guard guess guest guide gun guy habit hair
half hall hand handle hang happen happy hard hate have he head health hear heart heat heavy hello help here hide high
hill history hit hold hole holiday home honest hope horse hospital host hot hotel hour house how however huge human
hundred hurry husband idea if ignore image imagine impact important improve in include income increase indeed
individual industry inform inside instead interest interested interesting introduce invite involve issue it item its
job join joke journey judge jump just keep key kid kill kind king kitchen knee knock know knowledge lack lady land
language large last late laugh law lay lead learn least leave left leg length less lesson let letter level lie life lift
light like likely limit line link list listen little live local lock long look lose loss lot love low lucky lunch
machine main major make man manage manager many map mark market marry master match material matter may maybe me meal
mean measure meat media medical meet meeting member memory mention mess message method middle might mile mind minute
miss mistake mix model modern moment monday money month mood more morning most mother mountain mouth move movie much
music must my name narrow nation natural nature near nearly necessary neck need neighbour never new news next nice
night no noise none normal north nose not note nothing notice now number nurse object obvious occasion of off offer
office officer often oil old on once one only open operate opinion opportunity option or order ordinary organise
organize other otherwise out outside over own owner pack page pain pair paper parent park part partner party pass past
path pay peace people per perfect perform period person phone pick picture piece place plan plant play please plenty
pocket point police policy poor popular position possible post pot pound power practice prefer prepare present president
press pressure pretty prevent price pride print private prize probably problem process produce product professional
program project promise proper protect proud prove provide public pull purpose push put quality quarter question quick
quiet quite race rain raise range rate rather reach read ready real realise realize really reason receive recent record
red reduce refer reflect refuse region regular relate relax release rely remain remember remind remove repeat reply
report represent request require research resource respect responsible rest result return reveal review rich ride right
ring rise risk river road rock role roll room round rule run safe sale same sample save say scene school science score
screen sea search season seat second secret section see seem sell send senior sense sentence separate series serious
serve service set settle several shake shall shape share sharp she sheet shift ship shirt shoe shoot shop short should
shoulder show shut sick side sign signal silly similar simple since sing single sister sit site situation size skill
skin sleep slow small smart smile smoke snow so social society soft solid solution some someone something sometimes son
song soon sorry sort sound source south space speak special speed spell spend spirit split sport spot spread spring
square staff stage stand standard star start state station stay step stick still stock stone stop store story straight
strange street stress strike strong structure student study stuff style subject succeed success such sudden suddenly
suggest suit summer sun sunday support suppose sure surprise surround sweet swim system table take talk tall task taste
tax tea teach team tear tell ten tend term terrible test than thank that the their them then theory there therefore
these they thing think third this those though thought thousand threat three through throw thursday ticket tie time
tired title to today together tomorrow tone tonight too tool top total touch toward town track trade train training
travel treat tree trip trouble true trust try tuesday turn twice two type ugly under understand unit unless until up
upon upset use used useful usual usually value variety various very view village visit voice wait wake walk wall want
war warm warn wash waste watch water way we weak wear weather wednesday week weekend weight welcome well west what
whatever when whenever where whether which while white who whole whom whose why wide wife will win wind window winter
wish with within without woman wonder wood word work worker world worry worth would write wrong yard year yes yesterday
yet you young your yourself
agree aim alert along approach approve arrange assign assist attend avoid backup balance basis behaviour belief better
bigger blame boost bring broken brought budget bug busy buy careful carefully careless cases catch certain challenge
chance changed charge chat clearly collaborate collaboration colleague colleagues commit communicate communication
company complain complete concrete confirm conflict consistent consult cooperate coordinate correct couple coverage
critical daily deadline decision deliver delivery department depend deploy detail determine develop developer
discipline discuss document drive duty effective efficient either emergency employee encourage ensure environment
escalate essential establish estimate evaluate eventually everyday evidence exactly excellent exercise expect
expertise facilitate factor failure familiar feedback fewer figure finish firstly flexible focus forward foundation
frequently fundamental generally genuinely goal guideline handle handling happen helpful highlight honest honestly
identify implement important improve include incident individual inform initiative input insight instead integrate
involve involved keen knowledge lead leader leadership leading learning listen manage management mentor mindset
monitor motivate necessary objective obviously ongoing operation organisation organization outcome overall ownership
particular passion patient perspective plan planning positive possible potential practical practice prioritise
prioritize proactive productive progress promote proper properly proposal provide quality quickly rapid rather
reasonable recommend regular relevant reliable repeatedly require requirement resolve responsibility responsible
reliable review robust routine satisfy scalable schedule seamless secondly senior sensible severe significant simply
situation skilled smooth solid solve solving specific stable stakeholder stakeholders standard steady strategy strength
strengthen strictly structured stuff successful sufficient suitable supportive sure sustain synergy systematic target
teamwork thorough thoroughly together tolerate transparent trust typical understand understanding unexpected
unfortunately update urgent useful valuable various version visible vision willing wonderful worker workload
absolutely amazing awesome basically cafeteria bowling beach birthday cinema concert cooking dinner football gym
holiday hobby movie music party pizza restaurant weekend vacation yoga garden hiking cycling pet dog cat kids
family coworker colleagues office culture lunch coffee snacks games trivia karaoke
"""

_RAW += """
using used making doing going being having getting taking giving coming looking working running trying keeping
align aligned compliant vital adopt adopted resilient resilience minimal minimum maximum platform platforms
security secure securely continuous continuously maintainable maintain maintenance prior dependable reliability
scalability efficiency effectiveness excellence innovative leverage leveraging holistic robustly proactively
commitment dedicated diligence diligent mindful mindset ecosystem landscape framework frameworks guidance
guidelines policies principle principles methodology methodologies approach approaches paradigm paradigms
strategic strategically tactical stakeholders deliverables milestone milestones roadmap alignment visibility
transparency accountable accountability culture cultural diverse inclusion inclusive agile lean waterfall
sprint sprints retrospective standup backlog ticket tickets process processes procedure procedures workflow
workflows efficient effective optimal optimise optimize optimisation streamline streamlined best practices
industry standards compliance governance audit audits auditing risk risks mitigation mitigate cautious careful
thoughtful thoughtfully methodical methodically systematically analysis analytical analyst consider considered
consideration considerations implications impact impacts outcome outcomes objective objectives priorities
network networks networking company companies enterprise organisation organisations organizational
wide width face faced facing times time timing tim
"""
COMMON: frozenset[str] = frozenset(_RAW.split())
