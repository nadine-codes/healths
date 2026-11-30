"""Classification and summarizing logic.

Pure Python with no AWS code: the model call is passed in as `invoke(system, user) -> str`,
so the same functions can be reused later by an MCP server or voice briefing.

Code decides the evidence label, link, date and dedupe. The model decides sector, focus
areas, the own-words summary and whether a headline announces funding. Anything the model
returns is validated against the taxonomy and rejected if it does not fit. When no model is
available (or it fails), a keyword fallback fills the same fields so the site still works.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from . import config
from . import taxonomy as tx

Invoke = Callable[[str, str], str]

SYSTEM_PROMPT = (
    "You label health news for a reading list. You never give medical advice, dosing, or "
    "treatment recommendations. You never judge how good the evidence is; words like proven, "
    "breakthrough, or high-quality are not allowed. Summaries are neutral, in your own words, "
    "and at most two sentences. Only state facts present in the input. Reply with JSON only."
)

BANNED_WORDS = re.compile(r"\b(proven|proves|breakthrough|miracle|cure[sd]?|high[- ]quality evidence)\b", re.I)
AMOUNT_RE = re.compile(r"\$\s?\d+(?:\.\d+)?\s?(?:million|billion|[mb]n?)\b", re.I)


_BLOCKED = re.compile(config.BLOCKED_STORY_TERMS, re.I)
RACE_RE = re.compile(config.RACE_TERMS, re.I)


def is_blocked_story(*texts: str) -> bool:
    """True when a story touches a topic we never pull (see config.BLOCKED_STORY_TERMS) in any text, or
    when the first text (a headline, or a single sentence being checked) is about race (config.RACE_TERMS).
    A race mention further in, such as a summary, is removed with without_race instead."""
    return any(_BLOCKED.search(t or "") for t in texts) or bool(texts and RACE_RE.search(texts[0] or ""))


def without_race(text: str) -> str:
    """The text minus any sentence that mentions race or ethnicity."""
    sentences = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return " ".join(s for s in sentences if s and not RACE_RE.search(s))


# ---------- prompts ----------

SECTOR_GUIDE = {
    "Health Tech": "consumer and clinical digital health products, apps, virtual care companies",
    "Med Tech": "medical devices, diagnostics hardware, implants, imaging, device clearances",
    "Life Sciences and Biotech": "biology research, genetics, cell and gene therapy, lab science, preprints on disease biology",
    "Pharma": "drugs and biologics, including peptide drugs such as GLP-1s: approvals, generics, trials of medicines, drug pricing",
    "Health AI": "AI or machine learning built for health care",
    "Health Data and IT": "EHRs, health data infrastructure, interoperability, cybersecurity (not general statistics)",
    "Care Delivery and Payers": "hospitals, clinics, insurers, Medicare/Medicaid operations, care access",
    "Policy and Regulation": "government agency actions, public health announcements, laws, federal funding programs, policy debates",
}


def story_prompt(item: dict) -> str:
    guide = "\n".join(f"- {name}: {desc}" for name, desc in SECTOR_GUIDE.items())
    return (
        f"Sectors (pick exactly one, copied exactly):\n{guide}\n"
        f"Focus areas (pick zero to three, copied exactly from this list only): {json.dumps(tx.FOCUS_AREAS)}\n"
        f"Round stages: {json.dumps(tx.ROUND_STAGES)}\n\n"
        f"Source: {item.get('source_name')}\nSource type: {item.get('label')}\n"
        f"Headline: {item.get('title')}\nDescription: {(item.get('description') or '')[:1200]}\n\n"
        "Return JSON with keys: sector, focus_areas (array), summary (max 2 sentences, own words, "
        "no medical advice), confidence (0 to 1), is_funding_announcement (true only if the headline "
        "or description says a company raised money, closed a round, or was acquired), funding "
        "(object or null with keys company, amount_usd (number or null), round_stage (from the list "
        "or null), date (YYYY-MM-DD or null), investors (array)). Leave any funding field null "
        "unless it is stated. Never guess an amount."
    )


JOB_GUIDE = (
    "Classify by what the person does every day, not by seniority. Directors, VPs and heads belong to the "
    "function they lead (Director of Machine Learning is AI Engineer, Director of Product is Product Manager, "
    "VP of Sales is Sales). Executive and Admin is only for C-suite general management, chiefs of staff, and "
    "executive or administrative assistants. Clinical types are only for licensed clinicians and roles that "
    "practice or directly support clinical care (nurses, physicians, therapists, pharmacists, coaches who "
    "work with patients). Talent, benefits and HR operations are People and Recruiting. Payroll is Finance and "
    "Accounting. Fraud, risk, compliance and privacy are Legal and Compliance. Account Manager owns existing "
    "accounts; Sales wins new ones, including territory managers and RFP or proposal roles. Platform, cloud, "
    "IT and infrastructure engineers are DevOps and Security. Hardware, manufacturing, facilities, lab and "
    "materials roles that fit nothing on the list are Other.\n"
    "Types that are easy to confuse:\n"
    "- Clinical Product Specialist: licensed clinicians who see or treat patients, such as nurse practitioners, "
    "nurses, physicians, pharmacists, therapists, counselors, dietitians and patient-facing health coaches.\n"
    "- Clinical Operations: running clinical trials or clinical programs without treating patients.\n"
    "- Medical Affairs and Science: scientists, medical science liaisons, health economics and outcomes research.\n"
    "- Product Marketing: positioning and launching products. Product Manager: deciding what to build.\n"
    "- Product Designer: titled product designer; owns the product experience end to end. UX/UI Designer: titled "
    "UX, UI or interaction designer. Marketing Designer: designs for marketing and growth.\n"
    "- Product Engineer: engineers titled product engineer, who build features and help decide what to build. "
    "Product Builder: titled product builder.\n"
    "- UX Engineer: builds interfaces with design craft, including UX engineers, design engineers and design "
    "technologists. UI Engineer: front-end and mobile engineers.\n"
    "- Software Engineer: general software, including automation and engineering leadership. "
    "AI Engineer: machine learning and AI only.\n"
    "Seniority: Staff, Principal and Lead are Lead, above Senior. Manager means people manager; a Product, "
    "Account or Customer Success Manager with no other level is Mid. Director includes Associate Director. "
    "VP, Head of and Chief are Executive. With no level in the title, judge from the posting; default to Mid."
)


JOB_CLASSIFIER = "model5"  # bump with JOB_GUIDE changes; stored jobs from older versions are retagged


def job_prompt(job: dict) -> str:
    return (
        f"{JOB_GUIDE}\n\n"
        f"Job types: {json.dumps(tx.JOB_TYPES)}\n"
        f"Employment types: {json.dumps(tx.EMPLOYMENT_TYPES)}\n"
        f"Seniority: {json.dumps(tx.SENIORITY)}\n\n"
        f"Title: {job.get('title')}\nCompany: {job.get('company')}\n"
        f"Posting excerpt: {(job.get('text') or '')[:800]}\n\n"
        "Return JSON with keys: job_type, employment_type, seniority. Copy each value exactly from its list."
    )


def brief_prompt(stories: list[dict]) -> str:
    lines = [f"[{i}] ({s['label']}) {s['title']}" for i, s in enumerate(stories)]
    return (
        "Pick the 6 most notable stories for a general reader interested in health and health tech. "
        "Prefer a mix of source types and topics, and avoid near-duplicates. "
        'Return JSON: {"picks": [<story numbers in order of importance>]}\n\n' + "\n".join(lines)
    )


# ---------- parsing and validation ----------

def parse_json(text: str) -> dict:
    """Extract the first JSON object from a model reply (tolerates code fences)."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        raise ValueError("no JSON object in reply")
    return json.loads(match.group(0))


