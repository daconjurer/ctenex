# Energy exchange: core concepts

Energy is traded both through private bilateral ("OTC") deals and on organised **exchanges**.
An exchange brings buyers and sellers together in one place and matches their orders under a fixed, public set of rules.
This document covers the basics that the codebase models.

## Participants

- **Physical players** produce or consume energy: power plants, large industrial consumers, gas storage operators, wind farms.
  They trade to manage their real position, for example a plant selling its expected output for next month.
- **Trading companies** neither produce nor consume energy; they trade to profit from price moves and to provide liquidity.
- **Market makers** are trading companies that continuously quote both a buy and a sell price, earning the **spread** between them and ensuring others can always trade.
- **Banks** occasionally trade for themselves or to help clients hedge energy price risk.

## Orders

A participant tells the exchange what it wants to do by submitting an **order**.

- A **limit order** sets both a quantity and a price bound: "buy 10 MW of March 2025 baseload power at £150/MWh or lower".
  It only trades at that price or better; otherwise it rests in the book and waits.
- A **market order** sets only a quantity and trades immediately against whatever is available, accepting the resulting price.
  It is used when speed matters more than price.

In the codebase these are `OrderSide` (buy/sell) and `OrderType` (limit/market) on the `Order` model.

## The order book

The exchange keeps one **order book** per contract, with two sides:

- The **bid side** lists all buy orders, best (highest) price first.
- The **ask side** (or offer side) lists all sell orders, best (lowest) price first.

The gap between the best bid and the best ask is the **spread**.
A narrow spread usually means an active, liquid market.

## Matching: a worked example

Order book for March 2025 UK baseload power:

| Bid (buyers) | Ask (sellers) |
| --- | --- |
| £150.50 - 4 MW | £151.00 - 7 MW |
| £150.00 - 6 MW | £151.50 - 3 MW |
| £149.50 - 8 MW | £152.00 - 5 MW |

A **market buy** for 10 MW fills against the ask side, best price first:

1. 7 MW at £151.00
2. 3 MW at £151.50

Average fill price: £151.15/MW.

A **limit buy** for 10 MW at £150.75 does not cross the best ask (£151.00), so it rests at the top of the bid side and waits for a seller willing to meet it.

### Price-time priority

When several orders sit at the same price, the one received first trades first ("first in, first out").
This is the fairness rule the matching engine enforces.
A trade executes at the price of the order that was already resting in the book, not the price of the incoming order.

## Contracts

Exchange-traded energy contracts have standardised terms so that "5 March contracts" means the same thing to everyone:

- **Commodity**: power, gas, and so on.
- **Delivery period**: the window the energy is delivered over, for example a month, a quarter, or a year.
  Flexible periods with an explicit start and end datetime are increasingly common.
- **Delivery location**: the grid or hub where delivery happens.
- **Contract size**: the amount of energy one contract represents, for example 1 MW of continuous power for every hour of the delivery period.
- **Tick size**: the smallest allowed price increment, for example £0.01/MWh.
  Prices must always be a multiple of the tick size.

Example: "UK Baseload Power March 2025" delivers 1 MW for every hour in March 2025 through the UK grid, with a £0.01/MWh tick.

In the codebase a contract is a row of the contract registry (`ContractRow`, the `metadata.contracts` table), keyed by its `ContractId`.

## Clearing (out of scope here)

Real exchanges sit behind a **clearing house** that guarantees trades, collects margin (collateral), and settles gains and losses daily so risk does not accumulate.
This codebase models order entry and matching only; clearing and settlement are not implemented.
