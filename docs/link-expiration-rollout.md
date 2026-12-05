# Link expiration: assumptions and rollout gates

## A3 — Server clock and expiration boundary

Use the server's UTC wall clock, not a client clock or a cached timestamp. Sample it once at creation validation and once per otherwise-accessible read when evaluating expiration. Compare instants without rounding the server clock to the input's precision. Creation accepts an optional, non-null RFC 3339 string with seconds, `Z` or a numeric UTC offset, and at most three fractional-second digits. Reject invalid values and instants at or before validation time with the existing HTTP 400 validation response and no insert. Omission stores `NULL`; existing rows also have `NULL` and never expire.

Redirects and details use the same predicate: `expires_at != null` and `now >= expires_at`. Check the before, equal, and after cases with a controlled clock. Before enabling writes, verify clock synchronization and skew monitoring across serving instances. Treat unhealthy clock synchronization as a rollout blocker; do not add a grace interval that changes the expiration boundary.

## A4 — Access checks precede expiration

For `GET /{code}` and `GET /api/v1/links/{code}`, preserve the existing lookup, access checks, and failure responses. Evaluate expiration only after the request would otherwise be allowed to read the link. Unknown or inaccessible codes must not reveal expiration or gain a different response because of it.

For an otherwise-accessible expired link, `GET /{code}` returns HTTP 410 Gone with no `Location` header. Expiration alone does not change the details response status. Every successful details response includes `expires_at` as a UTC timestamp ending in `Z` or `null`, and `expired` as a boolean computed for that request (`false` for `null`).

## A7 — Cache policy

Send `Cache-Control: no-store` on successful redirects for expiring links; retain the existing redirect status and `Location` before expiration. Preserve existing redirect and cache behavior for non-expiring links. Use `no-store` on expiration-generated 410 responses and successful details responses for expiring links so caches do not replay an expiration decision. Do not cache a precomputed `expired` value in the application.

Verify the policy through the production proxy and CDN paths, not only at the origin: an expiring link must reach an expiration-aware handler on each read. Confirm that edge rules honor `no-store` and do not serve stale redirects or details. Bypass or purge affected cached responses before write enablement if they can mask the new behavior or omit the required details fields. A new header does not invalidate a response already cached.

## Migration-first rollout

1. **Keep expiring writes disabled.** Apply the additive migration for a nullable `expires_at` timestamp before deploying code that reads or writes it. Verify that existing rows remain `NULL`, legacy code works against the migrated schema, and the column is available on every database used by creation, redirects, or details, including read replicas.
2. **Deploy expiration-aware readers everywhere.** While expiring writes remain disabled on every creation instance, deploy redirect and details code. Verify that every instance eligible to serve either route enforces the expiration rules, including canaries, fallback pools, and failover targets. Drain legacy instances and remove them from traffic eligibility. Readiness must verify the expiration-aware release and schema compatibility; a healthy `/healthz` response alone is not evidence of either.
3. **Verify before enabling writes.** On an isolated test path using the deployed release and equivalent cache rules, verify the boundary behavior for both routes: a normal redirect with `no-store` before expiry, 410 without `Location` at and after expiry, and successful details with the correct UTC timestamp and boolean throughout. Verify unchanged behavior for unknown and inaccessible codes and non-expiring links. Record migration, fleet, clock, and cache verification in the release checklist. If any redirect or details instance is unverified, do not enable writes.
4. **Enable expiring writes only after the gate passes.** Verify creation rejects invalid or non-future timestamps without inserting rows, normalizes a valid offset timestamp in details, and still accepts omission. Keep the reader gate in force for scaling, failover, and subsequent deployments.

## T16 — Staging verification and write-enable gate

Run this check against the release candidate through the normal staging proxy and CDN, with production-equivalent cache keys, TTL overrides, and stale-serving rules for both read routes. Keep expiring writes disabled on every creation instance. Use an isolated, otherwise-accessible staging fixture seeded with a known `expires_at` through the test fixture setup, not through the disabled creation input. Use a dedicated code and a harmless redirect destination.

### Verify the edge does not replay expiration decisions

1. Use the same URL and request headers for repeated requests to each route, preserving any authentication needed for access. Do not follow redirects, add cache-busting query parameters, or send request headers that force cache revalidation. Warm the normal edge path by making repeated requests before expiry, then continue through and after expiry without purging between samples.
2. Before expiry, `GET /{code}` must return its normal redirect status and `Location` with `Cache-Control: no-store`. At and after expiry it must return 410 with `Cache-Control: no-store` and no `Location`, including on repeated reads. `GET /api/v1/links/{code}` must retain its normal success status and return `Cache-Control: no-store`, the same UTC `expires_at` ending in `Z`, and `expired: false` before expiry and `expired: true` at and after it. Use an isolated, controlled server clock for exact-equality verification; a timed edge request that merely crosses the deadline is not proof of equality. Also run the repeated edge requests across a real deadline with synchronized clocks.
3. Correlate every measured request with proxy/CDN cache telemetry and a fresh expiration-aware handler invocation in origin logs or traces. A `no-store` header alone is not a pass. A cache hit, stale response, or missing evidence that a request reached the handler blocks enablement. Exercise each distinct cache policy serving these routes. If a pre-existing cached response can mask the new behavior, purge it or change the applicable edge rule before enablement, then rerun through the normal edge path.
4. Compare with the existing behavior for unknown and inaccessible codes and for non-expiring links. Non-expiring redirects must retain their existing status, `Location`, and cache policy; their successful details must include `expires_at: null` and `expired: false`.

### Verify the creation gate fails closed

1. Inventory every instance eligible to serve redirects or details, including canaries, fallback pools, and failover targets. Map both routes to their eligible instances and record release identity, schema readiness, clock health, and per-instance evidence that expiration is enforced. A successful request through the load balancer or a healthy `/healthz` does not cover the fleet.
2. In staging, attempt the normal enablement procedure with one otherwise-eligible redirect or details instance unverified. Exercise each route's coverage check independently; simulate missing evidence rather than exposing a legacy reader to normal traffic. Enablement must be blocked in each case. Verify on every creation instance that `POST /api/v1/links` with an otherwise valid payload and a valid future `expires_at` does not create a row while the gate is closed. A request omitting `expires_at` must still succeed and store `NULL`.
3. Enable staging writes only after all reader, schema, clock, and cache checks pass. Verify that creation accepts a valid future timestamp with a numeric offset and that details returns its UTC equivalent with `expired: false`. Verify that invalid, past, and exactly-at-validation-time values return the existing HTTP 400 validation response with no insert; use a controlled server clock for the equality case. Confirm omission still works.

Record the release and edge configuration revisions, fleet inventory, clock and schema checks, UTC test times, response status and relevant headers and fields, correlated request IDs, and gate test results in the release checklist. Treat missing evidence as a failed gate. A staging pass does not authorize production writes until production's reader fleet and edge checks also pass.

## Rollback

Disable expiring writes first to stop new commitments. This does not change stored deadlines: keep the migration and expiration-aware redirect and details handlers active for all existing expiring links, including links already past their deadline. Roll back only to a version that honors those deadlines. If no compatible reader is available, take the affected routes out of service rather than route traffic to a legacy handler that can ignore expiration. Do not clear deadlines or drop the column as an emergency rollback.
