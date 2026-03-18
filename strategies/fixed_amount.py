"""
定期不定额策略 - 根据估值调整投入金额
"""
from .base import BaseStrategy
import config
import pandas as pd


class FixedAmountStrategy(BaseStrategy):
    """
    定期不定额策略
    
    每月固定日期投入，但根据沪深300的PE估值调整投入金额：
    - PE < 12 (低估): 投入 1.5倍基准金额
    - 12 <= PE <= 18 (正常): 投入基准金额
    - PE > 18 (高估): 投入 0.5倍基准金额
    
    支持止盈功能
    """
    
    # 止盈方法名称映射
    STOP_PROFIT_NAMES = {
        'target': '目标止盈',
        'trailing': '移动止盈',
        'pe': '估值止盈'
    }
    
    def __init__(self, monthly_base_amount=config.MONTHLY_BASE_AMOUNT, 
                 investment_day=config.INVESTMENT_DAY,
                 pe_low=config.VALUATION_LOW,
                 pe_high=config.VALUATION_HIGH,
                 multiplier_low=config.VALUATION_MULTIPLIER_LOW,
                 multiplier_high=config.VALUATION_MULTIPLIER_HIGH,
                 enable_stop_profit=False,
                 stop_profit_method='target',
                 stop_profit_target=20,
                 trailing_stop_percent=10,
                 stop_profit_pe_high=20):
        # 生成策略名称
        if enable_stop_profit:
            stop_name = self.STOP_PROFIT_NAMES.get(stop_profit_method, '止盈')
            name = f"定期不定额策略({stop_name})"
        else:
            name = "定期不定额策略"
        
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
        self.pe_low = pe_low
        self.pe_high = pe_high
        self.multiplier_low = multiplier_low
        self.multiplier_high = multiplier_high
    
    def calculate_investment_amount(self, date, price, context):
        """
        计算投资金额
        
        只有在定投日才投资，根据PE调整金额
        """
        # 检查是否为定投日
        if not self.is_investment_day(date):
            return 0
        
        pe = context.get('pe_ttm')
        
        # 如果没有PE数据（None或NaN），使用基准金额
        if pe is None or (isinstance(pe, float) and pd.isna(pe)):
            return self.monthly_base_amount
        
        # 根据PE确定投入倍数
        if pe < self.pe_low:
            # 低估
            multiplier = self.multiplier_low
        elif pe > self.pe_high:
            # 高估
            multiplier = self.multiplier_high
        else:
            # 正常估值，线性插值
            # PE在12-18之间时，倍数从1.5线性降到0.5
            multiplier = self.multiplier_low - (pe - self.pe_low) / (self.pe_high - self.pe_low) * (self.multiplier_low - self.multiplier_high)
        
        return self.monthly_base_amount * multiplier
    
    def get_valuation_status(self, pe):
        """
        获取估值状态描述
        
        Args:
            pe: 市盈率
        
        Returns:
            str: 估值状态
        """
        if pe is None:
            return "未知"
        elif pe < self.pe_low:
            return "低估"
        elif pe > self.pe_high:
            return "高估"
        else:
            return "正常"
