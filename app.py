"""
Flask主应用
"""
from flask import Flask, render_template, jsonify, request
from database.models import db, IndexData, StrategyResult, TradeRecord
from data.fetcher import IndexDataFetcher
from strategies import FixedAmountStrategy, ValueAveragingStrategy, MAStrategy
from analysis.calculator import StrategyCalculator
from datetime import datetime, timedelta
import config
import pandas as pd
import os

# 创建Flask应用
app = Flask(__name__)
app.config.from_object(config)

# 初始化数据库
db.init_app(app)

# 创建所有表
with app.app_context():
    db.create_all()


def check_and_update_data():
    """检查数据是否为最新，不是则自动拉取"""
    with app.app_context():
        try:
            # 获取数据库中最新日期
            latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
            
            if latest is None:
                print("数据库为空，请手动初始化数据")
                return
            
            latest_date = latest.date
            now = datetime.now()
            today = now.date()
            
            # 判断是否需要更新
            # 1. 如果最新数据就是今天，不需要更新
            if latest_date == today:
                print(f"数据已是最新（{latest_date}）")
                return
            
            # 2. 如果是今天但还没到下午15:00（收盘时间），不更新今天的数据
            market_close_time = now.replace(hour=15, minute=0, second=0, microsecond=0)
            if now < market_close_time:
                # 还没收盘，检查是否有昨天之前的数据需要更新
                yesterday = (today - timedelta(days=1))
                if latest_date >= yesterday:
                    print(f"当前时间 {now.strftime('%H:%M')}，未到收盘时间15:00，数据已是最新（{latest_date}）")
                    return
                target_end_date = yesterday
            else:
                # 已收盘，可以更新到今天
                target_end_date = today
            
            days_diff = (target_end_date - latest_date).days
            
            if days_diff <= 0:
                print(f"数据已是最新（{latest_date}）")
                return
            
            # 考虑周末和节假日，允许3天差距不算过旧
            if days_diff <= 3:
                print(f"数据较新（最新: {latest_date}，差{days_diff}天），尝试更新...")
            else:
                print(f"数据过旧（最新: {latest_date}，差{days_diff}天），正在自动更新...")
            
            fetcher = IndexDataFetcher(config.INDEX_CODE, is_etf=getattr(config, 'IS_ETF', False))
            start_date = (latest_date + timedelta(days=1)).strftime('%Y%m%d')
            end_date = target_end_date.strftime('%Y%m%d')
            df = fetcher.fetch_history_data(start_date=start_date, end_date=end_date)
            
            if df is not None and not df.empty:
                count = fetcher.save_to_database(df)
                print(f"数据更新完成，新增 {count} 条记录")
            else:
                print("无新数据需要更新（可能是节假日）")
                
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"检查数据更新失败: {e}")


# 启动时检查并更新数据（仅在主进程中执行）
if os.environ.get('WERKZEUG_RUN_MAIN') == 'true' or not app.debug:
    check_and_update_data()


@app.route('/')
def index():
    """首页 - 仪表盘"""
    return render_template('index.html')


@app.route('/strategies')
def strategies():
    """策略对比页面"""
    return render_template('strategies.html')


