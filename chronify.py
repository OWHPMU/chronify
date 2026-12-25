import argparse
import os
import csv
import hashlib
import json
import logging
import re
import stanza
from pypdf import PdfReader

from noun_families import (
    analyze_contextual_evidence,
    find_searchable_candidates,
    plan_initial_noun_family_states
)
from text_matching import contains_literal_word

from pathlib import Path
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime, parseaddr

logging.getLogger("pypdf").setLevel(logging.ERROR)

# =========================================================================================
# Chronify - Turn emails, documents and attachments into a structured, searchable timeline.
# =========================================================================================


# ==========================================
# KONFIGURATION
# ==========================================

SCRIPT_VERSION = "v7.2"

ROOT_DIR = "./01_E-Mails_EML"
PDF_ROOT_DIR = "./02_Anhaenge_PDF"

OUTPUT_CSV = (
    # f"./00_Timeline/"
    # f"chronify_{SCRIPT_VERSION}.csv"
    "./00_Timeline/chronify_timeline.csv"
)

PDF_OUTPUT_CSV = (
    "./00_Timeline/chronify_pdf_attachments.csv"
)

TOPIC_CANDIDATES_FILE = (
    "./data/topic_candidates.txt"
)

TOPICS_FILE = (
    "./data/topics.json"
)

ANALYSIS_CACHE_FILE = "./data/analysis_cache.json"

TO_REVIEW_HEADER = "# ----- TO REVIEW -----"
REVIEWED_HEADER = "# ----- REVIEWED -----"
PROVISIONAL_PREFIXES = {"?+", "?-"}
SETTLED_PREFIXES = {"+", "-", "*+", "*-"}
VALID_CANDIDATE_PREFIXES = PROVISIONAL_PREFIXES | SETTLED_PREFIXES
RESERVED_TOPIC_PREFIXES = (
    "- ",
    "*- ",
    "?+ ",
    "?- ",
    "[absent] ",
)

TEXT_PREVIEW_LENGTH = 250
MIN_WORD_LENGTH = 5
WORD_CHARACTERS = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜ"
    "abcdefghijklmnopqrstuvwxyzäöüß"
)

NLP = None


def get_nlp():
    global NLP

    if NLP is None:
        NLP = stanza.Pipeline(
            "de",
            processors="tokenize,pos",
            download_method=None,
            use_gpu=False,
            verbose=False
        )

    return NLP


# ==========================================
# HELPER FUNCTIONS
# ==========================================

# Return a sanitized email header value; question: what exact kind of message is msg? The eml-message? The eml name?
def safe_header(msg, name):
    value = msg.get(name, "")
    return str(value).replace("\n", " ").replace("\r", " ").strip()


# Parse the email date into a local datetime object; question: what kind og message is msg?
def parse_date(msg):
    try:
        date_str = msg.get("Date")

        if not date_str:
            return None

        dt = parsedate_to_datetime(date_str)

        if dt.tzinfo:
            dt = dt.astimezone()

        return dt

    except Exception:
        return None


# Extract the email address from a mail header
def get_email_address(header_value):
    return parseaddr(header_value)[1]


# Returns whether the message was send or received
def get_direction(path_str):
    path_lower = path_str.lower()

    if "gesendet" in path_lower:
        return "gesendet"

    if "empfangen" in path_lower:
        return "empfangen"

    return "Unbekannt"


# ==========================================
# MAILTEXT
# ==========================================

# Extract the plain text body from an email message
def extract_text(msg):
    try:
        if msg.is_multipart():

            parts = []

            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    try:
                        text = part.get_content()

                        if text:
                            parts.append(str(text))

                    except Exception:
                        pass

            return "\n".join(parts).strip()

        else:
            try:
                return str(msg.get_content()).strip()
            except Exception:
                return ""

    except Exception:
        return ""


# Remove signatures, reply threads and boilerplate from the email text; FIXME at least 2 messages contain text after the signature :(
def clean_mail_text(text):
    if not text:
        return ""

    # ----------------------------------
    # Remove URLs
    # ----------------------------------

    text = re.sub(
        r'https?://\S+',
        ' ',
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r'mailto:\S+',
        ' ',
        text,
        flags=re.IGNORECASE
    )

    # ----------------------------------
    # Trim reply threads
    # ----------------------------------

    reply_markers = [
        "-----Original-Nachricht-----",
        "Von:",
        "Gesendet:",
        "An:",
        "Betreff:"
    ]

    lines = text.splitlines()

    cleaned_lines = []

    for line in lines:
        if any(
            marker in line
            for marker in reply_markers
        ):
            break

        cleaned_lines.append(line)

    text = "\n".join(cleaned_lines)

    # ----------------------------------
    # Trim DATEV / SEPPmail
    # ----------------------------------

    disclaimer_markers = [
        "SEPPmail",
        "Viewer",
        "Vertraulichkeit",
        "Verschlüsselung",
        "Diese Nachricht ist vertraulich"
    ]

    for marker in disclaimer_markers:
        pos = text.lower().find(
            marker.lower()
        )

        if pos >= 0:
            text = text[:pos]

    # ----------------------------------
    # Trim the signatures
    # ----------------------------------

    signature_markers = [
        "Mit freundlichen Grüßen",
        "Mit freundlichem Gruß",
        "Freundliche Grüße",
        "Viele Grüße"
    ]

    for marker in signature_markers:
        pos = text.lower().find(
            marker.lower()
        )

        if pos >= 0:
            text = text[:pos]

    return text.strip()


