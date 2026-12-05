from datetime import datetime, timedelta, timezone


def test_expiring_link_reads_at_expiration_boundary(client, clock):
    target_url = "https://example.com/expiration-boundary"
    expires_at = datetime(2035, 1, 1, 12, 0, tzinfo=timezone.utc)
    expires_at_wire = "2035-01-01T12:00:00Z"
    tick = timedelta(milliseconds=1)
    clock.set(expires_at - timedelta(minutes=1))

    control = client.post("/api/v1/links", json={"url": target_url})
    assert control.is_success, control.text
    control_code = control.json()["code"]
    original = client.get(f"/{control_code}", follow_redirects=False)
    assert original.status_code in (301, 302, 303, 307, 308)
    assert original.headers["location"] == target_url

    created = client.post(
        "/api/v1/links", json={"url": target_url, "expires_at": expires_at_wire}
    )
    assert created.is_success, created.text
    code = created.json()["code"]
    details_path = f"/api/v1/links/{code}"

    def successful_clicks():
        response = client.get(f"{details_path}/stats")
        assert response.status_code == 200, response.text
        return response.json()["total_clicks"]

    initial_clicks = successful_clicks()
    for read_time, expected_expired in (
        (expires_at - tick, False),
        (expires_at, True),
        (expires_at + tick, True),
    ):
        clock.set(read_time)

        redirect = client.get(f"/{code}", follow_redirects=False)
        if expected_expired:
            assert redirect.status_code == 410, read_time
            assert "location" not in redirect.headers, read_time
        else:
            assert redirect.status_code == original.status_code
            assert redirect.headers["location"] == original.headers["location"]
            assert redirect.headers["cache-control"] == "no-store"

        details = client.get(details_path)
        assert details.status_code == 200, details.text
        body = details.json()
        assert body["expired"] is expected_expired, read_time
        returned_expiry = body["expires_at"]
        assert returned_expiry.endswith("Z"), read_time
        assert datetime.fromisoformat(returned_expiry[:-1] + "+00:00") == expires_at
        assert successful_clicks() == initial_clicks + 1, read_time
