"""
定投策略基类
"""
from abc import ABC, abstractmethod
from datetime import datetime
import pandas as pd
import numpy as np


class BaseStrategy(ABC):
    """定投策略基类"""
    
    def __init__(self, name, monthly_base_amount=10000, investment_day=1,
                 enable_stop_profit=False, stop_profit_method='target',
                 stop_profit_target=20, trailing_stop_percent=10,
                 stop_profit_pe_high=20):
        """
        初始化策略
        
        Args:
            name: 策略名称
            monthly_base_amount: 每月基础投入金额
            investment_day: 每月定投日
            enable_stop_profit: 是否启用止盈
            stop_profit_method: 止盈方法 ('target'=目标收益率, 'trailing'=移动止盈, 'pe'=估值止盈)
            stop_profit_target: 目标收益率(%)
            trailing_stop_percent: 移动止盈回撤比例(%)
            stop_profit_pe_high: 估值止盈PE阈值
        """
        self.name = name
        self.monthly_base_amount = monthly_base_amount
        self.investment_day = investment_day
        self.records = []  # 投资记录
        
        # 止盈参数
        self.enable_stop_profit = enable_stop_profit
        self.stop_profit_method = stop_profit_method
        self.stop_profit_target = stop_profit_target
        self.trailing_stop_percent = trailing_stop_percent
        self.stop_profit_pe_high = stop_profit_pe_high
        
        # 止盈状态
        self.stop_profit_triggered = False
        self.stop_profit_date = None
        self.max_return_rate = 0  # 用于移动止盈
        self.total_shares_after_stop = 0  # 止盈后剩余份额
        self.stop_profit_records = []  # 止盈记录
    
    @abstractmethod
    def calculate_investment_amount(self, date, price, context):
        """
        计算投资金额
        
        Args:
            date: 当前日期
            price: 当前价格
            context: 上下文信息（包含历史数据、当前持仓等）
        
        Returns:
            float: 投资金额（0表示不投资）
        """
        pass
    
    def is_investment_day(self, date):
        """
        判断是否为定投日
        
        Args:
            date: 日期
        
        Returns:
            bool: 是否为定投日
        """
        return date.day == self.investment_day
    
    def run_backtest(self, df):
        """
        运行回测（支持多轮定投-止盈循环）
        
        Args:
            df: DataFrame包含历史数据，必须包含date和close列
        
        Returns:
            list: 投资记录列表
        """
        self.records = []
        self.stop_profit_records = []
        
        # 当前轮次状态
        total_shares = 0
        total_cost = 0
        total_cash_invested = 0  # 累计投入的现金（不会因止盈减少）
        current_round_investment = 0  # 当前轮次累计投入
        current_round_start_date = None
        round_number = 1
        
        # 止盈状态
        stop_profit_triggered = False
        max_return_rate = 0
        
        for idx, row in df.iterrows():
            date = row['date']
            price = row['close']
            pe_ttm = row.get('pe_ttm')
            
            # 计算当前市值和收益率
            current_market_value = total_shares * price
            current_return_rate = 0
            if total_cost > 0:
                current_return_rate = (current_market_value - total_cost) / total_cost * 100
            
            # 更新最大收益率（用于移动止盈）
            if current_return_rate > max_return_rate:
                max_return_rate = current_return_rate
            
            # 检查是否触发止盈（多轮循环）
            if self.enable_stop_profit and total_cost > 0:
                should_stop, stop_reason = self._check_stop_profit(
                    date, price, current_return_rate, pe_ttm, max_return_rate, context
                )
                
                if should_stop:
                    # 执行止盈
                    self._execute_stop_profit(
                        date, price, total_shares, total_cost, current_market_value, 
                        stop_reason, round_number
                    )
                    
                    # 止盈后重置状态，开始新一轮定投
                    sell_ratio = 0.5  # 卖出50%
                    shares_sold = total_shares * sell_ratio
                    total_shares = total_shares - shares_sold
                    
                    # 保留的成本按比例计算，实现"落袋为安"
                    realized_profit = current_market_value * sell_ratio - total_cost * sell_ratio
                    total_cost = total_cost * (1 - sell_ratio)
                    
                    # 重置新一轮状态
                    current_round_investment = 0
                    current_round_start_date = date
                    max_return_rate = 0
                    round_number += 1
                    stop_profit_triggered = True
            
            # 记录本轮开始日期
            if current_round_start_date is None and total_cost == 0:
                current_round_start_date = date
            
            # 构建上下文
            context = {
                'current_idx': idx,
                'total_shares': total_shares,
                'total_cost': total_cost,
                'history': df.iloc[:idx+1],
                'pe_ttm': pe_ttm,
                'pb': row.get('pb'),
                'round_number': round_number,
                'current_round_investment': current_round_investment
            }
            
            # 计算投资金额
            investment_amount = self.calculate_investment_amount(date, price, context)
            
            if investment_amount > 0:
                # 计算购买的份额
                shares_bought = investment_amount / price
                total_shares += shares_bought
                total_cost += investment_amount
                total_cash_invested += investment_amount  # 累计现金投入
                current_round_investment += investment_amount
                
                # 计算当前市值和收益
                market_value = total_shares * price
                profit_loss = market_value - total_cost
                return_rate = (profit_loss / total_cost) * 100 if total_cost > 0 else 0
                
                record = {
                    'date': date,
                    'price': price,
                    'investment_amount': investment_amount,
                    'shares_bought': shares_bought,
                    'total_shares': total_shares,
                    'total_cost': total_cost,
                    'total_cash_invested': total_cash_invested,  # 累计现金投入
                    'market_value': market_value,
                    'profit_loss': profit_loss,
                    'return_rate': return_rate,
                    'pe_ttm': pe_ttm,
                    'round_number': round_number,
                    'current_round_investment': current_round_investment
                }
                self.records.append(record)
        
        return self.records
    
    def _check_stop_profit(self, date, price, current_return_rate, pe_ttm, max_return_rate, context=None):
        """
        检查是否触发止盈
        
        支持多种止盈方法：
        - target: 目标收益率止盈
        - trailing: 移动止盈（从最高点回撤）
        - pe: 估值止盈
        - combined: 组合止盈
        - tiered: 分阶段止盈（20%/25%/30%分别止盈）
        - volatility: 波动率自适应止盈
        - time: 时间衰减止盈（持有时间越长，止盈阈值越低）
        
        Returns:
            (bool, str): (是否止盈, 止盈原因)
        """
        if self.stop_profit_method == 'target':
            # 目标收益率止盈
            if current_return_rate >= self.stop_profit_target:
                return True, f"达到目标收益率 {current_return_rate:.1f}%"
                
        elif self.stop_profit_method == 'trailing':
            # 移动止盈：从最高点回撤一定比例
            if max_return_rate > self.stop_profit_target:
                drawdown_from_peak = max_return_rate - current_return_rate
                if drawdown_from_peak >= self.trailing_stop_percent:
                    return True, f"移动止盈触发，从最高点 {max_return_rate:.1f}% 回撤 {drawdown_from_peak:.1f}%"
                    
        elif self.stop_profit_method == 'pe':
            # 估值止盈：PE过高时止盈
            if pe_ttm and pe_ttm >= self.stop_profit_pe_high:
                return True, f"PE估值过高 ({pe_ttm:.1f})"
                
        elif self.stop_profit_method == 'combined':
            # 组合止盈：目标收益率或估值止盈
            if current_return_rate >= self.stop_profit_target:
                return True, f"达到目标收益率 {current_return_rate:.1f}%"
            if pe_ttm and pe_ttm >= self.stop_profit_pe_high:
                return True, f"PE估值过高 ({pe_ttm:.1f})"
                
        elif self.stop_profit_method == 'tiered':
            # 分阶段止盈：不同收益率阶段，不同止盈策略
            return self._check_tiered_stop_profit(date, current_return_rate, max_return_rate)
            
        elif self.stop_profit_method == 'volatility':
            # 波动率自适应止盈：根据市场波动率动态调整回撤阈值
            return self._check_volatility_stop_profit(date, current_return_rate, max_return_rate, context)
            
        elif self.stop_profit_method == 'time':
            # 时间衰减止盈：持有时间越长，止盈阈值越宽松
            return self._check_time_decay_stop_profit(date, current_return_rate, max_return_rate, context)
        
        return False, ""
    
    def _check_tiered_stop_profit(self, date, current_return_rate, max_return_rate):
        """
        分阶段止盈策略
        
        不同收益阶段采用不同的止盈阈值：
        - 20%-25%：回撤5%止盈（保护早期利润）
        - 25%-30%：回撤7%止盈（平衡）
        - 30%+：回撤10%止盈（让利润奔跑）
        
        Returns:
            (bool, str): (是否止盈, 止盈原因)
        """
        if max_return_rate < 20:
            return False, ""
        
        # 根据收益阶段确定回撤阈值
        if max_return_rate < 25:
            threshold = 5  # 早期利润，严格保护
            stage = "20-25%阶段"
        elif max_return_rate < 30:
            threshold = 7  # 中期利润，适度宽松
            stage = "25-30%阶段"
        else:
            threshold = 10  # 高利润，允许更大回撤
            stage = "30%+阶段"
        
        drawdown = max_return_rate - current_return_rate
        if drawdown >= threshold:
            return True, f"分阶段止盈触发({stage})，从最高点{max_return_rate:.1f}%回撤{drawdown:.1f}%"
        
        return False, ""
    
    def _check_volatility_stop_profit(self, date, current_return_rate, max_return_rate, context):
        """
        波动率自适应止盈
        
        根据近期市场波动率动态调整回撤阈值：
        - 高波动市场：放宽回撤阈值（避免被震荡洗出）
        - 低波动市场：收紧回撤阈值（及时锁定利润）
        
        Returns:
            (bool, str): (是否止盈, 止盈原因)
        """
        if max_return_rate < 20:
            return False, ""
        
        # 计算近期波动率（需要历史数据）
        volatility = self._calculate_recent_volatility(context)
        
        # 根据波动率调整回撤阈值
        # 基础阈值10%，根据波动率调整
        base_threshold = 10
        adjusted_threshold = base_threshold * (1 + volatility * 2)  # 波动率越高，阈值越大
        adjusted_threshold = max(5, min(20, adjusted_threshold))  # 限制在5%-20%之间
        
        drawdown = max_return_rate - current_return_rate
        if drawdown >= adjusted_threshold:
            return True, f"波动率自适应止盈触发(波动率{volatility:.1%})，从最高点{max_return_rate:.1f}%回撤{drawdown:.1f}%"
        
        return False, ""
    
    def _check_time_decay_stop_profit(self, date, current_return_rate, max_return_rate, context):
        """
        时间衰减止盈
        
        持有时间越长，止盈阈值越宽松，让长期持有者享受更大收益：
        - 持有<1年：回撤8%止盈
        - 持有1-2年：回撤10%止盈
        - 持有2-3年：回撤12%止盈
        - 持有>3年：回撤15%止盈
        
        Returns:
            (bool, str): (是否止盈, 止盈原因)
        """
        if max_return_rate < 20:
            return False, ""
        
        # 计算本轮持有时间
        holding_days = self._calculate_holding_days(context)
        holding_years = holding_days / 365
        
        # 根据持有时间确定阈值
        if holding_years < 1:
            threshold = 8
            stage = "<1年"
        elif holding_years < 2:
            threshold = 10
            stage = "1-2年"
        elif holding_years < 3:
            threshold = 12
            stage = "2-3年"
        else:
            threshold = 15
            stage = ">3年"
        
        drawdown = max_return_rate - current_return_rate
        if drawdown >= threshold:
            return True, f"时间衰减止盈触发(持有{stage})，从最高点{max_return_rate:.1f}%回撤{drawdown:.1f}%"
        
        return False, ""
    
    def _calculate_recent_volatility(self, context):
        """计算近期波动率"""
        if not context or 'history' not in context:
            return 0.2  # 默认20%波动率
        
        history = context['history']
        if len(history) < 20:
            return 0.2
        
        # 计算最近20天的收益率标准差
        recent_prices = history['close'].tail(20)
        returns = recent_prices.pct_change().dropna()
        volatility = returns.std() * np.sqrt(252)  # 年化波动率
        
        return volatility
    
    def _calculate_holding_days(self, context):
        """计算本轮持有天数"""
        if not self.stop_profit_records:
            # 第一轮，从第一次定投开始
            if self.records:
                first_date = self.records[0]['date']
                if isinstance(first_date, str):
                    first_date = datetime.strptime(first_date, '%Y-%m-%d')
                return (datetime.now() - first_date).days
        else:
            # 从上一轮止盈后开始
            last_stop_date = self.stop_profit_records[-1]['date']
            if isinstance(last_stop_date, str):
                last_stop_date = datetime.strptime(last_stop_date, '%Y-%m-%d')
            return (datetime.now() - last_stop_date).days
        
        return 0
    
    def _execute_stop_profit(self, date, price, total_shares, total_cost, market_value, reason, round_number):
        """执行止盈操作"""
        profit = market_value - total_cost
        return_rate = (profit / total_cost) * 100 if total_cost > 0 else 0
        
        # 计算卖出的50%仓位的实际盈利
        sell_ratio = 0.5
        shares_sold = total_shares * sell_ratio
        market_value_sold = market_value * sell_ratio
        cost_sold = total_cost * sell_ratio
        realized_profit = market_value_sold - cost_sold
        
        stop_record = {
            'date': date,
            'price': price,
            'round_number': round_number,
            'total_shares': total_shares,
            'shares_sold': shares_sold,
            'total_cost': total_cost,
            'market_value': market_value,
            'market_value_sold': market_value_sold,
            'realized_profit': realized_profit,
            'return_rate': return_rate,
            'reason': reason
        }
        self.stop_profit_records.append(stop_record)
        print(f"  [止盈-第{round_number}轮] {date.strftime('%Y-%m-%d')}: {reason}")
        print(f"    卖出50%仓位: {shares_sold:.2f}份, 实现盈利: {realized_profit:.2f}元")
    
    def get_summary(self):
        """
        获取策略回测摘要
        
        提供多种收益率计算方式，便于全面评估策略表现：
        1. 净投入收益率：基于实际掏出的钱计算（适合评估资金效率）
        2. 总成本收益率：基于累计投入计算（适合评估策略绝对表现）
        3. 内部收益率(IRR)：考虑时间价值的年化收益（最科学的指标）
        
        Returns:
            dict: 摘要信息
        """
        if not self.records:
            return None
        
        first_record = self.records[0]
        last_record = self.records[-1]
        
        # 累计定投金额（每次定投的总和）
        total_cash_invested = last_record.get('total_cash_invested', last_record['total_cost'])
        
        # 当前持仓市值
        final_value = last_record['market_value']
        
        # 当前持仓成本（实际还套在里面的钱）
        current_cost = last_record['total_cost']
        
        # 计算止盈回收金额（卖出的市值，可用于后续定投）
        total_cashed_out = 0
        total_realized_profit = 0
        if self.stop_profit_records:
            total_cashed_out = sum(r['market_value_sold'] for r in self.stop_profit_records)
            total_realized_profit = sum(r['realized_profit'] for r in self.stop_profit_records)
        
        # 计算时间
        start_date = first_record['date']
        end_date = last_record['date']
        if isinstance(start_date, str):
            start_date = datetime.strptime(start_date, '%Y-%m-%d')
        if isinstance(end_date, str):
            end_date = datetime.strptime(end_date, '%Y-%m-%d')
        
        years = (end_date - start_date).days / 365.25
        
        # ==================== 收益率计算方式 ====================
        
        # 核心数据：
        # - 累计定投金额：每次买入的总和
        # - 止盈回收金额：卖出时回收的总金额（本金+盈利）
        # - 已实现盈利：卖出时真正落袋的盈利部分
        # - 当前持仓市值：现在还持有的份额的市值
        
        # 最终总资产 = 当前市值 + 已实现盈利（已落袋的钱也是资产）
        total_assets = final_value + total_realized_profit
        
        # 方式1：时间加权平均投入收益率（用户建议的方法）
        # 计算逻辑：按时间加权的平均投入成本
        # 类似于基金的"净值"概念，考虑资金的时间价值
        time_weighted_investment = self._calculate_time_weighted_investment()
        
        if time_weighted_investment > 0:
            tw_return_rate = ((total_assets - time_weighted_investment) / time_weighted_investment) * 100
            tw_annualized = ((total_assets / time_weighted_investment) ** (1/years) - 1) * 100 if years > 0 else 0
        else:
            tw_return_rate = 0
            tw_annualized = 0
        
        # 方式2：净现金投入收益率
        net_cash_invested = total_cash_invested - total_cashed_out
        if net_cash_invested <= 0:
            net_cash_invested = 0
        
        if net_cash_invested > 0:
            net_cash_return_rate = ((total_assets - net_cash_invested) / net_cash_invested) * 100
            net_cash_annualized = ((total_assets / net_cash_invested) ** (1/years) - 1) * 100 if years > 0 else 0
        else:
            net_cash_return_rate = float('inf')
            net_cash_annualized = 0
        
        # 方式3：总成本收益率
        if total_cash_invested > 0:
            total_cost_return_rate = ((total_assets - total_cash_invested) / total_cash_invested) * 100
            total_cost_annualized = ((total_assets / total_cash_invested) ** (1/years) - 1) * 100 if years > 0 else 0
        else:
            total_cost_return_rate = 0
            total_cost_annualized = 0
        
        # 方式4：内部收益率(IRR)
        irr_annualized = self._calculate_irr()
        
        # 计算最大回撤
        max_drawdown = self._calculate_max_drawdown()
        
        summary = {
            'strategy_name': self.name,
            'start_date': first_record['date'],
            'end_date': last_record['date'],
            'years': years,
            'investment_count': len(self.records),
            
            # 资金数据
            'total_cash_invested': total_cash_invested,  # 累计定投金额
            'total_cashed_out': total_cashed_out,  # 止盈回收金额
            'current_cost': current_cost,  # 当前持仓成本
            'final_value': final_value,  # 当前持仓市值
            'total_realized_profit': total_realized_profit,  # 已实现盈利
            'total_assets': total_assets,  # 总资产（市值+已实现盈利）
            
            # 收益率指标 - 多种计算方式
            # 方式1：时间加权平均投入收益率（用户建议，最科学）⭐
            'time_weighted_investment': time_weighted_investment,
            'time_weighted_return_rate': tw_return_rate,
            'time_weighted_annualized_return': tw_annualized,
            
            # 方式2：净现金投入收益率
            'net_cash_invested': net_cash_invested,
            'net_cash_return_rate': net_cash_return_rate,
            'net_cash_annualized_return': net_cash_annualized,
            
            # 方式3：总成本收益率
            'total_cost_return_rate': total_cost_return_rate,
            'total_cost_annualized_return': total_cost_annualized,
            
            # 方式4：IRR
            'irr_annualized_return': irr_annualized,
            
            # 风险指标
            'max_drawdown': max_drawdown,
            
            # 兼容性字段（默认使用时间加权指标，最科学）
            'total_investment': time_weighted_investment,
            'total_return': total_assets - time_weighted_investment,
            'return_rate': tw_return_rate,
            'annualized_return': tw_annualized,
        }
        
        # 添加止盈信息
        if self.enable_stop_profit:
            summary['stop_profit_enabled'] = True
            summary['stop_profit_method'] = self.stop_profit_method
            summary['stop_profit_count'] = len(self.stop_profit_records)
            
            # 统计多轮止盈数据
            if self.stop_profit_records:
                avg_return_rate = sum(r['return_rate'] for r in self.stop_profit_records) / len(self.stop_profit_records)
                
                summary['avg_stop_profit_return_rate'] = avg_return_rate
                summary['stop_profit_details'] = [
                    {
                        'round': r['round_number'],
                        'date': r['date'].strftime('%Y-%m-%d') if hasattr(r['date'], 'strftime') else str(r['date']),
                        'return_rate': r['return_rate'],
                        'realized_profit': r['realized_profit'],
                        'reason': r['reason']
                    }
                    for r in self.stop_profit_records
                ]
                
                # 预测分析
                prediction = self._predict_next_round()
                if prediction:
                    summary['prediction'] = prediction
        
        return summary
    
    def _calculate_time_weighted_investment(self):
        """
        计算时间加权平均投入金额
        
        用户建议的方法：按时间加权的平均投入成本
        公式：时间加权投入 = Σ(每次投入金额 × 投入天数权重)
        其中，投入天数权重 = 该笔投入距离结束的天数 / 总天数
        
        这个指标反映了资金的时间价值，越早投入的资金权重越高
        
        Returns:
            float: 时间加权平均投入金额
        """
        if not self.records:
            return 0
        
        # 获取开始和结束日期
        start_date = self.records[0]['date']
        end_date = self.records[-1]['date']
        
        if isinstance(start_date, str):
            start_date = datetime.strptime(start_date, '%Y-%m-%d')
        if isinstance(end_date, str):
            end_date = datetime.strptime(end_date, '%Y-%m-%d')
        
        total_days = (end_date - start_date).days
        if total_days <= 0:
            return 0
        
        # 计算每笔投入的时间加权值
        time_weighted_sum = 0
        
        for record in self.records:
            investment_date = record['date']
            if isinstance(investment_date, str):
                investment_date = datetime.strptime(investment_date, '%Y-%m-%d')
            
            # 该笔投入在市场中停留的天数
            days_in_market = (end_date - investment_date).days
            
            # 时间权重 = 停留天数 / 总天数
            time_weight = days_in_market / total_days
            
            # 时间加权投入 = 投入金额 × 时间权重
            time_weighted_sum += record['investment_amount'] * time_weight
        
        return time_weighted_sum
    
    def _calculate_irr(self):
        """
        计算内部收益率(IRR)
        
        IRR是考虑时间价值的年化收益率，是最科学的投资收益指标。
        现金流：每次定投为负（流出），止盈回收为正（流入），最终市值为正（流入）
        
        Returns:
            float: 年化IRR (%)
        """
        try:
            from numpy import irr
            
            # 构建现金流列表
            cashflows = []
            dates = []
            
            # 添加定投现金流（负值，表示流出）
            for record in self.records:
                cashflows.append(-record['investment_amount'])
                dates.append(record['date'])
            
            # 添加止盈回收现金流（正值，表示流入）
            for stop_record in self.stop_profit_records:
                cashflows.append(stop_record['market_value_sold'])
                dates.append(stop_record['date'])
            
            # 添加最终市值（正值，表示流入）
            if self.records:
                final_value = self.records[-1]['market_value']
                cashflows.append(final_value)
                dates.append(self.records[-1]['date'])
            
            if len(cashflows) < 2:
                return 0
            
            # 计算IRR（每期收益率）
            monthly_irr = irr(cashflows)
            
            # 转换为年化收益率
            if monthly_irr is not None and not np.isnan(monthly_irr):
                annual_irr = (1 + monthly_irr) ** 12 - 1
                return annual_irr * 100
            else:
                return 0
        except:
            return 0
    
    def _predict_next_round(self):
        """
        基于历史止盈数据预测下一轮
        
        Returns:
            dict: 预测结果
        """
        if len(self.stop_profit_records) < 2:
            return None
        
        # 计算历史平均周期（天数）
        intervals = []
        for i in range(1, len(self.stop_profit_records)):
            prev_date = self.stop_profit_records[i-1]['date']
            curr_date = self.stop_profit_records[i]['date']
            if hasattr(prev_date, 'strftime') and hasattr(curr_date, 'strftime'):
                interval = (curr_date - prev_date).days
                intervals.append(interval)
        
        if not intervals:
            return None
        
        avg_interval = sum(intervals) / len(intervals)
        avg_return = sum(r['return_rate'] for r in self.stop_profit_records) / len(self.stop_profit_records)
        
        # 预测下一轮
        last_stop = self.stop_profit_records[-1]
        last_date = last_stop['date']
        
        if hasattr(last_date, 'strftime'):
            from datetime import timedelta
            predicted_date = last_date + timedelta(days=int(avg_interval))
            
            return {
                'avg_cycle_days': round(avg_interval, 0),
                'avg_return_rate': round(avg_return, 2),
                'predicted_next_date': predicted_date.strftime('%Y-%m-%d'),
                'predicted_return_rate': round(avg_return, 2),
                'total_rounds': len(self.stop_profit_records)
            }
        
        return None
    
    def _calculate_max_drawdown(self):
        """计算最大回撤"""
        if not self.records:
            return 0
        
        max_value = 0
        max_dd = 0
        
        for record in self.records:
            market_value = record['market_value']
            if market_value > max_value:
                max_value = market_value
            
            if max_value > 0:
                dd = (max_value - market_value) / max_value
                if dd > max_dd:
                    max_dd = dd
        
        return max_dd * 100
    
    def get_records_df(self):
        """
        获取投资记录的DataFrame
        
        Returns:
            DataFrame: 投资记录
        """
        if not self.records:
            return pd.DataFrame()
        
        return pd.DataFrame(self.records)
