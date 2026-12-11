from datetime import datetime
from urllib.parse import parse_qs, urlparse

from parser import BaseUrlParser, ParsedUrl


class LotUrlParser(BaseUrlParser):
    @classmethod
    def can_parse(cls, url: str) -> bool:
        return url.startswith('https://www.lot.com/')

    def parse(self) -> ParsedUrl:
        query_params = parse_qs(urlparse(self.url).query)

        src = query_params.get('departureAirport', [''])[0].upper()
        dst = query_params.get('destinationAirport', [''])[0].upper()
        raw_date = query_params.get('departureDate', [''])[0]

        travel_date = ''
        if raw_date:
            try:
                travel_date = datetime.strptime(raw_date, '%Y-%m-%d').strftime('%d.%m.%Y')
            except ValueError:
                travel_date = ''

        return ParsedUrl(src, dst, travel_date)
