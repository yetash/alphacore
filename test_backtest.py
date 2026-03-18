"""
回测分析脚本 - 分析为什么止盈策略收益率变化
"""
from app import app
from database.models import db, IndexData
from strategies import FixedAmountStrategy, ValueAveragingStrategy, MAStrategy
from analysis.calculator import StrategyCalculator
from datetime import datetime
import pandas as pd

def analyze_strategy(name, strategy, df):
    """分析单个策略的详细情况"""
    records = strategy.run_backtest(df)
    summary = strategy.get_summary()
    
    print(f"\n{'='*60}")
    print(f"策略: {name}")
    print(f"{'='*60}")
    
    # 基础数据
    print(f"\n【基础数据】")
    print(f"  投资次数: {summary['investment_count']}")
    print(f"  回测年数: {summary['years']:.2f}年")
    
    # 资金情况
    print(f"\n【资金情况】")
    print(f"  总投入: {summary['total_investment']:,.2f} 元")
    print(f"  最终市值: {summary['final_value']:,.2f} 元")
    print(f"  总收益: {summary['total_return']:,.2f} 元")
    print(f"  总收益率: {summary['return_rate']:.2f}%")
    print(f"  年化收益率: {summary['annualized_return']:.2f}%")
    print(f"  最大回撤: {summary['max_drawdown']:.2f}%")
    
    # 止盈情况
    if summary.get('stop_profit_enabled'):
        print(f"\n【止盈情况】")
        print(f"  止盈轮次: {summary['stop_profit_count']}")
        print(f"  已实现盈利: {summary['total_realized_profit']:,.2f} 元")
        
        # 详细分析
        unrealized = summary['final_value'] - summary['total_realized_profit'] - (summary['total_investment'] - summary['total_realized_profit'])
        print(f"\n【收益构成分析】")
        print(f"  已实现盈利（已落袋）: {summary['total_realized_profit']:,.2f} 元")
        print(f"  当前持仓浮盈: {unrealized:,.2f} 元")
        print(f"  总收益: {summary['total_realized_profit'] + unrealized:,.2f} 元")
        
        # 每次止盈详情
        if summary.get('stop_profit_details'):
            print(f"\n【止盈详情 - 前5次】")
            for detail in summary['stop_profit_details'][:5]:
                print(f"  第{detail['round']:2d}轮: {detail['date']}, 收益率{detail['return_rate']:5.1f}%, 盈利{detail['realized_profit']:10,.2f}元")
    
    return summary

def main():
    with app.app_context():
        # 获取数据
        print("正在加载数据...")
        records = IndexData.query.filter(
            IndexData.index_code == '000300',
            IndexData.date >= datetime(2015, 1, 1)
        ).order_by(IndexData.date.asc()).all()
        
        print(f"数据条数: {len(records)}")
        
        data = [r.to_dict() for r in records]
        df = pd.DataFrame(data)
        df['date'] = pd.to_datetime(df['date'])
        df['close'] = df['close_price']
        # 确保数值类型正确
        df['pe_ttm'] = pd.to_numeric(df['pe_ttm'], errors='coerce')
        df['pb'] = pd.to_numeric(df['pb'], errors='coerce')
        
        # 运行三种策略对比
        results = []
        
        # 1. 无止盈
        s1 = FixedAmountStrategy(enable_stop_profit=False)
        s1.name = '定期不定额-无止盈'
        r1 = analyze_strategy('定期不定额-无止盈', s1, df)
        results.append(('无止盈', r1))
        
        # 2. 目标止盈
        s2 = FixedAmountStrategy(enable_stop_profit=True, 
                                  stop_profit_method='target', 
                                  stop_profit_target=20)
        s2.name = '定期不定额-目标止盈20%'
        r2 = analyze_strategy('定期不定额-目标止盈20%', s2, df)
        results.append(('目标止盈20%', r2))
        
        # 3. 移动止盈
        s3 = FixedAmountStrategy(enable_stop_profit=True, 
                                  stop_profit_method='trailing', 
                                  stop_profit_target=20, 
                                  trailing_stop_percent=10)
        s3.name = '定期不定额-移动止盈'
        r3 = analyze_strategy('定期不定额-移动止盈', s3, df)
        results.append(('移动止盈', r3))
        
        # 对比分析
        print(f"\n{'='*60}")
        print("【对比分析】")
        print(f"{'='*60}")
        
        base_return = results[0][1]['return_rate']
        print(f"\n基准（无止盈）收益率: {base_return:.2f}%")
        
        for name, result in results[1:]:
            diff = result['return_rate'] - base_return
            print(f"\n{name}:")
            print(f"  收益率: {result['return_rate']:.2f}% ({diff:+.2f}%)")
            print(f"  止盈次数: {result['stop_profit_count']}")
            print(f"  已实现盈利: {result['total_realized_profit']:,.2f}元")
            
            if diff > 0:
                print(f"  结论: 止盈策略跑赢基准 {diff:.2f}个百分点")
            else:
                print(f"  结论: 止盈策略跑输基准 {abs(diff):.2f}个百分点")
                print(f"  原因分析: 过早止盈导致错过了后续的上涨行情")

if __name__ == '__main__':
    main()