def clean_summary(text: str) -> str:
    text = " ".join((text or "").split()).replace("—", ", ").replace("–", "-")
    sentences = re.split(r"(?<=[.!?])\s+", text)
    text = " ".join(sentences[:2])
    if not text or BANNED_WORDS.search(text):
        raise ValueError("summary empty or uses banned wording")
    return text[:400]


def validate_story(raw: dict) -> dict:
    sector = raw.get("sector")
    if sector not in tx.SECTORS:
        raise ValueError(f"bad sector: {sector!r}")
    # Values outside the taxonomy are dropped. An empty list is allowed (e.g. agency policy news).
    focus = [f for f in (raw.get("focus_areas") or []) if f in tx.FOCUS_AREAS]
    out = {
        "sector": sector,
        "focus_areas": list(dict.fromkeys(focus))[:3],
        "summary": without_race(clean_summary(raw.get("summary", ""))),
        "confidence": max(0.0, min(1.0, float(raw.get("confidence") or 0))),
        "is_funding_announcement": bool(raw.get("is_funding_announcement")),
        "funding": None,
    }
    if out["is_funding_announcement"]:
        out["funding"] = validate_funding(raw.get("funding") or {})
    return out


def validate_funding(raw: dict) -> Optional[dict]:
    company = (raw.get("company") or "").strip()
    if not company:
        return None
    amount = raw.get("amount_usd")
    try:
        amount = float(amount) if amount not in (None, "") else None
    except (TypeError, ValueError):
        amount = None
    stage = raw.get("round_stage") if raw.get("round_stage") in tx.ROUND_STAGES else None
    date = raw.get("date") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(raw.get("date") or "")) else None
    investors = [str(i).strip() for i in (raw.get("investors") or []) if str(i).strip()][:10]
    return {"company": company[:120], "amount_usd": amount, "round_stage": stage, "date": date, "investors": investors}


def validate_job(raw: dict, title: str = "") -> dict:
    # Nova sometimes wraps single answers in a list; take the first value.
    raw = {k: (v[0] if isinstance(v, list) and v else v) for k, v in raw.items()}
    job_type = raw.get("job_type")
    if job_type not in tx.JOB_TYPES or (job_type in TITLE_ONLY_TYPES and not re.search(TITLE_ONLY_TYPES[job_type], title, re.I)):
        # Off-list answers, and title-only types the title doesn't name, defer to the keyword rules.
        job_type = rule_classify_job({"title": title})["job_type"]
    emp = raw.get("employment_type")
    if emp not in tx.EMPLOYMENT_TYPES:
        raise ValueError(f"bad employment type: {emp!r}")
    # A level named in the title (Staff, Senior, Director...) beats the model's guess.
    seniority = title_seniority(title) or (raw.get("seniority") if raw.get("seniority") in tx.SENIORITY else None)
    return {
        "job_type": job_type,
        "function_group": tx.function_group_for(job_type),
        "employment_type": emp,
        "seniority": seniority,
    }


# ---------- keyword fallback (no model) ----------

SECTOR_KEYWORDS = [
    ("Policy and Regulation", r"\b(policy|congress|cms|medicare|medicaid|legislat|rule|regulat|hhs|guidance|advisory committee)\b"),
    ("Health AI", r"\b(ai|artificial intelligence|machine learning|deep learning|llm|large language|algorithm)\b"),
    ("Health Data and IT", r"\b(ehr|electronic health record|interoperab|data platform|cyber|epic|cerner|health it)\b"),
    ("Care Delivery and Payers", r"\b(hospital|health system|payer|insurer|medicare advantage|clinic|telehealth|telemedicine|primary care)\b"),
    ("Med Tech", r"\b(device|implant|510\(k\)|catheter|stent|valve|diagnostic|imaging|surgical|wearable)\b"),
    ("Pharma", r"\b(drug|tablet|injection|nda|anda|pharma|dose|capsule|biosimilar|peptide|glp-1|semaglutide|tirzepatide)\b"),
    ("Life Sciences and Biotech", r"\b(biotech|gene|cell therapy|antibody|crispr|genom|protein|trial|vaccine)\b"),
    ("Health Tech", r"\b(app|platform|digital|startup|software|virtual)\b"),
]

