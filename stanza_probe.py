import stanza


nlp = stanza.Pipeline(
    "de",
    processors="tokenize,pos,lemma",
    download_method=None,
    use_gpu=False,
    verbose=False
)


texts = [
    # Bank: bench vs financial institution
    "Die Bank im Park ist neu.",
    "Die Bänke im Park sind neu.",
    "Die Bank hat den Kredit genehmigt.",
    "Die Banken haben den Kredit genehmigt.",

    # Band: book volume vs ribbon/strip
    "Der Band steht im Regal.",
    "Die Bände stehen im Regal.",
    "Das Band ist gerissen.",
    "Die Bänder sind gerissen.",

    # Gehalt: salary vs content/concentration
    "Das Gehalt wurde überwiesen.",
    "Die Gehälter wurden überwiesen.",
    "Der Gehalt des Stoffes wurde gemessen.",
    "Die Gehalte der Stoffe wurden gemessen.",

    # Schild: sign vs shield
    "Das Schild steht an der Straße.",
    "Die Schilder stehen an der Straße.",
    "Der Schild schützte den Kämpfer.",
    "Die Schilde schützten die Kämpfer.",

    # Strauß: bouquet vs ostrich
    "Der Strauß steht in der Vase.",
    "Die Sträuße stehen in der Vase.",
    "Der Strauß läuft über die Ebene.",
    "Die Strauße laufen über die Ebene.",

    # Ton: sound vs clay
    "Der Ton klingt sehr hoch.",
    "Die Töne klingen sehr hoch.",
    "Der Ton wird verarbeitet.",
    "Die Tone werden verarbeitet.",
]


for text in texts:
    print()
    print(text)

    doc = nlp(text)

    for sentence in doc.sentences:
        for word in sentence.words:
            print(
                f"  {word.text:25}"
                f" lemma={str(word.lemma):25}"
                f" upos={str(word.upos):8}"
                f" xpos={str(word.xpos):12}"
                f" feats={word.feats}"
            )
