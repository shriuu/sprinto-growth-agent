"""Schema for every workflow entity (parameterized access lives in db.py)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
  company_id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, website TEXT UNIQUE NOT NULL, description TEXT, industry TEXT,
  funding_stage TEXT, qualification_status TEXT DEFAULT 'NOT_QUALIFIED',
  qualification_score REAL, qualification_reason TEXT, qualification_detail TEXT, qualification_confidence REAL,
  researched_at TEXT, research_trace TEXT,
  research_status TEXT DEFAULT 'PENDING',      -- PENDING / OK / PARTIAL / FAILED
  research_notes TEXT,
  prospect_status TEXT DEFAULT 'NEW',          -- NEW / CONTACTED / INTERESTED / FOLLOW_UP_LATER / CLOSED_NOT_INTERESTED / MEETING_BOOKED ...
  follow_up_date TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS evidence (
  evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id INTEGER NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
  parameter TEXT, evidence_text TEXT, source_url TEXT, source_type TEXT, confidence REAL,
  status TEXT DEFAULT 'FOUND',                 -- FOUND / FAILED (scrape failure, never evidence)
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS contacts (
  contact_id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id INTEGER NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
  name TEXT, designation TEXT, email TEXT, email_confidence REAL, discovery_source TEXT,
  verification_status TEXT, role_rank INTEGER, is_simulated INTEGER DEFAULT 0,
  needs_review INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS emails (
  email_id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id INTEGER NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
  contact_id INTEGER REFERENCES contacts(contact_id),
  subject TEXT, body TEXT, original_subject TEXT, original_body TEXT,
  personalization_evidence TEXT, angle_reason TEXT, applied_preferences TEXT, retrieved_corrections TEXT, gmail_message_id TEXT, generated_by TEXT,
  approval_status TEXT DEFAULT 'PENDING',      -- PENDING / APPROVED / REJECTED
  sent_status TEXT DEFAULT 'NOT_SENT',         -- NOT_SENT / SENT (only when a real integration or the human confirms)
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS replies (
  reply_id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id INTEGER NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
  email_id INTEGER REFERENCES emails(email_id),
  reply_text TEXT, reply_category TEXT, recommended_action TEXT,
  explanation TEXT, suggested_response TEXT, requires_human INTEGER DEFAULT 0,
  follow_up_date TEXT, is_simulated INTEGER DEFAULT 1,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS meetings (
  meeting_id INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id INTEGER NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
  contact_id INTEGER REFERENCES contacts(contact_id),
  start_time TEXT, end_time TEXT,
  meeting_status TEXT DEFAULT 'PROPOSED',      -- PROPOSED / CONFIRMED / CANCELLED
  calendar_source TEXT DEFAULT 'SIMULATED',    -- SIMULATED / GOOGLE_CALENDAR
  calendar_event_id TEXT, invite_sent INTEGER DEFAULT 0,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_memory (
  memory_id INTEGER PRIMARY KEY AUTOINCREMENT,
  correction_type TEXT, original_text TEXT, corrected_text TEXT, learning_rule TEXT,
  recurrence INTEGER DEFAULT 1, confidence REAL DEFAULT 0.3, rule_key TEXT,
  example_before TEXT, example_after TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS edit_log (
  edit_id INTEGER PRIMARY KEY AUTOINCREMENT, email_id INTEGER,
  original_text TEXT, corrected_text TEXT, detected_types TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS corrections (
  correction_id INTEGER PRIMARY KEY AUTOINCREMENT, email_id INTEGER, company_id INTEGER,
  decision TEXT,                                -- APPROVED_UNTOUCHED / EDITED / REJECTED
  generated_subject TEXT, generated_body TEXT, final_subject TEXT, final_body TEXT,
  change_pct REAL, disagreement REAL,           -- 0 untouched, share changed if edited, 100 rejected
  stage TEXT, segment TEXT, trigger_signal TEXT, contact_role TEXT, why TEXT,
  situation TEXT, embedding TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS do_not_contact (
  dnc_id INTEGER PRIMARY KEY AUTOINCREMENT, domain TEXT UNIQUE, reason TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS agent_runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER, reply_id INTEGER, state TEXT, trace TEXT, outcome TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS mail_log (
  mail_id INTEGER PRIMARY KEY AUTOINCREMENT, msg_id TEXT UNIQUE, company_id INTEGER, email_id INTEGER, direction TEXT,
  subject TEXT, body TEXT, status TEXT, kind TEXT, label TEXT, reason TEXT, quote TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS activity (
  activity_id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER, text TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS crm_log (
  crm_id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER, outcome TEXT, detail TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

SCHEMA += """
CREATE TABLE IF NOT EXISTS usage (
  usage_id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT, model TEXT, in_tokens INTEGER, out_tokens INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

MIGRATIONS = {"companies": {"researched_at": "TEXT", "research_trace": "TEXT"}, "mail_log": {"kind": "TEXT", "label": "TEXT", "reason": "TEXT", "quote": "TEXT"}, "emails": {"retrieved_corrections": "TEXT", "gmail_message_id": "TEXT"}}
TABLES = ["companies", "evidence", "contacts", "emails", "replies", "meetings", "learning_memory", "edit_log", "corrections", "do_not_contact", "agent_runs", "crm_log", "mail_log", "activity", "usage"]
PKS = {"companies": "company_id", "evidence": "evidence_id", "contacts": "contact_id", "emails": "email_id",
       "replies": "reply_id", "meetings": "meeting_id", "learning_memory": "memory_id", "edit_log": "edit_id",
       "corrections": "correction_id", "do_not_contact": "dnc_id", "agent_runs": "run_id", "crm_log": "crm_id", "mail_log": "mail_id", "activity": "activity_id", "usage": "usage_id"}