def sector_from_text(text: str, default: str) -> str:
    """Company sector from a grant title or press-release headline. Policy is a news topic, never a raiser."""
    return next((s for s, rx in SECTOR_KEYWORDS if s != "Policy and Regulation" and re.search(rx, text or "", re.I)), default)


FOCUS_KEYWORDS = [
    ("Longevity and healthspan", r"\b(longevity|aging|ageing|healthspan|lifespan)\b"),
    ("Hormones", r"\b(hormone|testosterone|estrogen|menopause|thyroid)\b"),
    ("Sleep", r"\b(sleep|insomnia|apnea)\b"),
    ("Fitness and recovery", r"\b(exercise|fitness|physical activity|recovery|rehabilitation)\b"),
    ("Women's health", r"\b(women|maternal|pregnan|fertility|menopause|ovarian|cervical|breast)\b"),
    ("Men's health", r"\b(men's|prostate|erectile|testosterone)\b"),
    ("Metabolic health and obesity", r"\b(obesity|weight|metabolic|glp-1|semaglutide|tirzepatide)\b"),
    ("Diabetes", r"\b(diabet|insulin|glucose|a1c)\b"),
    ("Nutrition and gut health", r"\b(nutrition|diet|gut|microbiome|food)\b"),
    ("Mental health", r"\b(mental|depress|anxiety|psychiatr|suicid|substance|opioid|addiction)\b"),
    ("Neurology and brain health", r"\b(brain|neuro|alzheimer|parkinson|stroke|dementia|epilep|migraine)\b"),
    ("Cardiovascular", r"\b(heart|cardi|hypertension|blood pressure|cholesterol|vascular|valve)\b"),
    ("Cancer and oncology", r"\b(cancer|oncolog|tumou?r|leukemia|lymphoma|carcinoma)\b"),
    ("Immunology and autoimmune", r"\b(immun|autoimmune|lupus|arthritis|psoriasis|allerg|epinephrine)\b"),
    ("Infectious disease", r"\b(infect|virus|viral|covid|influenza|vaccine|antibiotic|hiv|measles)\b"),
    ("Skin and dermatology", r"\b(skin|derma|eczema|acne|melanoma)\b"),
    ("Pain and chronic conditions", r"\b(pain|chronic|fibromyalgia|arthritis)\b"),
    ("Genetics and precision medicine", r"\b(gene|genetic|genom|precision|crispr|variant)\b"),
    ("Pediatrics and family health", r"\b(child|children|pediatric|paediatric|infant|adolescent|newborn)\b"),
    ("Senior care", r"\b(older adults|elderly|senior|nursing home|aging)\b"),
    ("Supplements", r"\b(supplements?|vitamins?|nutraceuticals?|probiotics?|omega-3|shilajit)\b"),
    ("Peptides and GLP-1s", r"\b(peptides?|glp-1s?|semaglutide|tirzepatide|ozempic|wegovy|mounjaro|zepbound)\b"),
]

FUNDING_RE = re.compile(
    r"\b(raises?|raised|closes?|closed|secures?|secured|lands?|nabs?|bags?)\b[^.]*?(\$\s?\d|\b(round|funding|financing|seed|series [a-z])\b)"
    r"|\b(acquires|acquired|to acquire)\b", re.I)

SOURCE_SUMMARIES = {
    "Regulatory action": "An official notice from the FDA about this product or topic.",
    "Preprint": "A research paper posted before peer review, so its findings may still change.",
    "Peer-reviewed study": "A study published in a peer-reviewed journal.",
    "Press release": "An announcement written by the organization itself.",
    "Reported news": "A news report from a health industry outlet.",
}


NOISE_RE = re.compile(r"(u\.s\. )?food and drug administration|\bfda\b", re.I)


def rule_classify_story(item: dict) -> dict:
    text = NOISE_RE.sub(" ", f"{item.get('title', '')} {item.get('description', '')} {item.get('category', '')}")
    sector = next((s for s, rx in SECTOR_KEYWORDS if re.search(rx, text, re.I)), None)
    if not sector:
        sector = "Policy and Regulation" if item.get("label") == "Regulatory action" else "Life Sciences and Biotech"
    focus = [f for f, rx in FOCUS_KEYWORDS if re.search(rx, text, re.I)][:3]
    detail = item.get("summary_hint") or SOURCE_SUMMARIES.get(item.get("label"), "")
    return {
        "sector": sector,
        "focus_areas": focus,
        "summary": detail,
        "confidence": 0.3,
        "is_funding_announcement": bool(FUNDING_RE.search(item.get("title", ""))),
        "funding": None,
    }


# The model over-uses these types, so it may pick one only when the title says so.
TITLE_ONLY_TYPES = {
    "UX Engineer": r"ux engineer|design engineer|design technologist",
    "Product Builder": r"product builder",
    "Product Engineer": r"product engineer",
    "Product Designer": r"product design|head of design|design lead|director of design|\bdesign (manager|director)",
}

