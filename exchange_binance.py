import datetime
import time
from typing import List, Dict
import os

import ccxt
import pandas as pd

# from . import config
# from . import exchange


import config
from . import exchange


class ExchangeBinance(exchange.Exchange):

    def __init__(self):
        self.exchange = ccxt.binanceusdm({
            'proxies': {
                'https': "http://%s:%s" % (config.PROXY_HOST, config.PROXY_PORT),
                'http': "http://%s:%s" % (config.PROXY_HOST, config.PROXY_PORT)
            },
            'apiKey': config.BINANCE_APIKEY,
            'secret': config.BINANCE_SECRET,
            # 'verbose': True,
        })

        self._g_stocks = []

    def all_stocks(self):
        if len(self._g_stocks) > 0:
            return self._g_stocks

        markets = self.exchange.load_markets()
        stocks = []
        for s in markets:
            if '/' in s:
                stocks.append({'code': s, 'name': s})
        self._g_stocks = stocks
        return stocks

    def klines(self, code: str, frequency: str,
               start_date: str = None, end_date: str = None,
               args: dict = {}) -> [pd.DataFrame, None]:
        import os
        import pandas as pd

        # 1. 构造文件名
        # 注意：这里把可能导致报错的冒号替换掉，Windows文件名不喜欢冒号
        safe_code = code.replace('/', '_').replace(':', '_')
        file_name = f"{safe_code}_{frequency}.csv"
        file_path = os.path.join(config.DATA_DIR, file_name)

        # -------------------------------------------------------
        # 【A计划：读取缓存】
        # -------------------------------------------------------
        if os.path.exists(file_path) and not args.get('refresh', False):
            if os.path.getsize(file_path) < 10:
                print(f"🗑️ [缓存清洗] 删除无效文件: {file_path}")
                os.remove(file_path)
            else:
                try:
                    kline_pd = pd.read_csv(file_path)
                    kline_pd['date'] = pd.to_datetime(kline_pd['date'])
                    return kline_pd[['code', 'date', 'open', 'close', 'high', 'low', 'volume']]
                except Exception as e:
                    print(f"⚠️ 缓存读取失败: {e}")

        # -------------------------------------------------------
        # 【B计划：联网下载】
        # -------------------------------------------------------
        frequency_map = {'d': '1d', '4h': '4h', '60m': '1h', '30m': '30m', '15m': '15m', '5m': '5m', '1m': '1m'}
        if frequency not in frequency_map:
            return pd.DataFrame()  # 返回空表

        limit_num = 1500

        # 计算时间戳
        if start_date:
            start_date_ts = int(
                datetime.datetime.timestamp(datetime.datetime.strptime(start_date, '%Y-%m-%d %H:%M:%S'))) * 1000
        else:
            tf_ms_map = {'1m': 60000, '5m': 300000, '15m': 900000, '30m': 1800000, '60m': 3600000, '4h': 14400000,
                         'd': 86400000}
            ms = tf_ms_map.get(frequency, 86400000)
            start_date_ts = int(time.time() * 1000) - (limit_num * ms)

        params = {'startTime': start_date_ts}
        if end_date:
            end_date_ts = int(
                datetime.datetime.timestamp(datetime.datetime.strptime(end_date, '%Y-%m-%d %H:%M:%S'))) * 1000
            params['endTime'] = end_date_ts

        print(f"🌐 [网络] 正在下载 {code} ...")
        try:
            kline = self.exchange.fetchOHLCV(
                symbol=code,
                timeframe=frequency_map[frequency],
                limit=limit_num,
                params=params
            )
        except Exception as e:
            print(f"❌ 下载失败: {e}")
            return pd.DataFrame()

        if not kline:
            print(f"⚠️ 币安返回空数据")
            return pd.DataFrame()

        # 处理数据
        kline_pd = pd.DataFrame(kline, columns=['date', 'open', 'high', 'low', 'close', 'volume'])
        kline_pd['code'] = code
        kline_pd['date'] = pd.to_datetime(kline_pd['date'].values / 1000, unit='s', utc=True).tz_convert(
            'Asia/Shanghai')
        kline_pd['date'] = kline_pd['date'].dt.strftime('%Y-%m-%d %H:%M:%S')

        # 保存文件
        try:
            print(f"💾 [保存] 写入文件: {file_name}")
            kline_pd.to_csv(file_path, index=False)
        except Exception as e:
            print(f"❌ 保存失败: {e}")

        # -------------------------------------------------------
        # 【关键修复】这里必须把处理好的数据返回出去！
        # 之前可能这里缩进不对，导致没有执行到 return
        # -------------------------------------------------------
        kline_pd['date'] = pd.to_datetime(kline_pd['date'])
        return kline_pd[['code', 'date', 'open', 'close', 'high', 'low', 'volume']]

    def ticks(self, codes: List[str]) -> Dict[str, exchange.Tick]:
        res_ticks = {}
        for code in codes:
            _t = self.exchange.fetch_ticker(code)
            res_ticks[code] = exchange.Tick(
                code=code, last=_t['last'], high=_t['high'], low=_t['low'], open=_t['open'], volume=_t['quoteVolume'])
        return res_ticks

    def ticker24HrRank(self, num=20):
        """
        获取24小时交易量排行前的交易对儿
        :param num:
        :return:
        """
        tickers = self.exchange.fapiPublicGetTicker24hr()
        tickers = sorted(tickers, key=lambda d: float(d['quoteVolume']), reverse=True)
        codes = []
        for t in tickers:
            if t['symbol'][-4:] == 'USDT':
                codes.append(t['symbol'][:-4] + '/' + t['symbol'][-4:])
            if len(codes) >= num:
                break
        return codes

    def balance(self):
        b = self.exchange.fetch_balance()
        balances = {
            'total': b['USDT']['total'],
            'free': b['USDT']['free'],
            'used': b['USDT']['used'],
            'profit': b['info']['totalUnrealizedProfit']
        }
        for asset in b['info']['assets']:
            balances[asset['asset']] = {
                'total': asset['availableBalance'],
                'profit': asset['unrealizedProfit'],
            }
        return balances

    def positions(self, code: str = ''):
        position = self.exchange.fetchPositions(symbolOrSymbols=code if code != '' else None)
        """
        symbol 标的
        entryPrice 价格
        contracts 持仓数量
        side 方向 long short
        leverage 杠杠倍数
        unrealizedPnl 未实现盈亏
        initialMargin 占用保证金
        percentage 盈亏百分比
        """
        res = []
        for p in position:
            if p['entryPrice'] != 0.0:
                res.append(p)

        return res

    # 撤销所有挂单
    def cancel_all_order(self, code):
        self.exchange.cancel_all_orders(symbol=code)
        return True

    def order(self, code: str, o_type: str, amount: float, args=None):
        trade_maps = {
            'open_long': {'side': 'BUY', 'positionSide': 'LONG'},
            'open_short': {'side': 'SELL', 'positionSide': 'SHORT'},
            'close_long': {'side': 'SELL', 'positionSide': 'LONG'},
            'close_short': {'side': 'BUY', 'positionSide': 'SHORT'},
        }
        if 'open' in o_type:
            self.exchange.fapiPrivate_post_leverage(
                params={'symbol': code.replace('/', ''), 'leverage': args['leverage']})
        order = self.exchange.create_order(symbol=code,
                                           type='MARKET',
                                           side=trade_maps[o_type]['side'],
                                           amount=amount,
                                           params={'positionSide': trade_maps[o_type]['positionSide']})
        return order

    @staticmethod
    def convert_kline_frequency(klines: pd.DataFrame, to_f: str) -> pd.DataFrame:
        new_kline = {}
        f_maps = {
            '5m': 5 * 60, '15m': 15 * 60, '30m': 30 * 60, '60m': 60 * 60, '120m': 120 * 60, '4h': 4 * 60 * 60,
            'd': 24 * 60 * 60
        }
        seconds = f_maps[to_f]

        for k in klines.iterrows():
            _date = k[1]['date'].to_pydatetime()
            date_time = _date.timestamp()

            new_date_time = date_time - (date_time % seconds)
            new_date_time = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(new_date_time))
            if new_date_time in new_kline:
                n_k = new_kline[new_date_time]
                if k[1]['high'] > n_k['high']:
                    n_k['high'] = k[1]['high']
                if k[1]['low'] < n_k['low']:
                    n_k['low'] = k[1]['low']
                n_k['close'] = k[1]['close']
                n_k['volume'] += float(k[1]['volume'])
                new_kline[new_date_time] = n_k
            else:
                new_kline[new_date_time] = {
                    'code': k[1]['code'],
                    'date': new_date_time,
                    'open': k[1]['open'],
                    'close': k[1]['close'],
                    'high': k[1]['high'],
                    'low': k[1]['low'],
                    'volume': float(k[1]['volume']),
                }
        kline_pd = pd.DataFrame(new_kline.values())
        kline_pd['date'] = pd.to_datetime(kline_pd['date'])
        return kline_pd[['code', 'date', 'open', 'close', 'high', 'low', 'volume']]
