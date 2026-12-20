# Scholarly sources (papers, reviews, abstracts)

Use when claims rest on scientific literature (neuroscience, medicine,
psychology, ML). Publisher pages are often paywalled, behind cookie walls, or
extract as navigation chrome, and PubMed HTML pages extract as menus. Neither
gives text you can quote from.

## Recipe: PubMed E-utilities for clean abstracts

1. **Resolve each paper to a PMID by search, never from memory.**
   ```bash
   curl -s 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmode=json&retmax=3&term=<urlencoded>'
   # term example: Gerstner W[au] AND eligibility traces[ti]
   ```
   Use `retmax` ≥ 2 and choose by title in step 4. The first hit is often a
   newer paper by a co-author, not the one you meant. Query with author plus
   a few title keywords (`Fazio LK[au] AND illusory truth[ti]`); a quoted
   full-title phrase often returns nothing. Some classic papers, especially
   older psychology, are not indexed at all. Cite an indexed review that
   states the same finding instead of a paper you could not read.
2. **Fetch every abstract in one batch as XML:**
   ```bash
   curl -s 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=<pmid1>,<pmid2>&rettype=abstract&retmode=xml' -o pubmed.xml
   ```
   Without an API key, E-utilities allows about 3 requests per second. A burst
   of esearch calls followed straight away by efetch can return a non-XML error
   body, and the parser then fails at line 1. Check that the file starts with
   `<?xml`, then sleep about 1 s and retry once.
3. **Parse with `xml.etree.ElementTree`:** `.//PubmedArticle` →
   `.//PMID`, `.//ArticleTitle`, `.//Author/LastName`,
   `.//JournalIssue/PubDate/Year`, `.//Journal/ISOAbbreviation`, and the joined
   `.//Abstract/AbstractText`. Write each one to `pm_<pmid>.txt` (title, then
   abstract).
4. **Check that the fetched title matches the paper you meant before you
   register it.** A PMID guessed from memory often resolves to an unrelated
   article, and the verbatim-quote check still passes against that wrong
   abstract.
5. **Register and attach evidence:**
   ```bash
   python "$S" --ledger L add https://pubmed.ncbi.nlm.nih.gov/<pmid>/ --title "Author Year, Title (Journal)"
   python "$S" --ledger L quote <n> --text "<sentence copied from the abstract>" --from pm_<pmid>.txt
   ```
   Put author, year and journal in `--title` so the rendered list reads as a
   reference list. Build the author string from the fetched
   `.//Author/LastName` list, not from memory: one or two names in full, three
   or more as "First et al.". A remembered pairing like "Anderson & Schooler"
   is wrong when the record lists five authors.

Use `web_search` only to *discover* candidate papers. Cite the PubMed record,
whose abstract you actually read, rather than a search snippet. For arXiv-only
work use the `arxiv` skill.

## Writing rules for literature-backed design docs

- **Cite the background, not the design.** In a design document, cite the
  sentences that state what a paper found. The design rules you derive from it
  are your own work and carry no citation. A coverage figure of 5–10 % is
  normal for such documents, so skip `--min-coverage` and gate with
  `verify --evidence`.
- **Separate finding from analogy.** Write the paper's finding in its own
  sentence with its id, then the engineering analogy in the next sentence.
  Label brain-inspired mechanisms as analogies, never as simulations.
- **Claim only what the abstract supports.** When the claim needs the full
  text (a specific figure or condition) and the full text is unavailable,
  narrow the claim to what the abstract says.
- **Research the downsides as well as the upsides.** When a design borrows from
  a natural system (brain, evolution, markets), also search the literature on
  how that system fails, such as biases, disorders and error taxonomies, and
  cite both. A design grounded only in success papers inherits failure modes
  nobody looked up.
- **Keep one ledger across plan versions.** When a design doc is revised into
  a new version, keep using the same `--ledger` and append new sources, so
  existing `[n]` ids stay valid. Then re-run
  `render --style evidence --replace-in` and `verify --evidence --strict`.