@app.route('/api/index/current')
def get_current_index():
    """获取当前指数数据"""
    try:
        # 获取最新数据
        latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
        
        if not latest:
            return jsonify({'error': '暂无数据'}), 404
        
        # 获取前一日数据（用于计算涨跌幅）
        prev = IndexData.query.filter(
            IndexData.index_code == config.INDEX_CODE,
            IndexData.date < latest.date
        ).order_by(IndexData.date.desc()).first()
        
        change = 0
        change_pct = 0
        if prev:
            change = latest.close_price - prev.close_price
            change_pct = (change / prev.close_price) * 100 if prev.close_price > 0 else 0
        
        return jsonify({
            'index_code': latest.index_code,
            'index_name': config.INDEX_NAME,
            'date': latest.date.strftime('%Y-%m-%d'),
            'close_price': latest.close_price,
            'change': round(change, 2),
            'change_pct': round(change_pct, 2),
            'pe_ttm': latest.pe_ttm,
            'pb': latest.pb
        })
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/strategy/actions')
def get_strategy_actions():
    """获取均线20%-回撤10%-月末策略的最近5个操作建议"""
    try:
        import pandas as pd
        from dateutil.relativedelta import relativedelta
        
        # 策略参数
        ma_period = 250
        deviation_threshold = 0.20
        investment_day = 25
        base_amount = config.MONTHLY_BASE_AMOUNT  # 从配置读取
        stop_profit_target = 20
        trailing_stop_percent = 10
        
        # 获取最近数据用于计算均线
        records = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).limit(ma_period + 10).all()
        
        if len(records) < ma_period:
            return jsonify({'error': '数据不足，无法计算均线'}), 400
        
        # 计算250日均线
        records = list(reversed(records))  # 按日期升序
        prices = [r.close_price for r in records]
        ma250 = sum(prices[-ma_period:]) / ma_period
        
        current_price = prices[-1]
        current_date = records[-1].date
        
        # 计算当前偏离度
        deviation = (current_price - ma250) / ma250
        deviation_pct = deviation * 100
        
        # 计算建议投入金额
        clamped_dev = max(-deviation_threshold, min(deviation_threshold, deviation))
        multiplier = 1 - clamped_dev / deviation_threshold * 0.5
        multiplier = max(0.3, min(2.0, multiplier))
        suggested_amount = base_amount * multiplier
        
        # 计算近期波动率（用于止盈建议）
        recent_prices = [r.close_price for r in records[-20:]]
        volatility = calculate_volatility(recent_prices)
        
        # 获取用户实际持仓数据
        portfolio_data = get_portfolio_data()
        
        # 使用实际持仓收益率（如果有），否则使用模拟数据
        if portfolio_data and portfolio_data['has_position']:
            current_return_rate = portfolio_data['return_rate']
            max_return_rate = portfolio_data['max_return_rate']
        else:
            # 没有实际持仓时使用模拟数据
            current_return_rate = calculate_current_return_rate(records)
            max_return_rate = current_return_rate
        
        # 生成智能止盈建议（基于波动率自适应）
        stop_profit_advice = generate_volatility_stop_profit_advice(
            current_return_rate, volatility, deviation_pct, max_return_rate
        )
        
        # 生成未来5个定投日的操作建议
        actions = []
        today = datetime.now().date()
        
        for i in range(5):
            # 计算下一个定投日
            if i == 0:
                # 第一个：找当月或下月的定投日
                target_date = today.replace(day=investment_day)
                if target_date <= today:
                    # 当月定投日已过，取下个月
                    target_date = (today + relativedelta(months=1)).replace(day=investment_day)
            else:
                target_date = (actions[-1]['date_obj'] + relativedelta(months=1))
            
            # 判断操作类型
            days_until = (target_date - today).days
            if days_until <= 0:
                status = '今日执行'
                status_class = 'urgent'
            elif days_until <= 7:
                status = f'{days_until}天后'
                status_class = 'soon'
            else:
                status = f'{days_until}天后'
                status_class = 'normal'
            
            # 市场状态描述
            if deviation_pct < -15:
                market_status = '低估区间'
                market_class = 'positive'
            elif deviation_pct < -5:
                market_status = '偏低估'
                market_class = 'positive'
            elif deviation_pct < 5:
                market_status = '正常区间'
                market_class = 'neutral'
            elif deviation_pct < 15:
                market_status = '偏高估'
                market_class = 'negative'
            else:
                market_status = '高估区间'
                market_class = 'negative'
            
            actions.append({
                'date': target_date.strftime('%Y-%m-%d'),
                'date_obj': target_date,
                'day_of_week': ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][target_date.weekday()],
                'action': '定投买入',
                'amount': round(suggested_amount, 0),
                'multiplier': round(multiplier, 2),
                'status': status,
                'status_class': status_class,
                'note': f'均线偏离{deviation_pct:+.1f}%，建议{multiplier:.1f}倍投入'
            })
        
        # 移除date_obj（不可序列化）
        for action in actions:
            del action['date_obj']
        
        return jsonify({
            'strategy_name': '均线20%-回撤10%-月末(25号)',
            'current_price': round(current_price, 2),
            'ma250': round(ma250, 2),
            'deviation_pct': round(deviation_pct, 2),
            'market_status': market_status,
            'market_class': market_class,
            'base_amount': base_amount,
            'suggested_amount': round(suggested_amount, 0),
            'multiplier': round(multiplier, 2),
            'volatility': round(volatility * 100, 2),  # 年化波动率(%)
            'current_return_rate': round(current_return_rate, 2),  # 当前收益率(%)
            'stop_profit_advice': stop_profit_advice,  # 止盈建议
            'actions': actions
        })
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


