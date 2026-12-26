# 美股正股回撤与期权异动监控看板

线上地址：https://maoyinling.github.io/stock-anomaly-monitor/

本项目是一个纯静态的 GitHub Pages 看板，监控 10 只美股正股的 52 周高点回撤、历史/隐含波动率和期权成交异动（不含个人持仓期权）。

## 监控标的

| 分组 | 代码 | 名称 |
| --- | --- | --- |
| 持仓正股 | GOOGL | 谷歌 |
| 持仓正股 | TSLA | 特斯拉 |
| 持仓正股 | MRVL | 迈威尔 |
| 持仓正股 | TSM | 台积电 |
| 持仓正股 | SPCX | SPCX |
| 自选白名单 | NVDA | 英伟达 |
| 自选白名单 | AAPL | 苹果 |
| 自选白名单 | MSFT | 微软 |
| 自选白名单 | AMZN | 亚马逊 |
| 自选白名单 | META | Meta |

## 数据来源

- 数据来自 Yahoo Finance（通过 Python 库 `yfinance` 免费获取，非官方接口），期权数据约延迟 15 分钟。
- 抓取脚本：`scripts/fetch_yf.py`，结果写入 `data.json`；页面 `index.html` 在浏览器中读取 `data.json` 展示。
- 所有数字均直接来自 Yahoo Finance 或由其计算得出；缺失值记为 null 并写入备注。

## 自动更新

- GitHub Actions 工作流 `.github/workflows/update-data.yml`（名称：Update Stock Anomaly Data）。
- 定时：每周一至周五 UTC 23:50，即**北京时间周二至周六 07:50**，在美股收盘后运行。
- 也可在仓库 Actions 页面手动触发（workflow_dispatch）。
- 运行后重新抓取数据，仅当 `data.json` 有变化时才提交回 `main` 分支，GitHub Pages 随后自动发布。

## 本地运行

```bash
pip install -r requirements.txt
python scripts/fetch_yf.py -o data.json
python -m http.server 8000   # 然后访问 http://localhost:8000/
```

## 页面功能

- 分组筛选：全部 / 持仓正股 / 自选白名单；支持单只股票筛选。
- 排序：默认顺序 / 回撤最深 / Vol/OI 最高 / 日涨跌幅。
- 阈值：52 周高点回撤阈值（默认 ≥ 15%）、期权 Vol/OI 阈值（默认 ≥ 3x）。
- 开关：「仅看 Vol ≥ 100 且 OI ≥ 100 合约」（默认开启）、「仅看触发异动」。

## 说明

- SPCX 自 2026-06-12 起上市交易，其 52 周最高/最低仅覆盖上市以来的历史。
- 深度实值期权的隐含波动率可能失真，Vol/OI 偏高也可能来自价差、移仓或对冲交易。

**仅客观数据监控，不构成投资建议。**
