# Knowledge Base

The workspace administrator manages website and uploaded sources, reviews extracted text, and publishes evidence. Voice operators can use the approved knowledge in Voice Playground. The Retrieval Playground exposes administrator-only draft previews and ranking diagnostics.

## Review and publish

1. Open **Knowledge Base → Website sources → Preview website scan** to inspect the public source inventory. **Import website drafts** writes newly discovered versions and indexes their text. Repeating an import with unchanged text reuses the existing version.
2. For documents, upload a PDF, DOCX, TXT, CSV or XLSX up to 8 MiB. The parser stores extracted text, file identity, time, processing status and source metadata. Uploads with identical bytes in the same workspace reuse their document. An updated file with the same filename creates a new version.
3. Open a document and inspect the text, source, versions and review history. Correct mistakes using **Correct extracted content**, which creates a draft version. Include Markdown headings such as `# Location` or `# Amenities` to preserve section intent.
4. Submit a ready document for review, then approve or reject it. Approval activates the reviewed version and archives the previous approved version from the same source. Disable a source to remove its evidence from customer retrieval immediately. Use **Re-index document** after installing a local model or changing the index model.
5. Under **Projects**, cite an approved source, set canonical spelling, location, category and aliases in relevant scripts, then save. Review the approved source linkage again after replacing its evidence version.
6. Under **Verified facts**, select the project and an approved source linked to it. Enter the fact as it appears in that document and set its validity window. Submit and approve the fact independently. Overlapping approved values that disagree cause abstention. A new value uses a new fact record, with the old one archived when appropriate.
7. Use **Retrieval Playground** to check the answer, project, cited evidence, lexical and semantic scores, and elapsed time. Select administrator preview to inspect drafts. Use a follow-up query to reuse the previous project. For voice, start a mock session and enter a simulated question exactly as written.

Deletion removes the stored document text, extracted metadata and chunks, archives related facts, and keeps an audit tombstone. Document bodies never render as HTML. A failed parser result displays a reason and stays outside approved retrieval. Image-heavy PDFs are marked **needs OCR**. No local OCR binaries were present in the Windows verification environment. Tesseract with the Telugu, Hindi and English language data remains a candidate for a separate CPU, reading-order and extraction-accuracy check before use.

## Official source inventory

The crawler started at the home page, checked robots rules, followed the official sitemap and navigation links, and discovered individual project pages. HTTP errors and redirects outside the canonical host are recorded. FAQ and brochure PDF discovery is supported when eligible links are present. The observed crawl found no separate FAQ page or downloadable brochure PDF.

| Source | Contents to review |
| --- | --- |
| [Home](https://www.yoshithainfra.in/) | Company entry point and navigation |
| [About](https://www.yoshithainfra.in/about-us.html) | Company description |
| [Ongoing project directory](https://www.yoshithainfra.in/ongoing-projects.html) | Project discovery |
| [Completed project directory](https://www.yoshithainfra.in/completed-projects.html) | Historical project discovery |
| [NRI support](https://www.yoshithainfra.in/nri-support.html) | Published enquiry guidance |
| [Contact](https://www.yoshithainfra.in/contact-us.html) | Public contact details requiring review |
| [Sitemap](https://www.yoshithainfra.in/sitemap.xml) | Public source discovery |

Observed directory labels include **Dharani Enclave, Eminent Emphire, Green Valley, Hillview, Land Mark, Luminous Serenity, Neel Gardens, SSR Green Meadows, Stellar Estate, Supreme Zone, Wox-View, and Woxridge**. A related page titled **Yoshitha’s Woxridge** was also discovered. Directory and page names can differ. Review identity before merging aliases or claiming active inventory.

The project-page inventory includes [Dharani Enclave](https://www.yoshithainfra.in/dharani-enclave.html), [Eminent Emphire](https://www.yoshithainfra.in/eminent-empire.html), [Green Valley](https://www.yoshithainfra.in/green-valley.html), [Hillview](https://www.yoshithainfra.in/hillview.html), [Land Mark](https://www.yoshithainfra.in/nimz-landmark.html), [Luminous Serenity](https://www.yoshithainfra.in/luminous-serenity.html), [Neel Gardens](https://www.yoshithainfra.in/neel-gardens.html), [SSR Green Meadows](https://www.yoshithainfra.in/ssr-green-meadows.html), [Stellar Estate](https://www.yoshithainfra.in/stellar-estate.html), [Supreme Zone](https://www.yoshithainfra.in/supreme-zone.html), [Wox-View](https://www.yoshithainfra.in/wox-view.html), [Woxridge](https://www.yoshithainfra.in/woxridge.html), and [Yoshitha’s Woxridge](https://www.yoshithainfra.in/yoshitha-woxridge.html).

From the backend directory, produce an inventory without writing database records.

```powershell
uv run --no-sync python -m app.knowledge.ingest --output ../.local/yoshitha-source-inventory.json
```

The command creates a new report path. The application intentionally imports website pages as drafts. A source listing or published approval reference supplies no evidence of present availability, price, project status, or legal approval.
