#!/usr/bin/env python3
# F - Per-Document Generator (mechanical half of the AICT Insight Generator).
# Pipeline: GRAZE (isolate project content) -> FAMILY/VEIN sort -> document-type assessment
#           + per-doc LEGISLATION.AICT (operative-Act recovery + transition signal).
# Filenames encode the broad sort: [VEIN]- prefix + -P (pending) suffix.
#   Veins: T Project-Technical · C EAC-Core · O Official-Process · L Legislation/Regime · X Leftover
# Assessment is metadata/name-derived this pass; content-read refinement is the next iteration.
import json, csv, os, re, copy

IA   = "/sessions/affectionate-eager-newton/mnt/000 - Information Architecture"
WORK = "/sessions/affectionate-eager-newton/mnt/Work"
G_PATH   = f"{IA}/E - Per-Document Data Format.json"
BACKBONE = f"{WORK}/009 - Per-Document Baseline - Test Run 1/! - BACKBONE.csv"
ATTRS    = f"{WORK}/005 - PDF - CSV MATCHING - FIRST PASS IN CSV/002 - Cariboo Gold Project Attributes.csv"
MATCH    = f"{WORK}/005 - PDF - CSV MATCHING - FIRST PASS IN CSV/000 - PDF - CSV MATCHING - FIRST PASS IN CSV.csv"
TXT      = f"{WORK}/003 - EPIC PDF TEXT - 619 ITEMS - PLUS INDEX"
OUT      = f"{WORK}/012 - Generator Run - Content-Grounded"
TODAY    = "2026-06-08"
PROCESS_ORDER = "2021-04-16"
G = json.load(open(G_PATH)); TEMPLATE = G["DOCUMENT"]
attr_by_id = {i+1: r for i, r in enumerate(csv.DictReader(open(ATTRS, encoding="utf-8-sig")))}
backbone = list(csv.DictReader(open(BACKBONE, encoding="utf-8-sig")))

# --- CONTENT BRIDGE (the recovered slack): csv_id -> actual document text in 003 ---
# Act-named artifact head-nouns (from B - ACT-LEGISLATION · Act-named artifacts table). Bottom-up entry: read the
# document's real text and let its own terminal vocabulary vote on what artifact it is.
ACT_HEADS = ["order","certificate","application","decision","agreement","exemption","amendment",
             "project description","process order","transfer","assessment report","notification",
             "extension","designation","compliance"]
_mrows = list(csv.DictReader(open(MATCH, encoding="utf-8-sig")))
_by_name = {}; _by_desc = {}
for _r in _mrows:
    _fn=(_r.get("Filename") or "").strip(); _dn=(_r.get("Document Name") or "").strip(); _de=(_r.get("Description") or "").strip()
    if _dn and _fn: _by_name.setdefault(_dn, _fn)
    if _de and _fn: _by_desc.setdefault(_de, _fn)
def content_path(a):
    if not a: return None
    fn = _by_name.get((a.get("Document Name") or "").strip()) or _by_desc.get((a.get("Description") or "").strip())
    p = os.path.join(TXT, fn) if fn else None
    return p if (p and os.path.exists(p)) else None
def content_signal(a):
    p = content_path(a)
    if not p: return {"_status": "no text matched — assess from metadata only (content N/A)"}
    t = open(p, encoding="utf-8", errors="ignore").read().lower()
    votes = sorted(({"term":h,"count":t.count(h)} for h in ACT_HEADS if t.count(h)>0), key=lambda x:-x["count"])
    cand = votes[0]["term"] if votes else "(no Act-named artifact term in text)"
    return {"_status": "content matched (actual document text)", "source_text_file": os.path.basename(p),
            "chars": len(t), "Act-grounding (content vote — Act-named terms by frequency)": votes[:6],
            "Artifact candidate (bottom-up, from content)": f"🔸{cand}🔸 · 🔒✨🤖✨ AICT (content)"}

def setk(block, sub, val):
    for k in list(block):
        if sub in k:
            block[k] = val; return

def clean(s, n=95):
    return re.sub(r'[<>:"/\\|?*]', "-", str(s)).strip()[:n].rstrip()

PROJECT_PREFIX = "504M001"   # Cariboo Gold: Area 5 · Region 04 · Type M (Mine) · Serial 001 — constant per project (from project reference)
def dtcode(doctype):
    s = re.sub(r'[^A-Za-z]', '', doctype or '')
    return (s[:4].upper() or "????")   # 4-char contraction — a liberty; just signals a doc-type ID exists