def get_portfolio_data():
    """
    获取用户实际持仓数据
    
    Returns:
        dict: 持仓数据，如果没有持仓返回None
    """
    try:
        # 获取所有买入记录
        trades = TradeRecord.query.order_by(TradeRecord.trade_date.asc()).all()
        
        if not trades:
            return None
        
        # 获取当前价格
        latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
        current_price = latest.close_price if latest else 0
        
        # 计算持仓概览
        total_cost = sum(t.amount for t in trades)
        total_shares = sum(t.shares for t in trades)
        current_value = total_shares * current_price
        profit_loss = current_value - total_cost
        return_rate = (profit_loss / total_cost * 100) if total_cost > 0 else 0
        
        # 计算历史最高收益率
        first_trade_date = trades[0].trade_date
        price_data = IndexData.query.filter(
            IndexData.index_code == config.INDEX_CODE,
            IndexData.date >= first_trade_date
        ).order_by(IndexData.date.asc()).all()
        
        cumulative_cost = 0
        cumulative_shares = 0
        max_return_rate = 0
        trade_idx = 0
        
        for price_record in price_data:
            while trade_idx < len(trades) and trades[trade_idx].trade_date <= price_record.date:
                cumulative_cost += trades[trade_idx].amount
                cumulative_shares += trades[trade_idx].shares
                trade_idx += 1
            
            if cumulative_shares > 0 and cumulative_cost > 0:
                day_value = cumulative_shares * price_record.close_price
                day_return = (day_value - cumulative_cost) / cumulative_cost * 100
                max_return_rate = max(max_return_rate, day_return)
        
        return {
            'has_position': True,
            'total_cost': total_cost,
            'total_shares': total_shares,
            'current_value': current_value,
            'profit_loss': profit_loss,
            'return_rate': return_rate,
            'max_return_rate': max_return_rate,
            'trade_count': len(trades),
            'first_trade_date': trades[0].trade_date.strftime('%Y-%m-%d'),
            'current_price': current_price
        }
    except Exception as e:
        print(f"获取持仓数据失败: {e}")
        return None


def calculate_volatility(prices):
    """
    计算价格波动率（年化）
    
    Args:
        prices: 价格列表
    
    Returns:
        float: 年化波动率
    """
    if len(prices) < 2:
        return 0.2  # 默认20%波动率
    
    import numpy as np
    
    # 计算日收益率
    returns = []
    for i in range(1, len(prices)):
        if prices[i-1] > 0:
            daily_return = (prices[i] - prices[i-1]) / prices[i-1]
            returns.append(daily_return)
    
    if not returns:
        return 0.2
    
    # 计算标准差并年化
    std = np.std(returns)
    annual_volatility = std * np.sqrt(252)  # 假设252个交易日
    
    return annual_volatility


def calculate_current_return_rate(records):
    """
    计算当前模拟持仓的收益率
    
    基于历史定投记录计算平均成本和当前收益率
    
    Args:
        records: 历史数据记录
    
    Returns:
        float: 当前收益率(%)
    """
    if not records or len(records) < 250:
        return 0
    
    # 获取最近250天的数据
    recent_records = records[-250:]
    
    # 模拟定投：每月25号买入（如果数据中有）
    total_cost = 0
    total_shares = 0
    
    for r in recent_records:
        if r.date.day == 25:  # 假设每月25号定投
            investment = 20000  # 基础金额
            shares = investment / r.close_price
            total_shares += shares
            total_cost += investment
    
    if total_cost <= 0 or total_shares <= 0:
        return 0
    
    current_price = records[-1].close_price
    current_value = total_shares * current_price
    
    return ((current_value - total_cost) / total_cost) * 100


