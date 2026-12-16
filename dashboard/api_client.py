"""Synchronous HTTP client used by the Streamlit dashboard to talk exclusively to FastAPI."""

from typing import Any

import httpx


class ApiClientError(Exception):
    """Raised when the PulseWatch FastAPI backend returns an error or is unreachable."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class PulseWatchClient:
    """REST client for PulseWatch `/api/v1` endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        timeout_seconds: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._client = client

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        authenticated: bool = False,
    ) -> Any:
        url = f"{self._base_url}{path}"
        headers: dict[str, str] = {}
        if authenticated and self._api_key:
            headers["X-API-Key"] = self._api_key

        try:
            if self._client is not None:
                response = self._client.request(
                    method, url, params=params, json=json_body, headers=headers
                )
            else:
                with httpx.Client(timeout=self._timeout) as owned:
                    response = owned.request(
                        method, url, params=params, json=json_body, headers=headers
                    )
        except httpx.RequestError as exc:
            raise ApiClientError(f"Failed to connect to API at {url}: {exc}") from exc

        if response.status_code >= 400:
            detail = response.text
            try:
                err = response.json().get("error")
                if isinstance(err, dict) and "message" in err:
                    detail = str(err["message"])
            except Exception:
                pass
            raise ApiClientError(detail, status_code=response.status_code)

        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    # Summary & Health
    def get_summary(self) -> dict[str, Any]:
        return dict(self._request("GET", "/api/v1/summary"))

    # Targets
    def list_targets(
        self, *, limit: int = 200, offset: int = 0, enabled: bool | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if enabled is not None:
            params["enabled"] = enabled
        return dict(self._request("GET", "/api/v1/targets", params=params))

    def create_target(self, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(self._request("POST", "/api/v1/targets", json_body=payload, authenticated=True))

    def update_target(self, target_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(
            self._request(
                "PATCH", f"/api/v1/targets/{target_id}", json_body=payload, authenticated=True
            )
        )

    def delete_target(self, target_id: int) -> None:
        self._request("DELETE", f"/api/v1/targets/{target_id}", authenticated=True)

    def pause_target(self, target_id: int) -> dict[str, Any]:
        return dict(self._request("POST", f"/api/v1/targets/{target_id}/pause", authenticated=True))

    def resume_target(self, target_id: int) -> dict[str, Any]:
        return dict(
            self._request("POST", f"/api/v1/targets/{target_id}/resume", authenticated=True)
        )

    # Results & Metrics
    def get_target_results(
        self, target_id: int, *, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]:
        return dict(
            self._request(
                "GET",
                f"/api/v1/targets/{target_id}/results",
                params={"limit": limit, "offset": offset},
            )
        )

    def get_target_metrics(self, target_id: int, *, window: str = "24h") -> dict[str, Any]:
        return dict(
            self._request(
                "GET",
                f"/api/v1/targets/{target_id}/metrics",
                params={"window": window},
            )
        )

    # Incidents
    def list_incidents(
        self,
        *,
        status: str | None = None,
        target_id: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        if target_id is not None:
            params["target_id"] = target_id
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        return dict(self._request("GET", "/api/v1/incidents", params=params))

    # Alerts
    def list_alert_channels(self, *, limit: int = 100) -> dict[str, Any]:
        return dict(self._request("GET", "/api/v1/alerts/channels", params={"limit": limit}))

    def create_alert_channel(self, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(
            self._request("POST", "/api/v1/alerts/channels", json_body=payload, authenticated=True)
        )

    def update_alert_channel(self, channel_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(
            self._request(
                "PATCH",
                f"/api/v1/alerts/channels/{channel_id}",
                json_body=payload,
                authenticated=True,
            )
        )

    def delete_alert_channel(self, channel_id: int) -> None:
        self._request("DELETE", f"/api/v1/alerts/channels/{channel_id}", authenticated=True)

    def send_test_alert(self, channel_id: int) -> dict[str, Any]:
        return dict(
            self._request("POST", f"/api/v1/alerts/channels/{channel_id}/test", authenticated=True)
        )

    def list_alert_events(self, *, limit: int = 100) -> dict[str, Any]:
        return dict(self._request("GET", "/api/v1/alerts/events", params={"limit": limit}))
