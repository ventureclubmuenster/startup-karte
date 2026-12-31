"""Fine map categories. The sources and scouts only know rough ones ("Gesundheit & Bio"); refine() turns the rough one
plus name and description into the category shown on the map. Every name in CATEGORIES needs an icon in app.js.
A manual `domain,sector,<category>` line in overrides.csv always wins."""
import re

UNKNOWN = "Noch offen"   # nothing known about what the startup does
CATEGORIES = [
    "KI & Daten", "Software & SaaS", "IT-Sicherheit", "Marketing & Medien", "Handel & E-Commerce", "Recht & Verwaltung",
    "Fintech & Insurtech", "Medizintechnik", "Biotech & Pharma", "Gesundheit & Pflege", "Klima & Energie", "Landwirtschaft",
    "Mobilität & Logistik", "Luft- & Raumfahrt", "Robotik", "Chips & Photonik", "Industrie & Hardware", "Food & Getränke",
    "Mode & Lifestyle", "Gaming & Freizeit", "Bildung", "HR & Recruiting", "Immobilien & Bau", "Gesellschaft & Soziales",
]
# rough category -> what is left of it when no finer rule matches
REST = {"Gesundheit & Bio": "Gesundheit & Pflege", "Konsum & Food": "Mode & Lifestyle", "Bildung & HR": "Bildung", "Sonstige": UNKNOWN}

SOFT = {"Software & SaaS", "KI & Daten", "Sonstige"}
MAKE = {"Industrie & Hardware", "Software & SaaS", "KI & Daten", "Sonstige"}
SHOP = {"Konsum & Food", "Sonstige"}
MED = {"Gesundheit & Bio", "Sonstige"}