JOB_TYPE_KEYWORDS = [
    ("Other", r"battery|hardware|mechanical|electrical|manufacturing|facilities|technician|silicon|photonics|materials"),
    ("Regulatory and Quality", r"regulatory|quality assurance specialist|\bqms\b"),
    ("Project or Program Manager", r"program manager|project manager|\btpm\b"),
    ("Operations and Strategy", r"revenue cycle"),
    ("UX Engineer", TITLE_ONLY_TYPES["UX Engineer"]),
    ("Product Builder", TITLE_ONLY_TYPES["Product Builder"]),
    ("Product Engineer", TITLE_ONLY_TYPES["Product Engineer"]),
    ("UX Researcher", r"ux research|user research"),
    ("Product Designer", TITLE_ONLY_TYPES["Product Designer"]),
    ("UX/UI Designer", r"\bux\b|\bui\b.*designer|interaction design"),
    ("Brand Designer", r"brand design"),
    ("Graphic Designer", r"graphic design|visual design"),
    ("Marketing Designer", r"marketing design|creative design|growth/digital designer|digital designer"),
    ("AI Engineer", r"machine learning|\bml\b|\bai\b|applied scientist|\bllm"),
    ("Legal and Compliance", r"\bsiu\b|fraud|investigator|governance|risk|compliance|privacy|legal|counsel|attorney"),
    ("Data and Analytics", r"data scien|data engineer|data specialist|analytics|analyst|biostatistic"),
    ("DevOps and Security", r"devops|site reliability|\bsre\b|security|infrastructure|platform engineer|cloud"),
    ("QA and Test", r"\bqa\b|quality assurance engineer|test engineer|sdet"),
    ("UI Engineer", r"front[- ]?end|ui engineer|ios|android|mobile engineer"),
    ("Software Engineer", r"software|engineer|developer|backend|full[- ]?stack"),
    ("Product Manager", r"product manager|product lead|product owner|head of product|director, [\w ]*product$"),
    ("Project or Program Manager", r"program manager|project manager|tpm"),
    ("Product Marketing", r"product marketing"),
    ("Growth and Lifecycle Marketing", r"growth|lifecycle|performance marketing|demand gen|marketing"),
    ("Content and Editorial", r"content|editor|writer|copywrit"),
    ("Social Media and Community", r"social media|community"),
    ("PR and Communications", r"communications|\bpr\b|public relations"),
    ("Solutions and Sales Engineering", r"solutions engineer|sales engineer|solutions architect|solutions consultant"),
    ("Account Manager", r"accounts? (manager|director)|account executive|key account"),
    ("Customer Success Manager", r"customer success|patient success|member success"),
    ("Implementation and Onboarding", r"implementation|onboarding|deployment"),
    ("Customer Support", r"support|customer service|member services|care coordinator"),
    ("Partnerships and Business Development", r"partnership|business development|\bbd\b|alliances"),
    ("Sales", r"sales|business development representative|\bsdr\b|\bbdr\b|territory manager|proposal"),
    ("Medical Writing and Content", r"medical writ"),
    ("Medical Affairs and Science", r"medical affairs|medical science|msl|scientist|research associate|clinical scien"),
    ("Regulatory and Quality", r"regulatory|quality|compliance specialist|\bqms\b"),
    ("Health Informatics", r"informatic"),
    ("Clinical Operations", r"clinical operations|clinical trial|cra\b|study manager"),
    ("Clinical Product Specialist", r"nurse|\brn\b|physician|clinician|therapist|pharmacist|dietitian|psychiatr|psycholog|\bmd\b|\bdo\b|\bnp\b|\blcsw\b|\blpc\b|\bcnm\b|medical director|clinical|coach|counselor|provider"),
    ("Finance and Accounting", r"financ|accountant|accounting|controller|fp&a|tax|equity|payroll"),
    ("People and Recruiting", r"recruit|talent|people|\bhr\b|human resources|learning|training|benefits"),
    ("Legal and Compliance", r"legal|counsel|attorney|compliance|privacy"),
    ("Executive and Admin", r"chief|\bceo\b|\bcfo\b|\bcto\b|vp\b|vice president|executive assistant|office manager|admin"),
    ("Operations and Strategy", r"operations|strategy|bizops|chief of staff|revenue cycle"),
]


# "Manager" in these titles names the role, not a people-manager level.
_IC_MANAGER = (r"(product|project|program|account|accounts|success|territory|case|care|community|office|partner|"
               r"partnerships|channel|study|social media|brand|content|marketing|campaign|growth|lifecycle|"
               r"practice|clinic|nurse|benefits|payroll|implementation|engagement|relationship|population health)"
               r"\s+manager")
# "Staff" before these is a plain job title (staff nurse, staff accountant), not the Staff level.
_STAFF_ROLE = (r"nurse|rn|lpn|accountant|pharmacist|physician|therapist|psychiatrist|psychologist|clinician|"
               r"counsel|attorney|provider|dietitian|midwife|writer")
SENIORITY_RULES = [  # first match wins
    ("Intern", r"\bintern(s|ship)?\b|\bco-?op\b"),
    ("Lead", r"chief of staff"),
    ("Executive", r"\bchief\b|\b(s|e)?vp\b|vice president|head of|\bc[eotfm]o\b|(?<!the )\bpresident\b|general manager"),
    ("Director", r"\bdirector\b"),
    ("Manager", rf"^(?!.*{_IC_MANAGER}).*\bmanager\b|\bsupervisor\b"),
    ("Lead", rf"\bstaff\b(?!\s+({_STAFF_ROLE})\b)|\bprincipal\b|\blead\b|\bdistinguished\b|\bfellow\b"),
    ("Senior", r"\bsenior\b|\bsr\b|\biii\b|\biv\b|\blevel (3|4)\b"),
    ("Entry", r"\bjunior\b|\bjr\b|\bentry\b|\bnew grad|\bgraduate\b|\bassociate\b|\bapprentice\b|\b(engineer|analyst|scientist|designer|developer|specialist|representative|coordinator|technician) i\b|\blevel 1\b"),
    ("Mid", r"\bii\b|\bmid[- ]level\b|\bintermediate\b|\blevel 2\b"),
]


def title_seniority(title: str) -> Optional[str]:
    """The level a job title names outright, or None when the title doesn't say."""
    t = (title or "").replace(".", " ")
    t = re.sub(r"member of [\w ]*staff", " ", t, flags=re.I)  # a generic title, not the Staff level
    return next((level for level, rx in SENIORITY_RULES if re.search(rx, t, re.I)), None)


def rule_classify_job(job: dict) -> dict:
    title = job.get("title", "")
    job_type = next((t for t, rx in JOB_TYPE_KEYWORDS if re.search(rx, title, re.I)), "Other")
    blob = f"{title} {job.get('commitment', '')}"
    if re.search(r"intern", blob, re.I):
        emp = "Internship"
    elif re.search(r"freelance", blob, re.I):
        emp = "Freelance"
    elif re.search(r"contract|temporary|temp\b|fixed[- ]term", blob, re.I):
        emp = "Contract"
    elif re.search(r"part[- ]time|per diem|prn", blob, re.I):
        emp = "Part-time"
    else:
        emp = "Full-time"
    seniority = title_seniority(title) or "Mid"
    return {"job_type": job_type, "function_group": tx.function_group_for(job_type),
            "employment_type": emp, "seniority": seniority}


