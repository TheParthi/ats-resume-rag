"""
Deterministic job tagging: location, work mode, level, job type, field, technologies.

Every job that /jobs/search returns gets these structured attributes so the UI can
filter on them. Nothing here calls the network or an AI model — the same job text
always produces the same tags, and a tag we are not sure about stays null
(we never "default" a level or a job type).

Public functions:
  parse_location(text)          → (city, country)         canonical names or None
  tag_job(...)                  → dict with city, country, work_mode, level,
                                  job_type, field, technologies
  tech_canonical(term)          → canonical technology name for a term, or None
  tech_fit_aliases(term)        → lowercase aliases of that technology (for the
                                  resume-fit matcher: "Postgres" ≡ "PostgreSQL")

Signals, strongest first:
  - title (e.g. "Senior", "Intern", "Data Analyst"),
  - fields the job board itself provides (employment type, experience level,
    department/category, remote/workplace flags) — passed in as `hints`,
  - the full description (years-of-experience phrases, "full-time", tech names).
"""
from __future__ import annotations

import re
import unicodedata

# --------------------------------------------------------------------------- #
# Location dictionaries
# --------------------------------------------------------------------------- #
# Indian cities: canonical display name → aliases (lowercase). Country = India.
INDIA_CITIES: dict[str, list[str]] = {
    "Bengaluru": ["bengaluru", "bangalore", "bengalooru", "bangalore urban", "blr", "whitefield",
                  "electronic city", "electronics city", "koramangala", "hsr layout",
                  "marathahalli", "bellandur", "manyata tech park", "embassy tech village",
                  "bagmane tech park", "indiranagar", "jp nagar", "yelahanka", "hebbal"],
    "Gurugram": ["gurugram", "gurgaon", "dlf cyber city", "cyber city gurgaon", "udyog vihar"],
    "Mumbai": ["mumbai", "bombay", "andheri", "powai", "bandra kurla complex", "bkc",
               "lower parel", "goregaon", "malad"],
    "Navi Mumbai": ["navi mumbai"],
    "Thane": ["thane"],
    "Chennai": ["chennai", "madras", "omr", "old mahabalipuram road", "sholinganallur", "guindy",
                "perungudi", "tidel park", "taramani", "siruseri", "porur", "ambattur"],
    "Kochi": ["kochi", "cochin", "ernakulam"],
    "Thiruvananthapuram": ["thiruvananthapuram", "trivandrum"],
    "Delhi": ["delhi", "new delhi", "delhi ncr", "ncr", "new delhi ncr"],
    "Noida": ["noida", "greater noida"],
    "Ghaziabad": ["ghaziabad"],
    "Faridabad": ["faridabad"],
    "Hyderabad": ["hyderabad", "secunderabad", "hitec city", "hitech city", "gachibowli",
                  "madhapur", "kondapur", "financial district", "nanakramguda", "kokapet"],
    "Pune": ["pune", "poona", "hinjewadi", "hinjawadi", "kharadi", "magarpatta", "viman nagar",
             "baner", "yerwada"],
    "Kolkata": ["kolkata", "calcutta"],
    "Ahmedabad": ["ahmedabad", "amdavad"],
    "Gandhinagar": ["gandhinagar", "gift city"],
    "Vadodara": ["vadodara", "baroda"],
    "Surat": ["surat"],
    "Jaipur": ["jaipur"],
    "Coimbatore": ["coimbatore", "kovai"],
    "Chandigarh": ["chandigarh", "tricity"],
    "Mohali": ["mohali"],
    "Panchkula": ["panchkula"],
    "Indore": ["indore"],
    "Bhopal": ["bhopal"],
    "Mysuru": ["mysuru", "mysore"],
    "Mangaluru": ["mangaluru", "mangalore"],
    "Hubballi": ["hubballi", "hubli"],
    "Belagavi": ["belagavi", "belgaum"],
    "Manipal": ["manipal"],
    "Visakhapatnam": ["visakhapatnam", "vizag", "vishakhapatnam"],
    "Vijayawada": ["vijayawada"],
    "Tirupati": ["tirupati"],
    "Warangal": ["warangal"],
    "Bhubaneswar": ["bhubaneswar", "bhubaneshwar"],
    "Nagpur": ["nagpur"],
    "Nashik": ["nashik", "nasik"],
    "Aurangabad": ["aurangabad", "chhatrapati sambhajinagar"],
    "Tiruchirappalli": ["tiruchirappalli", "tiruchirapalli", "trichy", "tiruchi"],
    "Madurai": ["madurai"],
    "Salem": ["salem"],
    "Hosur": ["hosur"],
    "Vellore": ["vellore"],
    "Puducherry": ["puducherry", "pondicherry"],
    "Lucknow": ["lucknow"],
    "Kanpur": ["kanpur"],
    "Patna": ["patna"],
    "Ranchi": ["ranchi"],
    "Guwahati": ["guwahati"],
    "Dehradun": ["dehradun"],
    "Ludhiana": ["ludhiana"],
    "Amritsar": ["amritsar"],
    "Raipur": ["raipur"],
    "Goa": ["goa", "panaji", "panjim"],
    "Kozhikode": ["kozhikode", "calicut"],
    "Thrissur": ["thrissur"],
    "Jodhpur": ["jodhpur"],
    "Udaipur": ["udaipur"],
    "Varanasi": ["varanasi"],
    "Agra": ["agra"],
}

# Indian states / union territories → country India, no city.
INDIA_REGIONS = [
    "karnataka", "maharashtra", "tamil nadu", "tamilnadu", "telangana", "kerala", "haryana",
    "uttar pradesh", "gujarat", "west bengal", "rajasthan", "andhra pradesh", "odisha",
    "orissa", "madhya pradesh", "punjab", "bihar", "jharkhand", "assam", "uttarakhand",
    "himachal pradesh", "chhattisgarh",
]

