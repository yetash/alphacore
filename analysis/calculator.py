"""
策略收益计算分析模块
"""
import pandas as pd
import numpy as np
from datetime import datetime


class StrategyCalculator:
    """策略计算器"""
    
    @staticmethod
    def calculate_returns(strategy_records):
        """
        计算策略收益指标
        
        Args:
            strategy_records: 策略投资记录列表
        
        Returns:
            dict: 收益指标
        """
        if not strategy_records:
            return None
        
        first_record = strategy_records[0]
        last_record = strategy_records[-1]
        
        total_investment = last_record['total_cost']
        final_value = last_record['market_value']
        total_return = final_value - total_investment
        return_rate = (total_return / total_investment) * 100 if total_investment > 0 else 0
        
        # 计算年化收益率
        start_date = first_record['date']
        end_date = last_record['date']
        if isinstance(start_date, str):
            start_date = datetime.strptime(start_date, '%Y-%m-%d')
        if isinstance(end_date, str):
            end_date = datetime.strptime(end_date, '%Y-%m-%d')
        
        years = (end_date - start_date).days / 365.25
        annualized_return = ((final_value / total_investment) ** (1/years) - 1) * 100 if years > 0 and total_investment > 0 else 0
        
        # 计算最大回撤
        max_drawdown = StrategyCalculator._calculate_max_drawdown(strategy_records)
        
        # 计算夏普比率（简化版，假设无风险利率为3%）
        sharpe_ratio = StrategyCalculator._calculate_sharpe_ratio(strategy_records, years)
        
        return {
            'total_investment': total_investment,
            'final_value': final_value,
            'total_return': total_return,
            'return_rate': return_rate,
            'annualized_return': annualized_return,
            'max_drawdown': max_drawdown,
            'sharpe_ratio': sharpe_ratio,
            'investment_count': len(strategy_records),
            'years': years,
            'start_date': start_date.strftime('%Y-%m-%d'),
            'end_date': end_date.strftime('%Y-%m-%d')
        }
    
    @staticmethod
    def _calculate_max_drawdown(strategy_records):
        """计算最大回撤"""
        if not strategy_records:
            return 0
        
        max_value = 0
        max_dd = 0
        
        for record in strategy_records:
            market_value = record['market_value']
            if market_value > max_value:
                max_value = market_value
            
            if max_value > 0:
                dd = (max_value - market_value) / max_value
                if dd > max_dd:
                    max_dd = dd
        
        return max_dd * 100
    
    @staticmethod
    def _calculate_sharpe_ratio(strategy_records, years, risk_free_rate=0.03):
        """
        计算夏普比率
        
        Args:
            strategy_records: 投资记录
            years: 投资年数
            risk_free_rate: 无风险利率（默认3%）
        
        Returns:
            float: 夏普比率
        """
        if not strategy_records or years <= 0:
            return 0
        
        # 计算每期收益率
        returns = []
        for i in range(1, len(strategy_records)):
            prev_value = strategy_records[i-1]['market_value']
            curr_value = strategy_records[i]['market_value']
            if prev_value > 0:
                ret = (curr_value - prev_value) / prev_value
                returns.append(ret)
        
        if not returns:
            return 0
        
        # 年化收益率
        avg_return = np.mean(returns) * 12  # 假设每月投资一次
        
        # 年化波动率
        std_return = np.std(returns) * np.sqrt(12)
        
        if std_return == 0:
            return 0
        
        # 夏普比率
        sharpe = (avg_return - risk_free_rate) / std_return
        
        return sharpe
    
    @staticmethod
    def compare_strategies(strategies_results, strategies_dict=None):
        """
        比较多个策略的结果
        
        Args:
            strategies_results: dict，键为策略名，值为策略记录列表
            strategies_dict: dict，键为策略名，值为策略对象（用于获取止盈信息）
        
        Returns:
            DataFrame: 比较结果
        """
        comparison = []
        
        for strategy_name, records in strategies_results.items():
            # 优先使用策略对象的get_summary()方法获取完整计算结果（包含止盈逻辑）
            if strategies_dict and strategy_name in strategies_dict:
                strategy = strategies_dict[strategy_name]
                summary = strategy.get_summary()
                if summary:
                    # 从summary构建metrics
                    metrics = {
                        'strategy_name': summary.get('strategy_name', strategy_name),
                        'total_investment': summary.get('total_investment', 0),
                        'final_value': summary.get('final_value', 0),
                        'total_return': summary.get('total_return', 0),
                        'return_rate': summary.get('return_rate', 0),
                        'annualized_return': summary.get('annualized_return', 0),
                        'max_drawdown': summary.get('max_drawdown', 0),
                        'investment_count': summary.get('investment_count', 0),
                        'years': summary.get('years', 0),
                        'start_date': summary.get('start_date'),
                        'end_date': summary.get('end_date'),
                        'stop_profit_enabled': summary.get('stop_profit_enabled', False),
                        'stop_profit_count': summary.get('stop_profit_count', 0),
                        'total_realized_profit': summary.get('total_realized_profit', 0),
                        'avg_stop_profit_return_rate': summary.get('avg_stop_profit_return_rate', 0),
                        'prediction': summary.get('prediction')
                    }
                    # 计算夏普比率
                    metrics['sharpe_ratio'] = StrategyCalculator._calculate_sharpe_ratio(records, metrics['years'])
                    comparison.append(metrics)
                    continue
            
            # 如果没有策略对象，使用旧的计算方法
            metrics = StrategyCalculator.calculate_returns(records)
            if metrics:
                metrics['strategy_name'] = strategy_name
                metrics['stop_profit_enabled'] = False
                metrics['stop_profit_count'] = 0
                metrics['total_realized_profit'] = 0
                comparison.append(metrics)
        
        if not comparison:
            return pd.DataFrame()
        
        df = pd.DataFrame(comparison)
        
        # 重新排列列顺序
        columns = [
            'strategy_name', 'total_investment', 'final_value', 'total_return',
            'return_rate', 'annualized_return', 'max_drawdown', 'sharpe_ratio',
            'investment_count', 'stop_profit_enabled', 'stop_profit_count', 
            'total_realized_profit', 'years', 'start_date', 'end_date', 'prediction'
        ]
        
        # 只保留存在的列
        available_columns = [c for c in columns if c in df.columns]
        df = df[available_columns]
        
        return df
    
    @staticmethod
    def get_monthly_investment_data(strategy_records):
        """
        获取月度投资数据（用于图表展示）
        
        Args:
            strategy_records: 策略投资记录
        
        Returns:
            dict: 图表数据
        """
        if not strategy_records:
            return {}
        
        dates = []
        investments = []
        market_values = []
        return_rates = []
        
        for record in strategy_records:
            date = record['date']
            if isinstance(date, datetime):
                date = date.strftime('%Y-%m-%d')
            dates.append(date)
            investments.append(record['total_cost'])
            market_values.append(record['market_value'])
            return_rates.append(record['return_rate'])
        
        return {
            'dates': dates,
            'investments': investments,
            'market_values': market_values,
            'return_rates': return_rates
        }
    
    @staticmethod
    def get_comparison_chart_data(strategies_results):
        """
        获取策略对比图表数据
        
        Args:
            strategies_results: dict，键为策略名，值为策略记录列表
        
        Returns:
            dict: 图表数据
        """
        if not strategies_results:
            return {}
        
        # 获取所有日期
        all_dates = set()
        for records in strategies_results.values():
            for record in records:
                date = record['date']
                if isinstance(date, datetime):
                    date = date.strftime('%Y-%m-%d')
                all_dates.add(date)
        
        dates = sorted(list(all_dates))
        
        # 为每个策略准备数据
        series = {}
        for strategy_name, records in strategies_results.items():
            # 创建日期到数据的映射
            date_map = {}
            for record in records:
                date = record['date']
                if isinstance(date, datetime):
                    date = date.strftime('%Y-%m-%d')
                date_map[date] = {
                    'market_value': record['market_value'],
                    'return_rate': record['return_rate']
                }
            
            # 填充数据（如果某个日期没有数据，使用前一个日期的数据）
            market_values = []
            return_rates = []
            last_market_value = 0
            last_return_rate = 0
            
            for date in dates:
                if date in date_map:
                    last_market_value = date_map[date]['market_value']
                    last_return_rate = date_map[date]['return_rate']
                market_values.append(last_market_value)
                return_rates.append(last_return_rate)
            
            series[strategy_name] = {
                'market_values': market_values,
                'return_rates': return_rates
            }
        
        return {
            'dates': dates,
            'series': series
        }