# ---------- entry points ----------

STAGE_PATTERNS = {
    "Pre-seed": r"pre-?seed", "Seed": r"\bseed\b", "Series A": r"series a\b", "Series B": r"series b\b",
    "Series C or later": r"series [c-h]\b", "Growth": r"growth (round|equity|financing)", "IPO": r"\bipo\b|initial public offering",
    "Acquisition": r"\bacquir", "Grant": r"\bgrant\b",
}


def _amount_values(text: str) -> list[float]:
    values = []
    for m in AMOUNT_RE.finditer(text):
        num = float(re.search(r"\d+(?:\.\d+)?", m.group(0)).group(0))
        values.append(num * (1e9 if re.search(r"b", m.group(0)[-8:], re.I) else 1e6))
    return values


def verify_funding(item: dict, result: dict) -> dict:
    """Code check on the model's funding facts: keep only what the source text states."""
    text = f"{item.get('title', '')} {item.get('description', '')}"
    if not result["is_funding_announcement"] or not FUNDING_RE.search(text):
        return {**result, "is_funding_announcement": False, "funding": None}
    f = result.get("funding")
    if not f:
        return result
    f = dict(f)
    if f.get("round_stage") and not re.search(STAGE_PATTERNS[f["round_stage"]], text, re.I):
        f["round_stage"] = None
    if f.get("amount_usd") is not None and not any(abs(v - f["amount_usd"]) < 0.06 * v for v in _amount_values(text)):
        f["amount_usd"] = None
    f["investors"] = [i for i in f.get("investors", []) if i.lower() in text.lower()]
    return {**result, "funding": f}


def classify_story(item: dict, invoke: Optional[Invoke] = None) -> tuple[dict, str]:
    """Return (classification, method) where method is 'model' or 'rules'."""
    if invoke:
        try:
            return verify_funding(item, validate_story(parse_json(invoke(SYSTEM_PROMPT, story_prompt(item))))), "model"
        except Exception:  # noqa: BLE001 - any model or validation failure falls back to rules
            pass
    return rule_classify_story(item), "rules"


# ---------- Remote OK employers: health company or not ----------
# Remote OK tags often name benefits ("health insurance"), so its health filter lets in employers that
# aren't health companies. The model names the employer's sector or says it isn't one.
NOT_HEALTH = "Not a health company"
EMPLOYER_CHECK = 2  # bump when the employer check changes; stored Remote OK jobs are checked again
REMOTE_HEALTH_RE = re.compile(r"health|medical|medic|clinic|biotech|pharma|patient|hospital|nurs|therap|telehealth"
                              r"|care\b|dental|\bbio\b|diagnos|genom|surg", re.I)
COMPANY_SECTORS = [s for s in tx.SECTORS if s != "Policy and Regulation"]


def employer_prompt(job: dict) -> str:
    guide = "\n".join(f"- {s}: {SECTOR_GUIDE[s]}" for s in COMPANY_SECTORS)
    return (
        "Is this employer a health company? A health company makes health, medical or life sciences products, "
        "or delivers or pays for care. Software, payments, fintech, HR, recruiting, staffing, payroll, developer "
        "tools, education, pet insurance and consulting companies are not, even if they offer health benefits "
        "or have some health customers. If you don't know the company and the name and title show no health "
        f"product or care, answer \"{NOT_HEALTH}\".\n"
        f"Answers:\n- {NOT_HEALTH}\n{guide}\n\n"
        f"Company: {job.get('company')}\nJob title: {job.get('title')}\nTags: {(job.get('text') or '')[:300]}\n\n"
        'Return JSON {"evidence": "<what about the company shows it is or is not a health company, in a few words>", '
        '"sector": "<one answer copied exactly from the list>"}.'
    )


def employer_sector(job: dict, invoke: Optional[Invoke] = None) -> Optional[str]:
    """A sector for a health employer, or None when it isn't one (the job is then left out).

    The model knows big companies but not many small ones, so a health word in the company's own name
    ("Vytalize Health", "Orca Bio") keeps the job even when the model says no. When the model can't
    answer, the job title counts too ("Telehealth Endocrinologist")."""
    company, title = job.get("company") or "", job.get("title") or ""
    answer = None
    if invoke:
        try:
            answer = parse_json(invoke(SYSTEM_PROMPT, employer_prompt(job))).get("sector")
        except Exception:  # noqa: BLE001 - fall back to the name rule
            answer = None
    if answer in COMPANY_SECTORS:
        return answer
    named = REMOTE_HEALTH_RE.search(company) or (answer != NOT_HEALTH and REMOTE_HEALTH_RE.search(title))
    if not named:
        return None
    default = "Life Sciences and Biotech" if re.search(r"\bbio", company, re.I) else "Health Tech"
    return sector_from_text(f"{company} {title}", default)


def classify_job(job: dict, invoke: Optional[Invoke] = None) -> tuple[dict, str]:
    if invoke:
        try:
            return validate_job(parse_json(invoke(SYSTEM_PROMPT, job_prompt(job))), job.get("title", "")), JOB_CLASSIFIER
        except Exception:  # noqa: BLE001
            pass
    return rule_classify_job(job), "rules"


def todays_brief(stories: list[dict], invoke: Invoke) -> list[dict]:
    """5 to 7 bullets from stored stories. The model only chooses which stories; each bullet
    reuses that story's own summary, label and link, so a bullet can never carry the wrong label."""
    raw = parse_json(invoke(SYSTEM_PROMPT, brief_prompt(stories)))
    flat = []  # the model sometimes nests its picks ([[3], [7]]) or sends numbers as strings
    for p in raw.get("picks") or []:
        flat.extend(p if isinstance(p, list) else [p])
    nums = [int(p) for p in flat if isinstance(p, int) or (isinstance(p, str) and p.strip().isdigit())]
    picks = [i for i in dict.fromkeys(nums) if 0 <= i < len(stories)][:7]
    bullets = [{"text": stories[i]["summary"].split(". ")[0].rstrip(".") + ".", "label": stories[i]["label"],
                "url": stories[i]["url"], "title": stories[i]["title"]} for i in picks if stories[i].get("summary")]
    if len(bullets) < 5:
        raise ValueError("brief too short")
    return bullets


