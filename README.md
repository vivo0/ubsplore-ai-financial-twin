# UBSPLORE — AI Financial Twin

**One choice. Many possible futures. Don't predict the future. Make it explorable.**

> Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan.

This repository contains the team implementation only: the code, the model parameters, the tests and the interface.
It uses synthetic data used for UBS challenge. It is an exploration tool. It is not financial advice and it is not a forecast.

The full specification is in [`SPECS.pdf`](SPECS.pdf).

## What it does

A person describes a decision in plain words ("I do a master's, then I work").
A language model translates the sentence into typed actions. A deterministic engine calculates every number.
The interface shows each decision as a road on a pixel-art map and compares it with the baseline.

| Part | Folder | Role |
|---|---|---|
| Twin | `twin/` | Reads the synthetic records, reconciles them and builds the financial state of a profile |
| Engine | `engine/` | Simulates a plan month by month, in one central world and in 1,000 macro worlds |
| AI layer | `ai/` | Translates language into engine actions and explains engine facts. It never calculates |
| Contracts | `contracts/` | Pydantic models shared by all parts |
| API | `api/` | FastAPI service |
| Interface | `src/ui/` | React and TypeScript application (Italian, English, German, French) |
| Parameters | `params/` | Assumptions with source and range, tax table, decision catalogue |
| Tests | `tests/` | 101 automated tests |

## Setup

Requirements: Python 3 and Node.js. The team tested with Python 3.13 and Node.js 24.

### 1. Get the challenge data

The synthetic data set belongs to the challenge organizers and is **not** in this repository.
Copy the `Data/` folder from the official challenge repository into the root of this repository:

```
Data/
  synthetic-profiles.csv        synthetic-cash-balances.csv   synthetic-accounts.csv
  synthetic-assets.csv          synthetic-liabilities.csv     synthetic-goals.csv
  life-events.csv               synthetic-transactions.zip
```

### 2. Start the backend

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m twin show P00001        # the state of the fictional profile Alexia
.venv/bin/python -m engine P00001           # her plans in the central world
.venv/bin/uvicorn api.main:app --reload     # API documentation at http://localhost:8000/docs
```

### 3. Build the interface

```bash
cd src/ui && npm install && npm run build && cd ../..
```

The API then serves the interface at http://localhost:8000/.
For development, run `npm run dev` in `src/ui` and open http://localhost:5173.

### 4. Optional: enable the AI layer

Copy `.env.example` to `.env` and set `OPEN_ROUTER_KEY`. Never commit `.env`.
Without a key, the engine, the comparisons and the analysis endpoints still work. The language endpoints do not.

## Reproduce one scenario

```bash
curl -s -X POST localhost:8000/compare -H 'content-type: application/json' -d '{"profile_id":"P00001"}'
```

The response compares the baseline of Alexia with four plans: work now, master's, move abroad and part-time master's.

## Run the tests

```bash
.venv/bin/python -m pytest tests -q
```

The tests need the `Data/` folder and the built interface (step 3). Result on 2026-12-04: 101 passed.

## Known limits

See section 10 of [`SPECS.pdf`](SPECS.pdf). The main ones:

- The income tax table is indicative. The team verified only one point against the official calculator.
- Salaries abroad, living costs abroad and event probabilities are placeholders with wide ranges.
- The horizon is 10 years. This horizon penalises education.
- The macro worlds are conditional scenarios under assumed distributions. They are not forecast probabilities.

## Attribution and rights

Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan.

The challenge concept, the synthetic data and the challenge documentation belong to their rights holders and are not redistributed here.
The code in this repository is the independent work of the team.
The interface shows a UBS-themed mark because the project is a submission to a UBS challenge. UBS does not endorse this project.
