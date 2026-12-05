# CashSight

An AI cash-flow analyst for small businesses (ITOM 6216 capstone, Group 11).

CashSight reads a business's bank transactions, labels them, forecasts the next 6 months of cash, and answers
plain-English questions like *"Can we afford a $3,000 espresso machine in March?"* using real numbers from the
books. The demo business is **Blue Bean Café**, a synthetic Austin café with 36 months of transactions.

**Design rule:** Claude never makes up a number. Every figure comes from a Python tool (pandas or the forecast
model). Claude decides which tools to call, explains the results, and recommends actions. Each answer shows the
tool calls it used.

## What's inside

| Path | What it does |
| --- | --- |
| `app.py` | Streamlit app: Dashboard, Forecast, Ask CashSight (chat), Monthly briefing, How it works |
| `cashsight/data.py` | Loads bank CSVs (signed amount or debit/credit columns), rule-based labelling, merges AI labels |
| `cashsight/sheets.py` | Reads any bank spreadsheet: picks the sheet(s), finds the header row and the date / description / amount (or money in / out) / balance columns by header name, then by content, then (optionally) by asking Claude about the header names only |
| `cashsight/forecast.py` | Holt-Winters forecast of money in and money out, 80% range, 6-month backtest (MAPE) |
| `cashsight/tools.py` | The 10 analysis tools Claude can call, and their JSON schemas |
| `cashsight/recommend.py` | Cost recommendations: café benchmarks + the business's own trends + the matching cost playbook |
| `cashsight/knowledge.py` | TF-IDF retrieval over the knowledge base (RAG) |
| `cashsight/llm.py` | Claude calls: merchant labelling (structured JSON), tool-calling chat loop, monthly briefing |
| `knowledge_base/notes.md` | 15 short notes: IRS estimated tax and payroll deposit rules, Texas sales tax, SBA guidance, cash-reserve practice |
| `knowledge_base/playbooks.md` | 4 sourced cost playbooks (cost of goods and suppliers, labour, rent, utilities) behind the recommendations |
| `data/generate_demo_data.py` | Rebuilds the synthetic café dataset (`python data/generate_demo_data.py`) |

## Run it locally

```bash
pip install -r requirements.txt
mkdir -p .streamlit
echo 'ANTHROPIC_API_KEY = "sk-ant-..."' > .streamlit/secrets.toml   # never commit this file
streamlit run app.py
```

Without a key, the dashboard and forecast still work and the AI features are switched off.

## Put it online (free, public link, no login)

1. Push this folder to a GitHub repository (keep `.streamlit/secrets.toml` out of it; `.gitignore` already does).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **Create app**, pick the
   repository, branch `main`, and main file `app.py`.
3. Under **Advanced settings > Secrets**, paste `ANTHROPIC_API_KEY = "sk-ant-..."`.
4. Deploy. Open the link in a private window to confirm it works without logging in.
5. Set a monthly spending limit on the API key in the Anthropic Console. The app also caps each visitor
   at 25 questions per session.

### Logins

The app opens on a welcome page. **Try the demo** always works and needs no account (a direct link is
`https://blue-bean-cashsight.streamlit.app/?demo=1`). **Log in** checks accounts kept in the app's secrets; add them
under **Settings > Secrets** next to the API key:

```toml
[auth.users]
lucas = "choose-a-password"
partner = "another-password"
```

With no `[auth.users]` section the Log in window points visitors to the demo instead.

Free Streamlit apps go to sleep after a period without visitors. Open the link about 10 minutes before presenting.

## Model and cost notes

- Model: `claude-opus-5-5` for labelling, chat and the briefing, with server-side fallback turned on in case a
  request is declined. Labelling runs once per new merchant (12 merchants in the demo data), not once per transaction.
- Chat uses effort `medium`; labelling uses `low`. Both are set in `cashsight/llm.py`.

## Demo script (about 2 minutes)

1. Dashboard: balance, 12-month totals, monthly chart (15 s).
2. Forecast: January dip, the 80% range, the payroll line, backtest error (20 s).
3. Ask: "Can we afford a $3,000 espresso machine in March?" Open "Numbers used" to show the tool calls (40 s).
4. Ask: "When is our next estimated tax payment, and how much should we set aside?" It cites the IRS note (30 s).
5. Hand the keyboard to the audience.