def generate_volatility_stop_profit_advice(current_return_rate, volatility, deviation_pct, max_return_rate=None):
    """
    基于波动率自适应生成止盈建议
    
    Args:
        current_return_rate: 当前收益率(%)
        volatility: 年化波动率(小数)
        deviation_pct: 均线偏离度(%)
        max_return_rate: 历史最高收益率(%)，如果为None则使用当前收益率
    
    Returns:
        dict: 止盈建议
    """
    advice = {
        'should_stop_profit': False,
        'signal_strength': 'neutral',  # strong, moderate, weak, neutral
        'message': '',
        'suggested_action': '持有',
        'stop_profit_threshold': 0,
        'current_drawdown': 0,
        'volatility_level': '',
        'reason': []
    }
    
    # 判断波动率水平
    vol_pct = volatility * 100
    if vol_pct < 15:
        advice['volatility_level'] = '低波动'
        base_threshold = 8
    elif vol_pct < 25:
        advice['volatility_level'] = '中波动'
        base_threshold = 10
    elif vol_pct < 35:
        advice['volatility_level'] = '高波动'
        base_threshold = 12
    else:
        advice['volatility_level'] = '极高波动'
        base_threshold = 15
    
    advice['stop_profit_threshold'] = base_threshold
    
    # 处理亏损情况
    if current_return_rate < 0:
        advice['message'] = f'当前亏损{abs(current_return_rate):.1f}%，建议继续持有等待回本'
        advice['reason'].append(f'当前浮亏{abs(current_return_rate):.1f}%，不适合止盈')
        if deviation_pct < -10:
            advice['reason'].append(f'价格低于均线{abs(deviation_pct):.1f}%，市场低估，可继续定投摊低成本')
        return advice
    
    # 如果没有收益或收益很低，不建议止盈
    if current_return_rate < 5:
        advice['message'] = f'当前收益率{current_return_rate:.1f}%较低，建议继续持有'
        advice['reason'].append('收益率未达到止盈条件')
        return advice
    
    # 使用传入的历史最高收益率，如果没有则使用当前收益率
    if max_return_rate is None:
        max_return_rate = current_return_rate
    
    # 计算从最高点的回撤
    drawdown = max_return_rate - current_return_rate
    advice['current_drawdown'] = round(drawdown, 2)
    
    # 生成建议
    if current_return_rate >= 20:
        # 收益率超过20%，进入止盈监控区域
        advice['should_stop_profit'] = True
        
        if vol_pct > 30:
            # 高波动市场
            advice['signal_strength'] = 'moderate'
            advice['message'] = f'当前收益率{current_return_rate:.1f}%，市场处于{advice["volatility_level"]}({vol_pct:.1f}%)，建议放宽止盈阈值至{base_threshold}%'
            advice['suggested_action'] = '监控回撤'
            advice['reason'].append(f'高波动市场({vol_pct:.1f}%)，避免被震荡洗出')
            advice['reason'].append(f'建议回撤阈值：{base_threshold}%')
        elif vol_pct < 20:
            # 低波动市场
            advice['signal_strength'] = 'strong'
            advice['message'] = f'当前收益率{current_return_rate:.1f}%，市场处于{advice["volatility_level"]}({vol_pct:.1f}%)，建议收紧止盈阈值至{base_threshold}%'
            advice['suggested_action'] = '密切关注'
            advice['reason'].append(f'低波动市场({vol_pct:.1f}%)，及时锁定利润')
            advice['reason'].append(f'建议回撤阈值：{base_threshold}%')
        else:
            # 中波动市场
            advice['signal_strength'] = 'moderate'
            advice['message'] = f'当前收益率{current_return_rate:.1f}%，市场处于{advice["volatility_level"]}({vol_pct:.1f}%)，标准止盈阈值{base_threshold}%'
            advice['suggested_action'] = '正常监控'
            advice['reason'].append(f'正常波动市场({vol_pct:.1f}%)')
            advice['reason'].append(f'建议回撤阈值：{base_threshold}%')
        
        # 添加均线偏离度建议
        if deviation_pct > 15:
            advice['reason'].append(f'价格高于均线{deviation_pct:.1f}%，处于高位，注意风险')
        elif deviation_pct < -15:
            advice['reason'].append(f'价格低于均线{abs(deviation_pct):.1f}%，处于低位，可继续持有')
    else:
        # 收益率在5-20%之间
        advice['message'] = f'当前收益率{current_return_rate:.1f}%，未达到止盈监控阈值(20%)，建议继续持有'
        advice['reason'].append('收益率未达到20%的止盈监控线')
        
        if deviation_pct < -10:
            advice['reason'].append(f'价格低于均线{abs(deviation_pct):.1f}%，市场低估，适合定投')
    
    return advice


