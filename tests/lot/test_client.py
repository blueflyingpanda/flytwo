from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from client import Airport, ClientError, Flight
from plugins.lot.client import LotClient

PRICE_BOXES_RESPONSE = {
    'priceBoxes': [
        {
            'originAirportIATA': 'RMO',
            'originAirportName': 'Chisinau',
            'destinationAirportIATA': 'WAW',
            'destinationAirportName': 'Warsaw',
            'tripType': 'O',
        },
    ]
}

EMPTY_RESPONSE = {
    'status': 'SUCCESS',
    'data': {'airBounds': [], 'available': False},
    'airBounds': [],
    'errors': [],
    'message': 'No flights available for selected criteria',
}


TARGET_DATE = date.today() + timedelta(days=30)


def _entry(offset: int, total: int | None = None) -> dict:
    entry: dict = {'departureDate': (TARGET_DATE + timedelta(days=offset)).isoformat()}
    if total is None:
        entry['status'] = {'value': 'unavailable', 'unavailabilityReasonCodes': ['noFares']}
    else:
        unit_price = {'travelerIds': ['ADT-1'], 'prices': [{'total': total, 'currencyCode': 'EUR'}]}
        entry['prices'] = {'unitPrices': [unit_price]}
    return entry


CALENDAR_RESPONSE = {
    'errors': [],
    'data': {
        'calendarEntries': [
            _entry(-3, 10000),  # outside the window
            _entry(-1),
            _entry(0, 48789),
            _entry(2, 45789),
            _entry(3, 10000),  # outside the window
        ]
    },
    'dictionaries': {'currency': {'EUR': {'decimalPlaces': 2}}},
}


@pytest.mark.asyncio
async def test_lot_airport_by_code():
    client = LotClient()
    with patch.object(client, '_request', new=AsyncMock(return_value=PRICE_BOXES_RESPONSE)):
        airports = await client.airport_by_code()

    assert airports['RMO'] == Airport(code='RMO', name='Chisinau')
    assert airports['WAW'] == Airport(code='WAW', name='Warsaw')


@pytest.mark.asyncio
async def test_lot_get_flights():
    client = LotClient()

    async def fake_request(path: str, data=None, market='de', is_retry=False):
        if data is None:
            return PRICE_BOXES_RESPONSE
        if data['itinerary'][0]['originLocationCode'] == 'WAW':
            return EMPTY_RESPONSE
        return CALENDAR_RESPONSE

    request = AsyncMock(side_effect=fake_request)
    with patch.object(client, '_request', new=request):
        outbound, inbound = await client.get_flights(
            dep='RMO',
            arr='WAW',
            dep_date=TARGET_DATE.isoformat(),
            arr_date=TARGET_DATE.isoformat(),
            currency='EUR',
            before=2,
            after=2,
        )

    assert request.await_count == 3  # airports + one calendar per direction
    assert inbound == []
    assert all(isinstance(f, Flight) for f in outbound)
    assert [(f.travel_date, f.price) for f in outbound] == [
        (TARGET_DATE, Decimal('487.89')),
        (TARGET_DATE + timedelta(days=2), Decimal('457.89')),
    ]


@pytest.mark.asyncio
async def test_lot_get_flights_skips_past_window():
    client = LotClient()
    client._airports_by_code = {'RMO': Airport(code='RMO'), 'WAW': Airport(code='WAW')}
    past = (date.today() - timedelta(days=30)).isoformat()

    request = AsyncMock(return_value=EMPTY_RESPONSE)
    with patch.object(client, '_request', new=request):
        result = await client.get_flights(dep='RMO', arr='WAW', dep_date=past, arr_date=past, currency='EUR')

    assert result == ([], [])
    request.assert_not_awaited()


@pytest.mark.asyncio
async def test_lot_get_flights_propagates_client_error():
    client = LotClient()
    client._airports_by_code = {'RMO': Airport(code='RMO'), 'WAW': Airport(code='WAW')}

    with patch.object(client, '_request', new=AsyncMock(side_effect=ClientError('boom'))):
        with pytest.raises(ClientError):
            await client.get_flights(
                dep='RMO',
                arr='WAW',
                dep_date=TARGET_DATE.isoformat(),
                arr_date=TARGET_DATE.isoformat(),
                currency='EUR',
            )


@pytest.mark.asyncio
async def test_lot_get_fare_stats_not_implemented():
    with pytest.raises(NotImplementedError):
        await LotClient().get_fare_stats(dep='RMO', travel_date=TARGET_DATE.isoformat(), currency='EUR')
