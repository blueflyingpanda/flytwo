from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from client import Airport, FareStats, Flight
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
        {
            'originAirportIATA': 'WAW',
            'originAirportName': 'Warsaw',
            'destinationAirportIATA': 'LHR',
            'destinationAirportName': 'London',
            'tripType': 'O',
        },
    ]
}

CALENDAR_RESPONSE = {
    'months': {
        '2027-01': {
            'cheapestOffer': 79,
            'days': {
                '2027-01-10': {'cheapestOffer': 99},
                '2027-01-12': {'cheapestOffer': 79},
                '2027-01-30': {'cheapestOffer': 65},  # outside +/-10 day window
            },
        }
    }
}


@pytest.mark.asyncio
async def test_lot_airport_by_code():
    client = LotClient()
    with patch.object(client, '_request', new=AsyncMock(return_value=PRICE_BOXES_RESPONSE)):
        airports = await client.airport_by_code()

    assert airports['RMO'] == Airport(code='RMO', name='Chisinau')
    assert airports['WAW'] == Airport(code='WAW', name='Warsaw')
    assert airports['LHR'] == Airport(code='LHR', name='London')


@pytest.mark.asyncio
async def test_lot_get_flights():
    client = LotClient()

    async def fake_request(path: str, data=None, is_retry=False):
        if 'lowfarecalendarairports' in path:
            return PRICE_BOXES_RESPONSE
        return CALENDAR_RESPONSE

    with patch.object(client, '_request', new=AsyncMock(side_effect=fake_request)):
        outbound, inbound = await client.get_flights(
            dep='RMO',
            arr='WAW',
            dep_date='2027-01-12',
            arr_date='2027-01-12',
            currency='EUR',
            before=5,
            after=5,
        )

    assert len(outbound) == 2
    assert all(isinstance(f, Flight) for f in outbound)
    assert outbound[0].airline == 'lot'
    assert outbound[0].price == Decimal('99')
    assert outbound[1].price == Decimal('79')
    assert len(inbound) == 2


@pytest.mark.asyncio
async def test_lot_get_fare_stats():
    client = LotClient()

    async def fake_request(path: str, data=None, is_retry=False):
        if 'lowfarecalendarairports' in path:
            return PRICE_BOXES_RESPONSE
        return CALENDAR_RESPONSE

    with patch.object(client, '_request', new=AsyncMock(side_effect=fake_request)):
        stats = await client.get_fare_stats(dep='RMO', travel_date='2027-01-12', currency='EUR')

    assert isinstance(stats, FareStats)
    assert stats.origin == 'RMO'
    assert len(stats.destinationFares) == 1
    assert stats.destinationFares[0].destination == 'WAW'
    assert stats.destinationFares[0].price == Decimal('79')
    assert stats.destinationFares[0].airline == 'lot'


@pytest.mark.asyncio
async def test_lot_get_fare_stats_skips_failing_destination():
    client = LotClient()

    boxes = {
        'priceBoxes': [
            {
                'originAirportIATA': 'RMO',
                'destinationAirportIATA': 'WAW',
                'tripType': 'O',
            },
            {
                'originAirportIATA': 'RMO',
                'destinationAirportIATA': 'PRG',
                'tripType': 'O',
            },
        ]
    }

    async def fake_request(path: str, data=None, is_retry=False):
        if 'lowfarecalendarairports' in path:
            return boxes
        if '/PRG/' in path:
            raise ConnectionError('boom')
        return CALENDAR_RESPONSE

    with patch.object(client, '_request', new=AsyncMock(side_effect=fake_request)):
        stats = await client.get_fare_stats(dep='RMO', travel_date='2027-01-12', currency='EUR')

    assert [fare.destination for fare in stats.destinationFares] == ['WAW']
    assert stats.destinationFares[0].price == Decimal('79')