@app.route('/api/index/history')
def get_index_history():
    """获取指数历史数据（包含250日均线）"""
    try:
        import pandas as pd
        import numpy as np
        
        ma_period = 250  # 250日均线
        
        # 支持开始日期和结束日期参数
        end_date_str = request.args.get('end_date')
        start_date_str = request.args.get('start_date')
        
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        else:
            end_date = datetime.now()
        
        if start_date_str:
            display_start = datetime.strptime(start_date_str, '%Y-%m-%d')
        else:
            # 默认显示1年
            days = request.args.get('days', 365, type=int)
            display_start = end_date - timedelta(days=days)
        
        # 多获取ma_period天数据用于计算均线
        fetch_start = display_start - timedelta(days=ma_period + 50)
        
        records = IndexData.query.filter(
            IndexData.index_code == config.INDEX_CODE,
            IndexData.date >= fetch_start,
            IndexData.date <= end_date
        ).order_by(IndexData.date.asc()).all()
        
        if not records:
            return jsonify([])
        
        # 计算250日均线
        df = pd.DataFrame([r.to_dict() for r in records])
        df['ma250'] = df['close_price'].rolling(window=ma_period).mean()
        df['ma250_upper'] = df['ma250'] * 1.2  # 均线上方20%
        df['ma250_lower'] = df['ma250'] * 0.8  # 均线下方20%
        
        # 只返回显示范围内的数据
        df['date'] = pd.to_datetime(df['date'])
        df = df[(df['date'] >= display_start) & (df['date'] <= end_date)]
        
        # 转换为JSON可序列化格式
        df['date'] = df['date'].dt.strftime('%Y-%m-%d')
        
        # 将NaN替换为None（JSON可序列化）
        df = df.replace({np.nan: None})
        
        data = df.to_dict('records')
        return jsonify(data)
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/strategies/backtest')
def run_strategies_backtest():
    """运行策略回测
    
    参数:
    - start_date: 开始日期 (默认: 2015-01-01)
    - end_date: 结束日期 (默认: 今天)
    - investment_days: 定投日期，逗号分隔，如 "1,15,25" (默认: 1,15,25)
    - stop_profit_method: 止盈策略 (默认: trailing)
        - target: 目标止盈20%
        - trailing: 移动止盈20%-10%
        - tiered: 分阶段止盈
        - volatility: 波动率自适应
        - time: 时间衰减止盈
    """
    try:
        # 获取参数
        start_date_str = request.args.get('start_date', config.BACKTEST_START_DATE)
        end_date_str = request.args.get('end_date', datetime.now().strftime('%Y-%m-%d'))
        investment_days_str = request.args.get('investment_days', '1,15,25')
        stop_profit_method = request.args.get('stop_profit_method', 'trailing')
        
        # 验证止盈策略参数
        valid_methods = ['target', 'trailing', 'tiered', 'volatility', 'time']
        if stop_profit_method not in valid_methods:
            stop_profit_method = 'trailing'
        
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        
        # 解析定投日期参数
        try:
            investment_days = [int(d.strip()) for d in investment_days_str.split(',')]
            # 验证日期范围
            investment_days = [d for d in investment_days if 1 <= d <= 31]
            if not investment_days:
                investment_days = [1, 15, 25]
        except:
            investment_days = [1, 15, 25]
        
        # 从数据库获取数据
        records = IndexData.query.filter(
            IndexData.index_code == config.INDEX_CODE,
            IndexData.date >= start_date,
            IndexData.date <= end_date
        ).order_by(IndexData.date.asc()).all()
        
        if not records:
            return jsonify({'error': '没有足够的历史数据进行回测'}), 404
        
        # 转换为DataFrame
        data = [r.to_dict() for r in records]
        df = pd.DataFrame(data)
        df['date'] = pd.to_datetime(df['date'])
        df['close'] = df['close_price']
        
        # 止盈策略名称映射
        method_names = {
            'target': '目标20%',
            'trailing': '移动20-10%',
            'tiered': '分阶段',
            'volatility': '波动率自适应',
            'time': '时间衰减'
        }
        
        # 运行策略：根据参数指定的定投日期和止盈策略
        strategies = {}
        
        for day in investment_days:
            day_name = f"{day}号"
            method_name = method_names.get(stop_profit_method, '移动止盈')
            name = f"均线20%-{method_name}-{day_name}"
            strategies[name] = MAStrategy(
                investment_day=day,
                deviation_threshold=0.20,
                enable_stop_profit=True,
                stop_profit_method=stop_profit_method,
                stop_profit_target=20,
                trailing_stop_percent=10,
                custom_name=name
            )
        
        results = {}
        for name, strategy in strategies.items():
            print(f"运行策略: {name}")
            strategy_records = strategy.run_backtest(df)
            results[name] = strategy_records
        
        # 计算对比结果（传递策略对象以获取止盈信息）
        comparison_df = StrategyCalculator.compare_strategies(results, strategies)
        
        # 获取图表数据
        chart_data = StrategyCalculator.get_comparison_chart_data(results)
        
        return jsonify({
            'comparison': comparison_df.to_dict('records'),
            'chart_data': chart_data,
            'investment_days': investment_days,
            'stop_profit_method': stop_profit_method
        })
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/data/update', methods=['POST'])
def update_data():
    """手动更新数据"""
    try:
        fetcher = IndexDataFetcher(config.INDEX_CODE, is_etf=getattr(config, 'IS_ETF', False))
        result = fetcher.update_data()
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/data/status')
def get_data_status():
    """获取数据状态"""
    try:
        # 获取最新数据日期
        latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
        
        # 获取数据总数
        count = IndexData.query.filter_by(index_code=config.INDEX_CODE).count()
        
        return jsonify({
            'latest_date': latest.date.strftime('%Y-%m-%d') if latest else None,
            'record_count': count,
            'index_code': config.INDEX_CODE,
            'index_name': config.INDEX_NAME
        })
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/initialize', methods=['POST'])
def initialize_data():
    """初始化数据 - 获取历史所有数据"""
    try:
        fetcher = IndexDataFetcher(config.INDEX_CODE, is_etf=getattr(config, 'IS_ETF', False))
        
        # 获取历史数据（从2005年开始）
        df = fetcher.fetch_history_data(start_date='20050101')
        
        if df is None or df.empty:
            return jsonify({'success': False, 'message': '获取数据失败'}), 500
        
        # 保存到数据库
        count = fetcher.save_to_database(df)
        
        return jsonify({
            'success': True,
            'message': f'成功初始化 {count} 条历史数据',
            'records_count': count
        })
    
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


