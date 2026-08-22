# Chronify

Chronify turns emails, documents, and attachments into a structured, searchable timeline with topic detection.

## Project structure

```text
chronify/
├── data/
│   ├── analysis_cache.json
│   ├── blacklist.txt
│   ├── rejected_words.txt
│   ├── topic_candidates.txt
│   └── topics.json
├── 00_Timeline/
│   ├── chronify_timeline.csv
│   └── chronify_pdf_attachments.csv
├── 01_E-Mails_EML/
│   ├── gesendet/
│   │   ├── mail1.eml
│   │   ├── mail2.eml
│   │   └── ...
│   └── empfangen/
│       ├── mail1.eml
│       ├── mail2.eml
│       └── ...
├── 02_Anhaenge_PDF/
│   ├── gesendet/
│   │   ├── dokument1.pdf
│   │   ├── dokument2.pdf
│   │   └── ...
│   └── empfangen/
│       ├── dokument1.pdf
│       ├── dokument2.pdf
│       └── ...
├── 03_DATEV_Uploads/
├── 04_Sonstiges/
├── chronify.py
├── CHANGELOG.md
└── README.md
```

## Topic detection

Chronify separates generated review material from the user's topic decisions.

### `blacklist.txt`

User-maintained blacklist containing words that Chronify must not use as automatically detected topics. The file is alphabetically sorted.

### `topics.json`

Source of truth for usable topics and their matching keywords. It also acts as the whitelist in the review workflow and may be updated automatically by Chronify or manually by the user.

```json
{
    "Topic": [
        "keyword",
        "another keyword"
    ]
}
```

The file is alphabetically sorted by topic.

### `topic_candidates.txt`

Generated review list of words accepted by linguistic analysis as potential topics. It is plain UTF-8 text with one unique candidate per line, alphabetically sorted.

Review this file for false positives. If a candidate should not be a topic, it belongs in `blacklist.txt`.

### `rejected_words.txt`

Generated review list of words rejected by linguistic analysis. Review it for false negatives. If a rejected word should be a usable topic, add it manually to `topics.json`.

Its ordering is intentionally not alphabetical: new rejected words appear first, so newly rejected vocabulary can be reviewed without scanning the complete historical list again.

### Review flow

```text
                    Linguistic analysis
                           |
                +----------+----------+
                |                     |
             accepted              rejected
                |                     |
                v                     v
     topic_candidates.txt     rejected_words.txt
                |                     |
        unwanted candidate         wanted topic
                |                     |
                v                     v
         blacklist.txt           topics.json
```

`topic_candidates.txt` helps correct false positives, while `rejected_words.txt` helps correct false negatives. `blacklist.txt` and `topics.json` persist the resulting topic decisions.

### Initial review

If `blacklist.txt` does not exist, Chronify deliberately starts conservatively:

1. Chronify detects the current topic candidates.
2. It generates `topic_candidates.txt`.
3. It initializes `blacklist.txt` with all detected candidates.
4. No automatically discovered topics are usable yet.
5. Review `blacklist.txt`.
6. Delete every line representing a topic you want Chronify to keep.
7. Run Chronify again.
8. Released candidates can then flow into `topics.json` and appear in the timeline.

An existing but empty `blacklist.txt` means initialization is already complete: nothing is excluded, and all otherwise valid candidates may become topics.

### Later reviews

Already reviewed candidates do not need to be reviewed again. Later review effort is limited to newly encountered candidates. Running Chronify regularly keeps that workload smaller because fewer new emails accumulate between runs.

## Analysis cache

`data/analysis_cache.json` contains generated linguistic-analysis results, allowing unchanged sources to skip repeated Stanza processing. It normally requires no user editing. Deleting it is safe and forces a fresh linguistic analysis on the next run.

## File roles

- User-maintained: `data/blacklist.txt`, `data/topics.json`
- Generated review files: `data/topic_candidates.txt`, `data/rejected_words.txt`
- Generated internal data: `data/analysis_cache.json`
- Generated outputs: `00_Timeline/chronify_timeline.csv`, `00_Timeline/chronify_pdf_attachments.csv`