# (category, rough categories it may be taken from; None = any, pattern). First match wins, so special before general.
RULES = [
    ("Luft- & Raumfahrt", None, r"satellit(?!en-? ?(und|daten|bild))|satellites?\b|raumfahrt|spacecraft|aerospace|raketen|\brockets?\b|launcher|\bluftfahrt|aviation|"
                                r"flugzeug|aircraft|\bdrohnen|\bdrones?\b|\bevtol|\buavs?\b|weltraum|in-orbit|\borbital"),
    ("Landwirtschaft", None, r"landwirt|agrar|agricult|agritech|agtech|\bfarm(ing|ers?|plan)?\b|\backer|\bernte|saatgut|pflanzenschutz|gewächshaus|"
                             r"unkraut|\bherde|nutztier|viehh|stallg|\bstall\b|weinbau|winzer|bodenanalys|precision farming|\bcrops?\b"),
    ("Robotik", MAKE | {"Mobilität & Logistik"}, r"robot(?!erfrei)|cobot|exoskelet|humanoid"),
    ("IT-Sicherheit", SOFT | {"Industrie & Hardware"}, r"cyber|it-?sicherheit|it-security|informationssicherheit|security (platform|software|operations|awareness|testing)|phishing|"
                              r"malware|ransomware|penetrationstest|pentest|verschlüssel|encryption|kryptograf|cryptograph|passwor|schwachstell|vulnerabilit|"
                              r"digitale identität|digital identit|identitätspr|\bsoc\b|datenschutz|dsgvo|gdpr|übernahme durch unbefugte|deepfake|sicherheitslösung für ki"),
    ("Chips & Photonik", MAKE, r"halbleiter|semiconductor|\bchips?\b|chip-|mikroelektronik|quant(en|um)|qubit|photon|optoelectr|\blasers?\b|laser-|\blidar|"
                                 r"\brisc-v|processor|transistor|wafer|terahertz|\bvcsel|spintron|\boptical|optische (sensor|bauteil|system)|memory industry|frequency comb"),
    ("Recht & Verwaltung", SOFT | {"Fintech & Insurtech"}, r"legal|\brecht(e|s)?\b|\brechts(?!sicher)|jurist|kanzlei|anwält|anwalt|notar|vertragsm|vertragspr|verträge|contract (management|review)|"
                              r"kommune|für (stadt)?verwaltungen|behörde|öffentliche[nr]? (hand|verwaltung|dienst|sektor)|govtech|vergabe|ausschreibung|bürger|compliance"),
    ("Gesellschaft & Soziales", {"Sonstige", "Software & SaaS", "Konsum & Food", "KI & Daten"}, r"ehrenamt|spenden|social impact|sozialunternehm|gemeinnützig|inklusion|barrierefrei|nachbarschaft|wirkungsorientiert|"
                                r"\bvereine?\b(?!bar)|gebärdensprach|demokrat|beteiligung von bürger|geflüchtet|sehbehindert|blinde\b"),
    ("Gaming & Freizeit", SHOP | SOFT | {"Mobilität & Logistik"}, r"\bspiele?(n|r)?\b|spielentwick|spieleentwick|spieler|brettspiel|\bgam(e|es|ing)\b|e-?sport|\bsport|fußball|fitness|\blaufen\b|kletter|"
                                r"\breise|\btravel|touris|urlaub|camping|wohnmobil|\bhotel|\bausflug|freizeit|\bevents?\b|veranstaltung|konzert|festival|\bmusi[kc]|ticket(?!s? system|system)|\bgolf|"
                                r"escape|virtual reality arcade|fahrradtour|wander|outdoor|abenteuer|\bhobby|geocaching|hochzeit|\bkunst\b|künstler|museum|\bfilm(?!-)|dating|\bflirt|erlebnis|gruppentraining|videospiel|virtual reality|\bvr\b|whirlpool|sauna|sammelkarten"),
    ("Food & Getränke", SHOP | {"Klima & Energie", "Gesundheit & Bio"}, r"food|lebensmittel|getränk|drinks?\b|\bwein\b|\bweine\b|\bbier|\bgin\b|spirituos|alkohol|kaffee|coffee|\btee\b|\btees\b|restaurant|gastro|snack|vegan|protein(?!h|s?\b.{0,20}(design|engin|therap))|"
                              r"\bessen\b|\bgericht|schokolad|süßig|\bnuss|nüsse|\bfleisch|\bfisch|\bmilch|\bkäse|\beis\b|\bbrot|backw|gewürz|\bsauce|\bsoße|müsli|\bobst|gemüse|frucht|"
                              r"\bhonig|kochbox|\bkochen|\brezepten?\b|kulinar|catering|knabber|süßungs|zucker|\bnahrung|supermarkt|\bpilz|\bhafer|limonade|smoothie|\bbowls?\b|dattel|cashew|kerne\b|nahversorgung|vorräte"),
    ("Marketing & Medien", SOFT | SHOP, r"marketing|werb(e|ung|ekampagn)|advertis|\bads?\b|\bseo\b|social[- ]media|influencer|creator|content|newsletter|podcast|\bmedien\b|\bmedia\b|"
                                 r"journalis|verlag|publish|\bvideos?\b|videoprod|branding|\bmarken? (wahr|gestal|kommun)|sponsoring|\bpr-|kampagne|storytelling|streaming|copywrit|\btexte\b"),
    ("HR & Recruiting", SOFT, r"recruit|bewerb(er|ung)|personal(wesen|abteil|besetz|planung|suche|vermittl|einsatz|dienst|gewinn)|human resources|\bhr\b|hr-|jobbörse|"
                              r"stellen(anz|markt|bes|such|verm)|talent|fachkräfte|arbeitgeber|benefits|workforce|zeiterfassung|schichtplan|hiring"),
    ("HR & Recruiting", {"Bildung & HR"}, r"recruit|rekrut|relocation|bewerb(er|ung)|personal|human resources|\bhr\b|hr-|\bjobs?\b|jobbörse|stellen(anz|markt|bes|such|verm)|"
                              r"karriere|mitarbeite(r|nd)|beschäftigt|employee|talent|fachkräfte|onboarding|arbeitgeber|\bteams?\b.{0,25}(kultur|feedback|coach)|benefit|workforce|zeiterfassung|"
                              r"schichtplan|dienstplan|freelancer|hiring|leadership|führungskr|organisationen"),
    ("Handel & E-Commerce", SOFT | SHOP, r"commerce\b|commerce-|online-?(shop|händler|handel|auktion)|onlinehändler|webshop|shopify|\bamazon|einzelhandel|\bretail|\bhandel(s|ssysteme)?\b|händler|marktplatz|marketplace|"
                                  r"point of sale|\bkasse|\bpos\b|produktdaten|produktpass|\bverkauf (gebraucht|von)|\bauktion|second-?hand|\bgebrauchte|\bgeschenk|gutschein|stationary stores|\bmieten statt|einkaufen"),
    ("Medizintechnik", {"Industrie & Hardware"}, r"medtech|medizin|medical|implant|prothes|orthop|surgical|surgery|chirurg|endoskop|röntgen|\beeg\b|\bekg\b|patient|dental|rollstuhl|klinik|hörger"),
    ("Medizintechnik", MED, r"medtech|medizintechn|medizinprodukt|medical (device|technology|imaging)|implant|prothes|orthop|surgical|surgery|chirurg|operation(en|ssaal)|endoskop|katheter|catheter|ultras(ound|chall|onic)|"
                             r"\bmrt\b|\bmri\b|\bnmr\b|röntgen|x-ray|\bct\b|bildgebung|imaging|microscop|mikroskop|\beeg\b|\bekg\b|\becg\b|sensor|messgerät|messsystem|monitoring device|wearable|\blaser|"
                             r"\bgerät|\bdevices?\b|hearing|hörger|brille|dental|zahn|stent|beatm|ventilat|glucose|insulinpump|neurostimul|stimulation|brain-|dekubitus|notrufsystem|hydrogel|bioprint|robot"),
    ("Biotech & Pharma", MED | {"Industrie & Hardware", "Konsum & Food"}, r"biotech|biopharm|pharma|wirkstoff|arznei|medikamentenentw|\bdrugs?\b|drug-|therapeutic|antikörper|antibod|\bgene?\b|gen(therap|om|e therap|e edit)|genom|\bdna\b|\brna\b|mrna|crispr|protein|peptid|"
                               r"\bzell|\bcells?\b|cellular|\benzym|bakteri|bacteri|mikrob|microb|viral|\bviren|vaccin|impfst|antibiot|krebs(therap|immun|diag|früh)|cancer|tumou?r|onkolog|oncolog|immun|biomark|"
                               r"molek|molecul|life[- ]scien|bioinformat|biosolution|bioscience|\blabor|\blabs?\b.{0,20}autom|assay|fibrose|biolog|stammzell|stem cell|organoid|ferment|in[- ]vitro|preclinic|clinical[- ]stage"),
    # Leftovers of "Sonstige": the general categories
    ("Gesundheit & Pflege", {"Sonstige"}, r"gesundheit|health|therap|patient|pflege\b|klinik|medizin|erinnerung|gefühl|bone\b"),
    ("Klima & Energie", {"Sonstige"}, r"klima|energ|solar|batter|\bcells? for special|cylindrical cells|wasserbeh|abwasser|umwelt|nachhalt|\bgrüne|recycl|fusion|\besg\b|lithium|elektrifizier"),
    ("Immobilien & Bau", {"Sonstige"}, r"immobil|wohn|\bbau|gebäude|coworking|arbeitsorte|\bräume|office space|workspace"),
    ("Mobilität & Logistik", {"Sonstige"}, r"automotive|driving|fahrzeug|\bauto|verkehr|logist|\bschiff|maritim"),
    ("Bildung", {"Sonstige"}, r"lern(en|inhalt)|wissensverm|bildung|training|coaching|methoden|education"),
    ("Industrie & Hardware", {"Sonstige"}, r"industri|material|oberfläch|luftlager|turbomasch|beschicht|\bmotor|antrieb|fertigung|sensor|technik\b|messung|produktion"),
    ("KI & Daten", {"Sonstige"}, r"\bki\b|\bai\b|\bki-|\bai-|daten|\bdata\b|analytics"),
    ("Software & SaaS", {"Sonstige"}, r"software|\bapps?\b|plattform|platform|digital|automatisier|cloud|prozess"),
]
_RULES = [(cat, rough, re.compile(p, re.I)) for cat, rough, p in RULES]
# "Startup aus dem Netzwerk ..." says where it was found, not what it does
_EMPTY = re.compile(r"^(junge[rs]? |ein )?(team|startup|start-up|unternehmen|technologieunternehmen|softwareunternehmen|gründung|projekt|biotech-team|life-science-unternehmen|konsumprodukt|marke)\b.{0,40}\b(aus|im|in|vom)\b[^.]*\.?$", re.I)


def refine(rough, name="", pitch=""):
    if rough in CATEGORIES and rough not in ("KI & Daten", "Software & SaaS", "Industrie & Hardware", "Klima & Energie",
                                            "Mobilität & Logistik", "Fintech & Insurtech", "Immobilien & Bau"):
        return rough
    text = re.sub(r"\s+", " ", pitch or "")
    text = name if _EMPTY.match(text) else f"{name} {text}"
    text = re.sub(r"\bGmbH\b.*?(?= |$)", " ", text)
    for category, allowed, pattern in _RULES:
        if (allowed is None or rough in allowed) and pattern.search(text):
            return category
    return REST.get(rough, rough)


def fix_umlauts(text):
    """'fÃ¼r' -> 'für': UTF-8 that was read as Windows-1252 somewhere on the way."""
    if not re.search(r"Ã[\x80-\xbf\u0152-\u2122]|â€", text or ""):
        return text
    return re.sub(r"Ã.|â€.", lambda m: _undo(m.group()), text)


def _undo(part):
    raw = b"".join(bytes([ord(ch)]) if ord(ch) < 256 else ch.encode("cp1252", "ignore") for ch in part)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return part