# ==================== 买入记录管理 API ====================

@app.route('/api/trades', methods=['GET'])
def get_trades():
    """获取所有买入记录"""
    try:
        records = TradeRecord.query.order_by(TradeRecord.trade_date.asc()).all()
        return jsonify([r.to_dict() for r in records])
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/trades', methods=['POST'])
def add_trade():
    """添加买入记录"""
    try:
        data = request.json
        
        trade_date = datetime.strptime(data['trade_date'], '%Y-%m-%d').date()
        buy_price = float(data['buy_price'])
        amount = float(data['amount'])
        shares = amount / buy_price  # 自动计算份额
        
        record = TradeRecord(
            trade_date=trade_date,
            index_code=data.get('index_code', '000300'),
            buy_price=buy_price,
            amount=amount,
            shares=shares,
            note=data.get('note', '')
        )
        
        db.session.add(record)
        db.session.commit()
        
        return jsonify({'success': True, 'data': record.to_dict()})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/trades/<int:trade_id>', methods=['PUT'])
def update_trade(trade_id):
    """修改买入记录"""
    try:
        record = TradeRecord.query.get(trade_id)
        if not record:
            return jsonify({'error': '记录不存在'}), 404
        
        data = request.json
        
        if 'trade_date' in data:
            record.trade_date = datetime.strptime(data['trade_date'], '%Y-%m-%d').date()
        if 'buy_price' in data:
            record.buy_price = float(data['buy_price'])
        if 'amount' in data:
            record.amount = float(data['amount'])
        if 'note' in data:
            record.note = data['note']
        
        # 重新计算份额
        record.shares = record.amount / record.buy_price
        
        db.session.commit()
        return jsonify({'success': True, 'data': record.to_dict()})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/trades/<int:trade_id>', methods=['DELETE'])
def delete_trade(trade_id):
    """删除买入记录"""
    try:
        record = TradeRecord.query.get(trade_id)
        if not record:
            return jsonify({'error': '记录不存在'}), 404
        
        db.session.delete(record)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/portfolio')