# Create a preview of the EML email text
def create_preview(text):
    text = " ".join(text.split())

    if len(text) <= TEXT_PREVIEW_LENGTH:
        return text

    return text[:TEXT_PREVIEW_LENGTH] + "..."


# ==========================================
# PDF TEXT
# ==========================================

def build_physical_pdf_index():
    pdf_index = {
        "empfangen": {},
        "gesendet": {}
    }

    pdf_root = Path(PDF_ROOT_DIR)

    if not pdf_root.exists():
        print()
        print(f"WARNUNG: PDF-Verzeichnis fehlt: {PDF_ROOT_DIR}")
        return pdf_index

    for direction in pdf_index:
        direction_dir = pdf_root / direction

        if not direction_dir.exists():
            print()
            print(
                "WARNUNG: PDF-Richtungsverzeichnis fehlt: "
                f"{direction_dir}"
            )
            continue

        pdf_paths = (
            path
            for path in direction_dir.rglob("*")
            if path.is_file() and path.suffix.lower() == ".pdf"
        )

        for pdf_path in sorted(pdf_paths):
            try:
                content_hash = hashlib.sha256(
                    pdf_path.read_bytes()
                ).hexdigest()
            except OSError as ex:
                print()
                print(f"WARNUNG: PDF konnte nicht gelesen werden: {pdf_path}")
                print(ex)
                continue

            pdf_index[direction].setdefault(
                content_hash,
                []
            ).append(pdf_path)

    for direction, hashes in pdf_index.items():
        for paths in hashes.values():
            paths.sort(key=lambda path: str(path))

            if len(paths) > 1:
                print()
                print(
                    "WARNUNG: Byte-identische physische PDFs gefunden "
                    f"({direction}); verwendet wird: {paths[0]}"
                )
                for path in paths:
                    print(f"  {path}")

    return pdf_index


def extract_pdf_text(pdf_path):
    reader = PdfReader(str(pdf_path))
    page_texts = []

    for page in reader.pages:
        text = page.extract_text()

        if text:
            page_texts.append(text)

    return "\n".join(page_texts).strip()


def get_pdf_linguistic_result(
    pdf_path,
    content_hash,
    analysis_cache,
    current_source_ids,
    pdf_results
):
    source_id = "pdf:" + content_hash
    current_source_ids.add(source_id)

    if source_id in pdf_results:
        return pdf_results[source_id]

    try:
        pdf_text = extract_pdf_text(pdf_path)
    except Exception as ex:
        print()
        print(f"WARNUNG: PDF-Text konnte nicht extrahiert werden: {pdf_path}")
        print(ex)

        cached_analysis = analysis_cache.get(source_id)

        if (
            cached_analysis is not None
            and cached_analysis["content_hash"] == content_hash
        ):
            result = (
                "",
                cached_analysis["accepted_words"],
                cached_analysis["rejected_words"],
                "extraction_failed"
            )
        else:
            result = ("", [], [], "extraction_failed")

        pdf_results[source_id] = result
        return result

    cached_analysis = analysis_cache.get(source_id)

    if (
        cached_analysis is not None
        and cached_analysis["content_hash"] == content_hash
    ):
        linguistic_accepted_words = cached_analysis["accepted_words"]
        linguistic_rejected_words = cached_analysis["rejected_words"]
    elif pdf_text:
        (
            analyzed_accepted_words,
            analyzed_rejected_words
        ) = analyze_linguistic_words(pdf_text)
        linguistic_accepted_words = sorted(analyzed_accepted_words)
        linguistic_rejected_words = sorted(analyzed_rejected_words)
        analysis_cache[source_id] = {
            "content_hash": content_hash,
            "accepted_words": linguistic_accepted_words,
            "rejected_words": linguistic_rejected_words
        }
    else:
        linguistic_accepted_words = []
        linguistic_rejected_words = []
        analysis_cache[source_id] = {
            "content_hash": content_hash,
            "accepted_words": [],
            "rejected_words": []
        }
        print("WARNUNG (Text nicht extrahierbar)")
        print(f"  {pdf_path.name}")
        print(f"  {os.path.relpath(pdf_path.parent)}{os.sep}")

    status = "text" if pdf_text else "no_text"
    result = (
        pdf_text,
        linguistic_accepted_words,
        linguistic_rejected_words,
        status
    )
    pdf_results[source_id] = result
    return result


# ==========================================
# TOPIC CANDIDATES
# ==========================================

def load_analysis_cache(filepath):
    if not os.path.exists(filepath):
        return {}

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, json.JSONDecodeError) as ex:
        raise RuntimeError(
            f"Analysis cache could not be read: {filepath}. "
            "Delete the file and run Chronify again."
        ) from ex

    if not isinstance(cache, dict):
        raise RuntimeError(
            f"Analysis cache is invalid: {filepath}. "
            "Delete the file and run Chronify again."
        )

    for source_id, record in cache.items():
        valid_record = (
            isinstance(source_id, str)
            and isinstance(record, dict)
            and set(record) == {
                "content_hash",
                "accepted_words",
                "rejected_words"
            }
            and isinstance(record["content_hash"], str)
            and isinstance(record["accepted_words"], list)
            and all(
                isinstance(word, str)
                for word in record["accepted_words"]
            )
            and record["accepted_words"] == sorted(
                set(record["accepted_words"])
            )
            and isinstance(record["rejected_words"], list)
            and all(
                isinstance(word, str)
                for word in record["rejected_words"]
            )
            and record["rejected_words"] == sorted(
                set(record["rejected_words"])
            )
        )

        if not valid_record:
            raise RuntimeError(
                f"Analysis cache is invalid: {filepath}. "
                "Delete the file and run Chronify again."
            )

    return cache


