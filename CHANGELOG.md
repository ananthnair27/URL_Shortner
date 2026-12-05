# Changelog

## unreleased - Optional link expiration
- Add an optional expires_at field to the existing link creation request. When present, it must be a valid timestamp in the supported ISO 8601 format and represent an instant strictly later than the server's current time at validation. Return HTTP 400 using the existing validation error format and do not create a link if the value is invalid, equal to the current time, or in the past.
- Persist expires_at as a nullable timestamp. Store null when the field is omitted and treat existing links as having no expiration.
- For an otherwise accessible link on the redirect endpoint, return HTTP 410 Gone without a Location header when expires_at is non-null and the server time is greater than or equal to it. Otherwise, preserve existing redirect behavior. Send Cache-Control: no-store on successful redirects for links with an expiration so cached redirects cannot bypass the expiration check.
- Include expires_at and expired in every successful response from GET /api/v1/links/{code}. Return expires_at as a UTC timestamp string or null and expired as a boolean. Compute expired at request time using the same rule as the redirect endpoint. Expiration alone does not change the metadata response status.
- Update the OpenAPI specification to document the optional creation field, supported timestamp format, HTTP 400 validation behavior, HTTP 410 redirect behavior, and the required nullable expires_at and required boolean expired fields in successful link details responses.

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

