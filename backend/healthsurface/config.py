"""App-wide settings. Change the app name here only."""
import os

APP_NAME = "HealthSurface"
TAGLINE = "Health news, funding and jobs, labeled by source type."
DISCLAIMER = "This is a reading list, not medical advice."
SITE_URL = os.environ.get("SITE_URL", "https://d27dduaz3tjeg8.cloudfront.net")

CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
USER_AGENT = f"{APP_NAME}/1.0 (+https://github.com/nadine-codes/healths) {CONTACT_EMAIL}".strip()

# Stories whose headline or description match this are never pulled or shown.
# Covers suicide, suicides, suicidal and suicidality, and HIV and sexually transmitted infections (NAD-71:
# the owner doesn't want HIV or STD stories on the site). Acronyms match in capitals only, so "aids" the
# verb and "std" the statistic don't count. Shingles (herpes zoster) and respiratory chlamydia aren't STDs
# but are rare enough in health-tech news that the broad words are kept.
STD_TERMS = (
    r"(?-i:\b(?:HIV|AIDS|STDs?|STIs?|HPV|HSV(?:-?[12])?|PrEP)\b)"
    r"|\bhuman immunodeficiency virus\b|\bacquired immune ?deficiency\b|\bantiretroviral\w*|\bsexually transmitted\b"
    r"|\bsexual(?:ly)? health clinics?\b|\bhuman papillomavirus\b|\bsyphili\w*|\bgonorrh\w*|\bgonococc\w*"
    r"|\bchlamydi\w*|\btrichomon\w*|\bgenital (?:herpes|warts?)\b|\bherpes simplex\b|\bdoxy-?pep\b|\bmycoplasma genitalium\b"
)
BLOCKED_STORY_TERMS = r"\bsuicid(e|es|al|ality)\b|" + STD_TERMS
# The owner doesn't want the site to bring up race (NAD-68). A headline on race or ethnicity blocks the
# story; a summary sentence that mentions it is dropped. Words like "disparities" or "equity" alone don't
# count: they are as often about income, countries or algorithms.
RACE_TERMS = (
    r"\b(?:black|white|asian|hispanic|latin[oax]|brown) (?:and \w+ )?(?:men|women|people|patients|adults|americans|"
    r"children|youth|teens?|communit(?:y|ies)|individuals|residents|mothers|fathers|families|participants|populations?)\b"
    r"|\b(?:african|asian|mexican|hispanic)[- ]americans?\b|\bhispanics?\b|\blatin[oax]s?\b|\blatine\b"
    r"|\bnative americans?\b|\bamerican indians?\b|\balaska natives?\b|\bindigenous (?:people|peoples|communit\w*|population\w*)\b"
    r"|\bpacific islanders?\b|\bnon-hispanic\b|\bracial\w*|\bracis[mt]\w*|\bethnic\w*|\bsocio-ethnic\w*"
    r"|\bpeople of colou?r\b|\bbipoc\b|\brace(?: and| or|-based|-conscious|-neutral|/ethnicity)\b|\b(?:by|of|across) race\b"
)

# Per-run hard caps on Bedrock classification (cost guardrail).
MAX_NEW_STORIES_PER_RUN = 100
MAX_NEW_JOBS_PER_RUN = 200

# Every news source, its evidence label (decided by code, not AI) and whether
# visitors can read it without paying or signing up.
NEWS_SOURCES = {
    "openfda_drugs": {"name": "openFDA Drug Approvals", "label": "Regulatory action", "free_to_read": True, "commercial": False},
    "openfda_devices": {"name": "openFDA Device Clearances", "label": "Regulatory action", "free_to_read": True, "commercial": False},
    "medrxiv": {"name": "medRxiv", "label": "Preprint", "free_to_read": True, "commercial": False},
    "pubmed": {"name": "PubMed", "label": "Peer-reviewed study", "free_to_read": True, "commercial": False},
    # Open-license newsrooms. We show only headline, link, date and our own summary, credited by name.
    "cms_newsroom": {"name": "CMS Newsroom", "label": "Press release", "free_to_read": True, "commercial": False,
                     "feed": "https://www.cms.gov/newsroom/rss-feeds", "terms": "US government work, public domain"},
    "cdc_newsroom": {"name": "CDC Newsroom", "label": "Press release", "free_to_read": True, "commercial": False,
                     "feed": "https://tools.cdc.gov/api/v2/resources/media/132608.rss", "terms": "US government work, public domain"},
    # Commercial outlets are disabled. MedCity News terms prohibit automated access, republishing and
    # commercial use without consent; the others block AWS IPs and were not cleared. Kept for the record.
    "medcity": {"name": "MedCity News", "label": "Reported news", "free_to_read": True, "commercial": True,
                "enabled": False, "feed": "https://medcitynews.com/feed/"},
    "fierce_healthcare": {"name": "Fierce Healthcare", "label": "Reported news", "free_to_read": True, "commercial": True,
                          "enabled": False, "feed": "https://www.fiercehealthcare.com/rss/xml"},
    "biopharma_dive": {"name": "BioPharma Dive", "label": "Reported news", "free_to_read": True, "commercial": True,
                       "enabled": False, "feed": "https://www.biopharmadive.com/feeds/news/"},
    "healthcare_dive": {"name": "Healthcare Dive", "label": "Reported news", "free_to_read": True, "commercial": True,
                        "enabled": False, "feed": "https://www.healthcaredive.com/feeds/news/"},
}

# PubMed query: health tech and translational topics our audience follows.
PUBMED_TERM = (
    '("digital health"[tiab] OR "artificial intelligence"[tiab] OR "machine learning"[tiab] '
    'OR telemedicine[tiab] OR "wearable"[tiab] OR GLP-1[tiab] OR longevity[tiab]) '
    'AND (randomized controlled trial[pt] OR meta-analysis[pt] OR systematic review[pt])'
)
