from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import aiohttp

from client import Airport, BaseClient, ClientError, FareStats, Flight


class AirbalticClient(BaseClient):
    api_url = 'https://www.airbaltic.com/api/fsf'

    async def _refresh_token(self):
        """AirBaltic's fsf endpoint needs no auth, so there is nothing to refresh."""
        self._token = ''

    async def _request(self, path: str, params: dict[str, Any]) -> Any:
        async with aiohttp.ClientSession() as session:
            async with session.get(f'{self.api_url}/{path}', params=params) as response:
                if response.status != 200:
                    raise ClientError(f'{response.status}: {await response.text()}')
                return await response.json()

    async def airport_by_code(self) -> dict[str, Airport]:
        """No airports endpoint is known for AirBaltic, so airports are built lazily from the codes
        we're asked about. Replace with a real lookup if you find one."""
        return self._airports_by_code or {}

    def _get_airport(self, code: str) -> Airport:
        if self._airports_by_code is None:
            self._airports_by_code = {}
        if code not in self._airports_by_code:
            self._airports_by_code[code] = Airport(code=code, name=code, country='')
        return self._airports_by_code[code]

    async def _get_one_way(
        self,
        *,
        origin: str,
        destin: str,
        center: date,
        before: int,
        after: int,
        currency: str,
        from_airport: Airport,
        to_airport: Airport,
    ) -> list[Flight]:
        data = await self._request(
            'outbound',
            {'flightMode': 'oneway', 'origin': origin, 'destin': destin},
        )

        start = center - timedelta(days=before)
        end = center + timedelta(days=after)

        flights: list[Flight] = []
        for item in self._extract_days(data):
            raw_date = item.get('date') or item.get('departureDate')
            raw_price = item.get('price') or item.get('amount')
            if not raw_date or raw_price in (None, '', 0):
                continue

            travel_date = datetime.fromisoformat(str(raw_date)[:10]).date()
            if not start <= travel_date <= end:
                continue

            flights.append(
                Flight(
                    from_airport=from_airport,
                    to_airport=to_airport,
                    travel_date=travel_date,
                    currency=item.get('currency') or currency,
                    price=Decimal(str(raw_price)),
                    airline='airbaltic',
                )
            )
        return flights

    @staticmethod
    def _extract_days(data: Any) -> list[dict]:
        """Normalize the response into a list of {date, price, ...} dicts.
        Adjust this to the real response shape."""
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ('flights', 'days', 'outbound', 'data', 'result'):
                if isinstance(data.get(key), list):
                    return data[key]
        return []

    async def get_flights(
        self,
        *,
        dep: str,
        arr: str,
        dep_date: str,
        arr_date: str,
        currency: str,
        before: int = 10,
        after: int = 10,
        passengers: int = 1,
    ) -> tuple[list[Flight], list[Flight]]:
        """currency and passengers are not supported by the AirBaltic endpoint (prices are per
        passenger); the before/after window is applied client-side. Kept for BaseClient compatibility."""
        dep_airport = self._get_airport(dep)
        arr_airport = self._get_airport(arr)

        outbound = await self._get_one_way(
            origin=dep,
            destin=arr,
            center=date.fromisoformat(dep_date),
            before=before,
            after=after,
            currency=currency,
            from_airport=dep_airport,
            to_airport=arr_airport,
        )
        inbound = await self._get_one_way(
            origin=arr,
            destin=dep,
            center=date.fromisoformat(arr_date),
            before=before,
            after=after,
            currency=currency,
            from_airport=arr_airport,
            to_airport=dep_airport,
        )
        return outbound, inbound

    async def get_fare_stats(self, *, dep: str, travel_date: str, currency: str) -> FareStats:
        raise ClientError('AirBaltic fare stats are not supported')