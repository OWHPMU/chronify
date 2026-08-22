import os
import csv
import hashlib
import json
import re
import stanza

from pathlib import Path
from datetime import date

from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime, parseaddr

#from pypdf import PdfReader

# =========================================================================================
# Chronify - Turn emails, documents and attachments into a structured, searchable timeline.
# =========================================================================================


# ==========================================
# KONFIGURATION
# ==========================================

SCRIPT_VERSION = "v7.1"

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

REJECTED_WORDS_FILE = "./data/rejected_words.txt"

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
# BLACKLIST - exclude from topic detection
# ==========================================

BLACKLIST_FILE = "./data/blacklist.txt"


# Loads blacklist from file
def load_blacklist(filepath):
    if not os.path.exists(filepath):
        return set() # Create empty blacklist; TODO Create default blacklist if the file is missing

    with open(filepath, "r", encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()} # Remove whitespace (\n) and ignore empty lines


# Load the blacklist from the file when the app starts
BLACKLIST = load_blacklist(BLACKLIST_FILE)

# # Convert a wildcard pattern into a regular expression
def wildcard_to_regex(pattern):
    escaped = re.escape(pattern)
    escaped = escaped.replace(r"\*", ".*")
    return f"^{escaped}$"


# Create a regex compatible with the imported set
BLACKLIST_REGEX = [
    re.compile(wildcard_to_regex(pattern), re.IGNORECASE) for pattern in BLACKLIST
]

# Return whether a word is blacklisted
def is_blacklisted(word):
    for regex in BLACKLIST_REGEX:
        if regex.match(word):
            return True
    return False


def set_active_blacklist(words):
    global BLACKLIST
    global BLACKLIST_REGEX

    BLACKLIST = set(words)
    BLACKLIST_REGEX = [
        re.compile(wildcard_to_regex(pattern), re.IGNORECASE)
        for pattern in BLACKLIST
    ]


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
            and set(record) == {"content_hash", "words"}
            and isinstance(record["content_hash"], str)
            and isinstance(record["words"], list)
            and all(isinstance(word, str) for word in record["words"])
            and record["words"] == sorted(set(record["words"]))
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


def filter_candidate_words(words):
    result = set()

    for word_text in words:
        if not word_text or not all(
            character in WORD_CHARACTERS
            for character in word_text
        ):
            continue

        if len(word_text) < MIN_WORD_LENGTH:
            continue

        if is_blacklisted(word_text):
            continue

        result.add(word_text)

    return result


def load_rejected_words(filepath):
    new_rejected_words = []
    previously_reviewed_words = []

    if not os.path.exists(filepath):
        return new_rejected_words, previously_reviewed_words

    current_section = previously_reviewed_words

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            word = line.strip()

            if word.startswith("# ----- New rejected words ("):
                current_section = new_rejected_words
                continue

            if word == "# ----- Previously reviewed -----":
                current_section = previously_reviewed_words
                continue

            if word and not word.startswith("#"):
                current_section.append(word)

    return new_rejected_words, previously_reviewed_words


def write_rejected_words(filepath, new_rejected_words, previously_reviewed_words):
    lines = [
        f"# ----- New rejected words ({date.today().isoformat()}) -----",
        "",
        *new_rejected_words,
        "",
        "# ----- Previously reviewed -----",
        "",
        *previously_reviewed_words
    ]

    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def update_rejected_words(rejected_words):
    new_rejected_words, previously_reviewed_words = load_rejected_words(
        REJECTED_WORDS_FILE
    )

    known_words = set(new_rejected_words)
    known_words.update(previously_reviewed_words)

    unique_rejected_words = []

    for word in rejected_words:
        if word not in known_words:
            unique_rejected_words.append(word)
            known_words.add(word)

    rejected_words = unique_rejected_words

    if os.path.exists(REJECTED_WORDS_FILE) and not rejected_words:
        return

    reviewed_words = []
    reviewed_words_seen = set()

    for word in new_rejected_words + previously_reviewed_words:
        if word not in reviewed_words_seen:
            reviewed_words.append(word)
            reviewed_words_seen.add(word)

    write_rejected_words(
        REJECTED_WORDS_FILE,
        rejected_words,
        reviewed_words
    )


def record_rejected_word(rejected_words, word):
    rejected_words.append(word)


