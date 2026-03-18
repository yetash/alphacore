"""
简化版数据初始化脚本 - 使用东方财富数据源
"""
import requests
import pandas as pd
from datetime import datetime, timedelta
from database.models import db, IndexData, DataUpdateLog
from app import app
import sys


def print_progress(current, total, prefix='进度', bar_length=50):
    """打印进度条"""
    percent = 100 * (current / float(total))
    filled_length = int(bar_length * current // total)
    bar = '█' * filled_length + '-' * (bar_length - filled_length)
    sys.stdout.write(f'\r{prefix} |{bar}| {percent:.1f}%')
    sys.stdout.flush()
    if current == total:
        print()


def fetch_from_eastmoney(index_code="000300", start_date="20050101", end_date=None):
    """从东方财富获取数据"""
    if end_date is None:
        end_date = datetime.now().strftime('%Y%m%d')
    
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        'secid': f"1.{index_code}",
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
        'klt': '101',
        'fqt': '0',
        'beg': start_date,
        'end': end_date,
        'smplmt': '100000',
        'lmt': '1000000'
    }
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    }
    
    print(f"正在从东方财富获取数据...")
    response = requests.get(url, params=params, headers=headers, timeout=60)
    
    if response.status_code != 200:
        print(f"请求失败: {response.status_code}")
        return None
    
    data = response.json()
    
    if not data.get('data') or not data['data'].get('klines'):
        print("未获取到数据")
        return None
    
    klines = data['data']['klines']
    print(f"获取到 {len(klines)} 条原始数据")
    
    # 解析数据
    records = []
    for i, line in enumerate(klines):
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
        print_progress(i + 1, len(klines), prefix='解析进度')
    
    df = pd.DataFrame(records)
    df['date'] = pd.to_datetime(df['date'])
    
    return df


def save_to_database(df, index_code="000300"):
    """保存数据到数据库"""
    if df is None or df.empty:
        return 0
    
    print(f"\n开始保存 {len(df)} 条数据到数据库...")
    
    count = 0
    error_count = 0
    
    with app.app_context():
        for idx, row in df.iterrows():
            try:
                # 检查是否已存在
                existing = IndexData.query.filter_by(
                    index_code=index_code,
                    date=row['date']
                ).first()
                
                if existing:
                    # 更新现有记录
                    existing.open_price = row['open']
                    existing.high_price = row['high']
                    existing.low_price = row['low']
                    existing.close_price = row['close']
                    existing.volume = row['volume']
                    existing.amount = row['amount']
                else:
                    # 创建新记录
                    record = IndexData(
                        index_code=index_code,
                        date=row['date'],
                        open_price=row['open'],
                        high_price=row['high'],
                        low_price=row['low'],
                        close_price=row['close'],
                        volume=row['volume'],
                        amount=row['amount'],
                        pe_ttm=None,  # 东方财富API不直接提供PE
                        pb=None
                    )
                    db.session.add(record)
                
                count += 1
                
                # 每100条提交一次
                if count % 100 == 0:
                    db.session.commit()
                    print_progress(count, len(df), prefix='保存进度')
                    
            except Exception as e:
                error_count += 1
                if error_count <= 3:
                    print(f"\n保存记录失败: {e}")
                db.session.rollback()
                continue
        
        # 最终提交
        try:
            db.session.commit()
            print_progress(len(df), len(df), prefix='保存进度')
        except Exception as e:
            print(f"\n最终提交失败: {e}")
            db.session.rollback()
        
        # 记录更新日志
        try:
            log = DataUpdateLog(
                index_code=index_code,
                update_date=datetime.now().date(),
                records_count=count,
                status='success' if error_count == 0 else 'partial',
                message=f'初始化完成: 成功 {count} 条, 失败 {error_count} 条'
            )
            db.session.add(log)
            db.session.commit()
        except Exception as e:
            print(f"记录日志失败: {e}")
    
    print(f"\n{'='*60}")
    print(f"保存完成!")
    print(f"  成功: {count} 条")
    if error_count > 0:
        print(f"  失败: {error_count} 条")
    print(f"{'='*60}")
    
    return count


def show_summary(index_code="000300"):
    """显示数据摘要"""
    with app.app_context():
        latest = IndexData.query.filter_by(index_code=index_code).order_by(IndexData.date.desc()).first()
        earliest = IndexData.query.filter_by(index_code=index_code).order_by(IndexData.date.asc()).first()
        total_count = IndexData.query.filter_by(index_code=index_code).count()
        
        print(f"\n{'='*60}")
        print("数据摘要:")
        print(f"{'='*60}")
        print(f"  总记录数: {total_count}")
        if earliest and latest:
            print(f"  最早日期: {earliest.date.strftime('%Y-%m-%d')}")
            print(f"  最新日期: {latest.date.strftime('%Y-%m-%d')}")
            print(f"  时间跨度: {(latest.date - earliest.date).days} 天")
            print(f"  最新收盘价: {latest.close_price}")
        print(f"{'='*60}")


def main():
    """主函数"""
    print("="*60)
    print("沪深300数据初始化工具 (东方财富数据源)")
    print("="*60)
    
    # 确保表已创建
    with app.app_context():
        db.create_all()
        print("\n数据库表已创建/确认")
    
    # 获取数据
    df = fetch_from_eastmoney(
        index_code="000300",
        start_date="20050101"
    )
    
    if df is not None:
        # 保存数据
        count = save_to_database(df, "000300")
        
        # 显示摘要
        show_summary("000300")
        
        print("\n✓ 初始化完成!")
        print("\n注意: 东方财富API不直接提供PE/PB数据，")
        print("      估值数据需要在策略回测时单独获取或使用历史平均值")
    else:
        print("\n✗ 初始化失败!")


if __name__ == '__main__':
    main()
