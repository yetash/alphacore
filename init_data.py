"""
带进度显示的初始化数据脚本
"""
import akshare as ak
import pandas as pd
from datetime import datetime, timedelta
from database.models import db, IndexData, DataUpdateLog
from app import app
import config
import sys


def print_progress(current, total, prefix='进度', suffix='完成', bar_length=50):
    """打印进度条"""
    percent = 100 * (current / float(total))
    filled_length = int(bar_length * current // total)
    bar = '█' * filled_length + '-' * (bar_length - filled_length)
    sys.stdout.write(f'\r{prefix} |{bar}| {percent:.1f}% {suffix}')
    sys.stdout.flush()
    if current == total:
        print()


def fetch_with_progress(index_code="000300", start_date="20050101", end_date=None):
    """
    获取历史数据并显示进度
    分年度获取以避免连接超时
    """
    if end_date is None:
        end_date = datetime.now().strftime('%Y%m%d')
    
    print(f"\n开始获取沪深300历史数据...")
    print(f"时间范围: {start_date} 至 {end_date}")
    print("-" * 60)
    
    try:
        # 分年度获取数据，避免一次请求过多数据
        print("正在从AKShare获取数据（分年度获取）...")
        
        all_data = []
        start_year = int(start_date[:4])
        end_year = int(end_date[:4])
        
        for year in range(start_year, end_year + 1):
            year_start = f"{year}0101"
            year_end = f"{year}1231" if year < end_year else end_date
            
            print(f"  获取 {year} 年数据...", end=' ')
            
            max_retries = 3
            year_df = None
            for attempt in range(max_retries):
                try:
                    year_df = ak.index_zh_a_hist(
                        symbol=index_code,
                        period="daily",
                        start_date=year_start,
                        end_date=year_end
                    )
                    if year_df is not None and not year_df.empty:
                        break
                except Exception as e:
                    if attempt < max_retries - 1:
                        import time
                        time.sleep(1)
                    continue
            
            if year_df is not None and not year_df.empty:
                all_data.append(year_df)
                print(f"✓ {len(year_df)} 条")
            else:
                print(f"✗ 失败")
            
            import time
            time.sleep(0.5)  # 避免请求过快
        
        if not all_data:
            print("错误: 未获取到任何数据")
            return None
        
        # 合并所有数据
        df = pd.concat(all_data, ignore_index=True)
        # 去重
        df = df.drop_duplicates(subset=['日期'])
        # 排序
        df = df.sort_values('日期').reset_index(drop=True)
        
        print(f"\n成功获取 {len(df)} 条原始数据")
        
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
        
        # 转换日期格式
        df['date'] = pd.to_datetime(df['date'])
        
        # 尝试获取估值数据
        print("\n正在获取估值数据(PE/PB)...")
        try:
            # 获取PE数据
            pe_df = ak.index_value_hist_funddb(symbol=index_code, indicator="市盈率")
            if pe_df is not None and not pe_df.empty:
                pe_df['date'] = pd.to_datetime(pe_df['日期'])
                pe_df['pe'] = pd.to_numeric(pe_df['市盈率'], errors='coerce')
                df = df.merge(pe_df[['date', 'pe']], on='date', how='left')
                df['pe_ttm'] = df['pe']
                print(f"  ✓ PE数据获取成功")
            else:
                print(f"  ⚠ PE数据获取失败，将使用空值")
                df['pe_ttm'] = None
        except Exception as e:
            print(f"  ⚠ PE数据获取失败: {e}")
            df['pe_ttm'] = None
        
        try:
            # 获取PB数据
            pb_df = ak.index_value_hist_funddb(symbol=index_code, indicator="市净率")
            if pb_df is not None and not pb_df.empty:
                pb_df['date'] = pd.to_datetime(pb_df['日期'])
                pb_df['pb'] = pd.to_numeric(pb_df['市净率'], errors='coerce')
                df = df.merge(pb_df[['date', 'pb']], on='date', how='left')
                print(f"  ✓ PB数据获取成功")
            else:
                print(f"  ⚠ PB数据获取失败，将使用空值")
                df['pb'] = None
        except Exception as e:
            print(f"  ⚠ PB数据获取失败: {e}")
            df['pb'] = None
        
        return df
        
    except Exception as e:
        print(f"\n错误: 获取数据失败 - {e}")
        return None


def save_with_progress(df, index_code="000300"):
    """
    保存数据到数据库并显示进度
    """
    if df is None or df.empty:
        print("没有数据需要保存")
        return 0
    
    total = len(df)
    print(f"\n开始保存数据到数据库...")
    print(f"总计 {total} 条记录")
    print("-" * 60)
    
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
                        index_code=index_code,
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
                
                # 每10条更新一次进度
                if count % 10 == 0 or count == total:
                    print_progress(count, total, prefix='保存进度', suffix=f'({count}/{total})')
                    
            except Exception as e:
                error_count += 1
                if error_count <= 5:  # 只显示前5个错误
                    print(f"\n  保存记录失败: {e}")
                db.session.rollback()
                continue
        
        # 最终提交
        try:
            db.session.commit()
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


def show_data_summary():
    """显示数据摘要"""
    with app.app_context():
        # 获取最新数据
        latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
        earliest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.asc()).first()
        total_count = IndexData.query.filter_by(index_code=config.INDEX_CODE).count()
        
        print(f"\n{'='*60}")
        print("数据摘要:")
        print(f"{'='*60}")
        print(f"  总记录数: {total_count}")
        if earliest and latest:
            print(f"  最早日期: {earliest.date.strftime('%Y-%m-%d')}")
            print(f"  最新日期: {latest.date.strftime('%Y-%m-%d')}")
            print(f"  时间跨度: {(latest.date - earliest.date).days} 天")
            print(f"  最新收盘价: {latest.close_price}")
            print(f"  最新PE: {latest.pe_ttm if latest.pe_ttm else 'N/A'}")
            print(f"  最新PB: {latest.pb if latest.pb else 'N/A'}")
        print(f"{'='*60}")


def main():
    """主函数"""
    print("="*60)
    print("沪深300数据初始化工具")
    print("="*60)
    
    # 确认操作
    print("\n此操作将获取沪深300从2005年至今的所有历史数据")
    print("数据量较大，可能需要几分钟时间")
    print("\n开始初始化...")
    
    # 确保表已创建
    with app.app_context():
        db.create_all()
        print("\n数据库表已创建/确认")
    
    # 获取数据
    df = fetch_with_progress(
        index_code=config.INDEX_CODE,
        start_date="20050101"
    )
    
    if df is not None:
        # 保存数据
        count = save_with_progress(df, config.INDEX_CODE)
        
        # 显示摘要
        show_data_summary()
        
        print("\n✓ 初始化完成!")
    else:
        print("\n✗ 初始化失败!")


if __name__ == '__main__':
    main()