# World cities: canonical → (country, aliases).
WORLD_CITIES: dict[str, tuple[str, list[str]]] = {
    "New York": ("United States", ["new york", "new york city", "nyc", "manhattan", "brooklyn"]),
    "San Francisco": ("United States", ["san francisco", "sf bay area", "bay area", "san francisco bay area"]),
    "Los Angeles": ("United States", ["los angeles"]),
    "Seattle": ("United States", ["seattle", "bellevue", "redmond"]),
    "Austin": ("United States", ["austin"]),
    "Boston": ("United States", ["boston"]),
    "Chicago": ("United States", ["chicago"]),
    "Denver": ("United States", ["denver", "boulder"]),
    "Atlanta": ("United States", ["atlanta"]),
    "Miami": ("United States", ["miami"]),
    "Dallas": ("United States", ["dallas"]),
    "Houston": ("United States", ["houston"]),
    "Washington, D.C.": ("United States", ["washington dc", "washington d.c.", "washington, dc", "washington, d.c."]),
    "Philadelphia": ("United States", ["philadelphia"]),
    "San Jose": ("United States", ["san jose"]),
    "Palo Alto": ("United States", ["palo alto"]),
    "Mountain View": ("United States", ["mountain view"]),
    "Sunnyvale": ("United States", ["sunnyvale"]),
    "Menlo Park": ("United States", ["menlo park"]),
    "San Mateo": ("United States", ["san mateo"]),
    "San Diego": ("United States", ["san diego"]),
    "Portland": ("United States", ["portland"]),
    "Salt Lake City": ("United States", ["salt lake city"]),
    "Pittsburgh": ("United States", ["pittsburgh"]),
    "Phoenix": ("United States", ["phoenix"]),
    "Minneapolis": ("United States", ["minneapolis"]),
    "Raleigh": ("United States", ["raleigh"]),
    "Nashville": ("United States", ["nashville"]),
    "Detroit": ("United States", ["detroit"]),
    "Toronto": ("Canada", ["toronto"]),
    "Vancouver": ("Canada", ["vancouver"]),
    "Montreal": ("Canada", ["montreal", "montréal"]),
    "Ottawa": ("Canada", ["ottawa"]),
    "Calgary": ("Canada", ["calgary"]),
    "Waterloo": ("Canada", ["waterloo"]),
    "London": ("United Kingdom", ["london"]),
    "Manchester": ("United Kingdom", ["manchester"]),
    "Edinburgh": ("United Kingdom", ["edinburgh"]),
    "Bristol": ("United Kingdom", ["bristol"]),
    "Glasgow": ("United Kingdom", ["glasgow"]),
    "Belfast": ("United Kingdom", ["belfast"]),
    "Leeds": ("United Kingdom", ["leeds"]),
    "Dublin": ("Ireland", ["dublin"]),
    "Cork": ("Ireland", ["cork"]),
    "Berlin": ("Germany", ["berlin"]),
    "Munich": ("Germany", ["munich", "münchen", "muenchen"]),
    "Hamburg": ("Germany", ["hamburg"]),
    "Frankfurt": ("Germany", ["frankfurt"]),
    "Cologne": ("Germany", ["cologne", "köln", "koeln"]),
    "Stuttgart": ("Germany", ["stuttgart"]),
    "Düsseldorf": ("Germany", ["düsseldorf", "dusseldorf", "duesseldorf"]),
    "Paris": ("France", ["paris"]),
    "Lyon": ("France", ["lyon"]),
    "Amsterdam": ("Netherlands", ["amsterdam"]),
    "Rotterdam": ("Netherlands", ["rotterdam"]),
    "Utrecht": ("Netherlands", ["utrecht"]),
    "Eindhoven": ("Netherlands", ["eindhoven"]),
    "Madrid": ("Spain", ["madrid"]),
    "Barcelona": ("Spain", ["barcelona"]),
    "Lisbon": ("Portugal", ["lisbon", "lisboa"]),
    "Porto": ("Portugal", ["porto"]),
    "Milan": ("Italy", ["milan", "milano"]),
    "Rome": ("Italy", ["rome", "roma"]),
    "Zurich": ("Switzerland", ["zurich", "zürich"]),
    "Geneva": ("Switzerland", ["geneva"]),
    "Vienna": ("Austria", ["vienna", "wien"]),
    "Brussels": ("Belgium", ["brussels"]),
    "Copenhagen": ("Denmark", ["copenhagen"]),
    "Stockholm": ("Sweden", ["stockholm"]),
    "Oslo": ("Norway", ["oslo"]),
    "Helsinki": ("Finland", ["helsinki"]),
    "Warsaw": ("Poland", ["warsaw", "warszawa"]),
    "Kraków": ("Poland", ["krakow", "kraków", "cracow"]),
    "Wrocław": ("Poland", ["wroclaw", "wrocław"]),
    "Prague": ("Czech Republic", ["prague", "praha"]),
    "Bucharest": ("Romania", ["bucharest"]),
    "Budapest": ("Hungary", ["budapest"]),
    "Tallinn": ("Estonia", ["tallinn"]),
    "Athens": ("Greece", ["athens"]),
    "Istanbul": ("Turkey", ["istanbul"]),
    "Tel Aviv": ("Israel", ["tel aviv", "tel aviv-yafo"]),
    "Dubai": ("United Arab Emirates", ["dubai"]),
    "Abu Dhabi": ("United Arab Emirates", ["abu dhabi"]),
    "Riyadh": ("Saudi Arabia", ["riyadh"]),
    "Doha": ("Qatar", ["doha"]),
    "Cairo": ("Egypt", ["cairo"]),
    "Lagos": ("Nigeria", ["lagos"]),
    "Nairobi": ("Kenya", ["nairobi"]),
    "Cape Town": ("South Africa", ["cape town"]),
    "Johannesburg": ("South Africa", ["johannesburg"]),
    "Singapore": ("Singapore", ["singapore"]),
    "Kuala Lumpur": ("Malaysia", ["kuala lumpur"]),
    "Jakarta": ("Indonesia", ["jakarta"]),
    "Manila": ("Philippines", ["manila", "metro manila", "makati", "taguig"]),
    "Bangkok": ("Thailand", ["bangkok"]),
    "Ho Chi Minh City": ("Vietnam", ["ho chi minh city", "ho chi minh", "saigon"]),
    "Hanoi": ("Vietnam", ["hanoi"]),
    "Hong Kong": ("Hong Kong", ["hong kong"]),
    "Shanghai": ("China", ["shanghai"]),
    "Beijing": ("China", ["beijing"]),
    "Shenzhen": ("China", ["shenzhen"]),
    "Taipei": ("Taiwan", ["taipei"]),
    "Tokyo": ("Japan", ["tokyo"]),
    "Osaka": ("Japan", ["osaka"]),
    "Seoul": ("South Korea", ["seoul"]),
    "Sydney": ("Australia", ["sydney"]),
    "Melbourne": ("Australia", ["melbourne"]),
    "Brisbane": ("Australia", ["brisbane"]),
    "Perth": ("Australia", ["perth"]),
    "Adelaide": ("Australia", ["adelaide"]),
    "Auckland": ("New Zealand", ["auckland"]),
    "Wellington": ("New Zealand", ["wellington"]),
    "São Paulo": ("Brazil", ["são paulo", "sao paulo"]),
    "Rio de Janeiro": ("Brazil", ["rio de janeiro"]),
    "Mexico City": ("Mexico", ["mexico city", "ciudad de méxico", "ciudad de mexico", "cdmx"]),
    "Guadalajara": ("Mexico", ["guadalajara"]),
    "Buenos Aires": ("Argentina", ["buenos aires"]),
    "Bogotá": ("Colombia", ["bogotá", "bogota"]),
    "Medellín": ("Colombia", ["medellín", "medellin"]),
    "Santiago": ("Chile", ["santiago"]),
    "Lima": ("Peru", ["lima"]),
    "Karachi": ("Pakistan", ["karachi"]),
    "Lahore": ("Pakistan", ["lahore"]),
    "Islamabad": ("Pakistan", ["islamabad"]),
    "Dhaka": ("Bangladesh", ["dhaka"]),
    "Colombo": ("Sri Lanka", ["colombo"]),
    "Kathmandu": ("Nepal", ["kathmandu"]),
}

# Countries: canonical → lowercase aliases (full names / unambiguous variants).
COUNTRIES: dict[str, list[str]] = {
    "India": ["india", "bharat"],
    "United States": ["united states", "united states of america", "u.s.", "u.s.a.", "america"],
    "United Kingdom": ["united kingdom", "u.k.", "great britain", "britain", "england", "scotland",
                       "wales", "northern ireland"],
    "Canada": ["canada"],
    "Germany": ["germany", "deutschland"],
    "France": ["france"],
    "Netherlands": ["netherlands", "the netherlands", "holland"],
    "Ireland": ["ireland"],
    "Spain": ["spain", "españa"],
    "Portugal": ["portugal"],
    "Italy": ["italy"],
    "Switzerland": ["switzerland"],
    "Austria": ["austria"],
    "Belgium": ["belgium"],
    "Denmark": ["denmark"],
    "Sweden": ["sweden"],
    "Norway": ["norway"],
    "Finland": ["finland"],
    "Poland": ["poland"],
    "Czech Republic": ["czech republic", "czechia"],
    "Romania": ["romania"],
    "Hungary": ["hungary"],
    "Greece": ["greece"],
    "Turkey": ["turkey", "türkiye", "turkiye"],
    "Israel": ["israel"],
    "United Arab Emirates": ["united arab emirates", "u.a.e."],
    "Saudi Arabia": ["saudi arabia"],
    "Qatar": ["qatar"],
    "Egypt": ["egypt"],
    "Nigeria": ["nigeria"],
    "Kenya": ["kenya"],
    "South Africa": ["south africa"],
    "Singapore": ["singapore"],
    "Malaysia": ["malaysia"],
    "Indonesia": ["indonesia"],
    "Philippines": ["philippines"],
    "Thailand": ["thailand"],
    "Vietnam": ["vietnam", "viet nam"],
    "Hong Kong": ["hong kong"],
    "China": ["china"],
    "Taiwan": ["taiwan"],
    "Japan": ["japan"],
    "South Korea": ["south korea", "korea"],
    "Australia": ["australia"],
    "New Zealand": ["new zealand"],
    "Brazil": ["brazil", "brasil"],
    "Mexico": ["mexico", "méxico"],
    "Argentina": ["argentina"],
    "Colombia": ["colombia"],
    "Chile": ["chile"],
    "Peru": ["peru"],
    "Costa Rica": ["costa rica"],
    "Uruguay": ["uruguay"],
    "Pakistan": ["pakistan"],
    "Bangladesh": ["bangladesh"],
    "Sri Lanka": ["sri lanka"],
    "Nepal": ["nepal"],
    "Estonia": ["estonia"],
    "Lithuania": ["lithuania"],
    "Latvia": ["latvia"],
    "Ukraine": ["ukraine"],
    "Serbia": ["serbia"],
    "Bulgaria": ["bulgaria"],
    "Croatia": ["croatia"],
    "Luxembourg": ["luxembourg"],
}

# Upper-case abbreviations that are safe anywhere as a whole word.
COUNTRY_ABBREV_ANYWHERE = {"USA": "United States", "US": "United States", "UK": "United Kingdom",
                           "UAE": "United Arab Emirates", "KSA": "Saudi Arabia"}
