from airline import Airline
from plugins.lot.client import LotClient
from plugins.lot.constructor import LotUrlConstructor
from plugins.lot.parser import LotUrlParser


class Lot(Airline):
    name = 'lot'
    active = False
    url_parser_cls = LotUrlParser
    url_constructor_cls = LotUrlConstructor
    client_cls = LotClient
