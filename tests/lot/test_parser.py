from datetime import date

from plugins.lot.constructor import LotUrlConstructor
from plugins.lot.parser import LotUrlParser


def test_lot_url_parser_and_constructor():
    url = LotUrlConstructor('waw', 'lhr', date(2027, 1, 12)).construct()
    assert (
        url == 'https://www.lot.com/de/en?departureAirport=WAW&destinationAirport=LHR&departureDate=2027-01-12&adults=1'
    )
    assert LotUrlParser.can_parse(url)

    src, dst, travel_date = LotUrlParser(url).parse()
    assert src == 'WAW'
    assert dst == 'LHR'
    assert travel_date == '12.01.2027'


def test_lot_url_parser_invalid():
    assert not LotUrlParser.can_parse('https://www.wizzair.com/en-gb')
    src, dst, travel_date = LotUrlParser('https://www.lot.com/de/en?departureDate=bad').parse()
    assert src == ''
    assert dst == ''
    assert travel_date == ''
