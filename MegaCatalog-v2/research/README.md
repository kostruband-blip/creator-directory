# Research Engine (Stage 4 v1)
- Isolated Python module (stdlib only, budget $0, no Next.js HTTP calls, no automatic network or DNS requests).
- Scoped to ai_service; strict input, date, ID, hostname, port, and URL canonicalization rules.
- Hostname policy: IPv4 and IPv6 literals are validated via ipaddress; malformed IPv4-like hostnames (e.g. 999.999.999.999) and numeric TLDs are rejected; explicit empty ports (https://vendor.org) are rejected; trailing dots on DNS hostnames (vendor.org.) are explicitly rejected.
- IDN limitation: uses Python built-in idna codec (IDNA2003 / RFC 3490), NOT full IDNA2008 / UTS #46.
- Query parameters are sorted stably by parameter name while preserving original value order for repeated keys (?sort=price&sort=date).
- Unresolved metadata conflicts on identical canonical URL are recorded in sourceConflicts and block adapter export.
- export_store_bundle(dossier) validates schemaVersion, publishable === False, required fields, unique Source/Evidence/Claim IDs, Evidence -> Source and Claim -> Evidence references, and status === pending.
- write_dossier policy: last successful atomic replace (unique O_CREAT|O_EXCL temp file + fsync + os.replace with cleanup on error).