BULK_TYPES = {"application materials", "report/study", "management plan", "plan",
              "tracking table", "independent memo", "presentation"}
NAME_BULK = re.compile(r'appendix|chapter|technical memo|revised application|\bannex\b|\bmodel\b|existing conditions|\bstudy\b|baseline report', re.I)
def is_project_content(doctype, name):
    if (doctype or "").lower().strip() in BULK_TYPES: return True
    return bool(NAME_BULK.search(name or ""))

def family(name, doctype):
    n = (name or "").lower(); t = (doctype or "").lower()
    if "transfer" in n: return "Transfer"
    if "amend" in n or "amend" in t: return "Amendment"
    if "extension" in n or "substantial start" in n: return "Extension"
    if any(x in n for x in ["inspection", "warning", "non-compliance", "enforcement"]): return "Compliance & Enforcement"
    if any(x in n for x in ["comment", "open house", "notice of intent", "participating indigenous", "advertisement", "public comment period", "pcp"]): return "Public Engagement"
    if any(x in n for x in ["project description", "engagement plan", "readiness", "process order", "application", "assessment report", "recommendation", "reasons for decision", "summary of engagement", "notice of decision", "certificate", "certified project"]): return "EAC Certification"
    if "order" in n or t == "order": return "Orders"
    if t in ("letter", "meeting notes") or "letter" in n or "meeting" in n: return "Correspondence"
    return "Other / ambiguous"

def operative_act(date):
    if not date: return "2018 Act (operative)"
    return "2002 Act (operative)" if str(date) < PROCESS_ORDER else "2018 Act (operative)"

def transition_signal(name, phase):
    n = (name or "").lower(); ph = (phase or "").lower()
    if "request to start new" in n:                  return "Act Transition Request (2018 s.78(6))"
    if "section 10 order" in n:                       return "prior-Act foundational (2002 s.10) — Cross-Act Consolidation pair"
    if "issued process order" in n:                   return "new-Act foundational (2018 s.19) — Cross-Act Consolidation pair"
    if "passing of the new" in n or "new environmental assessment act" in n: return "Act Transition Discussion (2018 s.78)"
    if "project designation" in ph:                   return "Transitional phase marker"
    return "none detected (content-read pending)"

def vein(proj, name, fam, trans_fired):
    if proj: return "PT"           # Project Technical Detail (the bulk; tight)
    n = (name or "").lower()
    if "certificate" in n and not any(x in n for x in ["amend", "transfer", "application", "extension", "exemption"]):
        return "CP"                # Certificate proper — core issuance, isolated (obvious)
    if fam == "Public Engagement": return "PE"  # Public Engagement
    if trans_fired: return "AT"    # Act Transition — carved out even from communication (often lives in a letter)
    if fam == "Correspondence":    return "CM"  # Communication — residual letters (low precedence)
    if fam in ("Orders", "Amendment", "Transfer", "Extension", "Compliance & Enforcement", "EAC Certification"):
        return "OA"                # Official EA artifacts EAO has issued
    return "LF"                    # Leftover (deeper look)

VEIN_NAME = {"PT": "Project Technical Detail", "CP": "Certificate proper",
             "PE": "Public Engagement", "OA": "Official EA artifacts",
             "CM": "Communication", "AT": "Act Transition", "LF": "Leftover (deeper look)"}

