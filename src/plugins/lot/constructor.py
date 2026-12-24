from url_constructor import BaseUrlConstructor


class LotUrlConstructor(BaseUrlConstructor):
    url_prefix = 'https://www.lot.com/de/en'

    def construct(self) -> str:
        return (
            f'{self.url_prefix}?departureAirport={self.src.upper()}'
            f'&destinationAirport={self.dst.upper()}'
            f'&departureDate={self.travel_date:%Y-%m-%d}&adults=1'
        )