def get_portfolio():
    """获取持仓概览、盈亏曲线和卖出建议"""
    try:
        # 获取所有买入记录
        trades = TradeRecord.query.order_by(TradeRecord.trade_date.asc()).all()
        
        if not trades:
            return jsonify({
                'has_position': False,
                'message': '暂无买入记录'
            })
        
        # 获取当前价格
        latest = IndexData.query.filter_by(index_code=config.INDEX_CODE).order_by(IndexData.date.desc()).first()
        current_price = latest.close_price if latest else 0
        
        # 计算持仓概览
        total_cost = sum(t.amount for t in trades)
        total_shares = sum(t.shares for t in trades)
        avg_cost = total_cost / total_shares if total_shares > 0 else 0
        current_value = total_shares * current_price
        profit_loss = current_value - total_cost
        return_rate = (profit_loss / total_cost * 100) if total_cost > 0 else 0
        
        # 生成盈亏曲线（每次买入后的累计收益率）
        profit_curve = []
        cumulative_cost = 0
        cumulative_shares = 0
        max_return_rate = 0
        
        # 获取从第一笔定投开始的所有日期的收盘价
        first_trade_date = trades[0].trade_date
        price_data = IndexData.query.filter(
            IndexData.index_code == config.INDEX_CODE,
            IndexData.date >= first_trade_date
        ).order_by(IndexData.date.asc()).all()
        
        trade_idx = 0
        for price_record in price_data:
            # 检查当天是否有买入
            while trade_idx < len(trades) and trades[trade_idx].trade_date <= price_record.date:
                cumulative_cost += trades[trade_idx].amount
                cumulative_shares += trades[trade_idx].shares
                trade_idx += 1
            
            if cumulative_shares > 0:
                day_value = cumulative_shares * price_record.close_price
                day_return = (day_value - cumulative_cost) / cumulative_cost * 100
                max_return_rate = max(max_return_rate, day_return)
                
                profit_curve.append({
                    'date': price_record.date.strftime('%Y-%m-%d'),
                    'return_rate': round(day_return, 2),
                    'value': round(day_value, 2),
                    'cost': round(cumulative_cost, 2)
                })
        
        # 卖出建议（基于移动止盈策略）
        stop_profit_target = 20  # 目标收益率
        trailing_stop_percent = 10  # 回撤止盈比例
        
        sell_suggestion = {
            'should_sell': False,
            'reason': '',
            'current_return': round(return_rate, 2),
            'max_return': round(max_return_rate, 2),
            'drawdown': round(max_return_rate - return_rate, 2)
        }
        
        if return_rate >= stop_profit_target:
            if max_return_rate > stop_profit_target:
                drawdown = max_return_rate - return_rate
                if drawdown >= trailing_stop_percent:
                    sell_suggestion['should_sell'] = True
                    sell_suggestion['reason'] = f'移动止盈触发！从最高{max_return_rate:.1f}%回撤{drawdown:.1f}%'
                else:
                    sell_suggestion['reason'] = f'收益达标，继续持有。当前回撤{drawdown:.1f}%，距离止盈还有{trailing_stop_percent - drawdown:.1f}%'
            else:
                sell_suggestion['reason'] = f'刚达目标收益{stop_profit_target}%，开始追踪最高点'
        elif return_rate > 0:
            sell_suggestion['reason'] = f'收益率{return_rate:.1f}%，距离目标{stop_profit_target}%还有{stop_profit_target - return_rate:.1f}%'
        else:
            sell_suggestion['reason'] = f'当前亏损{return_rate:.1f}%，建议继续持有或加仓'
        
        return jsonify({
            'has_position': True,
            'summary': {
                'total_cost': round(total_cost, 2),
                'total_shares': round(total_shares, 4),
                'avg_cost': round(avg_cost, 2),
                'current_price': round(current_price, 2),
                'current_value': round(current_value, 2),
                'profit_loss': round(profit_loss, 2),
                'return_rate': round(return_rate, 2),
                'trade_count': len(trades),
                'first_trade_date': trades[0].trade_date.strftime('%Y-%m-%d')
            },
            'profit_curve': profit_curve,
            'sell_suggestion': sell_suggestion
        })
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/trades')
def trades_page():
    """买入记录管理页面"""
    return render_template('trades.html')


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
