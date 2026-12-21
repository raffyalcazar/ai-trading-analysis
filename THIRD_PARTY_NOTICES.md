# Third-party notices

Parts of this project adapt code and strategy logic from the following project.

## ZhuLinsen/daily_stock_analysis

<https://github.com/ZhuLinsen/daily_stock_analysis>

Adapted:

- `src/notification_sender/telegram_sender.py`: retry and backoff, Telegram 429 `retry_after`
  handling, plain-text fallback on parse errors (see `src/trading_analysis/telegram.py`).
- Strategy prompts `strategies/rsi_mean_reversion.yaml`, `turtle_donchian.yaml`,
  `volume_breakout.yaml`, `ma_golden_cross.yaml`, `bull_trend.yaml`, `shrink_pullback.yaml` and
  `growth_quality.yaml`, re-implemented as deterministic rules (see
  `src/trading_analysis/signals.py` and `src/trading_analysis/fundamentals.py`).

```
MIT License

Copyright (c) 2026 ZhuLinsen

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
