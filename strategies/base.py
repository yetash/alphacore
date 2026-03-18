"""
定投策略基类
"""
from abc import ABC, abstractmethod
from datetime import datetime
import pandas as pd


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
                    date, price, current_return_rate, pe_ttm, max_return_rate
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
    
    def _check_stop_profit(self, date, price, current_return_rate, pe_ttm, max_return_rate):
        """
        检查是否触发止盈
        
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
        
        return False, ""
    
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
        
        # 计算止盈回收金额（卖出的市值，可用于后续定投）
        total_cashed_out = 0
        total_realized_profit = 0
        if self.stop_profit_records:
            total_cashed_out = sum(r['market_value_sold'] for r in self.stop_profit_records)
            total_realized_profit = sum(r['realized_profit'] for r in self.stop_profit_records)
        
        # 净投入 = 累计定投 - 止盈回收金额（回收的钱用于后续定投）
        # 如果净投入为负，说明已完全收回本金并有结余，用当前持仓成本作为基准
        net_investment = total_cash_invested - total_cashed_out
        if net_investment <= 0:
            # 已完全收回本金，用当前持仓成本作为净投入
            net_investment = last_record['total_cost']
        
        # 最终资产 = 当前持仓市值（止盈回收的钱已循环再投资）
        final_total_value = final_value
        
        # 总收益 = 最终资产 - 净投入
        total_return = final_total_value - net_investment
        
        # 收益率 = 总收益 / 净投入
        return_rate = (total_return / net_investment) * 100 if net_investment > 0 else 0
        
        # 计算年化收益率
        start_date = first_record['date']
        end_date = last_record['date']
        if isinstance(start_date, str):
            start_date = datetime.strptime(start_date, '%Y-%m-%d')
        if isinstance(end_date, str):
            end_date = datetime.strptime(end_date, '%Y-%m-%d')
        
        years = (end_date - start_date).days / 365.25
        # 年化收益率 = (最终资产/净投入)^(1/年数) - 1
        if years > 0 and net_investment > 0:
            annualized_return = ((final_total_value / net_investment) ** (1/years) - 1) * 100
        else:
            annualized_return = 0
        
        # 计算最大回撤
        max_drawdown = self._calculate_max_drawdown()
        
        summary = {
            'strategy_name': self.name,
            'start_date': first_record['date'],
            'end_date': last_record['date'],
            'total_investment': net_investment,  # 净投入（实际掘出的钱）
            'total_cash_invested': total_cash_invested,  # 累计定投金额
            'total_cashed_out': total_cashed_out,  # 止盈回收金额
            'final_value': final_total_value,  # 最终资产
            'total_return': total_return,
            'return_rate': return_rate,
            'annualized_return': annualized_return,
            'max_drawdown': max_drawdown,
            'investment_count': len(self.records),
            'years': years
        }
        
        # 添加止盈信息
        if self.enable_stop_profit:
            summary['stop_profit_enabled'] = True
            summary['stop_profit_method'] = self.stop_profit_method
            summary['stop_profit_count'] = len(self.stop_profit_records)
            
            # 统计多轮止盈数据
            if self.stop_profit_records:
                avg_return_rate = sum(r['return_rate'] for r in self.stop_profit_records) / len(self.stop_profit_records)
                
                summary['total_realized_profit'] = total_realized_profit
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
