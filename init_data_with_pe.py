"""
初始化数据脚本 - 获取包含PE_TTM/PB估值的沪深300历史数据
"""
from app import app
from data.fetcher import IndexDataFetcher

with app.app_context():
    fetcher = IndexDataFetcher('000300')
    
    print('开始获取沪深300历史数据（包含PE_TTM/PB）...')
    df = fetcher.fetch_history_data(start_date='20050101')
    
    if df is not None and not df.empty:
        print(f'\n获取到 {len(df)} 条数据')
        pe_count = df['pe_ttm'].notna().sum()
        pb_count = df['pb'].notna().sum() if 'pb' in df.columns else 0
        print(f'PE_TTM数据覆盖: {pe_count}/{len(df)} 条')
        print(f'PB数据覆盖: {pb_count}/{len(df)} 条')
        
        # 显示数据列
        print(f'\n数据列: {df.columns.tolist()}')
        
        print('\n前5条数据:')
        cols = ['date', 'close', 'pe_ttm', 'pb']
        available_cols = [c for c in cols if c in df.columns]
        print(df[available_cols].head())
        
        print('\n后5条数据:')
        print(df[available_cols].tail())
        
        # 保存到数据库
        print('\n保存到数据库...')
        count = fetcher.save_to_database(df)
        print(f'保存了 {count} 条记录')
    else:
        print('获取数据失败')