def assess(date, leg, milestone, phase, doctype, name):
    if   "2018" in leg: act = "2018 Act"
    elif "2002" in leg: act = "2002 Act"
    elif "1996" in leg: act = "1996 Act"
    else:               act = "2018 Act" if str(date) >= "2019-12-16" else "2002 Act"
    blob = f"{milestone} {phase} {doctype} {name}".lower()
    if   "amend"     in blob: work = "EAC Amendment Work"
    elif "transfer"  in blob: work = "EAC Transfer Work"
    elif "extension" in blob: work = "EAC Extension Work"
    else:                     work = "EAC Work"
    l3 = (phase or "—") + ((" → " + milestone) if milestone else "")
    tree = f"{act} › {work} › {phase or '—'} › {milestone or '—'} › {doctype or '—'}"
    return {"Graze: Project Content?": "NO — in scope for assessment",
        "Value (declared)": (f"🔸{doctype}🔸 · 🔒 ETL (EPIC)" if doctype else "(blank in extract) · 🔒 ETL (EPIC)"),
        "AICT Assessment · OUT": {"Level 1 — Act (year)": f"🔸{act}🔸 · 🔒✨🤖✨ AICT (DTL)",
            "Level 2 — Work": f"🔸{work}🔸 · 🔒✨🤖✨ AICT (DTL)",
            "Level 3 — Phase": f"🔸{phase or '—'}🔸 · 🔒✨🤖✨ AICT (DTL)",
            "Level 4 — Milestone": f"🔸{milestone or '—'}🔸 · 🔒✨🤖✨ AICT (DTL)",
            "Level 5 — Document type (artifact)": f"🔸{doctype or '(NEED VALUE)'}🔸 · 🔒✨🤖✨ AICT (DTL)"},
        "Suggested Match": (f"🔸{doctype}🔸 · 🔒✨🤖✨ AICT (DTL) — metadata pass; content-read refinement pending" if doctype else "(NEED VALUE) · 🔒✨🤖✨ AICT (DTL)"),
        "Proposed Code (4-char ID — liberty)": f"🔸{dtcode(doctype)}🔸 · 🟢 — placeholder doc-type ID; feeds the naming convention (no scheme yet)",
        "Complete tree location": f"🔸{tree}🔸 · 🔒✨🤖✨ AICT (DTL)",
        "AICT Sources · IN  📥": {"Matrix (D)": "D — DOCUMENT TYPES · Act → Work → Phase → Milestone → artifact tree", "Act-Legislation (B)": "B — ACT-LEGISLATION · Act-named artifact vocabulary (the Level-5 leaf must trace here)"}}