def write_analysis_cache(filepath, cache):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=4, sort_keys=True)


def get_source_id(msg):
    message_id = safe_header(msg, "Message-ID")

    if message_id:
        return message_id

    fallback_fields = [
        get_email_address(msg.get("From", "")),
        get_email_address(msg.get("To", "")),
        safe_header(msg, "Date"),
        safe_header(msg, "Subject")
    ]
    fallback_value = json.dumps(
        fallback_fields,
        ensure_ascii=False,
        separators=(",", ":")
    )

    return "fallback:" + hashlib.sha256(
        fallback_value.encode("utf-8")
    ).hexdigest()


def filter_review_words(words):
    result = set()

    for word_text in words:
        if not word_text or not all(
            character in WORD_CHARACTERS
            for character in word_text
        ):
            continue

        if len(word_text) < MIN_WORD_LENGTH:
            continue

        result.add(word_text)

    return result


def filter_candidate_words(words):
    return filter_review_words(words)


# Run linguistic analysis and return accepted and rejected review words
def analyze_linguistic_words(text):
    doc = get_nlp()(text)

    accepted_words = set()
    rejected_words = set()

    for sentence in doc.sentences:
        for token in sentence.tokens:
            for word in token.words:
                word_text = word.text

                if word.upos in {"NOUN", "PROPN"}:
                    if word_text:
                        accepted_words.add(word_text)
                    continue

                if not word_text or not all(
                    character in WORD_CHARACTERS
                    for character in word_text
                ):
                    continue

                if len(word_text) < MIN_WORD_LENGTH:
                    continue

                if word_text[0].isupper():
                    rejected_words.add(word_text)

    return accepted_words, rejected_words


# Extract potential topic candidates from the email text
def extract_candidate_words(text, rejected_words=None):
    accepted_words, linguistic_rejected_words = (
        analyze_linguistic_words(text)
    )

    if rejected_words is not None:
        rejected_words.extend(linguistic_rejected_words)

    return filter_candidate_words(
        accepted_words
    )


def load_topic_candidate_ledger(filepath):
    if not os.path.exists(filepath):
        return {}

    with open(filepath, "r", encoding="utf-8") as f:
        lines = [
            (line_number, line.strip())
            for line_number, line in enumerate(f, start=1)
            if line.strip()
        ]

    section_headers = {TO_REVIEW_HEADER, REVIEWED_HEADER}

    if not lines:
        return {}

    if not any(line in section_headers for _, line in lines):
        raise ValueError(
            f"Invalid topic candidate ledger: {filepath}"
        )

    entries = {}
    current_section = None
    seen_sections = set()

    for line_number, line in lines:
        if line == TO_REVIEW_HEADER:
            current_section = "TO REVIEW"
            seen_sections.add(current_section)
            continue

        if line == REVIEWED_HEADER:
            current_section = "REVIEWED"
            seen_sections.add(current_section)
            continue

        if line.startswith("#"):
            continue

        if current_section is None:
            raise ValueError(
                f"Invalid topic candidate ledger: {filepath}"
            )

        prefix, separator, word = line.partition(" ")
        word = word.strip()

        if not separator or prefix not in VALID_CANDIDATE_PREFIXES or not word:
            raise ValueError(
                f"Invalid topic candidate entry at line {line_number}: {line}"
            )

        for reserved_prefix in RESERVED_TOPIC_PREFIXES:
            if word.startswith(reserved_prefix):
                raise ValueError(
                    "Invalid topic candidate spelling at line "
                    f"{line_number}: {word!r} begins with reserved Topic "
                    f"prefix {reserved_prefix!r}"
                )

        if word in entries:
            raise ValueError(
                f"Duplicate topic candidate word: {word}"
            )

        entries[word] = (prefix, current_section)

    if seen_sections != {"TO REVIEW", "REVIEWED"}:
        raise ValueError(
            f"Invalid topic candidate ledger: {filepath}"
        )

    return entries