# ---------- daily summary (read on the site and aloud by voice assistants) ----------

SUMMARY_SYSTEM = (
    "You write the HealthSurface daily summary: a short spoken roundup of health news that is shown "
    "on the site and read aloud by a voice assistant. You sound like a friendly, sharp health reporter "
    "talking to one listener over coffee: warm, plain words, short sentences, active voice, a little "
    "personality, never hype. You never give medical advice, dosing, or treatment recommendations. "
    "Every fact you write comes from the numbered item it is attached to. Reply with JSON only."
)

SUMMARY_MIN_WORDS, SUMMARY_MAX_WORDS = 90, 320
SUMMARY_MAX_CHARS = 3600  # the spoken version, with intro and sign-off, stays under Alexa's 4,500
SUMMARY_MIN_ITEMS, SUMMARY_MAX_ITEMS = 3, 10

# Capitalized words a sentence may use without them appearing in its item.
SPOKEN_ALLOWED = {
    "a", "an", "and", "the", "this", "that", "these", "it", "its", "in", "on", "for", "from", "with", "over", "now",
    "on", "one", "two", "three", "meanwhile", "also", "and", "but", "finally", "first", "next", "elsewhere",
    "fda", "cdc", "cms", "nih", "sec", "pubmed", "medrxiv", "us", "u.s.", "america", "american", "americans",
    "food", "drug", "administration", "centers", "disease", "control", "prevention", "medicare", "medicaid",
    "services", "national", "institutes", "health", "securities", "exchange", "commission", "form", "d",
    "today", "today's", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
}
# Words a sentence may use only when its item does: money terms, and claims about plans, investors or how
# well something works, which a model tends to invent when asked why something matters.
_MONEY_WORDS = re.compile(
    r"\b(grants?|loans?|awards?|awarded|acquisitions?|acquire[sd]?|IPO|investors?|bets?|plans?|planned|potential|"
    r"solid|promis(?:e[sd]?|ing)|significant|effective|works?|worked|safe|safer|confidence)\b", re.I)
_STOP = {"about", "after", "their", "there", "these", "those", "which", "where", "while", "would", "could", "should",
         "being", "other", "people", "study", "studies", "review", "health", "found", "shows", "new", "says"}


SUMMARY_MAX_FUNDING = 3
_TREATMENT_RE = re.compile(r"\b(treat\w*|therap\w*|drugs?|vaccin\w*|approv\w*|clear(s|ed|ance)|device|surgery|medicine)\b", re.I)


def is_funding_item(item: dict) -> bool:
    return item["label"].startswith(("SEC", "NIH"))


def is_research_item(item: dict) -> bool:
    return item["label"] in ("Peer-reviewed study", "Preprint")


SUMMARY_MIN_RESEARCH = 2
_MONEY_LINK = re.compile(r"\b(money|funding|funds|cash|raises?|raised|investments?)\b", re.I)


def is_treatment_item(item: dict) -> bool:
    """Treatments, approvals and public health or policy moves: what the second paragraph is for."""
    return item["label"] in ("Regulatory action", "Press release") or \
        (not is_funding_item(item) and bool(_TREATMENT_RE.search(f"{item['title']} {item.get('summary', '')}")))


def summary_prompt(items: list[dict]) -> str:
    lines = []
    for i, it in enumerate(items):
        detail = f" Our summary: {it['summary']}" if it.get("summary") else ""
        label = "Preprint, not yet peer reviewed" if it["label"] == "Preprint" else it["label"]
        kind = (" | FUNDING" if is_funding_item(it) else " | TREATMENT OR POLICY" if is_treatment_item(it)
                else " | RESEARCH" if is_research_item(it) else "")
        lines.append(f"[{i}] {label}{kind} | {it['source_name']} | {it['title']}.{detail}")
    return (
        "Write today's summary from the stories below. The money paragraph is written for you; skip funding.\n"
        f"- Pick the {SUMMARY_MIN_ITEMS} to {SUMMARY_MAX_ITEMS - 3} most interesting stories for a general listener. "
        "Skip dry or minor ones. Favor discoveries, new treatments and approvals, and big public health moves.\n"
        "- 2 paragraphs, 150 to 260 words in total. First: research and discoveries. Second: treatments, "
        "approvals and public health or policy moves.\n"
        f"- Include at least {SUMMARY_MIN_RESEARCH} stories marked RESEARCH and at least one marked TREATMENT OR POLICY.\n"
        "- Sound like a person talking to a friend, not a press release. Use contractions like it's, they're and "
        "that's. Mix short sentences with longer ones. Tie ideas together with words like so, but, meanwhile and "
        "also. Never start two sentences in a row the same way, and say \"a study\" or \"a review\" at most once each.\n"
        "- Give each story two or three sentences: what happened, then why it matters to a listener, using only "
        "what the story says.\n"
        "- Every sentence is attached to one story number and only says what that story says. Do not copy our "
        "summaries word for word.\n"
        "- Report, don't judge: say what a study looked at or reported, never that something works, is safe, or "
        "what the evidence shows. Add no rankings like largest or first unless the story says so.\n"
        "- You may add a short linking sentence of at most six words with \"item\": null, like \"Now, on to "
        "treatments.\" or \"Closer to home, there's news too.\" It ends with a period, carries no facts, names or "
        "numbers, and opens the paragraph it introduces.\n"
        "- Call money what the story calls it: an investment is not a grant.\n"
        "- Say where a story comes from in words a listener follows, like \"new peer-reviewed research\" or "
        "\"the FDA\". Always say a preprint has not been peer reviewed yet.\n"
        "- Write for the ear: no URLs, lists, markdown, parentheses or em dashes. Use only names and numbers "
        "that appear in the story. Never use the words proven, breakthrough, miracle or cure.\n"
        "- Do not greet the listener or sign off; that is added for you.\n"
        "- Style only, these facts are made up: \"Your gut might have a say in how well you sleep. Researchers "
        "followed 400 adults, and the ones with more varied gut bacteria slept longer. It's early days, but it's "
        "one more hint that your gut and your brain talk more than we thought.\"\n"
        'Return JSON: {"paragraphs": [[{"item": 4, "text": "..."}, {"item": null, "text": "..."}], [...]]}\n\n'
        + "\n".join(lines)
    )


