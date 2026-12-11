import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from curl_cffi.requests import AsyncSession

from client import Airport, BaseClient, ClientError, DestinationFare, FareStats, Flight

_CURRENCY_LOCALES: dict[str, tuple[str, str]] = {
    'EUR': ('de/en', 'EUR'),
    'GBP': ('gb/en', 'GBP'),
    'PLN': ('pl/en', 'PLN'),
    'USD': ('us/en', 'USD'),
}


class LotClient(BaseClient):
    api_url = 'https://www.lot.com/api'
    auth_url = 'https://www.lot.com/de/en'

    def __init__(self):
        super().__init__()
        self._cookies: dict[str, str] = {}

    @staticmethod
    def _locale_for_currency(currency: str) -> tuple[str, str]:
        return _CURRENCY_LOCALES.get(currency.upper(), ('de/en', 'EUR'))

    async def _refresh_token(self):
        async with AsyncSession(impersonate='chrome') as session:
            response = await session.get(self.auth_url, timeout=15)
            if response.status_code != 200:
                raise ClientError(f'LOT auth failed: {response.status_code}')
            self._cookies = dict(response.cookies)
            self._token = 'ready'

    async def _request(self, path: str, data: dict | list | None = None, is_retry: bool = False) -> dict[str, Any]:
        await self._get_token()

        async with AsyncSession(impersonate='chrome', cookies=self._cookies) as session:
            response = await session.get(f'{self.api_url}/{path}', timeout=15)
            if response.status_code in (401, 403) and not is_retry:
                self._token = ''
                await self._refresh_token()
                return await self._request(path, data, is_retry=True)

            if response.status_code == 204 or not response.content:
                return {}

            if response.status_code != 200:
                raise ClientError(f'LOT API error {response.status_code}: {response.text[:200]}')

            self._cookies.update(dict(response.cookies))
            return response.json()

    async def _get_price_boxes(self) -> list[dict[str, Any]]:
        data = await self._request('de/en/lowfarecalendarairports.json')
        return data.get('priceBoxes', [])

    async def airport_by_code(self) -> dict[str, Airport]:
        if self._airports_by_code:
            return self._airports_by_code

        result: dict[str, Airport] = {}
        for box in await self._get_price_boxes():
            for iata_key, name_key in (
                ('originAirportIATA', 'originAirportName'),
                ('destinationAirportIATA', 'destinationAirportName'),
            ):
                code = box.get(iata_key, '')
                if code and code not in result:
                    result[code] = Airport(code=code, name=box.get(name_key, '').strip())

        self._airports_by_code = result
        return self._airports_by_code

    def _parse_calendar_flights(
        self,
        data: dict[str, Any],
        from_airport: Airport,
        to_airport: Airport,
        target_date: date,
        before: int,
        after: int,
        currency: str,
    ) -> list[Flight]:
        start_date = target_date - timedelta(days=before)
        end_date = target_date + timedelta(days=after)
        flights: list[Flight] = []

        for month_data in data.get('months', {}).values():
            for date_str, day_info in month_data.get('days', {}).items():
                offer = day_info.get('cheapestOffer') if isinstance(day_info, dict) else None
                if not offer:
                    continue
                travel_date = date.fromisoformat(date_str)
                if start_date <= travel_date <= end_date:
                    flights.append(
                        Flight(
                            from_airport=from_airport,
                            to_airport=to_airport,
                            travel_date=travel_date,
                            currency=currency,
                            price=Decimal(str(offer)),
                            airline='lot',
                        )
                    )

        flights.sort(key=lambda f: f.travel_date)
        return flights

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
        locale, actual_currency = self._locale_for_currency(currency)
        dep_d = date.fromisoformat(dep_date)
        arr_d = date.fromisoformat(arr_date)

        airports, outbound_raw, inbound_raw = await asyncio.gather(
            self.airport_by_code(),
            self._request(f'{locale}/lowFareCalendarPrices.json/{dep}/{arr}/O.json'),
            self._request(f'{locale}/lowFareCalendarPrices.json/{arr}/{dep}/O.json'),
        )

        dep_airport = airports.get(dep, Airport(code=dep))
        arr_airport = airports.get(arr, Airport(code=arr))

        outbound = self._parse_calendar_flights(
            outbound_raw, dep_airport, arr_airport, dep_d, before, after, actual_currency
        )
        inbound = self._parse_calendar_flights(
            inbound_raw, arr_airport, dep_airport, arr_d, before, after, actual_currency
        )

        return outbound, inbound

    async def get_fare_stats(self, *, dep: str, travel_date: str, currency: str) -> FareStats:
        locale, actual_currency = self._locale_for_currency(currency)
        boxes = await self._get_price_boxes()

        destinations = sorted(
            {
                box['destinationAirportIATA']
                for box in boxes
                if box.get('originAirportIATA') == dep and box.get('tripType') == 'O'
            }
        )

        month_key = travel_date[:7]
        sem = asyncio.Semaphore(10)

        async def fetch_dst(dst: str) -> DestinationFare | None:
            async with sem:
                try:
                    data = await self._request(f'{locale}/lowFareCalendarPrices.json/{dep}/{dst}/O.json')
                except Exception:
                    return None
                day_info = data.get('months', {}).get(month_key, {}).get('days', {}).get(travel_date)
                offer = day_info.get('cheapestOffer') if isinstance(day_info, dict) else None
                if not offer:
                    return None
                return DestinationFare(
                    destination=dst,
                    price=Decimal(str(offer)),
                    currency=actual_currency,
                    airline='lot',
                )

        results = await asyncio.gather(*(fetch_dst(dst) for dst in destinations))
        destination_fares = [fare for fare in results if fare is not None]

        return FareStats(origin=dep, travelDate=travel_date, destinationFares=destination_fares)