os.makedirs(OUT, exist_ok=True)
made = markers = content_hits = 0
from collections import Counter
vcount = Counter()
for row in backbone:
    eid = int(row["epic_id"]); csvid = row["csv_id"]; date = row["date"]; name = row["name"]; filestat = row["file"]
    a = attr_by_id.get(int(csvid)) if str(csvid).isdigit() else None
    author    = (a or {}).get("Author", "").strip()
    doctype   = (a or {}).get("Document Type", "").strip()
    desc      = (a or {}).get("Description", "").strip()
    milestone = (a or {}).get("Milestone", "").strip()
    phase     = (a or {}).get("Project Phase", "").strip()
    leg       = (a or {}).get("Legislation", "").strip()
    stem = f"{eid:03d} ({csvid}) - {date} - {clean(name)} - {clean(phase)} - {clean(milestone)}"

    if filestat == "MISSING":
        open(f"{OUT}/{stem[:120].rstrip()} - MISSING FROM HANDOVER.md", "w").write(
            f"# Position {eid} — missing from handover\n\n{name} ({date}) — on the backbone, never delivered (FB-11).\n")
        markers += 1; continue

    proj = is_project_content(doctype, name)
    fam  = family(name, doctype)
    sig  = transition_signal(name, phase)
    trans_fired = not sig.startswith("none")
    vn   = vein(proj, name, fam, trans_fired)
    vcount[vn] += 1

    inst = {"_instance": {"epic_id": eid, "csv_id": csvid, "schema": "G v0.9 (new grammar)", "generated": TODAY,
                          "generated_by": "F — Per-Document Generator", "vein": f"{vn} — {VEIN_NAME[vn]}",
                          "family": fam, "status": "P (assessment pending)"},
            "DOCUMENT": copy.deepcopy(TEMPLATE)}
    doc = inst["DOCUMENT"]
    setk(doc["DFL STORAGE"], "DFL Document ID", f"🔸DFL-{eid:06d}🔸 · 🔒 System (DFL)")
    epicp = doc["PROJECT (EPIC.project)"]
    eao = doc["EAO"]
    setk(epicp, "Name (displayName)", f"🔸{name}🔸 · 🔒 ETL (EPIC)")
    setk(epicp, "Document Date", f"🔸{date}🔸 · 🔒 ETL (EPIC)")
    setk(epicp, "Description", (f"🔸{desc}🔸 · 🔒 ETL (EPIC)" if desc else "(blank in extract) · 🔒 ETL (EPIC)"))
    setk(epicp, "Author (documentAuthor)", (f"🔸{author}🔸 · 🔒 ETL (EPIC)" if author else "(blank in extract) · 🔒 ETL (EPIC)"))
    setk(epicp, "Author Type", "(NEED VALUE) · 🔒✨🤖✨ AICT")
    setk(epicp, "Phase (Project Phase)", (f"🔸{phase}🔸 · 🔒 ETL (EPIC)" if phase else "(blank in extract) · 🔒 ETL (EPIC)"))
    setk(epicp, "Milestone (Milestone)", (f"🔸{milestone}🔸 · 🔒 ETL (EPIC)" if milestone else "(blank in extract) · 🔒 ETL (EPIC)"))
    record_id = f"{(eid * 2749 + 100037) % 1000000:06d}"   # DFL-assigned-looking record id (deterministic, non-sequential)
    nc_val = f"[{date}] - [{name}] - [{phase or '—'}] - [{milestone or '—'}] - [{record_id}]".upper()
    setk(eao, "EAO Filename", {
        "Value": f"🔸{nc_val}🔸",
        "EAO NAMING CONVENTION COMPONENTS": {
            "Date": f"🔸[{date}]🔸",
            "Title": f"🔸[{name}]🔸",
            "Phase": f"🔸[{phase or '—'}]🔸",
            "Milestone": f"🔸[{milestone or '—'}]🔸",
            "DFL Record ID": f"🔸[{record_id}]🔸"
        }
    })
    setk(eao, "EAO Summary", {
        "Summary · OUT": {
            "Author & Role": "🔸(AICT — author / source & its role; real run)🔸 · 🔒✨🤖✨",
            "What it is": "🔸(AICT — one-to-two-sentence summary of the document; real run)🔸 · 🔒✨🤖✨",
            "Intended Audience": "🔸(AICT — broad category: EAO · Public · Project-focused; real run)🔸 · 🔒✨🤖✨"},
        "AICT Sources · IN  🔸draft🔸": {
            "_method": "Three points, each read from its own source — (1) Author & Role ⟵ the PROJECT (Author / Author Type) + the DOCUMENT; (2) What it is ⟵ the DOCUMENT (primary) + the PROJECT and its DESCRIPTION; (3) Intended Audience ⟵ the DOCUMENT + the DOCUMENT TYPE. The document's actual text is the primary source; the metadata dimensions corroborate. Dimension notation so the generator can address each directly. Values are placeholders, redone at the real run.",
            "0": "the DOCUMENT — primary (the document's actual paired text, read at the real run)",
            "1": "the PROJECT — its DESCRIPTION, Author & Author Type",
            "2": "the DOCUMENT TYPE — audience reads off type; PHASE and MILESTONE against ACT-LEGISLATION"}})
    csig = content_signal(a)
    if csig.get("_status","").startswith("content matched"): content_hits += 1
    if proj:
        setk(eao, "Document Type", {
            "Graze: Project Content?": "YES — isolated as bulk; not individually assessed (Director Guideline 04)",
            "Value (declared)": (f"🔸{doctype}🔸 · 🔒 ETL (EPIC)" if doctype else "(blank in extract) · 🔒 ETL (EPIC)"),
            "Proposed Code (4-char ID — liberty)": f"🔸{dtcode(doctype)}🔸 · 🟢 — placeholder doc-type ID; feeds the naming convention (no scheme yet)",
            "Content matched?": csig.get("_status")})
    else:
        dt = assess(date, leg, milestone, phase, doctype, name)
        dt["Content vote (bottom-up — from actual document text)"] = csig
        setk(eao, "Document Type", dt)
    la = doc["DIMENSION"]["ACT-LEGISLATION"]["AICT"]
    la["Operative Act (recovered)"] = f"🔸{operative_act(date)}🔸 · 🔒✨🤖✨ AICT — recovered from date (EPIC flattens to 2018)"
    la["Act-transition signal"] = f"{sig} · 🔒✨🤖✨ AICT"
    setk(doc["DIMENSION"]["RECORDS MANAGEMENT"], "Record ID", f"🔸{record_id}🔸 · 🔒 System (DFL)")
    fname = f"{stem} -[{vn}] -P.json"   # original name preserved; -[VEIN] + -P pending as SUFFIX
    json.dump(inst, open(f"{OUT}/{fname}", "w"), indent=2, ensure_ascii=False)
    made += 1

print(f"made: {made} | markers: {markers} | total: {made+markers} | content-matched: {content_hits}")
print("VEIN distribution:", {f"{k} {VEIN_NAME[k]}": vcount[k] for k in ['PT','CP','PE','AT','CM','OA','LF']})