def _words(text: str) -> int:
    return len(text.split())


def _clean(text) -> str:
    return " ".join(str(text or "").split()).replace("—", ", ").replace("–", "-")


def sentence_grounded(text: str, item: dict | None) -> bool:
    """True when every name and number in a sentence appears in its item (or it is a bare linking line)."""
    if BANNED_WORDS.search(text) or is_blocked_story(text) or re.search(r"https?://|www\.|[*#\[\]{}()<>]", text):
        return False
    source = "" if item is None else f"{item['title']} {item.get('summary', '')} {item['source_name']} {item['label']}".lower()
    if item is None:
        # A linking line is a whole short sentence with no names, so it can't misattribute the next story.
        return _words(text) <= 6 and text.endswith((".", "!", "?")) and not re.search(r"\d", text) and \
            not re.findall(r"(?<![.!?:]\s)(?<=\s)[A-Z][\w'-]*", text)
    if item["label"] == "Preprint" and re.search(r"peer[- ]review", text, re.I) and \
            not re.search(r"not (?:yet |been )*peer[- ]review|hasn't been peer[- ]review", text, re.I):
        return False  # a preprint is never called peer reviewed
    for word in _MONEY_WORDS.findall(text):  # "grant" only if the item says grant, and so on
        if not re.search(r"\b" + re.escape(word.lower().rstrip("s")[:5]), source):
            return False
    for num in re.findall(r"\d[\d,.]*\d|\d", text):
        if num.strip(".,") not in source.replace(",", "") and num.replace(",", "").strip(".") not in source.replace(",", ""):
            return False
    for name in re.findall(r"(?<![.!?:]\s)(?<=\s)[A-Z][\w'-]*", text):  # names, not sentence starts
        word = name.lower().removesuffix("'s")
        if word not in SPOKEN_ALLOWED and word not in source:
            return False
    content = {w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in _STOP}
    return any(w in source for w in content)


_PLAIN_STARTS = {"a", "an", "the", "this", "these", "researchers", "scientists", "investigators", "new", "one",
                 "two", "study", "studies"}
_PREPRINT_NOTES = ("That's from a preprint, so it hasn't been peer reviewed yet.",
                   "That one's a preprint too, not yet peer reviewed.",
                   "It's also a preprint, still waiting on peer review.",
                   "Another preprint, so no peer review yet.")


def preprint_note(nth: int = 0) -> str:
    """A sentence said right after a preprint's first sentence. The first note is used once; the rest rotate."""
    return _PREPRINT_NOTES[nth if nth == 0 else 1 + (nth - 1) % (len(_PREPRINT_NOTES) - 1)]


def join_sentences(texts: list[str]) -> str:
    """Joins sentences; after a linking line that ends in a comma ("Meanwhile,"), the next word goes lowercase."""
    out = []
    for t in texts:
        if out and out[-1].endswith(",") and t.split(" ", 1)[0].lower() in _PLAIN_STARTS | {"in", "on", "at", "more"}:
            t = t[0].lower() + t[1:]
        out.append(t)
    return " ".join(out)


# A sentence that opens with a word pointing back ("This helps...", "It's also...") can't introduce a story.
_BACK_REFERENCE = re.compile(
    r"(?:it|it's|its|they|they're|their|this|that|that's|these|those|such)\b(?!\s+(?:new\s+)?(?:study|trial|review|"
    r"preprint|report|paper|research|analysis|survey|program|project|week)\b)", re.I)