# ISO-3166 two-letter codes — matched only when a whole location segment equals the code.
ISO2 = {
    "IN": "India", "US": "United States", "GB": "United Kingdom", "UK": "United Kingdom",
    "CA": "Canada", "DE": "Germany", "FR": "France", "NL": "Netherlands", "IE": "Ireland",
    "ES": "Spain", "PT": "Portugal", "IT": "Italy", "CH": "Switzerland", "AT": "Austria",
    "BE": "Belgium", "DK": "Denmark", "SE": "Sweden", "NO": "Norway", "FI": "Finland",
    "PL": "Poland", "CZ": "Czech Republic", "RO": "Romania", "HU": "Hungary", "GR": "Greece",
    "TR": "Turkey", "IL": "Israel", "AE": "United Arab Emirates", "SA": "Saudi Arabia",
    "QA": "Qatar", "EG": "Egypt", "NG": "Nigeria", "KE": "Kenya", "ZA": "South Africa",
    "SG": "Singapore", "MY": "Malaysia", "ID": "Indonesia", "PH": "Philippines",
    "TH": "Thailand", "VN": "Vietnam", "HK": "Hong Kong", "CN": "China", "TW": "Taiwan",
    "JP": "Japan", "KR": "South Korea", "AU": "Australia", "NZ": "New Zealand",
    "BR": "Brazil", "MX": "Mexico", "AR": "Argentina", "CO": "Colombia", "CL": "Chile",
    "PE": "Peru", "PK": "Pakistan", "BD": "Bangladesh", "LK": "Sri Lanka", "NP": "Nepal",
    "EE": "Estonia", "LT": "Lithuania", "LV": "Latvia", "UA": "Ukraine", "RS": "Serbia",
    "BG": "Bulgaria", "HR": "Croatia", "LU": "Luxembourg", "CR": "Costa Rica", "UY": "Uruguay",
}
# US state codes ("Austin, TX"): a 2-letter segment AFTER a city-like segment is a state.
US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
    "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT",
    "VA", "WA", "WV", "WI", "WY", "DC",
}
US_STATE_NAMES = [
    "california", "texas", "florida", "washington state", "massachusetts", "illinois",
    "colorado", "georgia", "north carolina", "virginia", "new jersey", "pennsylvania",
    "ohio", "michigan", "arizona", "oregon", "utah", "minnesota", "tennessee", "maryland",
    "new york state",
]
CANADA_REGIONS = ["ontario", "british columbia", "quebec", "québec", "alberta"]
# "Anywhere"/"Worldwide"/"Global"/regions ("EMEA", "Europe") match nothing above → country None.

# Build one lookup: lowercase alias → (kind, canonical, country)
_LOC_ALIASES: dict[str, tuple[str, str | None, str | None]] = {}
for _city, _al in INDIA_CITIES.items():
    for _a in _al:
        _LOC_ALIASES[_a] = ("city", _city, "India")
for _city, (_cty, _al) in WORLD_CITIES.items():
    for _a in _al:
        _LOC_ALIASES.setdefault(_a, ("city", _city, _cty))
for _cty, _al in COUNTRIES.items():
    for _a in _al:
        _LOC_ALIASES.setdefault(_a, ("country", None, _cty))
for _a in INDIA_REGIONS:
    _LOC_ALIASES.setdefault(_a, ("region", None, "India"))
for _a in US_STATE_NAMES:
    _LOC_ALIASES.setdefault(_a, ("region", None, "United States"))
for _a in CANADA_REGIONS:
    _LOC_ALIASES.setdefault(_a, ("region", None, "Canada"))

