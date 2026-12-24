import asyncio
import random
import string
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from client import Airport, BaseClient, ClientError, FareStats, Flight

_CURRENCY_MARKETS: dict[str, str] = {
    'EUR': 'de',
    'GBP': 'gb',
    'PLN': 'pl',
    'USD': 'us',
}


class LotClient(BaseClient):
    api_url = 'https://www.lot.com/api'
    auth_url = 'https://www.lot.com/de/en'

    airports_path = 'de/en/lowfarecalendarairports.json'
    calendar_path = 'v1/ibe/search/air-calendars'

    def __init__(self):
        super().__init__()
        self._cookies: dict[str, str] = {}

    async def _refresh_token(self):
        try:
            async with AsyncSession(impersonate='chrome') as session:
                response = await session.get(self.auth_url, timeout=15)
        except RequestException as e:
            raise ClientError(f'LOT auth failed: {e}') from e

        if response.status_code != 200:
            raise ClientError(f'LOT auth failed: {response.status_code}')

        self._cookies = dict(response.cookies)
        self._token = 'ready'

    def _search_headers(self, market: str) -> dict[str, str]:
        headers = {
            'accept': 'application/json',
            'channel': '1',
            'ibeflowid': ''.join(random.choices(string.ascii_letters + string.digits, k=10)),
            'language': 'en',
            'market': market,
            'origin': 'https://www.lot.com',
            'referer': f'https://www.lot.com/{market}/en/book/availability/departure',
        }
        if xsrf_token := self._cookies.get('__HOST-XSRF-TOKEN'):
            headers['x-xsrf-token'] = xsrf_token
        return headers

    async def _request(
        self, path: str, data: dict | list | None = None, market: str = 'de', is_retry: bool = False
    ) -> dict[str, Any]:
        """GET when there is no data, otherwise POST a search"""
        await self._get_token()

        url = f'{self.api_url}/{path}'
        try:
            async with AsyncSession(impersonate='chrome', cookies=self._cookies) as session:
                if data is None:
                    response = await session.get(url, timeout=15)
                else:
                    response = await session.post(url, json=data, headers=self._search_headers(market), timeout=30)
        except RequestException as e:
            raise ClientError(f'LOT request failed: {e}') from e

        if response.status_code in (401, 403) and not is_retry:
            await self._refresh_token()
            return await self._request(path, data, market, is_retry=True)

        if response.status_code == 204:
            return {}

        if response.status_code != 200:
            raise ClientError(f'LOT API error {response.status_code}: {response.text[:200]}')

        self._cookies.update(dict(response.cookies))

        try:
            return response.json()
        except ValueError as e:
            raise ClientError(f'LOT API returned not JSON: {response.text[:200]}') from e

    async def airport_by_code(self) -> dict[str, Airport]:
        if self._airports_by_code:
            return self._airports_by_code

        data = await self._request(self.airports_path)

        result: dict[str, Airport] = {}
        for box in data.get('priceBoxes', []):
            for iata_key, name_key in (
                ('originAirportIATA', 'originAirportName'),
                ('destinationAirportIATA', 'destinationAirportName'),
            ):
                code = box.get(iata_key, '')
                if code and code not in result:
                    result[code] = Airport(code=code, name=box.get(name_key, '').strip())

        self._airports_by_code = result
        return self._airports_by_code

    @staticmethod
    def _cheapest_price(entry: dict[str, Any]) -> tuple[int, str] | None:
        """Cheapest price per adult of a calendar day in minor units, None when the day is unavailable"""
        prices = [
            (price['total'], price['currencyCode'])
            for unit_price in entry.get('prices', {}).get('unitPrices', [])
            if any(traveler.startswith('ADT') for traveler in unit_price['travelerIds'])
            for price in unit_price['prices']
        ]
        return min(prices) if prices else None

    async def _search_calendar(
        self,
        from_airport: Airport,
        to_airport: Airport,
        target_date: date,
        before: int,
        after: int,
        market: str,
        passengers: int,
    ) -> list[Flight]:
        """
        A single air-calendars request returns about 15 days around the departure date,
        dates of a wider window are not fetched.
        """
        start_date = max(target_date - timedelta(days=before), date.today())
        end_date = target_date + timedelta(days=after)
        if start_date > end_date:
            return []

        payload = {
            'travelers': ['ADT'] * passengers,
            'compartment': 'ECONOMY',
            'itinerary': [
                {
                    'originLocationCode': from_airport.code,
                    'destinationLocationCode': to_airport.code,
                    'departureDate': max(target_date, start_date).isoformat(),
                    'isRequestedBound': True,
                }
            ],
            'searchPreferences': {},
            'promotion': None,
        }
        data = await self._request(self.calendar_path, payload, market)
        currencies = data.get('dictionaries', {}).get('currency', {})

        flights: list[Flight] = []
        for entry in (data.get('data') or {}).get('calendarEntries', []):
            travel_date = date.fromisoformat(entry['departureDate'])
            cheapest = self._cheapest_price(entry)
            if cheapest is None or not start_date <= travel_date <= end_date:
                continue

            total, currency = cheapest
            decimal_places = currencies.get(currency, {}).get('decimalPlaces', 2)
            flights.append(
                Flight(
                    from_airport=from_airport,
                    to_airport=to_airport,
                    travel_date=travel_date,
                    currency=currency,
                    price=Decimal(total).scaleb(-decimal_places),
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
        market = _CURRENCY_MARKETS.get(currency.upper(), 'de')
        airports = await self.airport_by_code()
        dep_airport = airports.get(dep, Airport(code=dep))
        arr_airport = airports.get(arr, Airport(code=arr))

        outbound, inbound = await asyncio.gather(
            self._search_calendar(
                dep_airport, arr_airport, date.fromisoformat(dep_date), before, after, market, passengers
            ),
            self._search_calendar(
                arr_airport, dep_airport, date.fromisoformat(arr_date), before, after, market, passengers
            ),
        )

        return outbound, inbound

    async def get_fare_stats(self, *, dep: str, travel_date: str, currency: str) -> FareStats:
        raise NotImplementedError('LOT has no endpoint for fares to all destinations')