def write_topic_candidate_ledger(filepath, entries):
    to_review = sorted(
        (
            word
            for word, (_, section) in entries.items()
            if section == "TO REVIEW"
        ),
        key=lambda word: (word.casefold(), word)
    )
    reviewed = sorted(
        (
            word
            for word, (_, section) in entries.items()
            if section == "REVIEWED"
        ),
        key=lambda word: (word.casefold(), word)
    )
    lines = [
        TO_REVIEW_HEADER,
        "",
        *(f"{entries[word][0]} {word}" for word in to_review),
        "",
        REVIEWED_HEADER,
        "",
        *(f"{entries[word][0]} {word}" for word in reviewed)
    ]

    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def update_topic_candidate_ledger(
    accepted_words,
    rejected_words,
    initial_candidate_states=None,
    family_plan=None
):
    entries = load_topic_candidate_ledger(
        TOPIC_CANDIDATES_FILE
    )
    initial_creation = not entries

    for word, (prefix, section) in list(entries.items()):
        if section == "TO REVIEW" and prefix in SETTLED_PREFIXES:
            entries[word] = (prefix, "REVIEWED")
        elif section == "REVIEWED" and prefix in PROVISIONAL_PREFIXES:
            entries[word] = (prefix, "TO REVIEW")

    previous_to_review_words = {
        word
        for word, (_, section) in entries.items()
        if section == "TO REVIEW"
    }

    accepted_words = set(accepted_words)
    rejected_words = set(rejected_words) - accepted_words
    current_words = accepted_words | rejected_words
    absent_unlocked_words = {
        word
        for word, (prefix, _) in entries.items()
        if word not in current_words and prefix not in {"*+", "*-"}
    }

    for word in absent_unlocked_words:
        del entries[word]

    for word in sorted(accepted_words):
        if word not in entries:
            prefix = (
                initial_candidate_states.get(word, "?+")
                if initial_creation and initial_candidate_states is not None
                else "?+"
            )
            section = (
                "TO REVIEW"
                if prefix in PROVISIONAL_PREFIXES
                else "REVIEWED"
            )
            entries[word] = (prefix, section)

    for word in sorted(rejected_words):
        if word not in entries:
            if initial_creation:
                entries[word] = ("-", "REVIEWED")
            else:
                entries[word] = ("?-", "TO REVIEW")

    if family_plan is not None:
        reopened_representatives = _find_reopened_family_representatives(
            family_plan,
            absent_unlocked_words
        )
        for representative in reopened_representatives:
            prefix, _ = entries[representative]
            if prefix not in {"*+", "*-"}:
                entries[representative] = ("?-", "TO REVIEW")

        for family in family_plan["families"]:
            representative = family["representative"]
            representative_prefix = entries[representative][0]
            derivative_prefix = (
                "+" if representative_prefix in {"+", "*+"} else "-"
            )
            for word in family["members"]:
                if word == representative:
                    continue
                prefix, _ = entries[word]
                if prefix not in {"*+", "*-"}:
                    entries[word] = (derivative_prefix, "REVIEWED")

    final_to_review_words = {
        word
        for word, (_, section) in entries.items()
        if section == "TO REVIEW"
    }
    review_required = bool(
        final_to_review_words - previous_to_review_words
    )

    write_topic_candidate_ledger(
        TOPIC_CANDIDATES_FILE,
        entries
    )

    return entries, review_required


def _find_reopened_family_representatives(
    family_plan,
    absent_unlocked_words
):
    """Find current families whose machine representative disappeared."""
    if not absent_unlocked_words:
        return set()

    reopened = set()
    families = family_plan["families"]
    family_by_member = {
        member: family
        for family in families
        for member in family["members"]
    }

    for word, evidence in family_plan["evidence"].items():
        absent_representative = (
            any(
                lemma in absent_unlocked_words
                for lemma in evidence["noun_lemmas"]
            )
        )
        if not absent_representative:
            continue
        family = family_by_member.get(word)
        reopened.add(
            family["representative"] if family is not None else word
        )

    return reopened


# ==========================================
# TOPIC MATCHING
# ==========================================

# Detect configured topics in the email text
def detect_topics(text, topics_dict):
    found = []

    for topic, keywords in topics_dict.items():
        for keyword in keywords:
            if contains_literal_word(text, keyword):
                found.append(topic)
                break

    return "; ".join(sorted(found, key=topic_key_sort_key))


def print_duplicate_source_warnings(source_files):
    for source_id, files in source_files.items():
        if len(files) < 2:
            continue

        content_hashes = {
            file_info["content_hash"]
            for file_info in files
        }
        subjects = list(dict.fromkeys(
            file_info["subject"]
            for file_info in files
        ))

        print()
        print("=" * 80)

        if len(content_hashes) == 1:
            print("WARNUNG: DOPPELTE E-MAIL GEFUNDEN")
        else:
            print("WARNUNG: MÖGLICHE QUELL-ID-KOLLISION MIT ABWEICHENDEM INHALT")

        print(f"Quell-ID: {source_id}")

        if len(subjects) == 1:
            print(f"Betreff: {subjects[0]}")
        else:
            print("Abweichende Betreffzeilen:")
            for subject in subjects:
                print(f"  {subject}")

        print()
        print("Dateien:")

        for file_info in files:
            print(f"  Dateiname: {file_info['filename']}")
            print(f"  Pfad: {os.path.dirname(file_info['path'])}/")
            print()

        if len(content_hashes) == 1:
            print("Inhalt: identisch")
        else:
            print("Inhalt: KONFLIKT - unterschiedliche Rohinhalte bei gleicher Quell-ID")

        print("=" * 80)