# Run linguistic analysis and return unique nouns and proper nouns
def analyze_linguistic_words(text, rejected_words=None):
    doc = get_nlp()(text)

    result = set()

    for sentence in doc.sentences:
        for token in sentence.tokens:
            for word in token.words:
                word_text = word.text

                if word.upos in {"NOUN", "PROPN"}:
                    if word_text:
                        result.add(word_text)
                    continue

                if not word_text or not all(
                    character in WORD_CHARACTERS
                    for character in word_text
                ):
                    continue

                if len(word_text) < MIN_WORD_LENGTH:
                    continue

                if is_blacklisted(word_text):
                    continue

                if (
                    word_text[0].isupper()
                    and rejected_words is not None
                ):
                    record_rejected_word(
                        rejected_words,
                        word_text
                    )

    return result


# Extract potential topic candidates from the email text
def extract_candidate_words(text, rejected_words=None):
    return filter_candidate_words(
        analyze_linguistic_words(text, rejected_words)
    )


# ==========================================
# TOPIC MATCHING
# ==========================================

# Reads current the topics, removes all newly blacklisted ones and returns cleaned topics
def load_topics():
    if not os.path.exists(TOPICS_FILE):
        return {}

    with open(TOPICS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Filter the loaded topics directly using the blacklist
    cleaned_topics = {
        word: count for word, count in data.items() if not is_blacklisted(word)
    }

    # If any words have been deleted, save the cleaned-up version right away
    if len(cleaned_topics) != len(data):
        with open(TOPICS_FILE, "w", encoding="utf-8") as f:
            json.dump(cleaned_topics, f, ensure_ascii=False, indent=4)

    return cleaned_topics


# Detect configured topics in the email text
def detect_topics(text, topics_dict):
    found = []

    text_lower = text.lower()

    for topic, keywords in topics_dict.items():
        for keyword in keywords:
            if keyword.lower() in text_lower:
                found.append(topic)
                break

    return "; ".join(sorted(found))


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





def collect_emails():
    eml_rows = []
    pdf_rows = []

    candidate_words = set()
    rejected_words = []
    analysis_cache = load_analysis_cache(
        ANALYSIS_CACHE_FILE
    )
    original_analysis_cache = dict(analysis_cache)
    current_source_ids = set()
    source_files = {}

    for eml_file in Path(ROOT_DIR).rglob("*.eml"):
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

            # Collect Words
            cached_analysis = analysis_cache.get(source_id)

            if (
                cached_analysis is not None
                and cached_analysis["content_hash"] == content_hash
            ):
                linguistic_words = cached_analysis["words"]
            else:
                linguistic_words = sorted(
                    analyze_linguistic_words(
                        mailtext,
                        rejected_words
                    )
                )
                analysis_cache[source_id] = {
                    "content_hash": content_hash,
                    "words": linguistic_words
                }

            candidate_words.update(
                filter_candidate_words(linguistic_words)
            )

            # Collect pdf attachments
            pdf_attachments = []

            for part in msg.walk():
                filename = part.get_filename()

                if not filename:
                    continue

                if filename.lower().endswith(".pdf"):
                    pdf_attachments.append(filename)

                    pdf_rows.append({
                        "_sort_dt": dt,

                        "Anhang_vom":
                            dt.strftime("%d.%m.%Y"),

                        "Uhrzeit":
                            dt.strftime("%H:%M"),

                        "Richtung":
                            get_direction(
                                str(eml_file.parent)
                            ),

                        "Dateiname":
                            filename,

                        "EML_Dateiname":
                            eml_file.name
                    })

            eml_rows.append({
                "_sort_dt": dt,
                "_mailtext": mailtext,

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

    print_duplicate_source_warnings(source_files)

    analysis_cache = {
        source_id: analysis_cache[source_id]
        for source_id in sorted(current_source_ids)
        if source_id in analysis_cache
    }

    if analysis_cache != original_analysis_cache:
        write_analysis_cache(
            ANALYSIS_CACHE_FILE,
            analysis_cache
        )

    update_rejected_words(rejected_words)

    eml_rows.sort(
        key=lambda r: r["_sort_dt"],
        reverse=True
    )


    pdf_rows.sort(
        key=lambda r: r["_sort_dt"],
        reverse=True
    )

    return eml_rows, pdf_rows, candidate_words


def write_word_list(filepath, words):
    with open(filepath, "w", encoding="utf-8") as f:
        if words:
            f.write("\n".join(words) + "\n")


def initialize_blacklist(candidate_words):
    if os.path.exists(BLACKLIST_FILE):
        return False

    write_word_list(
        BLACKLIST_FILE,
        candidate_words
    )
    set_active_blacklist(candidate_words)

    return True


def print_initial_topic_review(candidate_count, usable_topic_count):
    print()
    print("=" * 80)
    print("TOPIC-PRÜFUNG ERFORDERLICH")
    print()
    print(f"Erkannte Topic-Kandidaten: {candidate_count}")
    print(f"Nutzbare Topics: {usable_topic_count}")
    print()
    print("Sie haben gerade den initialen Lauf durchgeführt.")
    print("Aktuell stehen Ihnen noch keine Topics zur thematischen Einordnung Ihrer E-Mails zur Verfügung.")
    print()
    print("Die erstmalige Prüfung kann – abhängig von der Anzahl Ihrer bereits vorhandenen E-Mails – etwas Zeit in Anspruch nehmen. Bereits geprüfte Topic-Kandidaten müssen nicht erneut geprüft werden. Bei späteren Läufen beschränkt sich die Prüfung auf neu hinzugekommene Kandidaten, der Aufwand hängt somit davon ab, wie viele neue E-Mails seit der letzten Prüfung hinzugekommen sind. Wenn Sie Chronify regelmäßig ausführen, bleibt der Prüfaufwand entsprechend gering.")
    print()
    print("Damit Ihnen nutzbare Topics angezeigt werden, gehen Sie bitte wie folgt vor:")
    print()
    print(f"1. Öffnen Sie {BLACKLIST_FILE}")
    print("2. Löschen Sie jede Zeile, die ein von Ihnen gewünschtes Topic enthält.")
    print("3. Starten Sie Chronify anschließend erneut.")
    print("=" * 80)


def update_topics(candidate_words):
    # ==========================================
    # topic_candidates.txt
    # ==========================================

    merged_candidates = sorted(
        word
        for word in candidate_words
        if not is_blacklisted(word)
    )

    # Update topic_candidates.txt
    write_word_list(
        TOPIC_CANDIDATES_FILE,
        merged_candidates
    )

    blacklist_initialized = initialize_blacklist(
        merged_candidates
    )

    # ==========================================
    # topics.json
    # ==========================================

    topics = {}

    if os.path.exists(TOPICS_FILE):
        with open(TOPICS_FILE, "r", encoding="utf-8") as f:
            topics = json.load(f)

    if not blacklist_initialized:
        for word in merged_candidates:
            if word not in topics:
                topics[word] = [word]

    with open(TOPICS_FILE, "w", encoding="utf-8") as f:
        sorted_topics = dict(sorted(topics.items())) # Sort topics alphabetically right before saving
        json.dump(sorted_topics, f, indent=4, ensure_ascii=False )

    topics_dict = load_topics()

    if blacklist_initialized:
        print_initial_topic_review(
            len(merged_candidates),
            len(topics_dict)
        )

    return topics_dict


def detect_timeline_topics(eml_rows, topics_dict):
    for row in eml_rows:
        row["Topics"] = detect_topics(
            row["_mailtext"],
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


def print_summary(
    SCRIPT_VERSION,
    eml_rows,
    pdf_rows,
    TOPIC_CANDIDATES_FILE,
    TOPICS_FILE,
    OUTPUT_CSV,
    PDF_OUTPUT_CSV
):
    print()
    print("=" * 80)
    print(f"Chronify {SCRIPT_VERSION}")
    print("Verwandelt E-Mails, Dokumente und Anhänge in eine strukturierte, durchsuchbare Timeline.")
    print("=" * 80)

    print()
    print(f"EMLs gefunden: {len(eml_rows)}")
    print(f"PDFs gefunden: {len(pdf_rows)}")

    print()
    print("Topic-Kandidaten:")
    print(TOPIC_CANDIDATES_FILE)

    if os.path.exists(TOPICS_FILE):
        print()
        print("Topics:")
        print(TOPICS_FILE)

    print()
    print("CSV erzeugt:")
    print(OUTPUT_CSV)

    print()
    print("PDF CSV erzeugt:")
    print(PDF_OUTPUT_CSV)

    print()
    print("=" * 80)
    print()


# ==========================================
# Main application
# ==========================================

def main():
    # ==========================================
    # EML EINLESEN
    # ==========================================

    eml_rows, pdf_rows, candidate_words = collect_emails()


    # ==========================================
    # SORT EML-CSV
    # ==========================================

    topics_dict = update_topics(candidate_words)

    detect_timeline_topics(eml_rows, topics_dict)

    # ==========================================
    # WRITE EML-CSV UND PDF-ATTACHMENTS-CSV
    # ==========================================

    write_timeline_csv(eml_rows)

    write_pdf_attachment_csv(pdf_rows)


    # ==========================================
    # AUSGABE
    # ==========================================

    print_summary(
        SCRIPT_VERSION,
        eml_rows,
        pdf_rows,
        TOPIC_CANDIDATES_FILE,
        TOPICS_FILE,
        OUTPUT_CSV,
        PDF_OUTPUT_CSV
    )



# ==========================================
# CALL MAIN - python3 ./chronify.py
# ==========================================

if __name__ == "__main__":
    main()
