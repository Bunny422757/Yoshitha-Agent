# Knowledge data governance

## Evidence ownership

Use public authorized website material, company-approved documents and labeled synthetic test fixtures. Keep confidential attachments and customer personal information out of the knowledge store. A per-organization administrator controls source access and review. Track original publisher, URL or filename, retrieval time, document version and original value. Inspect conflicts with the business owner. Published marketing claims or old brochures remain descriptive source material until independently verified for the current use.

| Information | Required evidence |
| --- | --- |
| Company, general enquiry, amenities, location and landmarks | Approved, indexed document version and active source |
| Price, availability, dimensions, payment, offers, statuses, appointment availability and approval facts | Exact value in an approved project document, independent fact approval and a currently active validity window |
| Legal title, returns and investment guarantees | Refer to the business team |

Record the reason for approvals, source changes, edits and archiving. Disable a source or archive evidence promptly when an approved claim changes. A new approved version archives the prior approved version. Time-bound records expire at their exclusive end timestamp. Conflicting current facts cause abstention even when individual records are approved.

## Handling and isolation

- Authentication is required for knowledge API access. Administration, approval, source inventories and preview require the admin role. Voice operators receive approved evidence only.
- Mutating requests require a configured browser Origin. Runtime database roles have no bypass privileges. Each tenant table uses forced RLS with a transaction-local organization. Composite foreign keys reject cross-tenant source and project references.
- The official crawler accepts HTTPS on the canonical host. It checks robots rules before navigation, pins a public DNS result for each fetch, validates the original TLS hostname, and checks redirects before any follow-up request. Requests are paced and bounded. Public model downloads use pinned artifacts and digest verification.
- Uploads are file-size limited. Office ZIP/XML checks reject unsafe paths, oversized archives, macros and external entities. Spreadsheet formulas are skipped. PDFs are parsed as data in a time-limited subprocess. Linux adds CPU and address-space limits. Windows uses the file and wall-clock limits.
- Extracted text is untrusted. The parser drops recognized instruction patterns and renders text without HTML. Retrieval does not delegate publication decisions to a language model. The API returns generic errors and audit rows keep evidence IDs, outcomes and latency without raw queries.
- Original document bytes and microphone audio are not retained by Phase 3. Retention rules for extracted text, database backups and audit records remain workspace policy decisions. Deleted document text stays out of new backups after deletion, subject to the backup system's retention rules.
- Local retrieval uses no paid provider. Customer speech remains in the existing mock Voice Playground configuration. Public crawling and manual download of model files are explicit, independent operations.