def collect_emails(family_sources=None, persist_analysis_cache=True):
    eml_rows = []
    pdf_rows = []

    accepted_words = set()
    rejected_words = []
    print("Indiziere PDF-Dateien ...", flush=True)
    physical_pdf_index = build_physical_pdf_index()
    print()
    pdf_results = {}
    analysis_cache = load_analysis_cache(
        ANALYSIS_CACHE_FILE
    )
    original_analysis_cache = dict(analysis_cache)
    current_source_ids = set()
    source_files = {}
    family_pdf_source_ids = set()

    print("Lese E-Mails und Anhänge ...", flush=True)
    eml_files = list(Path(ROOT_DIR).rglob("*.eml"))
    eml_file_count = len(eml_files)
    if not eml_files:
        print("  0/0 – fertig.", flush=True)

    for current_eml, eml_file in enumerate(eml_files, start=1):
        try:
            with open(eml_file, "rb") as f:
                raw_eml = f.read()
                f.seek(0)

                msg = BytesParser(
                    policy=policy.default
                ).parse(f)

            source_id = get_source_id(msg)
            content_hash = hashlib.sha256(raw_eml).hexdigest()
            current_source_ids.add(source_id)

            dt = parse_date(msg)

            mail_subject = safe_header(
                msg,
                "Subject"
            )
            source_files.setdefault(source_id, []).append({
                "subject": mail_subject,
                "filename": eml_file.name,
                "path": os.path.relpath(eml_file),
                "content_hash": content_hash
            })

            mailtext_raw = extract_text(msg)
            mailtext = clean_mail_text(
                mailtext_raw
            )

            if family_sources is not None:
                family_sources.append({
                    "source_type": "EML",
                    "source": os.path.relpath(eml_file),
                    "text": mailtext
                })

            # Collect Words
            cached_analysis = analysis_cache.get(source_id)

            if (
                cached_analysis is not None
                and cached_analysis["content_hash"] == content_hash
            ):
                linguistic_accepted_words = (
                    cached_analysis["accepted_words"]
                )
                linguistic_rejected_words = (
                    cached_analysis["rejected_words"]
                )
            else:
                (
                    analyzed_accepted_words,
                    analyzed_rejected_words
                ) = analyze_linguistic_words(mailtext)
                linguistic_accepted_words = sorted(
                    analyzed_accepted_words
                )
                linguistic_rejected_words = sorted(
                    analyzed_rejected_words
                )
                analysis_cache[source_id] = {
                    "content_hash": content_hash,
                    "accepted_words": linguistic_accepted_words,
                    "rejected_words": linguistic_rejected_words
                }

            accepted_words.update(
                filter_review_words(linguistic_accepted_words)
            )
            rejected_words.extend(
                linguistic_rejected_words
            )

            # Collect pdf attachments
            pdf_attachments = []
            pdf_topic_texts = []
            direction = get_direction(
                str(eml_file.parent)
            )

            for part in msg.walk():
                filename = part.get_filename()

                if not filename:
                    continue

                if filename.lower().endswith(".pdf"):
                    pdf_attachments.append(filename)

                    try:
                        attachment_bytes = part.get_payload(
                            decode=True
                        )
                    except Exception as ex:
                        attachment_bytes = None
                        print()
                        print("WARNUNG: PDF-Anhang konnte nicht dekodiert werden")
                        print(f"  Anhang: {filename}")
                        print(f"  EML: {eml_file.name}")
                        print(ex)
                    physical_pdf_path = None
                    pdf_status = "unresolved"

                    if attachment_bytes is not None:
                        attachment_hash = hashlib.sha256(
                            attachment_bytes
                        ).hexdigest()
                        matching_paths = physical_pdf_index.get(
                            direction,
                            {}
                        ).get(attachment_hash, [])

                        if matching_paths:
                            physical_pdf_path = matching_paths[0]
                            (
                                pdf_text,
                                pdf_accepted_words,
                                pdf_rejected_words,
                                pdf_status
                            ) = get_pdf_linguistic_result(
                                physical_pdf_path,
                                attachment_hash,
                                analysis_cache,
                                current_source_ids,
                                pdf_results
                            )
                            accepted_words.update(
                                filter_review_words(
                                    pdf_accepted_words
                                )
                            )
                            rejected_words.extend(
                                pdf_rejected_words
                            )

                            if pdf_text:
                                pdf_topic_texts.append(
                                    pdf_text
                                )
                                pdf_source_id = "pdf:" + attachment_hash
                                if (
                                    family_sources is not None
                                    and pdf_source_id not in family_pdf_source_ids
                                ):
                                    family_sources.append({
                                        "source_type": "PDF",
                                        "source": os.path.relpath(
                                            physical_pdf_path
                                        ),
                                        "text": pdf_text
                                    })
                                    family_pdf_source_ids.add(pdf_source_id)

                    if physical_pdf_path is None:
                        mail_date = (
                            dt.strftime("%d.%m.%Y")
                            if dt else ""
                        )
                        print("WARNUNG (Anhang nicht aufgelöst)")
                        print(f"  {filename}")
                        print(f"  {direction} – {mail_date}")
                        print(f"  Betreff: {mail_subject}")
                        print(f"  EML: {eml_file.name}")

                    saved_filename = (
                        physical_pdf_path.name
                        if physical_pdf_path is not None
                        else None
                    )
                    display_filename = filename

                    if (
                        saved_filename is not None
                        and saved_filename != filename
                    ):
                        display_filename = (
                            f"{filename} ({saved_filename})"
                        )

                    pdf_rows.append({
                        "_sort_dt": dt,
                        "_resolved": physical_pdf_path is not None,
                        "_pdf_status": pdf_status,

                        "Anhang_vom":
                            dt.strftime("%d.%m.%Y"),

                        "Uhrzeit":
                            dt.strftime("%H:%M"),

                        "Richtung":
                            direction,

                        "Dateiname":
                            display_filename,

                        "Pfad":
                            (
                                os.path.relpath(
                                    physical_pdf_path.parent
                                ) + os.sep
                                if physical_pdf_path is not None
                                else ""
                            ),

                        "EML_Dateiname":
                            eml_file.name
                    })

            eml_rows.append({
                "_sort_dt": dt,
                "_mailtext": mailtext,
                "_topic_text": "\n".join(
                    [mailtext] + pdf_topic_texts
                ),

                "E_Mail_vom":
                    dt.strftime("%d.%m.%Y")
                    if dt else "",

                "Uhrzeit":
                    dt.strftime("%H:%M")
                    if dt else "",

                "Richtung":
                    get_direction(
                        str(eml_file.parent)
                    ),

                "Topics": "",

                "Betreff":
                    mail_subject,

                "Text_Auszug":
                    create_preview(mailtext),

                "PDF_Anhaenge":
                    "; ".join(pdf_attachments),

                "Absender":
                    get_email_address(
                        msg.get("From", "")
                    ),

                "Empfaenger":
                    get_email_address(
                        msg.get("To", "")
                    ),

                "Message_ID":
                    safe_header(
                        msg,
                        "Message-ID"
                    ),

                "In_Reply_To":
                    safe_header(
                        msg,
                        "In-Reply-To"
                    ),

                "Dateiname":
                    eml_file.name,
            })

        except Exception as ex:
            print()
            print("=" * 80)
            print("FEHLER BEIM EINLESEN")
            print(eml_file)
            print(ex)
            print("=" * 80)
            print()

        if current_eml == eml_file_count:
            print(
                f"  {current_eml}/{eml_file_count} – fertig.",
                flush=True
            )
        elif current_eml % 10 == 0:
            print(f"  {current_eml}/{eml_file_count}", flush=True)

    print_duplicate_source_warnings(source_files)
    print()

    analysis_cache = {
        source_id: analysis_cache[source_id]
        for source_id in sorted(current_source_ids)
        if source_id in analysis_cache
    }

    if (
        persist_analysis_cache
        and analysis_cache != original_analysis_cache
    ):
        write_analysis_cache(
            ANALYSIS_CACHE_FILE,
            analysis_cache
        )

    eml_rows.sort(
        key=lambda r: r["_sort_dt"],
        reverse=True
    )


    pdf_rows.sort(
        key=lambda r: r["_sort_dt"],
        reverse=True
    )

    return eml_rows, pdf_rows, accepted_words, set(rejected_words)