def validate_summary(raw: dict, items: list[dict]) -> dict:
    """Code checks on the model's summary. Ungrounded sentences are dropped; raises ValueError if too little is left."""
    drafts, dropped = [], 0
    opened: dict[int, bool] = {}  # item -> whether its opening sentence was kept
    for para in raw.get("paragraphs") or []:
        kept = []
        for sent in para if isinstance(para, list) else []:
            if not isinstance(sent, dict):
                dropped += 1
                continue
            idx, text = sent.get("item"), _clean(sent.get("text"))
            item = items[idx] if isinstance(idx, int) and 0 <= idx < len(items) else None
            if not text or (idx is not None and item is None):
                dropped += 1
                continue
            # Checked one sentence at a time, so one bad sentence doesn't take its neighbor with it.
            for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
                ok = sentence_grounded(part, item)
                if idx is not None:
                    # A story's later sentences lean on its first ("This kind of strategy..."), so when the
                    # first is rejected, or itself points back at nothing, the whole story goes.
                    if idx not in opened:
                        opened[idx] = ok and not _BACK_REFERENCE.match(part)
                    ok = ok and opened[idx]
                if ok:
                    kept.append((idx, part))
                else:
                    dropped += 1
        drafts.append(kept)
    # A linking line opens the paragraph it introduces: move any that end a paragraph to the next one.
    for n in range(len(drafts) - 1, -1, -1):
        while drafts[n] and drafts[n][-1][0] is None:
            line = drafts[n].pop()
            if n + 1 < len(drafts):
                drafts[n + 1].insert(0, line)
    # A funding record is one fact, so it gets one sentence; anything more would be invented.
    said = set()
    for n, para in enumerate(drafts):
        kept = []
        for i, t in para:
            if i is not None and is_funding_item(items[i]) and not items[i].get("summary"):
                if i in said:
                    dropped += 1
                    continue
                said.add(i)
            kept.append((i, t))
        drafts[n] = kept
    # At most SUMMARY_MAX_FUNDING funding items: sentences about any later ones are dropped.
    funding = list(dict.fromkeys(i for para in drafts for i, _ in para if i is not None and is_funding_item(items[i])))
    extra = set(funding[SUMMARY_MAX_FUNDING:])
    for n, para in enumerate(drafts):
        drafts[n] = [(i, t) for i, t in para if i not in extra]
        dropped += len(para) - len(drafts[n])
    # A money linking line only opens a paragraph whose first fact is a funding item.
    for n, para in enumerate(drafts):
        first = next((i for i, _ in para if i is not None), None)
        money_para = first is not None and is_funding_item(items[first])
        kept = [(i, t) for i, t in para if i is not None or money_para or not _MONEY_LINK.search(t)]
        dropped += len(para) - len(kept)
        drafts[n] = kept
    # A preprint is always called out as not yet peer reviewed; code adds it when the model did not.
    flagged = {i for para in drafts for i, t in para if re.search(r"preprint|not (?:yet |been )*peer[- ]review", t, re.I)}
    paragraphs, cited = [], []
    for para in drafts:
        kept = []
        for i, t in para:
            kept.append((i, t))
            if i is not None and items[i]["label"] == "Preprint" and i not in flagged:
                kept.append((i, preprint_note(sum(items[j]["label"] == "Preprint" for j in flagged))))
                flagged.add(i)
        if any(i is not None for i, _ in kept):  # a paragraph of linking lines alone is dropped
            paragraphs.append(join_sentences([t for _, t in kept]))
            cited += [i for i in dict.fromkeys(i for i, _ in kept) if i is not None and i not in cited]
    text = " ".join(paragraphs)
    if not 2 <= len(paragraphs) <= 3:
        raise ValueError(f"summary needs 2 or 3 paragraphs ({dropped} sentences dropped as ungrounded)")
    if not SUMMARY_MIN_WORDS <= _words(text) <= SUMMARY_MAX_WORDS or len(text) > SUMMARY_MAX_CHARS:
        raise ValueError(f"summary length out of range ({_words(text)} words, {dropped} sentences dropped as ungrounded)")
    if not SUMMARY_MIN_ITEMS <= len(cited) <= SUMMARY_MAX_ITEMS:
        raise ValueError(f"summary must cover {SUMMARY_MIN_ITEMS} to {SUMMARY_MAX_ITEMS} items, not {len(cited)}")
    if any(is_treatment_item(it) for it in items) and not any(is_treatment_item(items[i]) for i in cited):
        raise ValueError("summary must include at least one item marked TREATMENT OR POLICY")
    research = sum(is_research_item(items[i]) for i in cited)
    if research < min(SUMMARY_MIN_RESEARCH, sum(map(is_research_item, items))):
        raise ValueError(f"summary must include at least {SUMMARY_MIN_RESEARCH} items marked RESEARCH, not {research}")
    sources = [{k: items[i][k] for k in ("title", "url", "label", "source_name") if items[i].get(k)} for i in cited]
    return {"paragraphs": paragraphs, "sources": sources, "dropped": dropped}


def spoken_company(name: str) -> str:
    """"LISATA THERAPEUTICS, INC." -> "Lisata Therapeutics": no legal suffixes, no shouting."""
    name = re.sub(r",?\s+(inc|incorporated|corp|corporation|llc|ltd|co|plc)\.?$", "", name.strip(), flags=re.I)
    return name.title() if name.isupper() else name


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]


def funding_paragraph(funding: list[dict]) -> str:
    """The money paragraph, written by code from the filings themselves so nothing in it can be invented."""
    sec = [f for f in funding if f["label"].startswith("SEC")]
    nih = [f for f in funding if f["label"].startswith("NIH")]
    sentences = ["Now, the money."]
    if sec:
        raises = [f"{spoken_company(f['company'])} reported raising {f['amount']}" if n == 0 else
                  f"{spoken_company(f['company'])} {f['amount']}" for n, f in enumerate(sec)]
        sentences.append(f"In {'SEC filings' if len(sec) > 1 else 'an SEC filing'} this past week, {_join(raises)}.")
    for n, f in enumerate(nih):
        lead = "And on the research side, " if sec and n == 0 else "Also, " if n else ""
        who = spoken_company(f["company"])
        sentences.append(f"{lead}{who if lead else who[0].upper() + who[1:]} won a {f['amount']} {f['label']}.")
    return " ".join(sentences)


def todays_summary(items: list[dict], invoke: Invoke, attempts: int = 2) -> dict:
    """A few paragraphs in HealthSurface's voice. The model writes about stories; code writes the money
    paragraph. Links come from the cited items, never from the model."""
    stories = [it for it in items if not is_funding_item(it)]
    funding = [it for it in items if is_funding_item(it) and it.get("company") and it.get("amount")][:SUMMARY_MAX_FUNDING]
    prompt, last_err = summary_prompt(stories), ValueError("no attempts")
    for _ in range(attempts):
        try:
            summary = validate_summary(parse_json(invoke(SUMMARY_SYSTEM, prompt)), stories)
            break
        except Exception as err:  # noqa: BLE001 - a bad reply is retried once, then the old summary stays
            last_err = err
            prompt = summary_prompt(stories) + f"\n\nYour last reply was rejected ({err}). Fix that and reply again."
    else:
        raise last_err
    if funding:
        summary["paragraphs"].append(funding_paragraph(funding))
        summary["sources"] += [{k: f[k] for k in ("title", "url", "label", "source_name")} for f in funding]
    return summary


def spoken_summary(summary: dict, day: str) -> str:
    """The text a voice assistant reads: fixed intro and sign-off around the model's paragraphs."""
    return (f"Here's your {config.APP_NAME} summary for {day}. " + " ".join(summary["paragraphs"]) +
            f" That's the summary. You'll find links to every source on {config.APP_NAME}. "
            "Remember, it's a reading list, not medical advice.")
