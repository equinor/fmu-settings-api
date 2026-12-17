"""Interface for querying SMDA through Sumo's API."""

from collections.abc import Sequence
from typing import Any, Final
from uuid import UUID

import httpx2

from fmu_settings_api.config import HttpHeader


class SmdaRoutes:
    """Contains the Sumo routes used for querying SMDA."""

    HEALTH: Final[str] = "smda/health"
    FIELDS: Final[str] = "smda/fields"
    COUNTRIES: Final[str] = "smda/countries"
    DISCOVERIES: Final[str] = "smda/discoveries"
    STRAT_COLUMN_AREAS: Final[str] = "smda/strat-column-areas"
    STRAT_UNITS: Final[str] = "smda/strat-units"
    COORDINATE_SYSTEMS: Final[str] = "smda/crs"
    SURFACES: Final[str] = "smda/strat-surface-names"
    WELL_HEADERS: Final[str] = "smda/wellheader-insight-headers"


# Sumo queries SMDA one request at a time, so a response can take a while when
# several requests are made at once.
REQUEST_TIMEOUT_SECONDS: Final[float] = 60.0


class SmdaAPI:
    """Class for querying SMDA through Sumo's API.

    Sumo queries SMDA on behalf of the user, so neither an SMDA access token nor an
    SMDA subscription key is needed.
    """

    def __init__(self, base_url: str, access_token: str):
        """Sumo's base URL and a Sumo access token are required."""
        self._base_url = base_url.rstrip("/")
        self._access_token = access_token
        self._headers = {
            HttpHeader.AUTHORIZATION_KEY: f"Bearer {self._access_token}",
        }

    async def get(
        self, route: str, params: dict[str, Any] | None = None
    ) -> httpx2.Response:
        """Makes a GET request to one of Sumo's SMDA routes.

        Returns:
            The httpx2 response on success

        Raises:
            httpx2.HTTPError if not 200
        """
        url = f"{self._base_url}/{route}"
        async with httpx2.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            res = await client.get(url, headers=self._headers, params=params)
        res.raise_for_status()
        return res

    async def _search(
        self,
        route: str,
        filters: dict[str, Any],
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Searches SMDA, returning the columns of every matching item."""
        select = "identifier,uuid" if columns is None else ",".join(columns)
        res = await self.get(route, params={"$select": select, **filters})
        results: list[dict[str, Any]] = res.json()
        return results

    async def health(self) -> bool:
        """Checks if SMDA can be queried through Sumo."""
        res = await self.get(SmdaRoutes.HEALTH)
        return res.status_code == httpx2.codes.OK

    async def field(
        self,
        field_identifiers: Sequence[str] | None = None,
        field_uuid: UUID | None = None,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Searches for a field identifier in SMDA."""
        filters: dict[str, Any] = {}

        if field_identifiers:
            filters["identifier"] = list(field_identifiers)
        if field_uuid is not None:
            filters["uuid"] = str(field_uuid)

        return await self._search(SmdaRoutes.FIELDS, filters, columns)

    async def country(self, country_identifiers: Sequence[str]) -> list[dict[str, Any]]:
        """Searches for a country identifier in SMDA."""
        res = await self.get(SmdaRoutes.COUNTRIES)
        countries: list[dict[str, Any]] = res.json()
        return [
            country
            for country in countries
            if country["identifier"] in country_identifiers
        ]

    async def discovery(
        self, field_identifiers: Sequence[str], columns: Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """Searches for discoveries related to a field identifier."""
        return await self._search(
            SmdaRoutes.DISCOVERIES,
            {"field_identifier": list(field_identifiers)},
            columns,
        )

    async def well_headers(
        self,
        field_identifiers: Sequence[str] | None = None,
        columns: Sequence[str] | None = None,
        field_uuid: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Searches for well headers related to a field."""
        filters: dict[str, Any] = {}

        if field_identifiers:
            filters["field_identifier"] = list(field_identifiers)
        if field_uuid is not None:
            filters["field_uuid"] = str(field_uuid)

        return await self._search(SmdaRoutes.WELL_HEADERS, filters, columns)

    async def strat_column_areas(
        self, field_identifiers: Sequence[str], columns: Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """Searches for the stratigraphic column related to a field identifier."""
        return await self._search(
            SmdaRoutes.STRAT_COLUMN_AREAS,
            {
                "strat_area_identifier": list(field_identifiers),
                "strat_column_status": "official",
            },
            columns,
        )

    async def strat_units(
        self,
        strat_column_identifier: str,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Searches for the stratigraphic units related to a stratigraphic column."""
        return await self._search(
            SmdaRoutes.STRAT_UNITS,
            {
                "strat_column_identifier": strat_column_identifier,
                "$sort": "strat_unit_level,top_age",
            },
            columns,
        )

    async def coordinate_system(
        self,
        crs_identifier: Sequence[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Searches for coordinate systems in SMDA."""
        filters: dict[str, Any] = {}
        if crs_identifier:
            filters["identifier"] = list(crs_identifier)

        return await self._search(SmdaRoutes.COORDINATE_SYSTEMS, filters, columns)

    async def surface(
        self,
        identifier: str,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Searches for the surface related data using strat surface name identifier."""
        return await self._search(
            SmdaRoutes.SURFACES, {"identifier": identifier}, columns
        )