def topic_key_sort_key(topic_key):
    absent = topic_key.startswith("[absent] ")
    key_without_absence = (
        topic_key[len("[absent] "):]
        if absent else topic_key
    )
    marker_groups = (
        ("*- ", 2),
        ("?+ ", 3),
        ("?- ", 4),
        ("- ", 1),
    )
    marker_group = 0
    word = key_without_absence
    for marker, group in marker_groups:
        if key_without_absence.startswith(marker):
            marker_group = group
            word = key_without_absence[len(marker):]
            break

    group = marker_group + (5 if absent else 0)
    return group, word.casefold(), word


def build_topics(candidate_entries, family_plan, present_candidates):
    """Derive Topics from final ledger, current families and corpus presence."""
    present_candidates = set(present_candidates)
    topics = {}
    family_members = set()

    def add_topic(topic_key, matching_words):
        if topic_key in topics:
            raise ValueError(
                f"Duplicate formatted Topic key: {topic_key!r}"
            )
        topics[topic_key] = sorted(
            matching_words,
            key=lambda word: (word.casefold(), word)
        )

    for family in family_plan["families"]:
        representative = family["representative"]
        members = family["members"]
        family_members.update(members)
        matching_words = [
            member
            for member in members
            if candidate_entries[member][0] in {"+", "*+"}
        ]
        if not matching_words:
            continue

        representative_prefix = candidate_entries[representative][0]
        topic_key = (
            representative
            if representative_prefix in {"+", "*+"}
            else f"{representative_prefix} {representative}"
        )
        if representative not in present_candidates:
            topic_key = f"[absent] {topic_key}"
        add_topic(topic_key, matching_words)

    for word, (prefix, _) in candidate_entries.items():
        if word in family_members or prefix not in {"+", "*+"}:
            continue
        topic_key = word
        if word not in present_candidates:
            topic_key = f"[absent] {topic_key}"
        add_topic(topic_key, [word])

    return dict(sorted(
        topics.items(),
        key=lambda item: topic_key_sort_key(item[0])
    ))


def update_topics(candidate_entries, family_plan, present_candidates):
    # ==========================================
    # topics.json
    # ==========================================

    topics = build_topics(
        candidate_entries,
        family_plan,
        present_candidates
    )

    with open(TOPICS_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, indent=4, ensure_ascii=False)

    return topics


def print_initial_candidate_review():
    print()
    print("=" * 80)
    print("TOPIC-PRÜFUNG ERFORDERLICH")
    print()
    print(
        f"Die Datei {TOPIC_CANDIDATES_FILE} steuert die Anzeige von Topics "
        f"in der Datei {os.path.basename(OUTPUT_CSV)}."
    )
    print()
    print(
        f"Öffnen Sie die Datei {TOPIC_CANDIDATES_FILE} und entscheiden Sie "
        "mittels der Präfixe über die Verwendung als Topic. Ihre "
        "Entscheidungen werden beim nächsten Lauf als Einstellung für die "
        "Anzeige übernommen."
    )
    print()
    print("Präfixe:")
    print("  ?+ Potentiell guter Kandidat, Entscheidung über die Verwendung als Topic steht noch aus")
    print("  ?- Potentiell schlechter Kandidat, Entscheidung über die Verwendung als Topic steht noch aus")
    print("  +  Verwendung als Topic")
    print("  -  Keine Verwendung als Topic")
    print("  *+ Verwendung als Topic, kann programmatisch nicht verändert werden")
    print("  *- Keine Verwendung als Topic, kann programmatisch nicht verändert werden")
    print()
    print("Sektionen:")
    print("  TO REVIEW: Topic-Kandidaten")
    print("  REVIEWED: Aktuelle Einstellung")
    print()
    print("Hinweis: Sie können Präfixe in beiden Sektionen ändern.")
    print("=" * 80)


