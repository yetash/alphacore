"""
价值平均策略 - 目标市值增长策略
"""
from .base import BaseStrategy
import config


class ValueAveragingStrategy(BaseStrategy):
    """
    价值平均策略 (Value Averaging)
    
    核心思想：设定目标市值每月固定增长，实际投入金额 = 目标市值 - 当前市值
    
    例如：
    - 第1个月目标市值：1万，当前市值：0，投入：1万
    - 第2个月目标市值：2万，当前市值：1.2万（上涨），投入：0.8万
    - 第3个月目标市值：3万，当前市值：2.5万（上涨），投入：0.5万
    - 第4个月目标市值：4万，当前市值：3.5万（下跌），投入：0.5万
    - 第5个月目标市值：5万，当前市值：4.2万（下跌），投入：0.8万
    
    市场下跌时自动多投，上涨时少投甚至卖出
    """
    
    # 止盈方法名称映射
    STOP_PROFIT_NAMES = {
        'target': '目标止盈',
        'trailing': '移动止盈',
        'pe': '估值止盈'
    }
    
    def __init__(self, monthly_base_amount=config.MONTHLY_BASE_AMOUNT,
                 investment_day=config.INVESTMENT_DAY,
                 target_monthly_growth=config.TARGET_MONTHLY_GROWTH,
                 enable_stop_profit=False,
                 stop_profit_method='target',
                 stop_profit_target=20,
                 trailing_stop_percent=10,
                 stop_profit_pe_high=20):
        # 生成策略名称
        if enable_stop_profit:
            stop_name = self.STOP_PROFIT_NAMES.get(stop_profit_method, '止盈')
            name = f"价值平均策略({stop_name})"
        else:
            name = "价值平均策略"
        
        super().__init__(
            name=name,
            monthly_base_amount=monthly_base_amount,
            investment_day=investment_day,
            enable_stop_profit=enable_stop_profit,
            stop_profit_method=stop_profit_method,
            stop_profit_target=stop_profit_target,
            trailing_stop_percent=trailing_stop_percent,
            stop_profit_pe_high=stop_profit_pe_high
        )
        self.target_monthly_growth = target_monthly_growth
        self.month_count = 0
    
    def calculate_investment_amount(self, date, price, context):
        """
        计算投资金额
        
        只有在定投日才投资
        """
        # 检查是否为定投日
        if not self.is_investment_day(date):
            return 0
        
        self.month_count += 1
        
        total_shares = context.get('total_shares', 0)
        current_market_value = total_shares * price
        
        # 目标市值 = 月份数 × 每月目标增长
        target_value = self.month_count * self.target_monthly_growth
        
        # 需要投入的金额 = 目标市值 - 当前市值
        investment_needed = target_value - current_market_value
        
        # 设置最小和最大投入限制
        min_investment = self.monthly_base_amount * 0.2  # 最少投入20%
        max_investment = self.monthly_base_amount * 3    # 最多投入300%
        
        # 限制投入金额范围
        if investment_needed < min_investment:
            investment_needed = min_investment
        elif investment_needed > max_investment:
            investment_needed = max_investment
        
        return investment_needed
    
    def run_backtest(self, df):
        """
        运行回测，重置月份计数
        """
        self.month_count = 0
        return super().run_backtest(df)
