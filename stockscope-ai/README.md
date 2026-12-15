# StockScope AI

A visually distinct, static-first research dashboard for 500 leading S&P 500 constituents. The website is suitable for Cloudflare and its dataset is rebuilt each weekday using free sources.

## Live Website

[Open the S&P 500 Monitor Platform](https://sp500-top-100-monitor-platform.tangruirui7.workers.dev/#market)

## Run locally

```bash
cd stockscope-ai
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python generate_data.py
python app.py
```

Open `http://localhost:8080`.

## Deploy to Cloudflare Pages

1. Push the repository to GitHub.
2. In Cloudflare Pages, import the repository.
3. Set the build command to blank and the output directory to `/`.
4. Enable the included GitHub Action. It runs at 22:15 UTC Monday–Friday (09:15 Sydney time during AEDT), commits the refreshed JSON, and triggers a Pages deployment.

The folder is self-contained and intended to become its own repository. Keep `.github` inside it so the daily refresh workflow remains active.

After moving the folder, recreate `.venv` because Python virtual environments contain absolute paths from their original location. The source code and generated `data/stocks.json` are portable.

## Data definitions and limitations

- **Universe:** current S&P 500 constituent list from Wikipedia, ranked by market capitalisation; top 500 selected (the index can contain slightly more than 500 securities when companies have multiple share classes).
- **Latest price:** latest value returned by Yahoo Finance, which may be delayed.
- **P/E and P/B:** trailing P/E is preferred; forward P/E is the fallback. Missing values remain blank.
- **Sharpe:** annualised from one year of adjusted daily returns, using a 4% annual risk-free assumption.
- **Debt/equity:** Yahoo Finance's reported value. Provider scaling is preserved.
- **Net assets:** book value per share × shares outstanding when both fields exist.
- **Segments:** business/geographic segment assets, revenue and profit are not standardised in Yahoo Finance. The UI labels these as requiring annual-report review rather than presenting unreliable values.
- **ISIN:** no reliable free bulk US ISIN source is bundled. Tickers are always provided; unavailable ISIN values are explicitly labelled.

This product is for research and demonstration only, not investment advice. Confirm material figures against issuer filings before making decisions.
