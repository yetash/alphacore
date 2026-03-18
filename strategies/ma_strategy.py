"""
均线策略 - 根据价格与均线的偏离度调整投入金额
"""
from .base import BaseStrategy
import config
import pandas as pd


class MAStrategy(BaseStrategy):
    """
    均线策略
    
    以250日均线为基准，根据价格与均线的偏离度调整投入金额：
    - 价格低于均线时多投（市场相对便宜）
    - 价格高于均线时少投（市场相对贵）
    
    偏离度 = (当前价格 - 均线价格) / 均线价格
    
    投入倍数 = 1 - 偏离度 × 调整系数
    - 偏离度为负（价格低于均线）：倍数 > 1，多投
    - 偏离度为正（价格高于均线）：倍数 < 1，少投
    """
    
    # 止盈方法名称映射
    STOP_PROFIT_NAMES = {
        'target': '目标止盈',
        'trailing': '移动止盈',
        'pe': '估值止盈'
    }
    
    def __init__(self, monthly_base_amount=config.MONTHLY_BASE_AMOUNT,
                 investment_day=config.INVESTMENT_DAY,
                 ma_period=config.MA_PERIOD,
                 deviation_threshold=config.MA_DEVIATION_THRESHOLD,
                 enable_stop_profit=False,
                 stop_profit_method='target',
                 stop_profit_target=20,
                 trailing_stop_percent=10,
                 stop_profit_pe_high=20,
                 custom_name=None):
        # 生成策略名称
        if custom_name:
            name = custom_name
        elif enable_stop_profit:
            stop_name = self.STOP_PROFIT_NAMES.get(stop_profit_method, '止盈')
            name = f"均线策略({stop_name})"
        else:
            name = "均线策略"
        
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
        self.ma_period = ma_period
        self.deviation_threshold = deviation_threshold
    
    def calculate_investment_amount(self, date, price, context):
        """
        计算投资金额
        
        只有在定投日才投资
        """
        # 检查是否为定投日
        if not self.is_investment_day(date):
            return 0
        
        history = context.get('history')
        
        # 如果历史数据不足，使用基准金额
        if history is None or len(history) < self.ma_period:
            return self.monthly_base_amount
        
        # 计算均线
        ma_price = history['close'].tail(self.ma_period).mean()
        
        # 计算偏离度
        deviation = (price - ma_price) / ma_price if ma_price > 0 else 0
        
        # 限制偏离度范围
        deviation = max(-self.deviation_threshold, min(self.deviation_threshold, deviation))
        
        # 计算投入倍数
        # 偏离度为-threshold时，倍数为1.5
        # 偏离度为+threshold时，倍数为0.5
        multiplier = 1 - deviation / self.deviation_threshold * 0.5
        
        # 限制倍数范围
        multiplier = max(0.3, min(2.0, multiplier))
        
        return self.monthly_base_amount * multiplier
    
    def get_ma_info(self, df, current_idx):
        """
        获取均线信息
        
        Args:
            df: 历史数据DataFrame
            current_idx: 当前索引
        
        Returns:
            dict: 均线信息
        """
        if current_idx < self.ma_period:
            return None
        
        history = df.iloc[:current_idx+1]
        ma_price = history['close'].tail(self.ma_period).mean()
        current_price = df.iloc[current_idx]['close']
        deviation = (current_price - ma_price) / ma_price
        
        return {
            'ma_price': ma_price,
            'current_price': current_price,
            'deviation': deviation,
            'deviation_pct': deviation * 100
        }