def detect_timeline_topics(eml_rows, topics_dict):
    for row in eml_rows:
        row["Topics"] = detect_topics(
            row.get("_topic_text", row["_mailtext"]),
            topics_dict
        )


def write_timeline_csv(eml_rows):
    os.makedirs(
        os.path.dirname(OUTPUT_CSV),
        exist_ok=True
    )

    # Write EML to CSV
    fieldnames = [
        "E_Mail_vom",
        "Uhrzeit",
        "Richtung",
        "Topics",
        "Betreff",
        "Text_Auszug",
        "PDF_Anhaenge",
        "Absender",
        "Empfaenger",
        "Message_ID",
        "In_Reply_To",
        "Dateiname"
    ]

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=fieldnames,
            extrasaction="ignore"
        )

        writer.writeheader()
        writer.writerows(eml_rows)


def write_pdf_attachment_csv(pdf_rows):
    os.makedirs(
        os.path.dirname(PDF_OUTPUT_CSV),
        exist_ok=True
    )

    # Write PDF attachmenets list to PDF-attachments-CSV
    pdf_fieldnames = [
        "Anhang_vom",
        "Uhrzeit",
        "Richtung",
        "Dateiname",
        "Pfad",
        "EML_Dateiname"
    ]

    with open(PDF_OUTPUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=pdf_fieldnames,
            extrasaction="ignore"
        )

        writer.writeheader()
        writer.writerows(pdf_rows)


def print_run_header():
    print("=" * 80)
    print(f"Chronify {SCRIPT_VERSION}")
    print()
    print("Verwandelt E-Mails, Dokumente und Anhänge in eine strukturierte, durchsuchbare Timeline.")
    print()
    print("=" * 80)
    print()


def print_source_statistics(eml_rows, pdf_rows):
    print()
    print(f"EMLs gefunden: {len(eml_rows)}")
    print(f"PDF-Anhänge in EMLs: {len(pdf_rows)}")
    print(
        "PDF-Anhänge physisch aufgelöst: "
        f"{sum(row['_resolved'] for row in pdf_rows)}"
    )
    print(
        "PDF-Anhänge mit extrahierbarem Text: "
        f"{sum(row['_pdf_status'] == 'text' for row in pdf_rows)}"
    )
    print(
        "PDF-Anhänge ohne extrahierbaren Text: "
        f"{sum(row['_pdf_status'] == 'no_text' for row in pdf_rows)}"
    )
    print(
        "PDF-Anhänge mit Extraktionsfehler: "
        f"{sum(row['_pdf_status'] == 'extraction_failed' for row in pdf_rows)}"
    )
    print(
        "PDF-Anhänge nicht aufgelöst: "
        f"{sum(not row['_resolved'] for row in pdf_rows)}"
    )


def print_topic_state(candidate_entries, topics_dict):
    print()
    print("Aktuell haben Sie:")
    print(f"  Nutzbare Topics: {len(topics_dict)}")
    print(
        "  Kandidaten: "
        f"{sum(section == 'TO REVIEW' for _, section in candidate_entries.values())}"
    )


def print_summary():
    print()
    print(f"Topic-Kandidaten: {TOPIC_CANDIDATES_FILE}")
    print(f"Topics: {TOPICS_FILE}")
    print()
    print(f"Timeline-CSV erzeugt: {OUTPUT_CSV}")
    print(f"PDF-Anhang-CSV erzeugt: {PDF_OUTPUT_CSV}")
    print()
    print("=" * 80)


def run_noun_family_dry_run():
    family_sources = []
    _, _, accepted_words, _ = collect_emails(
        family_sources=family_sources,
        persist_analysis_cache=False
    )
    evidence = analyze_contextual_evidence(
        accepted_words,
        family_sources
    )
    plan = plan_initial_noun_family_states(
        accepted_words,
        evidence
    )
    print_initial_noun_family_report(accepted_words, plan)


