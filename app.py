"""
Flask主应用
"""
from flask import Flask, render_template, jsonify, request
from database.models import db, IndexData, StrategyResult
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
            
            fetcher = IndexDataFetcher(config.INDEX_CODE)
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
            'actions': actions
        })
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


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
    """运行策略回测"""
    try:
        # 获取参数
        start_date_str = request.args.get('start_date', config.BACKTEST_START_DATE)
        end_date_str = request.args.get('end_date', datetime.now().strftime('%Y-%m-%d'))
        
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        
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
        
        # 运行策略：均线偏离20%-回撤10%止盈，对比3种定投日期
        # 定投日：月初(1号)、月中(15号)、月末(25号)
        strategies = {}
        
        investment_days = [
            (1, "月初(1号)"),
            (15, "月中(15号)"),
            (25, "月末(25号)"),
        ]
        
        for day, day_name in investment_days:
            name = f"均线20%-回撤10%-{day_name}"
            strategies[name] = MAStrategy(
                investment_day=day,
                deviation_threshold=0.20,
                enable_stop_profit=True,
                stop_profit_method='trailing',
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
            'chart_data': chart_data
        })
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/data/update', methods=['POST'])
def update_data():
    """手动更新数据"""
    try:
        fetcher = IndexDataFetcher(config.INDEX_CODE)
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
        fetcher = IndexDataFetcher(config.INDEX_CODE)
        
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


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
