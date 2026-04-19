"""
数据获取模块 - 使用AKShare或Tushare获取沪深300历史数据
"""
import akshare as ak
import tushare as ts
import pandas as pd
from datetime import datetime, timedelta
from database.models import db, IndexData, DataUpdateLog
import config

# Tushare API Token
TUSHARE_TOKEN = "3a45219a15814b3dd10b5af9f6d8e2c1b0b6d4cc2aa01dcb40c91ed2"

# 初始化Tushare
try:
    ts.set_token(TUSHARE_TOKEN)
    ts_pro = ts.pro_api()
except:
    ts_pro = None


class IndexDataFetcher:
    """指数/ETF数据获取器"""
    
    def __init__(self, index_code="510300", is_etf=True):
        self.index_code = index_code
        self.is_etf = is_etf
        self.index_name = "沿深300ETF" if is_etf else "沿深300"
        self.use_tushare = False  # 是否使用Tushare
    
    def fetch_history_data(self, start_date=None, end_date=None):
        """
        获取历史数据
        
        Args:
            start_date: 开始日期，格式 'YYYYMMDD' 或 datetime
            end_date: 结束日期，格式 'YYYYMMDD' 或 datetime
        
        Returns:
            DataFrame: 包含历史数据的DataFrame
        """
        # 转换日期格式
        if start_date is None:
            start_date = "20050101"
        elif isinstance(start_date, datetime):
            start_date = start_date.strftime('%Y%m%d')
        
        if end_date is None:
            end_date = datetime.now().strftime('%Y%m%d')
        elif isinstance(end_date, datetime):
            end_date = end_date.strftime('%Y%m%d')
        
        # 尝试多个数据源（优先东方财富）
        sources = [
            ("东方财富", self._fetch_from_eastmoney),
            ("AKShare", self._fetch_from_akshare),
            ("Tushare", self._fetch_from_tushare),
        ]
        
        for source_name, fetch_func in sources:
            try:
                print(f"尝试从 {source_name} 获取数据...")
                df = fetch_func(start_date, end_date)
                if df is not None and not df.empty:
                    print(f"✓ 成功从 {source_name} 获取 {len(df)} 条数据")
                    return df
            except Exception as e:
                print(f"  {source_name} 获取失败: {e}")
                continue
        
        print("所有数据源均获取失败")
        return df
    
    def _fetch_from_akshare(self, start_date, end_date):
        """从AKShare获取数据（支持指数和ETF）"""
        try:
            if self.is_etf:
                # ETF使用fund_etf_hist_em
                df = ak.fund_etf_hist_em(
                    symbol=self.index_code,
                    period="daily",
                    start_date=start_date,
                    end_date=end_date,
                    adjust="qfq"  # 前复权
                )
            else:
                # 指数使用index_zh_a_hist
                df = ak.index_zh_a_hist(
                    symbol=self.index_code,
                    period="daily",
                    start_date=start_date,
                    end_date=end_date
                )
            
            if df is None or df.empty:
                return None
            
            # 重命名列
            df = df.rename(columns={
                '日期': 'date',
                '开盘': 'open',
                '最高': 'high',
                '最低': 'low',
                '收盘': 'close',
                '成交量': 'volume',
                '成交额': 'amount'
            })
            
            df['date'] = pd.to_datetime(df['date'])
            
            # ETF没有估值数据，设为None
            if self.is_etf:
                df['pe_ttm'] = None
                df['pb'] = None
            else:
                df = self._add_valuation_data(df)
            
            return df
            
        except Exception as e:
            print(f"AKShare获取失败: {e}")
            return None
    
    def _fetch_from_tushare(self, start_date, end_date):
        """从Tushare获取数据"""
        try:
            if ts_pro is None:
                print("Tushare未初始化")
                return None
            
            # Tushare指数代码格式：000300.SH
            ts_code = f"{self.index_code}.SH"
            
            # 转换日期格式为 YYYYMMDD
            start = start_date.replace('-', '') if '-' in start_date else start_date
            end = end_date.replace('-', '') if '-' in end_date else end_date
            
            df = ts_pro.index_daily(
                ts_code=ts_code,
                start_date=start,
                end_date=end
            )
            
            if df is None or df.empty:
                return None
            
            # 重命名列以匹配我们的模型
            df = df.rename(columns={
                'trade_date': 'date',
                'open': 'open',
                'high': 'high',
                'low': 'low',
                'close': 'close',
                'vol': 'volume',
                'amount': 'amount'
            })
            
            # 转换日期格式
            df['date'] = pd.to_datetime(df['date'])
            
            # 按日期排序（升序）
            df = df.sort_values('date').reset_index(drop=True)
            
            # 获取估值数据
            df = self._add_valuation_data_from_tushare(df)
            
            return df
            
        except Exception as e:
            print(f"Tushare获取失败: {e}")
            return None
    
    def _add_valuation_data_from_tushare(self, df):
        """从Tushare获取估值数据"""
        try:
            if ts_pro is None:
                return df
            
            ts_code = f"{self.index_code}.SH"
            start_date = df['date'].min().strftime('%Y%m%d')
            end_date = df['date'].max().strftime('%Y%m%d')
            
            # 获取指数每日指标（包含PE、PB）
            daily_basic = ts_pro.index_dailybasic(
                ts_code=ts_code,
                start_date=start_date,
                end_date=end_date
            )
            
            if daily_basic is not None and not daily_basic.empty:
                daily_basic['date'] = pd.to_datetime(daily_basic['trade_date'])
                
                # 合并数据
                df = df.merge(
                    daily_basic[['date', 'pe', 'pb']],
                    on='date',
                    how='left'
                )
                df['pe_ttm'] = df['pe']
            
            return df
            
        except Exception as e:
            print(f"获取Tushare估值数据失败: {e}")
            return df
    
    def _fetch_from_sina(self, start_date, end_date):
        """从新浪财经获取数据"""
        try:
            import requests
            import json
            
            # 转换日期格式
            start = datetime.strptime(start_date, '%Y%m%d')
            end = datetime.strptime(end_date, '%Y%m%d')
            
            # 新浪财经API
            url = f"https://quotes.sina.cn/cn/api/quotes.php"
            params = {
                'symbol': f"sh{self.index_code}",
                'start': start.strftime('%Y-%m-%d'),
                'end': end.strftime('%Y-%m-%d')
            }
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = requests.get(url, params=params, headers=headers, timeout=30)
            
            if response.status_code == 200:
                data = response.json()
                # 解析数据...
                return None  # 需要进一步解析
            
            return None
            
        except Exception as e:
            print(f"新浪财经获取失败: {e}")
            return None
    
    def _fetch_from_eastmoney(self, start_date, end_date):
        """从东方财富获取数据（支持指数和ETF）"""
        try:
            import requests
            import json
            
            # 东方财富API - K线数据
            url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
            
            # 转换日期格式
            start = start_date.replace('-', '')
            end = end_date.replace('-', '')
            
            # 根据代码判断市场（510xxx是上交所ETF，159xxx是深交所ETF）
            if self.index_code.startswith('51') or self.index_code.startswith('00'):
                market = '1'  # 上海
            else:
                market = '0'  # 深圳
            
            params = {
                'secid': f"{market}.{self.index_code}",
                'fields1': 'f1,f2,f3,f4,f5,f6',
                'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
                'klt': '101',  # 日K
                'fqt': '1' if self.is_etf else '0',  # ETF需要前复权
                'beg': start,
                'end': end,
                'smplmt': '10000',
                'lmt': '1000000'
            }
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = requests.get(url, params=params, headers=headers, timeout=30)
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get('data') and data['data'].get('klines'):
                    klines = data['data']['klines']
                    
                    # 解析K线数据
                    records = []
                    for line in klines:
                        parts = line.split(',')
                        if len(parts) >= 6:
                            records.append({
                                'date': parts[0],
                                'open': float(parts[1]),
                                'close': float(parts[2]),
                                'high': float(parts[3]),
                                'low': float(parts[4]),
                                'volume': int(float(parts[5])),
                                'amount': float(parts[6]) if len(parts) > 6 else None
                            })
                    
                    df = pd.DataFrame(records)
                    df['date'] = pd.to_datetime(df['date'])
                    
                    # 获取PE估值数据并合并
                    df = self._add_valuation_from_eastmoney(df)
                    
                    return df
            
            return None
            
        except Exception as e:
            print(f"东方财富获取失败: {e}")
            return None
    
    def _add_valuation_from_eastmoney(self, df):
        """从AKShare获取指数估值数据（PE_TTM/PB）并合并"""
        try:
            # 1. 获取PE数据（包含PE_TTM）
            print("  正在获取历史PE数据...")
            pe_df = ak.stock_index_pe_lg(symbol='沪深300')
            
            if pe_df is not None and not pe_df.empty:
                print(f"  获取到 {len(pe_df)} 条PE数据")
                
                # 重命名列
                pe_df = pe_df.rename(columns={
                    '日期': 'date',
                    '滚动市盈率': 'pe_ttm',
                    '静态市盈率': 'pe',
                    '滚动市盈率中位数': 'pe_ttm_median',
                    '等权滚动市盈率': 'pe_ttm_equal'
                })
                pe_df['date'] = pd.to_datetime(pe_df['date'])
                
                # 合并PE数据
                df = df.merge(
                    pe_df[['date', 'pe_ttm', 'pe', 'pe_ttm_median', 'pe_ttm_equal']],
                    on='date',
                    how='left'
                )
                pe_count = df['pe_ttm'].notna().sum()
                print(f"  成功合并PE_TTM数据，{pe_count}/{len(df)} 条记录有PE值")
            
            # 2. 获取PB数据
            print("  正在获取历史PB数据...")
            pb_df = ak.stock_index_pb_lg(symbol='沪深300')
            
            if pb_df is not None and not pb_df.empty:
                print(f"  获取到 {len(pb_df)} 条PB数据")
                
                # 重命名列
                pb_df = pb_df.rename(columns={
                    '日期': 'date',
                    '市净率': 'pb',
                    '等权市净率': 'pb_equal',
                    '市净率中位数': 'pb_median'
                })
                pb_df['date'] = pd.to_datetime(pb_df['date'])
                
                # 合并PB数据
                df = df.merge(
                    pb_df[['date', 'pb', 'pb_equal', 'pb_median']],
                    on='date',
                    how='left'
                )
                pb_count = df['pb'].notna().sum()
                print(f"  成功合并PB数据，{pb_count}/{len(df)} 条记录有PB值")
            
            return df
            
        except Exception as e:
            print(f"获取估值数据失败: {e}")
            return df
    
    def _add_valuation_data(self, df):
        """添加估值数据 (PE/PB)"""
        try:
            # 获取指数估值数据
            valuation_df = ak.index_value_hist_funddb(
                symbol=self.index_code,
                indicator="市盈率"
            )
            
            if valuation_df is not None and not valuation_df.empty:
                valuation_df['date'] = pd.to_datetime(valuation_df['日期'])
                valuation_df['pe'] = pd.to_numeric(valuation_df['市盈率'], errors='coerce')
                
                # 合并数据
                df = df.merge(
                    valuation_df[['date', 'pe']],
                    on='date',
                    how='left'
                )
                df['pe_ttm'] = df['pe']
            
            # 获取PB数据
            pb_df = ak.index_value_hist_funddb(
                symbol=self.index_code,
                indicator="市净率"
            )
            
            if pb_df is not None and not pb_df.empty:
                pb_df['date'] = pd.to_datetime(pb_df['日期'])
                pb_df['pb'] = pd.to_numeric(pb_df['市净率'], errors='coerce')
                
                # 合并数据
                if 'pb' not in df.columns:
                    df = df.merge(
                        pb_df[['date', 'pb']],
                        on='date',
                        how='left'
                    )
            
            return df
            
        except Exception as e:
            print(f"获取估值数据失败: {e}")
            return df
    
    def save_to_database(self, df):
        """
        将数据保存到数据库
        
        Args:
            df: DataFrame格式的数据
        
        Returns:
            int: 保存的记录数
        """
        if df is None or df.empty:
            return 0
        
        count = 0
        for _, row in df.iterrows():
            try:
                # 检查是否已存在
                existing = IndexData.query.filter_by(
                    index_code=self.index_code,
                    date=row['date']
                ).first()
                
                if existing:
                    # 更新现有记录
                    existing.open_price = float(row.get('open', 0)) if pd.notna(row.get('open')) else None
                    existing.high_price = float(row.get('high', 0)) if pd.notna(row.get('high')) else None
                    existing.low_price = float(row.get('low', 0)) if pd.notna(row.get('low')) else None
                    existing.close_price = float(row['close']) if pd.notna(row['close']) else 0
                    existing.volume = int(row.get('volume', 0)) if pd.notna(row.get('volume')) else None
                    existing.amount = float(row.get('amount', 0)) if pd.notna(row.get('amount')) else None
                    existing.pe_ttm = float(row.get('pe_ttm')) if pd.notna(row.get('pe_ttm')) else None
                    existing.pb = float(row.get('pb')) if pd.notna(row.get('pb')) else None
                else:
                    # 创建新记录
                    record = IndexData(
                        index_code=self.index_code,
                        date=row['date'],
                        open_price=float(row.get('open', 0)) if pd.notna(row.get('open')) else None,
                        high_price=float(row.get('high', 0)) if pd.notna(row.get('high')) else None,
                        low_price=float(row.get('low', 0)) if pd.notna(row.get('low')) else None,
                        close_price=float(row['close']) if pd.notna(row['close']) else 0,
                        volume=int(row.get('volume', 0)) if pd.notna(row.get('volume')) else None,
                        amount=float(row.get('amount', 0)) if pd.notna(row.get('amount')) else None,
                        pe_ttm=float(row.get('pe_ttm')) if pd.notna(row.get('pe_ttm')) else None,
                        pb=float(row.get('pb')) if pd.notna(row.get('pb')) else None
                    )
                    db.session.add(record)
                
                count += 1
                
                # 每100条提交一次
                if count % 100 == 0:
                    db.session.commit()
                    
            except Exception as e:
                print(f"保存数据失败: {e}")
                db.session.rollback()
                continue
        
        # 最终提交
        try:
            db.session.commit()
        except Exception as e:
            print(f"最终提交失败: {e}")
            db.session.rollback()
        
        return count
    
    def update_data(self):
        """
        更新数据（获取最新数据并保存）
        
        Returns:
            dict: 更新结果信息
        """
        try:
            # 获取数据库中最新的日期
            latest_record = IndexData.query.filter_by(
                index_code=self.index_code
            ).order_by(IndexData.date.desc()).first()
            
            if latest_record:
                # 从最新日期的下一天开始获取
                start_date = latest_record.date + timedelta(days=1)
            else:
                # 如果没有数据，从2005年开始获取
                start_date = datetime(2005, 1, 1)
            
            end_date = datetime.now()
            
            # 如果开始日期大于结束日期，说明数据已是最新
            if start_date > end_date:
                return {
                    'success': True,
                    'message': '数据已是最新',
                    'records_count': 0
                }
            
            # 获取数据
            df = self.fetch_history_data(start_date, end_date)
            
            if df is None or df.empty:
                return {
                    'success': True,
                    'message': '没有新数据需要更新',
                    'records_count': 0
                }
            
            # 保存到数据库
            count = self.save_to_database(df)
            
            # 记录更新日志
            log = DataUpdateLog(
                index_code=self.index_code,
                update_date=datetime.now().date(),
                records_count=count,
                status='success',
                message=f'成功更新 {count} 条记录'
            )
            db.session.add(log)
            db.session.commit()
            
            return {
                'success': True,
                'message': f'成功更新 {count} 条记录',
                'records_count': count
            }
            
        except Exception as e:
            error_msg = str(e)
            print(f"更新数据失败: {error_msg}")
            
            # 记录错误日志
            log = DataUpdateLog(
                index_code=self.index_code,
                update_date=datetime.now().date(),
                records_count=0,
                status='failed',
                message=error_msg
            )
            db.session.add(log)
            db.session.commit()
            
            return {
                'success': False,
                'message': error_msg,
                'records_count': 0
            }
    
    def get_data_from_db(self, start_date=None, end_date=None):
        """
        从数据库获取数据
        
        Args:
            start_date: 开始日期
            end_date: 结束日期
        
        Returns:
            DataFrame: 数据
        """
        query = IndexData.query.filter_by(index_code=self.index_code)
        
        if start_date:
            query = query.filter(IndexData.date >= start_date)
        if end_date:
            query = query.filter(IndexData.date <= end_date)
        
        records = query.order_by(IndexData.date.asc()).all()
        
        if not records:
            return pd.DataFrame()
        
        data = [r.to_dict() for r in records]
        df = pd.DataFrame(data)
        df['date'] = pd.to_datetime(df['date'])
        
        return df