def _fold(s: str) -> str:
    """Lower-case, accents/combining marks removed: 'İstanbul' / 'München' → 'istanbul' / 'munchen'."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.casefold())
                   if not unicodedata.combining(ch))


_LOC_FOLDED = {_fold(k): v for k, v in _LOC_ALIASES.items()}

_LOC_RE = re.compile(
    r"(?<![\w])(" + "|".join(re.escape(a) for a in sorted(_LOC_ALIASES, key=len, reverse=True))
    + r")(?![\w])", re.I)
_ABBREV_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(COUNTRY_ABBREV_ANYWHERE) + r")(?![A-Za-z])")
_SEG_SPLIT = re.compile(r"\s*[,;/|()\[\]•·–—]\s*|\s+-\s+")

_REMOTE_WORDS = re.compile(r"(?i)\b(remote|work from home|wfh|work-from-home|anywhere|"
                           r"distributed|telecommut\w*|home[- ]based)\b")
_HYBRID_WORD = re.compile(r"(?i)\bhybrid\b")
_HYBRID_DESC = re.compile(r"(?i)\bhybrid\s+(?:work|working|role|position|model|schedule|setup|"
                          r"arrangement|mode|policy|environment|opportunity|job)\b|"
                          r"\b(?:work|working)\s+(?:in\s+a\s+)?hybrid\b")
_ONSITE_WORDS = re.compile(r"(?i)\b(on[- ]?site|in[- ]office|office[- ]based|work from office|wfo)\b")


def parse_location(text) -> tuple[str | None, str | None]:
    """
    'Bangalore, Karnataka, India' → ('Bengaluru', 'India'); 'Remote (Canada)' → (None, 'Canada');
    'Anywhere' → (None, None). An Indian city wins over others in multi-city strings.
    """
    if not text:
        return None, None
    s = str(text).strip()
    if not s:
        return None, None
    cities: list[tuple[str, str]] = []
    countries: list[str] = []
    for m in _LOC_RE.finditer(s):
        alias = m.group(1).lower()
        if re.match(r"(?i)\s+(?:road|rd\.?|highway|street|st\.|marg|salai)\b", s[m.end():]):
            continue                      # "Hosur Road, Bangalore" is in Bengaluru
        hit = _LOC_ALIASES.get(alias) or _LOC_FOLDED.get(_fold(alias))
        if hit is None:          # e.g. 'İstanbul'.lower() has a combining dot
            continue
        kind, canon, cty = hit
        # "india" inside e.g. "Indiana" is excluded by the word boundary; guard a few
        # aliases that are also common English words when they are lower-case prose.
        if alias in ("america",) and re.search(r"(?i)(north|south|latin|central)\s+america", s):
            continue
        if kind == "city":
            cities.append((canon, cty))
        elif cty:
            countries.append(cty)
    for m in _ABBREV_RE.finditer(s):
        countries.append(COUNTRY_ABBREV_ANYWHERE[m.group(1)])
    # Two-letter codes: only as a whole segment ("Bengaluru, IN", "DE").
    segs = [x for x in _SEG_SPLIT.split(s) if x.strip()]
    for i, seg in enumerate(segs):
        seg = seg.strip()
        if len(seg) == 2 and seg.isupper() and seg in ISO2:
            prev_city_like = i > 0 and not _REMOTE_WORDS.search(segs[i - 1]) \
                and _LOC_ALIASES.get(segs[i - 1].strip().lower(), ("", None, None))[0] != "country"
            if seg in US_STATES and prev_city_like and not cities_in_india(cities):
                countries.append("United States")
            else:
                countries.append(ISO2[seg])
        elif seg.upper() in ("USA", "U.S.", "U.S.A."):
            countries.append("United States")

    if cities:
        india = [c for c in cities if c[1] == "India"]
        if not india and "India" in countries:
            return None, "India"          # "EU, India, Singapore, US" → open to India
        city, cty = (india or cities)[0]
        return city, cty
    if countries:
        uniq = list(dict.fromkeys(countries))
        if "India" in uniq:
            return None, "India"
        return None, uniq[0]
    return None, None


def cities_in_india(cities) -> bool:
    return any(c[1] == "India" for c in cities)


def _work_mode(title: str, location: str, remote_flag, workplace, desc: str,
               city: str | None) -> str | None:
    wp = (workplace or "").strip().lower().replace("_", "-")
    if wp:
        if "hybrid" in wp:
            return "Hybrid"
        if "remote" in wp:
            return "Remote"
        if wp in ("on-site", "onsite", "on site", "office", "in-office", "in office", "inoffice"):
            return "On-site"
    head = f"{title} | {location}"
    if _HYBRID_WORD.search(head):
        return "Hybrid"
    if remote_flag or _REMOTE_WORDS.search(head):
        return "Remote"
    if _ONSITE_WORDS.search(head):
        return "On-site"
    if desc and _HYBRID_DESC.search(desc[:4000]):
        return "Hybrid"
    if city:
        return "On-site"
    return None


# --------------------------------------------------------------------------- #
# Level
# --------------------------------------------------------------------------- #
_L_INTERN = re.compile(r"(?i)\b(intern|interns|internship|internships|co-?op|summer analyst|"
                       r"industrial training|stipend)\b")
_L_TRAINEE = re.compile(r"(?i)\b(trainee|trainees|apprentice|apprenticeship|graduate trainee|"
                        r"management trainee)\b|\bGET\b")
_L_FRESHER = re.compile(
    r"(?i)\b(fresher|freshers|entry[- ]level|new[- ]grads?|new graduates?|early[- ]career|"
    r"campus hire|campus|university grad(uate)?s?|recent grad(uate)?s?)\b|"
    r"(?<![\w-])(?<!post[- ])(?<!post)graduate(?!\s+(?:degree|studies|student|school))\b|"
    r"\b0\s*(?:-|–|to)\s*1\s*(?:years?|yrs?)\b")
_L_JUNIOR = re.compile(r"(?i)\b(junior|jr\.?|associate (?:software |data |ml |qa |cloud |devops )?"
                       r"(?:engineer|developer|consultant|analyst|programmer))(?![\w])|"
                       r"\b(?:sde|swe|engineer|developer|analyst)[\s-]*(?:i|1)\b(?![\w-])")
_L_MID = re.compile(r"(?i)\b(?:sde|swe|engineer|developer|analyst)[\s-]*(?:ii|2)\b(?![\w-])|"
                    r"\bmid[- ](?:level|senior)\b|\bmid(?:-?level)?\s+(?:engineer|developer|analyst|designer)\b")
_L_SENIOR = re.compile(r"(?i)\b(senior|sr\.?|(?<!technical )staff(?!\s+(?:accountant|nurse|auditor|writer))|"
                       r"principal|distinguished)(?![\w])|"
                       r"\b(?:sde|swe|engineer|developer)[\s-]*(?:iii|iv|3|4)\b(?![\w-])")
_L_LEAD = re.compile(
    r"(?i)\b(lead|tech lead|team lead|head|director|vp|vice president|architect|chief|cto|ceo|"
    r"cfo|coo|cio|ciso)\b(?!\s+(?:gen|generation|generator|qualification|management)\b)|"
    r"(?<!" + r")(?<!".join(["product", "project", "program", "account", "success", "community",
                              "media", "content", "relationship", "campaign", "partner",
                              "partnership", "channel", "category", "brand", "territory",
                              "office", "case", "marketing", "seo", "growth", "release",
                              "delivery", "implementation", "onboarding", "property", "store",
                              "shift", "accounts"]) +
    r")\s+manager\b|^manager\b|\b(?:engineering|people|general|senior|area|regional|country|"
    r"operations|sales|hr|finance|it|qa|data|technical|development|software)\s+manager\b")

_YEARS_RANGE = re.compile(
    r"(?i)(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)")
_YEARS_MIN = re.compile(
    r"(?i)(?:minimum|min\.?|at\s*least|atleast|over|more than)\s*(?:of\s*)?(\d{1,2})\s*\+?\s*"
    r"(?:years?|yrs?)")
_YEARS_PLUS = re.compile(r"(?i)(\d{1,2})\s*(?:\+|plus)\s*(?:years?|yrs?)")
_YEARS_PLAIN = re.compile(r"(?i)(\d{1,2})\s*(?:years?|yrs?)")
_EXP_NEAR = re.compile(r"(?i)experience|exp\b|expertise|background|industry|professional|"
                       r"working|hands[- ]on|track record|relevant")
_DESC_FRESHER = re.compile(
    r"(?i)\bfreshers?\s+(?:can|may|are|welcome|eligible|apply)|\bentry[- ]level\s+(?:role|"
    r"position|job|opportunity)|\bno (?:prior )?experience (?:is )?(?:required|needed)|"
    r"\bnew grad(?:uate)?s?\b")


def years_required(text: str) -> float | None:
    """First years-of-experience requirement in the text ('2-4 years' → 2), or None."""
    if not text:
        return None
    best = None
    for rx, kind in ((_YEARS_RANGE, "range"), (_YEARS_MIN, "min"), (_YEARS_PLUS, "plus"),
                     (_YEARS_PLAIN, "plain")):
        for m in rx.finditer(text):
            ctx_after = text[m.end(): m.end() + 70]
            ctx_before = text[max(0, m.start() - 45): m.start()]
            if not (_EXP_NEAR.search(ctx_after) or re.search(r"(?i)experience|exp\b", ctx_before)):
                continue
            try:
                n = float(m.group(1))
            except ValueError:
                continue
            if n > 25:
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), n)
            break
    return None if best is None else best[1]


def _years_level(text: str) -> str | None:
    """First years-of-experience requirement in the text → level."""
    n = years_required(text)
    if n is None:
        return None
    if n < 1:
        return "Fresher"
    if n < 3:
        return "Junior"
    if n < 6:
        return "Mid"
    return "Senior"


_SOURCE_LEVEL = [
    (re.compile(r"(?i)intern|student|stagiair|praktik|working student"), "Internship"),
    (re.compile(r"(?i)trainee|apprentice|graduate program"), "Trainee"),
    (re.compile(r"(?i)entry|fresher|graduate|junior[- ]?level|no experience|beginner"), "Fresher"),
    (re.compile(r"(?i)^associate$|junior"), "Junior"),
    (re.compile(r"(?i)\bmid|intermediate"), "Mid"),
    (re.compile(r"(?i)senior|expert"), "Senior"),
    (re.compile(r"(?i)director|executive|manager|management|lead|head"), "Lead"),
]


# Roman grade after a role word: "Engineer II", "Analyst III, Risk", "Specialist IV (Ops)".
_GRADE = re.compile(r"(?<=[A-Za-z])\s+(I|II|III|IV|V|VI)\s*(?=$|[,(\-–—|/:])")


def _level(title: str, hint_levels: list[str], desc: str) -> str | None:
    t = title or ""
    if _L_INTERN.search(t):
        return "Internship"
    if _L_TRAINEE.search(t):
        return "Trainee"
    if _L_FRESHER.search(t):
        return "Fresher"
    if _L_LEAD.search(t):
        return "Lead"
    if _L_SENIOR.search(t):
        return "Senior"
    g = _GRADE.search(t)
    if g:                     # "Analyst III": the grade beats description boilerplate
        return {"I": "Junior", "II": "Junior", "III": "Mid"}.get(g.group(1), "Senior")
    if _L_JUNIOR.search(t):
        return "Junior"
    if _L_MID.search(t):
        return "Mid"
    lvl = _years_level(t)
    if lvl:
        return lvl
    for h in hint_levels:
        h = (h or "").strip()
        if not h or re.fullmatch(r"(?i)not applicable|n/?a|none|other|any", h):
            continue
        if re.search(r"(?i)mid[- ]senior", h):
            return "Mid"
        for rx, lvl in _SOURCE_LEVEL:
            if rx.search(h):
                return lvl
    lvl = _years_level(desc[:6000] if desc else "")
    if lvl:
        return lvl
    if desc and _DESC_FRESHER.search(desc[:6000]):
        return "Fresher"
    return None


# --------------------------------------------------------------------------- #
# Job type
# --------------------------------------------------------------------------- #
def _type_from_value(v: str) -> str | None:
    s = (v or "").strip().lower().replace("_", " ")
    if not s:
        return None
    if re.search(r"intern|stage|praktikum|traineeship|apprentice", s):
        return "Internship"
    if re.search(r"freelanc", s):
        return "Freelance" if "contract" not in s else "Contract"
    if re.search(r"part[\s-]*time|parttime", s):
        return "Part-time"
    if re.search(r"contract|temporary|temp\b|fixed[\s-]*term|seasonal|c2h", s):
        return "Contract"
    if re.search(r"full[\s-]*time|fulltime|permanent|regular|salaried|vollzeit|unbefristet", s):
        return "Full-time"
    return None


_T_TITLE = [
    (re.compile(r"(?i)\bfreelanc\w*\b"), "Freelance"),
    (re.compile(r"(?i)\b(contract|contractor|contractual|temporary|temp|fixed[- ]term|"
                r"c2h|contract[- ]to[- ]hire)\b"), "Contract"),
    (re.compile(r"(?i)\bpart[- ]?time\b"), "Part-time"),
    (re.compile(r"(?i)\bfull[- ]?time\b|\bpermanent\b"), "Full-time"),
]
_T_DESC = re.compile(
    r"(?i)(?P<ft>\bfull[- ]?time\b|\bpermanent\s+(?:role|position|job|employment|contract|"
    r"opportunity)\b)|(?P<pt>\bpart[- ]?time\b)|"
    r"(?P<ct>\b(?:contract|contractual|temporary|fixed[- ]term)\s+(?:role|position|basis|job|"
    r"engagement|opportunity|assignment|employment)\b|\bcontract[- ]to[- ]hire\b|\bc2h\b|"
    r"\b\d+[- ](?:month|week)s?\s+contract\b)|(?P<fl>\bfreelance\s+(?:role|position|basis|"
    r"project|opportunity|work)\b)")


def _job_type(title: str, hint_types: list[str], desc: str, level: str | None) -> str | None:
    if level == "Internship":            # a "Full Time" internship is still an internship
        return "Internship"
    for h in hint_types:
        t = _type_from_value(h)
        if t:
            return t
    for rx, val in _T_TITLE:
        if rx.search(title or ""):
            return val
    if level == "Internship":
        return "Internship"
    if desc:
        m = _T_DESC.search(desc[:6000])
        if m:
            return {"ft": "Full-time", "pt": "Part-time", "ct": "Contract",
                    "fl": "Freelance"}[m.lastgroup]
    return None


# --------------------------------------------------------------------------- #
# Field (job family)
# --------------------------------------------------------------------------- #
FIELDS = ["Software Engineering", "Data & Analytics", "AI / ML", "DevOps & Cloud",
          "Cybersecurity", "QA & Testing", "Design (UI/UX)", "Product", "Marketing",
          "Sales & Business Dev", "Customer Support", "HR & Recruiting",
          "Finance & Accounting", "Operations", "Writing & Content", "Healthcare",
          "Education", "Legal", "Engineering (Core)", "Other"]

# Ordered: the first rule whose title pattern matches wins. Role nouns that are not
# engineering (sales, marketing, HR…) come before tech-domain words so that
# "Account Executive, AI Platform" is Sales, not AI / ML.
_FIELD_RULES: list[tuple[str, str]] = [
    ("Healthcare", r"^(?!.*\b(?:software|developer|engineer\w*|data scientist|sales|account|"
              r"marketing|recruit\w*)\b).*\b(?:behavior(?:al)? analyst|bcba|rbt|"
              r"behavior technician|clinical|clinician|medical|nurse|nursing|therapist|"
              r"pharmacist|pharma\w*|physician|doctor|dentist|dental|psychologist|"
              r"counsell?or|caregiver|patient care|radiolog\w*|phlebotom\w*)"),
    ("Legal", r"legal|lawyer|attorney|counsel|paralegal|advocate|complian\w*|regulatory|"
              r"\baml\b|\bkyc\b|anti[- ]money|\brisk\b|financial crime|fraud|"
              r"contracts? manager|company secretary|privacy officer"),
    ("HR & Recruiting", r"recruit\w*|talent|human resources|\bhr\b|hrbp|people (?:partner|"
              r"operations|ops|team|business partner)|payroll|sourcer|"
              r"learning (?:and|&) development|compensation|benefits"),
    ("Finance & Accounting", r"account(?:ant|ing|s payable|s receivable)|finance|financial|"
              r"\bfp&a\b|controller|treasury|\btax\b|taxation|audit\w*|bookkeep\w*|"
              r"chartered|credit analyst|billing|invoice|actuar\w*|underwrit\w*"),
    ("Design (UI/UX)", r"designer|ui/ux|ux/ui|\bui\b(?!\s*(?:developer|engineer|dev\b|architect))|"
              r"\bux\b|user experience|"
              r"product design|graphic|visual design|illustrat\w*|motion design|"
              r"user research\w*|ux research\w*|creative director|art director"),
    ("Marketing", r"marketing|marketer|lead gen\w*|\bseo\b|\bsem\b|growth market\w*|brand|social media|"
              r"demand gen\w*|performance market\w*|content market\w*|communications|"
              r"\bpr\b|public relations|digital market\w*|campaign|lifecycle|crm (?:manager|"
              r"specialist|executive)|influencer|community manager"),
    ("Sales & Business Dev", r"sales|account executive|\bae\b|business development|\bbdr\b|"
              r"\bsdr\b|\bbde\b|account manager|key account|partnerships?|channel partner|"
              r"pre[- ]?sales|solutions? (?:engineer|consultant)|sales engineer|"
              r"inside sales|revenue|go[- ]to[- ]market|\bgtm\b|business (?:development )?"
              r"(?:executive|associate)|relationship manager|merchant acquisition"),
    ("Customer Support", r"customer (?:support|service|success|care|experience)|support "
              r"(?:engineer|specialist|agent|analyst|associate|executive|representative)|"
              r"technical support|help ?desk|service desk|call cent\w*|client success|"
              r"\bcsm\b|\bcx\b|chat support|voice process|non[- ]voice"),
    ("Writing & Content", r"technical writer|writer|copywrit\w*|editor|content "
              r"(?:creator|strategist|specialist|developer|lead|manager|associate)|"
              r"journalist|documentation|proofread\w*|translator|transcription"),
    ("Product", r"product (?:manager|owner|lead|management|director|head|analyst|ops|"
              r"operations|specialist)|\bpm\b|\bapm\b|head of product|vp,? product|"
              r"chief product"),
    ("QA & Testing", r"\bqa\b|quality assurance|\bsdet\b|tester|testing|test (?:engineer|"
              r"analyst|lead|automation|manager|architect)|automation (?:test|qa)|"
              r"quality (?:engineer|analyst)|\bqc\b(?! analyst)"),
    ("Cybersecurity", r"security|cyber\w*|infosec|penetration|pentest\w*|\bsoc\b|appsec|"
              r"devsecops|threat|vulnerability|\biam\b|identity (?:and|&) access|"
              r"red team|blue team|forensic\w*|grc analyst"),
    ("AI / ML", r"machine learning|\bml\b|\bai\b|artificial intelligence|deep learning|"
              r"\bllms?\b|\bnlp\b|natural language|computer vision|\bcv engineer|mlops|"
              r"gen ?ai|generative|applied scien\w*|research scientist|research engineer|"
              r"(?:ml|ai|machine learning) scientist|scientist[ ,(-]+(?:ml|ai|machine learning)|"
              r"ai/ml|ml/ai|data scientist,? (?:ml|ai)|prompt engineer|ai trainer|"
              r"model (?:training|evaluation)|perception|robotics learning"),
    ("DevOps & Cloud", r"devops|\bsre\b|site reliability|cloud|infrastructure|infra\b|"
              r"platform engineer|kubernetes|systems? administrator|sysadmin|"
              r"network (?:engineer|administrator|architect)|linux admin\w*|"
              r"release engineer|build engineer|reliability|observability|"
              r"systems engineer|it (?:support|administrator|operations|infrastructure)"),
    ("Data & Analytics", r"\bdata\b(?!\s+entry)|analytics|business intelligence|\bbi\b|"
              r"business analyst|(?:reporting|insights?|sql|mis|bi|product|marketing|"
              r"operations|people|pricing|research) analyst|"
              r"\betl\b|sql developer|database|\bdba\b|statistic\w*|data scientist|"
              r"insights|reporting|power bi|tableau|quantitative|\bquant\b|mis executive"),
    ("Engineering (Core)", r"mechanical|civil|electrical|electronics?|chemical|structural|"
              r"manufacturing|production engineer|hardware|vlsi|asic|fpga|\brf\b|"
              r"analog|pcb|process engineer|maintenance engineer|site engineer|hvac|"
              r"aerospace|mechatronics|instrumentation|metallurg\w*|"
              r"design engineer|piping|plant engineer|field service|quality control|"
              r"cad engineer|cae|thermal|power systems|substation|telecom engineer|"
              r"physical design|verification engineer|silicon|semiconductor|"
              r"robotics engineer|controls engineer|plc|scada"),
    ("Software Engineering", r"software|developer|programmer|\bsde\b|\bswe\b|engineer|"
              r"engineering|full[- ]?stack|front[- ]?end|back[- ]?end|mobile|\bios\b|"
              r"android|web|technical staff|\bmts\b|architect|tech lead|firmware|"
              r"embedded|game|blockchain|smart contract|salesforce|\bsap\b|\berp\b"),
    ("Healthcare", r"nurse|nursing|doctor|physician|medical|clinical|clinic|pharmac\w*|"
              r"therap\w*|healthcare|health care|dental|dentist|hospital|patient|"
              r"radiolog\w*|lab technician|care (?:coordinator|assistant|worker)|"
              r"psycholog\w*|counsel+or|dietitian|nutritionist|physio\w*|veterinar\w*"),
    ("Education", r"teacher|teaching|tutor|instructor|professor|lecturer|faculty|"
              r"curriculum|educat\w*|academic|trainer|coach|mentor|school|e-?learning|"
              r"instructional"),
    ("Operations", r"operations|\bops\b|complaints?|claims|process excellence|supply chain|logistics|procurement|purchas\w*|"
              r"warehouse|inventory|fleet|dispatch|program manager|project manager|"
              r"project coordinator|office manager|administrat\w*|admin\b|"
              r"executive assistant|personal assistant|virtual assistant|"
              r"chief of staff|business operations|strategy|consulting|"
              r"facilities|vendor management|data entry|back office|coordinator|"
              r"scrum master|delivery manager"),
]
_FIELD_RES = [(f, re.compile(r"(?i)(?:" + p + r")")) for f, p in _FIELD_RULES]

# Department / category names that don't match the title rules on their own.
_DEPT_EXTRA = [
    ("Software Engineering", re.compile(r"(?i)\b(development|programming|engineering|r&d|"
                                        r"technology|tech|information technology|it|"
                                        r"software|full[- ]stack|back[- ]end|front[- ]end)\b")),
    ("Customer Support", re.compile(r"(?i)\b(support|customer|service)\b")),
    ("Operations", re.compile(r"(?i)\b(operations|admin|administration|management|"
                              r"business|strategy|general)\b")),
    ("HR & Recruiting", re.compile(r"(?i)\b(people|hr)\b")),
    ("Data & Analytics", re.compile(r"(?i)\b(data|analytics|insights)\b")),
    ("Product", re.compile(r"(?i)\bproduct\b")),
    ("Design (UI/UX)", re.compile(r"(?i)\b(design|creative|ux)\b")),
    ("AI / ML", re.compile(r"(?i)\b(ai|ml|research)\b")),
]


# Engineering domains compete by POSITION in the title (the role noun usually comes
# first): "ML Engineer, AI Security" → AI / ML, "Security Engineer, AI" → Cybersecurity.
_DOMAIN_FIELDS = {"QA & Testing", "Cybersecurity", "AI / ML", "DevOps & Cloud",
                  "Data & Analytics", "Engineering (Core)"}


def _title_field(t: str) -> str | None:
    best = None                                   # (position, rule order, field)
    for order, (f, rx) in enumerate(_FIELD_RES):
        if f in _DOMAIN_FIELDS:
            m = rx.search(t)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), order, f)
        elif best is None and rx.search(t):
            # Non-engineering role nouns (Legal, HR, Sales, Design, Product…) come before the
            # domain rules in _FIELD_RULES and win outright; Software/Healthcare/Education/
            # Operations come after them and are used only when no domain rule matched.
            return f
    return best[2] if best else None


def _field(title: str, groups: list[str]) -> str:
    t = title or ""
    # A product designer is Design, a product marketing manager Marketing: rule order handles it.
    f = _title_field(t)
    if f:
        return f
    for g in groups:
        g = (g or "").strip()
        if not g:
            continue
        for f, rx in _FIELD_RES:
            if rx.search(g):
                return f
        for f, rx in _DEPT_EXTRA:
            if rx.search(g):
                return f
    return "Other"


# --------------------------------------------------------------------------- #
# Technologies
# --------------------------------------------------------------------------- #
# canonical → aliases. Alias prefixes:
#   (plain)   case-insensitive anywhere
#   "=Word"   case-SENSITIVE (only this exact spelling counts: "React", "Excel", "Swift")
#   "#x"      only inside the job's tags (short/ambiguous: "go", "r", "c", "js", "ts")
TECH: dict[str, list[str]] = {
    "Python": ["python", "python3"],
    "Java": ["java", "core java", "java8", "java 8", "java 11", "java 17", "j2ee", "jee"],
    "JavaScript": ["javascript", "ecmascript", "es6", "#js", "vanilla js"],
    "TypeScript": ["typescript", "#ts"],
    "Go": ["golang", "go lang", "go programming", "go language", "go developer",
           "go engineer", "#go"],
    "Rust": ["=Rust", "rustlang", "#rust"],
    "C": ["c programming", "c language", "embedded c", "#c"],
    "C++": ["c++", "cpp", "c/c++"],
    "C#": ["c#", "csharp", "c sharp"],
    ".NET": [".net", "dotnet", ".net core", "dot net", "net core"],
    "ASP.NET": ["asp.net", "asp.net core", "aspnet"],
    "Kotlin": ["kotlin"],
    "Swift": ["=Swift", "swiftui", "#swift"],
    "Objective-C": ["objective-c", "objective c", "objc"],
    "Scala": ["scala"],
    "Ruby": ["ruby"],
    "Ruby on Rails": ["ruby on rails", "=Rails", "ror", "#rails"],
    "PHP": ["php"],
    "Laravel": ["laravel"],
    "Symfony": ["symfony"],
    "Perl": ["perl"],
    "R": ["r programming", "r language", "rstudio", "#r"],
    "Elixir": ["elixir"],
    "Haskell": ["haskell"],
    "Dart": ["dart"],
    "Solidity": ["solidity"],
    "MATLAB": ["matlab"],
    "Bash": ["bash", "shell scripting", "shell script", "unix shell"],
    "PowerShell": ["powershell"],
    "SQL": ["sql"],
    "PL/SQL": ["pl/sql", "plsql"],
    "T-SQL": ["t-sql", "tsql"],
    "NoSQL": ["nosql"],
    "PostgreSQL": ["postgresql", "postgres", "psql", "postgre sql"],
    "MySQL": ["mysql"],
    "MariaDB": ["mariadb"],
    "SQL Server": ["sql server", "mssql", "ms sql", "ms sql server", "microsoft sql server"],
    "Oracle": ["oracle", "oracle db", "oracle database"],
    "SQLite": ["sqlite"],
    "MongoDB": ["mongodb", "mongo"],
    "Cassandra": ["cassandra"],
    "DynamoDB": ["dynamodb"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch", "elastic search", "opensearch"],
    "Neo4j": ["neo4j"],
    "Firebase": ["firebase"],
    "Supabase": ["supabase"],
    "ClickHouse": ["clickhouse"],
    "React": ["=React", "react.js", "reactjs", "react js", "#react"],
    "React Native": ["react native", "react-native"],
    "Redux": ["redux"],
    "Next.js": ["next.js", "nextjs", "next js"],
    "Angular": ["angular", "angularjs", "angular.js"],
    "Vue.js": ["vue", "vue.js", "vuejs", "vue js"],
    "Nuxt": ["nuxt", "nuxt.js", "nuxtjs"],
    "Svelte": ["svelte", "sveltekit"],
    "jQuery": ["jquery"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "Sass": ["sass", "scss"],
    "Tailwind CSS": ["tailwind", "tailwindcss", "tailwind css"],
    "Bootstrap": ["bootstrap"],
    "Webpack": ["webpack"],
    "Node.js": ["node.js", "nodejs", "node js", "=Node", "#node"],
    "Express.js": ["express.js", "expressjs", "#express"],
    "NestJS": ["nestjs", "nest.js"],
    "Django": ["django"],
    "Flask": ["flask"],
    "FastAPI": ["fastapi"],
    "Spring Boot": ["spring boot", "springboot", "spring-boot"],
    "Spring": ["spring framework", "spring mvc", "#spring"],
    "Hibernate": ["hibernate"],
    "GraphQL": ["graphql"],
    "REST APIs": ["=REST", "=RESTful", "restful", "rest api", "rest apis", "restful apis"],
    "gRPC": ["grpc"],
    "Microservices": ["microservices", "microservice", "micro-services"],
    "WordPress": ["wordpress"],
    "Shopify": ["shopify"],
    "Flutter": ["flutter"],
    "Android": ["android"],
    "iOS": ["=iOS", "#ios"],
    "Jetpack Compose": ["jetpack compose"],
    "Xamarin": ["xamarin"],
    "Unity": ["unity3d", "unity engine", "unity developer", "unity game", "#unity"],
    "Unreal Engine": ["unreal engine", "unreal", "ue5"],
    "AWS": ["aws", "amazon web services"],
    "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud", "google cloud platform"],
    "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s", "eks", "aks", "gke"],
    "OpenShift": ["openshift"],
    "Helm": ["=Helm", "#helm"],
    "Terraform": ["terraform"],
    "Ansible": ["ansible"],
    "Jenkins": ["jenkins"],
    "GitHub Actions": ["github actions"],
    "GitLab CI": ["gitlab ci", "gitlab-ci", "gitlab ci/cd"],
    "CircleCI": ["circleci"],
    "Argo CD": ["argocd", "argo cd"],
    "CI/CD": ["ci/cd", "cicd", "ci cd"],
    "Linux": ["linux", "ubuntu", "rhel", "centos", "unix"],
    "Git": ["git"],
    "GitHub": ["github"],
    "GitLab": ["gitlab"],
    "Bitbucket": ["bitbucket"],
    "Nginx": ["nginx"],
    "Prometheus": ["prometheus"],
    "Grafana": ["grafana"],
    "Datadog": ["datadog"],
    "New Relic": ["new relic", "newrelic"],
    "Splunk": ["splunk"],
    "ELK Stack": ["elk", "elk stack", "kibana", "logstash"],
    "Kafka": ["kafka"],
    "RabbitMQ": ["rabbitmq"],
    "Celery": ["celery"],
    "Spark": ["apache spark", "=Spark", "#spark"],
    "PySpark": ["pyspark"],
    "Hadoop": ["hadoop", "hdfs", "mapreduce"],
    "Hive": ["=Hive", "apache hive", "hiveql"],
    "Flink": ["flink"],
    "Snowflake": ["snowflake"],
    "Databricks": ["databricks"],
    "BigQuery": ["bigquery", "big query"],
    "Redshift": ["redshift"],
    "dbt": ["=dbt", "dbt core", "dbt cloud"],
    "Airflow": ["airflow", "apache airflow"],
    "ETL": ["etl"],
    "Informatica": ["informatica"],
    "Talend": ["talend"],
    "SSIS": ["ssis"],
    "Alteryx": ["alteryx"],
    "Power BI": ["power bi", "powerbi", "power-bi"],
    "Tableau": ["tableau"],
    "Looker": ["looker"],
    "Excel": ["=Excel", "ms excel", "microsoft excel", "advanced excel", "#excel"],
    "VBA": ["vba"],
    "SAS": ["=SAS"],
    "SPSS": ["spss"],
    "Google Analytics": ["google analytics", "ga4"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "scikit-learn": ["scikit-learn", "sklearn", "scikit learn"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow"],
    "Keras": ["keras"],
    "Hugging Face": ["hugging face", "huggingface", "transformers library"],
    "LangChain": ["langchain"],
    "LlamaIndex": ["llamaindex", "llama index"],
    "LLM": ["llm", "llms", "large language model", "large language models"],
    "RAG": ["=RAG", "retrieval augmented generation", "retrieval-augmented generation"],
    "OpenAI API": ["openai api", "gpt-4", "gpt-4o", "chatgpt api"],
    "OpenCV": ["opencv"],
    "CUDA": ["cuda"],
    "MLflow": ["mlflow"],
    "Selenium": ["selenium"],
    "Playwright": ["playwright"],
    "Cypress": ["cypress"],
    "Appium": ["appium"],
    "JUnit": ["junit"],
    "TestNG": ["testng"],
    "pytest": ["pytest"],
    "Jest": ["jest"],
    "JMeter": ["jmeter"],
    "Postman": ["postman"],
    "Cucumber": ["cucumber", "bdd cucumber"],
    "Figma": ["figma"],
    "Sketch": ["=Sketch", "#sketch"],
    "Adobe XD": ["adobe xd"],
    "Photoshop": ["photoshop"],
    "Illustrator": ["adobe illustrator", "=Illustrator"],
    "After Effects": ["after effects"],
    "Salesforce": ["salesforce", "sfdc", "salesforce apex"],
    "HubSpot": ["hubspot"],
    "SAP": ["=SAP", "sap hana", "sap abap", "abap", "s/4hana", "s4hana"],
    "Workday": ["workday"],
    "ServiceNow": ["servicenow"],
    "Zendesk": ["zendesk"],
    "Jira": ["jira"],
    "Confluence": ["confluence"],
    "Tally": ["=Tally", "tally erp", "tally prime", "tally erp 9"],
    "QuickBooks": ["quickbooks"],
    "Xero": ["xero"],
    "Marketo": ["marketo"],
    "Blockchain": ["blockchain", "web3", "ethereum"],
    "Verilog": ["verilog", "systemverilog"],
    "VHDL": ["vhdl"],
    "AutoCAD": ["autocad"],
    "SolidWorks": ["solidworks"],
    "CATIA": ["catia"],
    "ANSYS": ["ansys"],
    "Revit": ["revit"],
    "STAAD Pro": ["staad", "staad pro", "staad.pro"],
    "PLC": ["=PLC", "plc programming"],
    "SCADA": ["scada"],
    "Wireshark": ["wireshark"],
    "Burp Suite": ["burp suite", "burpsuite"],
    "SIEM": ["siem"],
}

# alias → list[(canonical, mode)] where mode is "any" / "cs:<Exact>" / "tag"
_ALIAS: dict[str, list[tuple[str, str]]] = {}
_MAX_WORDS = 1
for _canon, _als in TECH.items():
    for _a in _als:
        if _a.startswith("="):
            key, mode = _a[1:].lower(), "cs:" + _a[1:]
        elif _a.startswith("#"):
            key, mode = _a[1:].lower(), "tag"
        else:
            key, mode = _a.lower(), "any"
        _ALIAS.setdefault(key, []).append((_canon, mode))
        _MAX_WORDS = max(_MAX_WORDS, len(key.split()))
# "c/c++" means both languages.
_ALIAS["c/c++"] = [("C++", "any"), ("C", "any")]

_TOKEN_RE = re.compile(r"\.net\b|[A-Za-z0-9+#][A-Za-z0-9+#./\-]*", re.I)


def _lookup(orig: str, in_tag: bool) -> list[str]:
    hits = _ALIAS.get(orig.lower())
    if not hits:
        return []
    out = []
    for canon, mode in hits:
        if mode == "any" or (mode == "tag" and in_tag) or \
                (mode.startswith("cs:") and (orig == mode[3:] or in_tag)):
            out.append(canon)
    return out


def _scan_techs(text: str, in_tag: bool, out: list[str]) -> None:
    if not text:
        return
    toks = []
    for m in _TOKEN_RE.finditer(text):
        t = m.group(0)
        if t.lower() != ".net":
            t = t.rstrip(".-/")
        if t:
            toks.append(t)
    i, n = 0, len(toks)
    while i < n:
        matched = False
        for k in range(min(_MAX_WORDS, n - i), 1, -1):   # multi-word aliases, longest first
            phrase = " ".join(toks[i:i + k])
            hits = _lookup(phrase, in_tag)
            if hits:
                for h in hits:
                    if h not in out:
                        out.append(h)
                i += k
                matched = True
                break
        if matched:
            continue
        tok = toks[i]
        hits = _lookup(tok, in_tag)
        if not hits and re.search(r"[/.\-]", tok):
            for part in re.split(r"(?i)[/\-]|\.(?!net\b|js\b)", tok):
                if part.lower().endswith(".net") and part.lower() != ".net":
                    hits += _lookup(".net", in_tag)
                part = part.strip(".")
                if part:
                    hits += _lookup(part, in_tag)
        for h in hits:
            if h not in out:
                out.append(h)
        i += 1


def technologies(title: str, tags: list[str], desc: str, cap: int = 10) -> list[str]:
    out: list[str] = []
    _scan_techs(title or "", False, out)
    for t in tags or []:
        t = str(t or "")
        whole = _lookup(t.strip(), True)
        if whole:
            for h in whole:
                if h not in out:
                    out.append(h)
        else:
            _scan_techs(t, True, out)
    _scan_techs((desc or "")[:4000], False, out)
    return out[:cap]


def tech_canonical(term: str) -> str | None:
    """'Postgres' → 'PostgreSQL', 'React.js' → 'React' (None if not a known technology)."""
    t = (term or "").strip()
    if not t:
        return None
    hits = _ALIAS.get(t.lower())
    if hits:
        return hits[0][0]
    if t in TECH:
        return t
    low = t.lower()
    for canon in TECH:
        if canon.lower() == low:
            return canon
    return None


def tech_fit_aliases(term: str) -> list[str]:
    """Lowercase aliases of the technology `term` names (tag-only short ones excluded)."""
    canon = tech_canonical(term)
    if not canon:
        return []
    out = [canon.lower()]
    for a in TECH.get(canon, []):
        if a.startswith("#"):
            continue
        a = a.lstrip("=").lower()
        if a not in out:
            out.append(a)
    return out


# --------------------------------------------------------------------------- #
# Can someone living in India apply?
# --------------------------------------------------------------------------- #
_IST = re.compile(r"\bIST\b(?:\s*(?:time ?zone|hours|overlap))?|\b(?:overlap with|in) IST\b")
_OPEN_LOC = re.compile(r"(?i)\b(anywhere|worldwide|world[- ]?wide|global(?:ly)?|"
                       r"international|apac|asia[- ]pacific|asia|india|ist)\b")
_OPEN_TEXT = re.compile(
    r"(?i)\b(?:work from anywhere|anywhere in the world|(?:hire|hiring|open to candidates|"
    r"remote) (?:from )?(?:anywhere|worldwide|globally)|(?:fully |100% )?remote[ ,(-]+"
    r"(?:worldwide|global|anywhere)|location[- ]independent|"
    r"(?:in|across|from) (?:the )?(?:apac|asia[- ]pacific) (?:region|time ?zones?)|"
    r"indian standard time|"
    r"(?:candidates|applicants|people|engineers) (?:based |located )?in india)\b")
# "anywhere in the US" is not anywhere: an open phrase followed by a region is ignored.
_OPEN_THEN_REGION = re.compile(
    r"(?i)\s*(?:in|within|from|across)\s+(?:the\s+)?(?:continental\s+|contiguous\s+)?"
    r"(?:US\b|U\.S|USA|United States|UK\b|United Kingdom|Europe|EU\b|Canada|Americas|"
    r"LATAM|Latin America|North America|EMEA)")
# A region named in the title: "Engineer (USA)", "Support (AMERICAS - Remote)", "Analyst - US".
_TITLE_REGION = re.compile(
    r"(?:[(\[]|\s[-–|]\s)\s*(?:(?i:remote)\s*[-–,]?\s*)?(?:US|USA|U\.S\.|UK|EU|EMEA|LATAM|AMER|"
    r"AMERICAS|Americas|North America|Europe|Canada)\b")


def _open_text(text: str):
    for m in _OPEN_TEXT.finditer(text):
        if not _OPEN_THEN_REGION.match(text, m.end()):
            return m
    return None


# "India" listed among allowed countries: "US, UK, India, Singapore" / "open to: India".
_INDIA_IN_LIST = re.compile(r"(?i)(?:countries|regions|locations|based in|located in|"
                            r"open to|eligible|hire in|hiring in)[^.\n]{0,80}\bindia\b")
_RESTRICT_TEXT = re.compile(
    r"(?i)\b(?:(?:US|U\.S\.|USA|UK|EU|Canada|Europe|EMEA|LATAM|North America|Americas)"
    r"[- ](?:only|based only)|"
    r"(?:must|should|need to|required to) (?:be )?(?:currently )?(?:based|located|reside|"
    r"residing|live|living)(?: in)? (?:the |one of the following[^.]{0,40})?"
    r"(?:US|U\.S\.|USA|United States|UK|United Kingdom|EU|European Union|Europe|Canada|"
    r"EMEA|LATAM|Latin America|North America|Americas|Germany|Australia)|"
    r"(?:legally )?(?:authori[sz]ed|eligible) to work in the (?:US|U\.S\.|United States|UK)|"
    r"(?:US|U\.S\.) (?:citizens?(?:hip)?|persons?|work authori[sz]ation)|"
    r"(?:active |current )?(?:security|secret|TS/SCI) clearance|"
    r"EU work permit|right to work in the (?:UK|EU|US)|"
    r"(?:work|overlap|available)[^.\n]{0,25}\b(?:PST|PT|EST|ET|CST|CET|CEST|GMT|BST|EET|"
    r"pacific|eastern|central european) (?:hours|time ?zone|business hours)|"
    r"within [±+-]?\s?\d+ ?(?:h|hours?) of (?:CET|GMT|UTC|EST|PST|ET|PT))\b")
_REGION_LOC = re.compile(r"(?i)\b(europe|emea|eu|latam|latin america|north america|"
                         r"americas|us|usa|uk|canada|cet|est|pst)\b")


_SPONSOR = re.compile(r"(?i)visa sponsorship|sponsor(?:ing|s)? (?:your |a |the |work |employment )?"
                      r"(?:visas?|work permits?)|we (?:can |will )?sponsor|relocation (?:support|"
                      r"assistance|package|bonus|allowance)|relocate you|help(?:ing)? you relocate")
_NO_SPONSOR = re.compile(r"(?i)(?:no|not|unable to|cannot|can't|don't|do not|won't|will not|"
                         r"without)[^.\n]{0,40}(?:sponsor|relocation)")


_COUNTRY_NAMES_RE = re.compile(r"(?i)\b(" + "|".join(
    re.escape(a) for al in COUNTRIES.values() for a in al if len(a) > 3) + r")\b")


def _loc_note(prefix: str, loc: str) -> str:
    """'Toronto | San Francisco | Canada | …' → 'Toronto, San Francisco +3 more' (≤ 120 chars)."""
    parts = []
    for p in re.split(r"\s*[|;]\s*", loc or ""):
        p = p.strip(" ,")
        if p and p.lower() not in (x.lower() for x in parts):
            parts.append(p)
    shown = ", ".join(parts[:2]) + (f" +{len(parts) - 2} more" if len(parts) > 2 else "")
    out = prefix + shown
    return out if len(out) <= 120 else out[:119].rstrip(" ,") + "…"


def _phrase(text: str, m) -> str:
    a = max(0, m.start() - 30)
    b = min(len(text), m.end() + 30)
    snip = re.sub(r"\s+", " ", text[a:b]).strip(" ,.;:-")
    if a > 0 and " " in snip:
        snip = snip.split(" ", 1)[1]
    if b < len(text) and " " in snip:
        snip = snip.rsplit(" ", 1)[0]
    return snip[:120]


def india_eligibility(title: str, location: str, country: str | None, work_mode: str | None,
                      desc: str) -> tuple[str, str | None]:
    """('Open to India' | 'Region-restricted' | 'Unclear', the phrase that decided it)."""
    loc = location or ""
    text = f"{title or ''}\n{(desc or '')[:6000]}"
    if country == "India":
        return "Open to India", loc[:120] or "India"
    m = _TITLE_REGION.search(title or "")
    if m and not re.search(r"(?i)india|apac|asia|global|worldwide", title or ""):
        return "Region-restricted", (title or "")[:120]
    m = _RESTRICT_TEXT.search(loc)
    if m:
        return "Region-restricted", _phrase(loc, m)
    m = _OPEN_LOC.search(loc)
    if m and not (m.group(1).lower() == "ist" and m.group(1) != "IST"):
        return "Open to India", loc[:120]
    # The description may only OPEN a job whose place of work is not fixed abroad:
    # an office job in Munich is not open to India because the company has an India office.
    office_abroad = bool(country) and work_mode != "Remote"
    if not office_abroad:
        m = _open_text(text) or _IST.search(text) or \
            (_INDIA_IN_LIST.search(text) if work_mode == "Remote" else None)
        if m:
            return "Open to India", _phrase(text, m)
    m = _RESTRICT_TEXT.search(loc) or _RESTRICT_TEXT.search(text)
    if m:
        src = loc if _RESTRICT_TEXT.search(loc) else text
        return "Region-restricted", _phrase(src, m)
    if country:                       # remote-only-in X, or an office outside India
        if work_mode == "Remote":
            many = len({x.lower() for x in _REGION_LOC.findall(loc)} |
                       {c.lower() for c in _COUNTRY_NAMES_RE.findall(loc)}) > 1
            return "Region-restricted", _loc_note(
                "Remote, limited to: " if many else f"Remote, {country} only: ", loc)
        if _SPONSOR.search(text) and not _NO_SPONSOR.search(text):
            return "Unclear", "Visa sponsorship / relocation mentioned"
        return "Region-restricted", _loc_note(f"Located in {country}: ", loc)
    if _REGION_LOC.search(loc) and not re.search(r"(?i)anywhere|worldwide", loc):
        return "Region-restricted", loc[:120]
    return "Unclear", None


# --------------------------------------------------------------------------- #
# Public: tag one job
# --------------------------------------------------------------------------- #
def tag_job(*, title: str, location: str, remote: bool, tags: list[str] | None,
            description: str, hints: dict | None = None, company_direct: bool = False) -> dict:
    """
    hints (all optional, from the job board itself):
      employment_type: str | list   e.g. "Full-time", "FullTime", "fulltime_permanent"
      experience: str | list         e.g. "Entry Level", "Mid-Senior Level"
      department: str | list         department / team / category names
      workplace: str                 "remote" / "hybrid" / "onsite"
      location_extra: str | list     more location text (offices, country fields)
      remote: bool                   explicit remote flag
    """
    hints = hints or {}

    def lst(v):
        if not v:
            return []
        if isinstance(v, (list, tuple)):
            return [str(x) for x in v if x]
        return [str(v)]

    title = title or ""
    desc = description or ""
    loc_text = " | ".join([location or ""] + lst(hints.get("location_extra")))
    if (location or "").strip().lower() in ("not specified",):
        loc_text = " | ".join(lst(hints.get("location_extra")))
    # The job's own location first; the board's office list only when that says nothing.
    own = "" if (location or "").strip().lower() in ("not specified",) else (location or "")
    city, country = parse_location(own)
    if not city and not country:
        city, country = parse_location(" | ".join(lst(hints.get("location_extra"))))
    if not city and not country:
        # Title sometimes carries the place: "Backend Engineer - Bangalore".
        city, country = parse_location(title)
    remote_flag = bool(remote) or bool(hints.get("remote"))
    work_mode = _work_mode(title, loc_text, remote_flag, hints.get("workplace"), desc, city)
    level = _level(title, lst(hints.get("experience")), desc)
    job_type = _job_type(title, lst(hints.get("employment_type")), desc, level)
    groups = lst(hints.get("department")) + [str(t) for t in (tags or [])]
    elig, note = india_eligibility(title, own or loc_text, country, work_mode, desc)
    return {
        "city": city,
        "country": country,
        "work_mode": work_mode,
        "level": level,
        "job_type": job_type,
        "field": _field(title, groups),
        "technologies": technologies(title, list(tags or []), desc),
        "company_direct": bool(company_direct),
        "india_eligibility": elig,
        "eligibility_note": note,
    }
