# Changelog

## unreleased - List shortened links
- Add GET /api/v1/links. Apply the service's authentication and link visibility rules before sorting or paginating. If no list visibility rule exists, require authentication and return only links owned by the caller. If ownership cannot be established, deny listing rather than returning an unscoped collection.
- Accept optional limit and offset query parameters. Limit defaults to 20 and must be between 1 and 100 inclusive. Offset defaults to 0 and must be between 0 and 2147483647 inclusive. Each supplied parameter must occur exactly once and contain only ASCII decimal digits after URL decoding; leading zeros are allowed. Return HTTP 400 using the service's standard error format if either value is empty, repeated, malformed, or out of range. Validate values without integer overflow.
- Sort visible links by stored creation time descending, breaking ties by unique link code ascending using case-sensitive ordinal comparison. Skip offset records, then return at most limit records.
- Return HTTP 200 with application/json and an items array. Each item contains code, targetUrl, and createdAt as strings. Return the stored target URL unchanged and serialize createdAt as an RFC 3339 UTC timestamp. Return an empty items array when no visible records remain at the requested offset.
- Update the OpenAPI specification to document the route, applicable security requirements, query parameters and their defaults and bounds, ordering, response schema, and HTTP 400 and applicable authentication or authorization errors.
- Add unit tests for pagination validation and item serialization, and integration tests for the HTTP endpoint using persisted fixtures, including visibility, ordering, pagination, empty results, and invalid input.

## 1.2.0 - Safer and faster short links
- Reject unsafe target URLs (SSRF / phishing patterns) with 400 unsafe_url
- Per-client token-bucket rate limiting on POST /api/v1/links (429 + Retry-After)

## 1.1.0 - Link expiry + alias conflict fix
- Added optional link expiry (ttl_seconds, expires_at, HTTP 410)
- Fixed: duplicate custom alias returned 500, now 409 alias_conflict
- Refactor: repository raises DuplicateCodeError instead of leaking sqlite3.IntegrityError
- Schema migration 2 (additive column links.expires_at)

## 1.0.0 - URL shortener service v1
- Initial service: create/get/delete links, redirect, analytics, health
- OpenAPI 3 contract, unit + integration tests

