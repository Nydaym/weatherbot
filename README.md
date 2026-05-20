# WeatherBet

Polymarket 天气预测市场纸面交易机器人。

## 文件

- `weatherbet.py` - 当前入口。
- `weatherbot/` - v2 实现模块。
- `config.json` - 纸面交易和策略配置。
- `dashboard.html` - v2 仪表盘。

## 使用

```bash
uv sync
uv run weatherbet run
uv run weatherbet status
uv run weatherbet report
```

## 数据

v2 会把本地纸面交易数据写入：

- `data/state.json`
- `data/markets/*.json`
- `data/market_index.json`
- `data/calibration.json`

仪表盘读取 `data/state.json` 和 `data/market_index.json`。

## 说明

这是纸面交易逻辑，不是 Polymarket 实盘交易。当前未实现钱包签名或订单提交。