def print_initial_noun_family_report(accepted_words, plan):
    states = plan["states"]
    families = plan["families"]
    fixed_negatives = plan["fixed_negatives"]
    ambiguous = plan["ambiguous_case_candidates"]
    to_review_count = sum(state == "?+" for state in states.values())
    derivatives = sum(state == "-" for state in states.values())
    fixed_count = sum(state == "*-" for state in states.values())
    independent_count = to_review_count - len(families)
    reduction = derivatives + fixed_count
    percentage = reduction / len(accepted_words) * 100 if accepted_words else 0

    print()
    print("INITIAL NOUN-FAMILY DRY RUN (no output files will be changed)")
    print()
    print(f"Current automatically positive candidate count: {len(accepted_words)}")
    print(f"Detected safe noun families: {len(families)}")
    print(f"Representatives that would become ?+: {len(families)}")
    print(f"Ordinary derivatives that would become -: {derivatives}")
    print(f"Fixed negatives that would become *-: {fixed_count}")
    print(f"Candidates remaining independently reviewable: {independent_count}")
    print(f"Estimated resulting TO REVIEW count: {to_review_count}")
    print(f"Estimated reduction in TO REVIEW rows: {reduction}")
    print(f"Estimated reduction percentage: {percentage:.2f}%")
    print()
    for reason_set in ({"LEMMA"}, {"CASE"}, {"CASE", "LEMMA"}):
        label = " + ".join(sorted(reason_set))
        count = sum(family["reasons"] == reason_set for family in families)
        print(f"{label} families: {count}")

    print()
    print("PROPOSED FIXED NEGATIVES")
    print()
    if not fixed_negatives:
        print("None")
    for candidate in sorted(fixed_negatives, key=lambda word: (word.casefold(), word)):
        candidate_evidence = plan["evidence"][candidate]
        print(f"Candidate: {candidate}")
        print(f"Reason: {fixed_negatives[candidate]}")
        print(
            "Occurrence summary: "
            f"noun/proper-noun={candidate_evidence['noun']}, "
            f"non-noun={candidate_evidence['non_noun']}, "
            f"compound fragments={candidate_evidence['compound_fragment']}, "
            f"ambiguous={candidate_evidence['ambiguous']}"
        )
        example_key = (
            "compound_fragment"
            if fixed_negatives[candidate] == "COMPOUND_FRAGMENT"
            else "non_noun"
        )
        example = candidate_evidence["examples"].get(example_key)
        if example:
            print(f"Evidence: {example['context']}")
        print()

    print("AMBIGUOUS CASE CANDIDATES")
    print()
    if not ambiguous:
        print("None")
    for candidate in sorted(ambiguous, key=lambda word: (word.casefold(), word)):
        print(f"  {candidate}: {ambiguous[candidate]}")

    print()
    print("REPRESENTATIVE FAMILY SAMPLE")
    print()
    for family in families[:100]:
        derivatives = [
            member for member in family["members"]
            if member != family["representative"]
        ]
        print(f"Representative: {family['representative']}")
        print(f"Derivatives: {', '.join(derivatives)}")
        print(f"Evidence: {' + '.join(sorted(family['reasons']))}")
        print()


# ==========================================
# Main application
# ==========================================

def main():
    print_run_header()

    # ==========================================
    # EML EINLESEN
    # ==========================================

    existing_candidate_entries = load_topic_candidate_ledger(
        TOPIC_CANDIDATES_FILE
    )
    initial_creation = not existing_candidate_entries
    locked_candidates = {
        word
        for word, (prefix, _) in existing_candidate_entries.items()
        if prefix in {"*+", "*-"}
    }
    family_sources = []
    eml_rows, pdf_rows, accepted_words, rejected_words = collect_emails(
        family_sources=family_sources
    )

    family_evidence = analyze_contextual_evidence(
        accepted_words | locked_candidates,
        family_sources,
        report_progress=True
    )
    print(
        "Prüfe Vorkommen gesperrter Topic-Kandidaten ...",
        flush=True
    )
    print()
    corpus_present_locked_candidates = find_searchable_candidates(
        locked_candidates,
        family_sources
    )
    print("Ermittle Wortfamilien ...", flush=True)
    family_plan = plan_initial_noun_family_states(
        accepted_words,
        family_evidence,
        locked_candidates=locked_candidates,
        corpus_present_candidates=corpus_present_locked_candidates
    )
    initial_candidate_states = None
    if initial_creation:
        initial_candidate_states = family_plan["states"]

    print_source_statistics(eml_rows, pdf_rows)
    print()
    print("Gleiche Topic-Kandidaten ab ...", flush=True)
    print()

    (
        candidate_entries,
        review_required
    ) = update_topic_candidate_ledger(
        accepted_words,
        rejected_words,
        initial_candidate_states=initial_candidate_states,
        family_plan=family_plan
    )


    # ==========================================
    # SORT EML-CSV
    # ==========================================

    print("Prüfe Vorkommen der Topic-Kandidaten ...", flush=True)
    print()
    corpus_present_candidates = find_searchable_candidates(
        candidate_entries,
        family_sources
    )
    print("Erzeuge Topics ...", flush=True)
    topics_dict = update_topics(
        candidate_entries,
        family_plan,
        corpus_present_candidates
    )

    print_topic_state(candidate_entries, topics_dict)

    if review_required:
        print_initial_candidate_review()
    else:
        print()

    print("Ordne Topics der Timeline zu ...", flush=True)
    print()
    detect_timeline_topics(eml_rows, topics_dict)

    # ==========================================
    # WRITE EML-CSV UND PDF-ATTACHMENTS-CSV
    # ==========================================

    print("Schreibe Ausgabedateien ...", flush=True)
    write_timeline_csv(eml_rows)

    write_pdf_attachment_csv(pdf_rows)


    # ==========================================
    # AUSGABE
    # ==========================================

    print_summary()



# ==========================================
# CALL MAIN - python3 ./chronify.py
# ==========================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--noun-family-dry-run",
        action="store_true",
        help="report safe noun families without changing Chronify output files"
    )
    arguments = parser.parse_args()

    if arguments.noun_family_dry_run:
        run_noun_family_dry_run()
    else:
        main()
