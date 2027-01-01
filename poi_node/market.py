"""What the crypto market shows right now, from CoinGecko's public data. One request when asked, never in the background.

This describes the present. It cannot tell which token will make a profit, so it does not rank by that.
"""
from __future__ import annotations
import json
import time
import urllib.error
import urllib.request

URL = 'https://api.coingecko.com/api/v3'
SOURCE = 'Data from CoinGecko, https://www.coingecko.com'
LIMITS = ['Trending means searched for most often on CoinGecko in the last hours. Interest can come from fraud, fear or paid promotion.',
          'Past prices do not show future prices. This list does not pick winners.',
          'Of about 20.2 million tokens that started trading between July 2021 and December 2025, 53.2% had stopped by the end of 2025 (CoinGecko, January 2026: https://www.coingecko.com/research/publications/how-many-cryptocurrencies-failed).']
LARGEST_ANSWER = 5_000_000


def _get(path):
    request = urllib.request.Request(URL + path, headers={'User-Agent': 'PoI/1.0', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            data = reply.read(LARGEST_ANSWER + 1)
    except urllib.error.HTTPError as error:
        raise ValueError('CoinGecko asks for a pause. Try again in a few minutes' if error.code == 429 else f'CoinGecko answered with error {error.code}') from None
    except OSError as error:
        raise ValueError(f'CoinGecko cannot be reached: {getattr(error, "reason", error)}') from None
    if len(data) > LARGEST_ANSWER:
        raise ValueError('CoinGecko sent more than expected')
    try:
        return json.loads(data)
    except ValueError:
        raise ValueError('CoinGecko sent something that is not JSON') from None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value, limit=100):
    return ' '.join(str(value or '').split())[:limit]


def _trending():
    data = _get('/search/trending')
    coins = [{'name': _text(item.get('name')), 'symbol': _text(item.get('symbol'), 20), 'rank_by_market_value': _number(item.get('market_cap_rank')), 'price_usd': _number((item.get('data') or {}).get('price')),
              'change_24h_percent': _number(((item.get('data') or {}).get('price_change_percentage_24h') or {}).get('usd'))} for item in (entry['item'] for entry in data.get('coins', []))]
    nfts = [{'name': _text(item.get('name')), 'floor_price': _text((item.get('data') or {}).get('floor_price'), 40), 'change_24h_percent': _number(item.get('floor_price_24h_percentage_change'))} for item in data.get('nfts', [])]
    return {'coins': coins, 'nft_collections': nfts, 'categories': [{'name': _text(item.get('name')), 'change_1h_percent': _number(item.get('market_cap_1h_change'))} for item in data.get('categories', [])]}


def _largest():
    rows = _get('/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=25&page=1&price_change_percentage=24h,30d,1y')
    return {'coins': [{'name': _text(row.get('name')), 'symbol': _text(row.get('symbol'), 20), 'price_usd': _number(row.get('current_price')), 'market_value_usd': _number(row.get('market_cap')), 'volume_24h_usd': _number(row.get('total_volume')),
                       **{f'change_{span}_percent': _number(row.get(f'price_change_percentage_{span}_in_currency')) for span in ('24h', '30d', '1y')}} for row in rows]}


VIEWS = {'trending': _trending, 'largest': _largest}


def snapshot(view='trending'):
    if view not in VIEWS:
        raise ValueError(f'view must be one of: {", ".join(VIEWS)}')
    try:
        found = VIEWS[view]()
    except (AttributeError, KeyError, TypeError):
        raise ValueError('CoinGecko has changed the form of its answer, so PoI cannot read it') from None
    return {'view': view, 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), **found, 'source': SOURCE, 'limits': LIMITS}
