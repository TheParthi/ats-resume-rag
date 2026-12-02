"""
Find more company career boards (developer tool, not used at request time).

    venv\\Scripts\\python.exe -m app.board_discovery            # all providers
    venv\\Scripts\\python.exe -m app.board_discovery ats        # Greenhouse/Lever/Ashby/…
    venv\\Scripts\\python.exe -m app.board_discovery workday    # Workday tenants only

For every company in COMPANIES it guesses board slugs on each ATS (name, name without
spaces, name-with-hyphens, name + "india", name + "careers"), asks that ATS's public job
board API, and keeps a guess only when:
  - it answers with ≥ 1 job, and
  - the board really belongs to that company: the board's own company name matches
    (Greenhouse board name, Workable account name, Recruitee/SmartRecruiters
    company_name) — Lever and Ashby don't expose a name, so there the company name must
    appear in the job descriptions, and an Indian company ("in") must have ≥ 1 job
    located in India.
One board per company per provider (the one with the most jobs). Workday tenants are
found by asking the cxs JSON endpoint: a wrong tenant/cluster answers 422, the right
tenant with a wrong site answers 404, the right site answers 200 — then the tenant
must have India postings. Verified boards are MERGED into company_boards.json.

Politeness: ≤ 6 requests in flight, request timeouts, the app's plain User-Agent, and
≤ 2 requests/second to any one Workday tenant.
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import company_boards as cb
from .jobs import HEADERS, _error_text

WORKERS = 6
TIMEOUT = 10

# "Display name | kind [| extra slug, extra slug]" — kind "in" = Indian company (its
# board must show India jobs), "mnc" = global company with a big India centre.
COMPANIES = """
Razorpay | in | razorpaysoftwareprivatelimited
CRED | in | dreamplug, cred-club
Swiggy | in | bundltechnologies
Zomato | in | eternal
Blinkit | in | grofers
Zepto | in | kiranakart
Meesho | in | fashnear
PhonePe | in
Groww | in | nextbillion
Zerodha | in
Postman | in
BrowserStack | in
Freshworks | in
Chargebee | in
Hasura | in
Atlan | in
Juspay | in
Dream11 | in
Dream Sports | in
Ola | in | olacabs, ani-technologies
Ola Electric | in
Krutrim | in | olakrutrim
Paytm | in | one97
ShareChat | in | mohalla-tech, mohallatech
Moj | in
Unacademy | in | sorting-hat
upGrad | in
Physics Wallah | in | pw, pwlive
Licious | in | delightful-gourmet
Urban Company | in | urbanclap
Nykaa | in | fsn-ecommerce
Lenskart | in
Delhivery | in
Cars24 | in
Spinny | in
Acko | in | ackotech
Slice | in | sliceit, slice-fintech
Jupiter | in | jupiter-money, jupitermoney
Fi Money | in | epifi, fi
InMobi | in
Glance | in | glanceinmobi
Myntra | in
Flipkart | in
Udaan | in
BharatPe | in
Khatabook | in
Vedantu | in
Sprinklr | mnc
Druva | in
Icertis | in
Innovaccer | in
MindTickle | in
Darwinbox | in
LeadSquared | in
Whatfix | in
Uniphore | in
Zeta | in | zetaglobal, zeta-suite
Fractal | in | fractalanalytics, fractal-analytics
Tiger Analytics | in
Mu Sigma | in
LatentView | in | latentviewanalytics
Tredence | in
Sigmoid | in | sigmoidanalytics
Quantiphi | in
Thoughtworks | mnc
Publicis Sapient | mnc | sapient
Nagarro | mnc
EPAM | mnc | epamsystems
Globant | mnc
Persistent Systems | in | persistent
Zensar | in | zensartechnologies
Cyient | in
Coforge | in
Birlasoft | in
Mastek | in
Happiest Minds | in
Sonata Software | in
KPIT | in | kpittechnologies
Tata Elxsi | in
LTTS | in | ltts, lnttechnologyservices
Infogain | mnc
Virtusa | mnc
Movate | in
Sasken | in
HCLTech | in | hcl, hcltechnologies
Cognizant | mnc
Course5 Intelligence | in | course5i, course5
Axtria | in
ZS Associates | mnc | zs, zsassociates
Saama | in | saamatechnologies
Indegene | in
Evalueserve | in
Ugam | in
Lumiq | in
Polestar Solutions | in | polestarllp
Kanerika | in
Grid Dynamics | mnc
Endava | mnc
SoftServe | mnc
Luxoft | mnc
DataArt | mnc
Valtech | mnc
GlobalLogic | mnc
Synechron | mnc
Xoriant | in
Altimetrik | mnc
Talentica | in | talenticasoftware
ThoughtFocus | in
Encora | mnc
Apexon | mnc
Brillio | mnc
HashedIn | in
Tavant | in | tavanttechnologies
Qualitest | mnc
3Pillar Global | mnc | 3pillar
Kellton | in | kelltontech
Searce | in
CloudThat | in
Wingify | in | vwo
CleverTap | in
MoEngage | in
WebEngage | in
Netcore Cloud | in | netcore
Gupshup | in
Exotel | in
Ozonetel | in
Kaleyra | mnc
Route Mobile | in
Interakt | in
Wati | in | clare-ai, wati-io
Haptik | in
Yellow.ai | in | yellowmessenger, yellowai
Kore.ai | mnc | koreai
Observe.AI | in | observeai
Gnani.ai | in | gnani
Skit.ai | in | skit, vernacularai
Sarvam AI | in | sarvam
Avaamo | mnc
Leena AI | in | leenaai
Atomicwork | in
SpotDraft | in
Rocketlane | in
Sprinto | in
Scrut Automation | in | scrut
Zluri | in
Springworks | in
Keka | in | kekahr
Greytip | in | greythr
PeopleStrong | in
Kissflow | in
Zoho | in
Capillary Technologies | in | capillary, capillarytech
Unicommerce | in
Increff | in
Zenoti | in
Amagi | in
Vymo | in
Xoxoday | in
Signeasy | in
Zuddl | in
Airmeet | in
Hubilo | in
Facilio | in
Spyne | in | spyneai
SuperOps | in | superopsai
Docsumo | in
Nanonets | in
Servify | in
Toplyne | in
Fyle | in | fylehq
Mailmodo | in
Plivo | mnc
SigNoz | in
Middleware | in | middlewareio
Last9 | in
Hevo Data | in | hevo
Appsmith | in
ToolJet | in
DronaHQ | in
LambdaTest | in
Testsigma | in
HackerEarth | in
HackerRank | mnc
InterviewBit | in
Scaler | in | scaleracademy
GeeksforGeeks | in
Coding Ninjas | in
Newton School | in
Masai School | in | masai
AlmaBetter | in
Crio.Do | in | crio, criodo
Kalvium | in
Great Learning | in | greatlearning
Simplilearn | in
Eruditus | in
Emeritus | in
Leap Scholar | in | leapscholar, leap
Leverage Edu | in
Cuemath | in
Teachmint | in
LEAD School | in | leadschool, lead-group
Classplus | in
Testbook | in
Adda247 | in
Doubtnut | in
Seekho | in
Unstop | in
Pocket FM | in
Kuku FM | in
Pratilipi | in
STAGE | in | stage-ott, stageott
Dailyhunt | in | verse, versemedia
Josh | in | joshtalks
Inshorts | in
Times Internet | in | timesinternet
JioSaavn | in
Koo | in
Lokal | in | getlokalapp
DealShare | in
CityMall | in
Apna | in | apnaco
WorkIndia | in
Vahan | in
Awign | in
Taskmo | in
BetterPlace | in
Instahyre | in
Cutshort | in
MPL | in | mpl, galactus
Games24x7 | in
WinZO | in
Nazara | in | nazaratechnologies
Zupee | in
Gameskraft | in
Junglee Games | in
Octro | in
Moonfrog | in | moonfroglabs
SuperGaming | in
Loco | in | getloconow
Rooter | in
Head Digital Works | in | headdigitalworks, a23
Baazi Games | in | baazigames
Navi | in | navi-tech, navitechnologies
Jar | in | jar-app, jarapp
Niyo | in | niyosolutions
Uni Cards | in | uni, unicards
OneCard | in | fpltechnologies, getonecard
KreditBee | in
Moneyview | in | moneyview, whizdm
Lendingkart | in
Axio | in | capitalfloat
Indifi | in
FlexiLoans | in
ZestMoney | in
Simpl | in | getsimpl
Rupeek | in
Kissht | in
Fibe | in | earlysalary
InCred | in
Upstox | in
Dhan | in | dhanhq, raise
Angel One | in | angelone, angelbroking
5paisa | in
smallcase | in
Kuvera | in
INDmoney | in | indmoney, finzoom
ET Money | in
Scripbox | in
Wint Wealth | in | wintwealth
Stable Money | in | stablemoney
Sensibull | in
Setu | in
Decentro | in
M2P Fintech | in | m2p
Open Financial | in | open, bankopen
Cashfree Payments | in | cashfree
PayU | in | payuindia, payu-india
Pine Labs | in | pinelabs
Easebuzz | in
MobiKwik | in
Freecharge | in
OkCredit | in
Vyapar | in | vyaparapp
Instamojo | in
Dukaan | in | mydukaan
Shiprocket | in
Shadowfax | in
Ecom Express | in | ecomexpress
Xpressbees | in
Porter | in | theporter, porter-in
BlackBuck | in | zinka
Rivigo | in
Locus | in | locus-sh, locusai
FarEye | in
LogiNext | in
Shipsy | in
Pando | in | pando-ai
Cogoport | in
Ninjacart | in
DeHaat | in
Jumbotail | in
Zetwerk | in
Moglix | in
Infra.Market | in | inframarket
OfBusiness | in
Bizongo | in
Vegrow | in
Arya.ag | in | aryaag
Cropin | in
AgroStar | in
WayCool | in
Country Delight | in | countrydelight
FreshToHome | in
Rebel Foods | in | rebelfoods
Wakefit | in
Livspace | in
HomeLane | in
Design Cafe | in | designcafe
NoBroker | in
Square Yards | in | squareyards
CarDekho | in | girnarsoft
CarTrade | in
Droom | in
Park+ | in | parkplus
Ather Energy | in | atherenergy
Bounce | in | bounceshare
Yulu | in
BluSmart | in
Euler Motors | in
Simple Energy | in
River | in | rideriver
Ultraviolette | in
Log9 Materials | in | log9
Exponent Energy | in
Zypp Electric | in
Agnikul | in | agnikulcosmos
Skyroot Aerospace | in | skyroot
Pixxel | in
Dhruva Space | in
ideaForge | in
Detect Technologies | in
Ati Motors | in
CynLr | in
Qure.ai | in | qureai
Niramai | in
Tricog | in
Eka Care | in | ekacare
Even Healthcare | in | even
Pristyn Care | in | pristyncare
PharmEasy | in
Tata 1mg | in | 1mg, onemg
MediBuddy | in
HealthifyMe | in
cult.fit | in | curefit, cultfit
Ultrahuman | in
Plum | in | plumhq
Onsurity | in
Ditto Insurance | in | ditto, joinditto
Go Digit | in | godigit, digitinsurance
Policybazaar | in | pbfintech
Turtlemint | in
RenewBuy | in
InsuranceDekho | in
MakeMyTrip | in | mmt
EaseMyTrip | in
Cleartrip | in
redBus | in
ixigo | in
OYO | in | oyo
Treebo | in | treebohotels
FabHotels | in
FirstCry | in | brainbees
Pepperfry | in
Purplle | in
Honasa Consumer | in | mamaearth, honasa
boAt | in | boat-lifestyle, imagine-marketing
SUGAR Cosmetics | in | sugarcosmetics
Bewakoof | in
Snapdeal | in
IndiaMART | in
Justdial | in
Info Edge | in | infoedge
Polygon Labs | mnc | polygon, polygontechnology
CoinDCX | in
CoinSwitch | in
Mudrex | in
WazirX | in
Atlassian | mnc
Uber | mnc
Intuit | mnc
Walmart Global Tech | mnc | walmartglobaltech
Target | mnc
Zendesk | mnc
Gainsight | mnc
Commvault | mnc
Informatica | mnc
Netskope | mnc
Akamai | mnc
Arista Networks | mnc | arista
Qualys | mnc
Rapid7 | mnc
Tenable | mnc
Coupa | mnc
Zuora | mnc
Anaplan | mnc
Workato | mnc
Celonis | mnc
UiPath | mnc
Automation Anywhere | mnc
Pega | mnc | pegasystems
OutSystems | mnc
Mendix | mnc
Optimizely | mnc
Contentstack | mnc
Sitecore | mnc
Smartsheet | mnc
monday.com | mnc | mondaycom
Grammarly | mnc
Box | mnc | boxinc
DocuSign | mnc
Calendly | mnc
RingCentral | mnc
Vonage | mnc
Sinch | mnc
Infobip | mnc
Clari | mnc
Gong | mnc | gongio
Salesloft | mnc
Highspot | mnc
Seismic | mnc
Medallia | mnc
Qualtrics | mnc
Meltwater | mnc
Similarweb | mnc
Semrush | mnc
Yext | mnc
Conga | mnc
Sirion | mnc | sirionlabs
GEP | mnc | gepworldwide
Zycus | in
Adyen | mnc
Revolut | mnc
Klarna | mnc
Payoneer | mnc
Rapyd | mnc
Crypto.com | mnc | cryptocom
Binance | mnc
Gemini | mnc
OKX | mnc
Bybit | mnc
Chainalysis | mnc
Alchemy | mnc
Consensys | mnc
Ripple | mnc
Circle | mnc
Fireblocks | mnc
Celigo | mnc
Mindtree | in
Hexaware | in
Mphasis | in
Firstsource | in
Sutherland | mnc
Startek | mnc
TaskUs | mnc
Teleperformance | mnc
Concentrix | mnc
IQVIA | mnc
Optum | mnc
Elevance Health | mnc
Philips | mnc
Siemens Healthineers | mnc
GE HealthCare | mnc | gehealthcare
Medtronic | mnc
Stryker | mnc
Baxter | mnc
Novo Nordisk | mnc
Biocon | in
Sun Pharma | in
Dr. Reddy's | in | drreddys
Cipla | in
Lupin | in
Zydus | in
Glenmark | in
Bosch | mnc
Siemens | mnc
ABB | mnc
Honeywell | mnc
Schneider Electric | mnc
Rolls-Royce | mnc | rollsroyce
Airbus | mnc
Mercedes-Benz | mnc | mercedesbenz, mbrdi
Continental | mnc
ZF | mnc | zfgroup
Valeo | mnc
Aptiv | mnc
Harman | mnc
Qualcomm | mnc
Texas Instruments | mnc
Infineon | mnc
STMicroelectronics | mnc
Synopsys | mnc
Arm | mnc
Western Digital | mnc
Seagate | mnc
Juniper Networks | mnc
Nokia | mnc
Ericsson | mnc
Samsung | mnc
Sony | mnc
Oracle | mnc
SAP | mnc
VMware | mnc
Okta | mnc
Twilio | mnc
American Express | mnc | amex
Goldman Sachs | mnc
JPMorgan Chase | mnc | jpmorgan
Deutsche Bank | mnc
UBS | mnc
Nomura | mnc
Macquarie | mnc
BNP Paribas | mnc
Societe Generale | mnc
ING | mnc
NatWest | mnc
Lloyds Banking Group | mnc | lloyds
LSEG | mnc
MSCI | mnc
Morningstar | mnc
FactSet | mnc
Bloomberg | mnc
ICE | mnc | intercontinentalexchange
Temenos | mnc
Finastra | mnc
Worldline | mnc
Experian | mnc
TransUnion | mnc
Dun & Bradstreet | mnc | dnb
Gartner | mnc
McKinsey | mnc
BCG | mnc | bostonconsultinggroup
Bain | mnc | bainandcompany
Kearney | mnc
EY | mnc
KPMG | mnc
PwC | mnc
Deloitte | mnc
Unilever | mnc
Procter & Gamble | mnc | pg
PepsiCo | mnc
Coca-Cola | mnc | cocacola
Mondelez | mnc
Nestle | mnc
Diageo | mnc
Reckitt | mnc
Shell | mnc
BP | mnc
Maersk | mnc
DHL | mnc
FedEx | mnc
Tesco | mnc
Sainsbury's | mnc | sainsburys
Lowe's | mnc | lowes
Home Depot | mnc | homedepot
Nike | mnc
H&M | mnc | hm
IKEA | mnc
Decathlon | mnc
Expedia | mnc
Booking.com | mnc | bookingcom
Agoda | mnc
Skyscanner | mnc
Trivago | mnc
Delivery Hero | mnc
Careem | mnc
Talabat | mnc
Noon | mnc
Gojek | mnc
Shopee | mnc
Sea | mnc | seagroup
Lazada | mnc
Tokopedia | mnc
Traveloka | mnc
GoTo | mnc | gotogroup
Coupang | mnc
Rakuten | mnc
Mercari | mnc
LINE | mnc
PayPay | mnc
Paidy | mnc
Kotak | in | kotakmahindra
HDFC Bank | in | hdfcbank
ICICI Bank | in | icici
Axis Bank | in | axisbank
Yes Bank | in | yesbank
IndusInd Bank | in | indusind
Bajaj Finserv | in | bajajfinserv
Tata Digital | in | tatadigital, tataneu
Tata Consumer | in | tataconsumer
Reliance Jio | in | jio
Airtel | in | bhartiairtel
Vodafone Idea | in | vi
Mahindra | in | mahindra
Tata Motors | in | tatamotors
Maruti Suzuki | in | marutisuzuki
Hero MotoCorp | in | heromotocorp
TVS Motor | in | tvsmotor
Bajaj Auto | in | bajajauto
Godrej | in
Asian Paints | in | asianpaints
ITC | in
Hindustan Unilever | in | hul
Marico | in
Dabur | in
Titan | in | titancompany
Tanishq | in
Aditya Birla | in | adityabirla
Adani | in
Larsen & Toubro | in | larsentoubro, lnt
JSW | in
Vedanta | in
Byju's | in | byjus
Toppr | in
Swiggy Instamart | in | instamart
BigBasket | in | bigbasket
Dunzo | in
Rapido | in | rapidobikes
Bluestone | in
CaratLane | in
Mensa Brands | in | mensabrands
GlobalBees | in
Good Glamm | in | goodglamm
Pilgrim | in | discoverpilgrim
Bombay Shaving | in | bombayshavingcompany
The Souled Store | in | thesouledstore
Snitch | in
Rare Rabbit | in | rarerabbit
Zivame | in
Clovia | in
Bewakoof | in
Ajio | in
Tata CLiQ | in | tatacliq
Nykaa Fashion | in | nykaafashion
"""

# Workday: "Display name | tenant guesses (comma) | site guesses (comma, optional)".
# Probing asks the cxs JSON endpoint only; nothing else on the career site is read.
WORKDAY = """
NVIDIA | nvidia | NVIDIAExternalCareerSite
Salesforce | salesforce | External_Career_Site
Adobe | adobe | external_experienced, external_university
Walmart | walmart | WalmartExternal
Intel | intel | External
Dell Technologies | dell | External
HP | hp | ExternalCareerSite
Hewlett Packard Enterprise | hpe | Jobsathpe, ExternalCareerSite
Cisco | cisco | Cisco_Careers
Visa | visa | Visa_Careers
Mastercard | mastercard | CorporateCareers
PayPal | paypal | jobs
Target | target | targetcareers
Lowe's | lowes | LWS_External_CS
Wells Fargo | wf, wellsfargo | WellsFargoJobs
Morgan Stanley | morganstanley, ms | External
Goldman Sachs | goldmansachs, gs |
Citi | citi | 2
Accenture | accenture | AccentureCareers
Deloitte | deloitte, deloitteus |
Capgemini | capgemini |
AstraZeneca | astrazeneca | Careers
GSK | gsk | GSKCareers
Novartis | novartis | Novartis_Careers
Siemens | siemens |
Philips | philips | jobs-and-careers
Bosch | bosch |
Shell | shell | ShellCareers
Unilever | unilever |
Barclays | barclays | External_Career_Site_Barclays
HSBC | hsbc | external
Standard Chartered | standardchartered, scb |
JPMorgan Chase | jpmc, jpmorgan, jpmorganchase |
Bank of America | ghr, bankofamerica | Lateral-US
Micron | micron | External
Broadcom | broadcom | External_Career
Qualcomm | qualcomm | External
AMD | amd | External
Analog Devices | analogdevices | External
Applied Materials | amat, appliedmaterials | External
KLA | kla | Search
Lam Research | lamresearch | LAM
Marvell | marvell | MarvellCareers
NXP Semiconductors | nxp | careers
Cadence | cadence | External_Careers
Synopsys | synopsys |
Autodesk | autodesk | Ext
Workday | workday | Workday
Zoom | zoom | Zoom
CrowdStrike | crowdstrike | crowdstrikecareers
Palo Alto Networks | paloaltonetworks |
Akamai | akamai | akamai
NetApp | netapp | NetAppCareers
Motorola Solutions | motorolasolutions | Careers
Ciena | ciena | Careers
Equinix | equinix | External
Expedia Group | expedia | search
Disney | disney | disneycareer
Warner Bros. Discovery | warnerbros | global
Comcast | comcast | Comcast_Careers
Boeing | boeing | EXTERNAL_CAREERS
Caterpillar | cat, caterpillar | CaterpillarCareers
GE HealthCare | gehc, gehealthcare | GEHC_ExternalSite
GE Aerospace | geaerospace | GE_ExternalSite
3M | 3m | Search
Pfizer | pfizer | PfizerCareers
Bristol Myers Squibb | bristolmyerssquibb, bms | BMS
Abbott | abbott | abbottcareers
Medtronic | medtronic | MedtronicCareers
Thermo Fisher Scientific | thermofisher | ThermoFisherCareers
Johnson & Johnson | jj | JJ
Sanofi | sanofi | SanofiCareers
Bayer | bayer |
Elevance Health | elevancehealth | ANT
Cigna | cigna | cignacareers
CVS Health | cvshealth | CVS_Health_Careers
Fidelity Investments | fmr | FidelityCareers
BlackRock | blackrock | BlackRock_Professional
State Street | statestreet | Global
Northern Trust | ntrs, northerntrust | northerntrust
BNY | bnymellon | BNY_Mellon
Deutsche Bank | db | DBWebsite
LSEG | lseg | Careers
S&P Global | spgi | SPGI_Careers
Moody's | moodys | Careers
Nasdaq | nasdaq | Global_External_Site
Broadridge | broadridge | Careers
FIS | fis, fisglobal | SearchJobs
Fiserv | fiserv | EXT
Global Payments | globalpayments, tsys | jobs
Western Union | westernunion | WesternUnionCareers
Equifax | equifax | External
TransUnion | transunion | TransUnion
Gartner | gartner | EXT
PwC | pwc | Global_Experienced_Careers
Kenvue | kenvue | KenvueCareers
Mondelez | mdlz, mondelez | External
Kimberly-Clark | kimberlyclark | GLOBAL
Cummins | cummins |
Eaton | eaton | eatoncareers
Emerson | emerson | emersoncareers
Volvo Group | volvogroup | volvocareers
Airbus | ag | Airbus
ABB | abb |
Ericsson | ericsson | External
Harman | harman | HARMAN
Aptiv | aptiv | APTIV_CAREERS
Visteon | visteon | Visteon_Careers
Lululemon | lululemon | lululemon_careers
Nike | nike | nke
McAfee | mcafee | External
Gen Digital | gen | careers
Sabre | sabre | SabreJobs
General Motors | generalmotors | Careers_GM
Ford | ford |
Chubb | chubb | ChubbCareers
MetLife | metlife | External
Prudential | prudential | prudential
AIG | aig | aig
Swiss Re | swissre | SwissReCareers
Marsh McLennan | mmc | MMC
Aon | aon | AonCareers
WTW | wtw | WTWCareers
Ameriprise | ameriprise | Ameriprise
Synchrony | synchronyfinancial | careers
Capital One | capitalone | Capital_One
American Express | aexp |
US Bank | usbank | US_Bank_Careers
PNC | pnc | External
Charles Schwab | schwab | Schwab_External
T. Rowe Price | troweprice | TRowePrice
Invesco | invesco | IVZ
Franklin Templeton | franklintempleton | Primary-External-1
Principal | principal | Principal
TIAA | tiaa | Search
eBay | ebay | apply
Yahoo | ouryahoo | careers
Snap | snapchat | snap
Red Hat | redhat | jobs
Kyndryl | kyndryl | KyndrylProfessionalCareers
DXC Technology | dxctechnology | DXCJobs
Unisys | unisys | External
NCR | ncr, ncratleos | ext_ncr
Hitachi | hitachi | hitachi
Baxter | baxter | baxter
BD | bdx | EXTERNAL_CAREER_SITE_INDIA, BD
Stryker | stryker | StrykerCareers
Zimmer Biomet | zimmerbiomet | zimmerbiomet
Boston Scientific | bostonscientific | BSCI
Agilent | agilent | Agilent_Careers
Illumina | illumina | illumina-careers
Waters | waters | WatersCareers
Takeda | takeda | External
Amgen | amgen | Careers
Gilead | gilead | gileadcareers
Viatris | viatris | Careers
Organon | organon | organoncareers
Haleon | haleon | HaleonCareers
Diageo | diageo | Diageo_Careers
Kellanova | kellanova | KellanovaCareers
General Mills | generalmills | General_Mills_Careers
Cargill | cargill | Cargill_Careers
ADM | adm | External
Maersk | maersk | Maersk
CH Robinson | chrobinson | CHRCareers
Honeywell | honeywell | Honeywell
Siemens Healthineers | healthineers |
Novo Nordisk | novonordisk |
Roche | roche |
Merck | msd, merck | SearchJobs
Eli Lilly | lilly |
Teva | teva |
Ingersoll Rand | irco | IngersollRand
Otis | otis | REC_Ext_Gateway
Carrier | carrier | jobs
Trane | trane | Trane
Johnson Controls | jci | JCI
Schneider Electric | schneiderelectric |
Rockwell Automation | rockwellautomation | External_Rockwell_Automation
Parker Hannifin | parker | parkercareers
Danaher | danaher | DanaherJobs
Corning | corning | External
TE Connectivity | te | TE
Amphenol | amphenol |
Flex | flextronics | Careers
Jabil | jabil | Jabil_Careers
Sanmina | sanmina | Sanmina
Keysight | keysight | Keysight
Teradyne | teradyne | Teradyne
Zebra Technologies | zebra | Zebra
Garmin | garmin | Garmin
Logitech | logitech | Logitech
Seagate | seagatecareers, seagate | Seagate
Western Digital | wdc | WD
Splunk | splunk |
Citrix | citrix |
Cloud Software Group | cloudsoftwaregroup | CloudSoftwareGroup
Ivanti | ivanti | Ivanti
OpenText | opentext | OpenText
Hitachi Vantara | hitachivantara |
Wipro | wipro |
Infosys | infosys |
Tata Consultancy Services | tcs |
Genpact | genpact |
WNS | wns |
EXL | exlservice |
Mphasis | mphasis |
Hexaware | hexaware |
"""


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _words(s: str) -> list[str]:
    s = re.sub(r"[&+'’.]", " ", (s or "").lower())
    return [w for w in re.split(r"[^a-z0-9]+", s) if w]


_GENERIC = {"the", "and", "inc", "ltd", "labs", "tech", "india", "group", "solutions",
            "software", "technologies", "technology", "global", "systems", "services",
            "private", "limited", "pvt", "company", "co", "ai", "io", "hq", "app"}


def name_match(display: str, board_name: str) -> bool:
    a, b = _alnum(display), _alnum(board_name)
    if not a or not b:
        return False
    if a in b or (len(b) >= 4 and b in a):
        return True
    sig = [w for w in _words(display) if len(w) >= 3 and w not in _GENERIC]
    return bool(sig) and all(w in b for w in sig)


def parse_companies() -> list[dict]:
    out, seen = [], set()
    for line in COMPANIES.strip().splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2 or not parts[0]:
            continue
        name, kind = parts[0], parts[1]
        if _alnum(name) in seen:
            continue
        seen.add(_alnum(name))
        extra = [x.strip() for x in (parts[2] if len(parts) > 2 else "").split(",") if x.strip()]
        out.append({"name": name, "kind": kind, "extra": extra})
    return out


def slug_guesses(c: dict) -> list[dict]:
    """(provider, slug) guesses for one company."""
    words = _words(c["name"])
    base = "".join(words)
    hy = "-".join(words)
    camel = "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", c["name"]) if w)
    extra = c["extra"]
    lower_extra = [e.lower() for e in extra]
    g = {
        "greenhouse": [base, base + "india", base + "careers"] + [_alnum(e) for e in extra],
        "lever": [base, hy, base + "india", hy + "-india", base + "careers"] + lower_extra,
        "ashby": [base, hy, base + "india"] + lower_extra,
        "workable": [base, hy, base + "india"] + lower_extra,
        "recruitee": [base, base + "india"] + [_alnum(e) for e in extra],
        "smartrecruiters": [camel, camel + "India"] +
                           ["".join(p[:1].upper() + p[1:] for p in re.split(r"[-_]", e)) for e in extra],
    }
    out = []
    for p, slugs in g.items():
        for s in dict.fromkeys(x for x in slugs if x and len(x) >= 2):
            out.append({"provider": p, "slug": s, "name": c["name"], "kind": c["kind"]})
    return out


def _raw_board_name(provider: str, slug: str) -> str | None:
    """The company name the board itself reports (None when the provider has none)."""
    def get(url, **kw):
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
        r.raise_for_status()
        return r.json()
    if provider == "greenhouse":
        return get(f"https://boards-api.greenhouse.io/v1/boards/{slug}").get("name")
    if provider == "workable":
        return get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}").get("name")
    if provider == "recruitee":
        offers = get(f"https://{slug}.recruitee.com/api/offers/").get("offers") or []
        return next((o.get("company_name") for o in offers if o.get("company_name")), None)
    if provider == "smartrecruiters":
        rows = get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                   params={"limit": 5}).get("content") or []
        return next(((r.get("company") or {}).get("name") for r in rows
                     if (r.get("company") or {}).get("name")), None)
    return None


def _try_ats(g: dict) -> dict:
    t = time.time()
    r = {**g, "ok": False, "jobs": 0, "india": 0, "error": None, "board_name": None}
    try:
        jobs = cb.fetch_board(g["provider"], g["slug"], g["name"], cb.PROBE_TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        r["error"] = _error_text(exc)
        return r
    r["jobs"] = len(jobs)
    r["india"] = sum(1 for j in jobs if j.get("country") == "India")
    if not jobs:
        r["error"] = "0 jobs"
        return r
    try:
        bname = _raw_board_name(g["provider"], g["slug"])
    except Exception:  # noqa: BLE001
        bname = None
    r["board_name"] = bname
    if g["provider"] in ("greenhouse", "workable", "recruitee", "smartrecruiters"):
        if not bname or not name_match(g["name"], bname):
            r["error"] = f"name mismatch ({bname!r})"
            return r
    else:   # lever / ashby: no board name → the company must be named in its own postings
        key = _alnum(g["name"])
        sig = [w for w in _words(g["name"]) if len(w) >= 3 and w not in _GENERIC]
        hits = sum(1 for j in jobs[:40]
                   if key in _alnum(j.get("_description") or "")
                   or (sig and all(w in (j.get("_description") or "").lower() for w in sig)))
        if hits == 0:
            r["error"] = "company not named in postings"
            return r
    if g["kind"] == "in" and r["india"] == 0:
        r["error"] = "no India jobs (likely another company)"
        return r
    r["ok"] = True
    r["secs"] = round(time.time() - t, 1)
    return r


# ---- Workday ---------------------------------------------------------------- #
WD_CLUSTERS = ["wd1", "wd3", "wd5", "wd12", "wd103", "wd10", "wd2", "wd101", "wd102",
               "wd105", "wd108", "wd501"]
WD_BLOCKED = {"count": 0}


def _wd_status(tenant: str, wd: str, site: str) -> tuple[int, dict | None]:
    host = f"{tenant}.{wd}.myworkdayjobs.com"
    cb._wd_wait(host)
    try:
        resp = requests.post(f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
                             headers=cb._WD_HEADERS, timeout=TIMEOUT,
                             json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
    except requests.RequestException:
        return 0, None
    if resp.status_code in (403, 429) or "captcha" in resp.text[:2000].lower():
        WD_BLOCKED["count"] += 1
    if resp.status_code != 200:
        return resp.status_code, None
    try:
        return 200, resp.json()
    except ValueError:
        return -1, None


def _site_guesses(tenant: str, name: str, given: list[str]) -> list[str]:
    camel = "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", name) if w)
    t = tenant
    gen = ["External", "Careers", "careers", "External_Careers", "ExternalCareers",
           "ExternalCareerSite", "External_Career_Site", "Ext", "EXT", "Search", "jobs",
           "Jobs", f"{camel}Careers", f"{camel}_Careers", f"{camel}External",
           f"{camel}ExternalCareerSite", f"{t}", f"{camel}", f"{t}careers", f"{t}_careers",
           "Global", "GlobalCareers", "External_Site", "ExternalSite", "careersite"]
    return list(dict.fromkeys(given + gen))


def _try_workday(entry: dict) -> dict:
    r = {"provider": "workday", "name": entry["name"], "ok": False, "slug": None,
         "jobs": 0, "india": 0, "error": None, "tries": 0}
    if WD_BLOCKED["count"] >= 5:
        r["error"] = "skipped: Workday blocking automated requests"
        return r
    for tenant in entry["tenants"]:
        cluster = None
        for wd in WD_CLUSTERS:
            st, data = _wd_status(tenant, wd, entry["sites"][0] if entry["sites"] else "External")
            r["tries"] += 1
            if st in (200, 404):
                cluster = (wd, st, data)
                break
        if not cluster:
            continue
        wd = cluster[0]
        site = None
        if cluster[1] == 200 and entry["sites"]:
            site = entry["sites"][0]
        else:
            for s in _site_guesses(tenant, entry["name"], entry["sites"]):
                st, data = _wd_status(tenant, wd, s)
                r["tries"] += 1
                if st == 200:
                    site = s
                    break
        if not site:
            r["error"] = f"tenant {tenant}.{wd} found, site not guessed"
            continue
        slug = f"{tenant}/{wd}/{site}"
        try:
            jobs = cb.fetch_board("workday", slug, entry["name"], cb.PROBE_TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            r["error"] = f"{slug}: {_error_text(exc)}"
            continue
        r.update(slug=slug, jobs=len(jobs),
                 india=sum(1 for j in jobs if j.get("country") == "India"))
        if r["india"] == 0:
            r["error"] = f"{slug}: no India postings"
            continue
        r["ok"], r["error"] = True, None
        return r
    if not r["error"]:
        r["error"] = "no tenant answered (422 on every cluster)"
    return r


def parse_workday() -> list[dict]:
    out = []
    for line in WORKDAY.strip().splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2 or not parts[0]:
            continue
        out.append({"name": parts[0],
                    "tenants": [x.strip() for x in parts[1].split(",") if x.strip()],
                    "sites": [x.strip() for x in (parts[2] if len(parts) > 2 else "").split(",")
                              if x.strip()]})
    return out


# ---- run ---------------------------------------------------------------------- #
def run(mode: str = "all", report_path: str | None = None) -> dict:
    existing = cb.load_boards()
    have_slug = {(b["provider"], b["slug"].lower()) for b in existing}
    have_name = {(b["provider"], _alnum(b["name"])) for b in existing}
    tried_before = {(c["provider"], c["slug"].lower()) for c in cb.candidates()}
    results: list[dict] = []
    t0 = time.time()

    if mode in ("all", "ats"):
        guesses = []
        for c in parse_companies():
            for g in slug_guesses(c):
                k = (g["provider"], g["slug"].lower())
                if k in have_slug or k in tried_before or (g["provider"], _alnum(g["name"])) in have_name:
                    continue
                guesses.append(g)
        uniq = list({(g["provider"], g["slug"].lower()): g for g in guesses}.values())
        random.Random(7).shuffle(uniq)        # spread the load over the providers' hosts
        print(f"ATS guesses to try: {len(uniq)} for {len(parse_companies())} companies", flush=True)
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for i, r in enumerate(pool.map(_try_ats, uniq), 1):
                results.append(r)
                if i % 500 == 0:
                    print(f"  … {i}/{len(uniq)} tried, {sum(x['ok'] for x in results)} verified "
                          f"({time.time() - t0:.0f}s)", flush=True)

    if mode in ("all", "workday"):
        wd = [w for w in parse_workday() if ("workday", _alnum(w["name"])) not in have_name]
        print(f"Workday companies to try: {len(wd)}", flush=True)
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for r in pool.map(_try_workday, wd):
                results.append(r)
        if WD_BLOCKED["count"]:
            print(f"Workday 403/429/captcha answers: {WD_BLOCKED['count']}")

    # Best board per (provider, company) — the one with the most jobs.
    best: dict[tuple, dict] = {}
    for r in results:
        if not r["ok"]:
            continue
        k = (r["provider"], _alnum(r["name"]))
        if k not in best or r["jobs"] > best[k]["jobs"]:
            best[k] = r
    added = [{"provider": r["provider"], "slug": r["slug"], "name": r["name"]}
             for r in best.values()]
    merged = existing + [b for b in added if (b["provider"], b["slug"].lower()) not in have_slug]
    merged.sort(key=lambda b: (b["provider"], b["name"].lower(), b["slug"]))
    with open(cb.BOARDS_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=1, ensure_ascii=False)
        f.write("\n")

    by_p: dict[str, list] = {}
    for r in results:
        by_p.setdefault(r["provider"], []).append(r)
    print(f"\nTried {len(results)} guesses in {time.time() - t0:.0f}s; "
          f"added {len(added)} boards (company_boards.json now {len(merged)}).")
    for p, rs in sorted(by_p.items()):
        kept = [r for r in best.values() if r["provider"] == p]
        print(f"  {p:16} tried {len(rs):5}  verified {len(kept):4}  jobs "
              f"{sum(r['jobs'] for r in kept):6}  India-located {sum(r['india'] for r in kept):5}")
    errs: dict[str, int] = {}
    for r in results:
        if not r["ok"]:
            e = re.sub(r"\(.*\)|^[\w./-]+: ", "", r["error"] or "").strip()
            errs[e] = errs.get(e, 0) + 1
    print("Rejected by reason:", dict(sorted(errs.items(), key=lambda kv: -kv[1])[:12]))
    mism = [f"{r['provider']}:{r['slug']} -> {r['board_name']}" for r in results
            if (r.get("error") or "").startswith("name mismatch")]
    if mism:
        print(f"Name mismatches rejected ({len(mism)}):", ", ".join(mism[:40]))
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump({"results": results, "added": added}, f, indent=1, ensure_ascii=False)
    return {"results": results, "added": added}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    rep = os.path.join(cb.DATA_DIR, f"board_discovery_{mode}.json")
    run(mode, rep)
