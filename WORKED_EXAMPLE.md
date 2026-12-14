# Worked example: check the engine with a calculator

This example is small enough to solve by hand. The engine solves the same network in `validate.py`, and every figure below must match it exactly. `python validate.py` prints the comparison.

## The network

| Item | Value |
|---|---|
| Days | 1 to 4 |
| Plant P | makes product Y. Each Y needs **2** units of component X. Capacity **3** Y a day. |
| Lane P to customer A | **1** day |
| X at the plant on day 1 | **4** |
| X arriving on day 3 | **6** |
| Customer A wants | **2** on day 2, **2** on day 3, **3** on day 4 (total 7) |
| Price / variable cost | 100 / 70, so contribution **30** per unit |
| Delay penalty | **5** per unit per day owed |
| End of horizon | half of what is still owed is lost (lost share **0.5**); the other half waits **2** more days |

## Step 1: what can be made, and when

| Day | X available | Can make (X / 2, at most 3) | Made | X left | Reaches A on |
|---|---|---|---|---|---|
| 1 | 4 | 2 | 2 | 0 | day 2 |
| 2 | 0 | 0 | 0 | 0 | |
| 3 | 0 + 6 | 3 | 3 | 0 | day 4 |
| 4 | 0 | 0 | 0 | 0 | |

Anything made on day 4 would reach A on day 5, after the plan ends, so nothing is made then. X in = 4 + 6 = 10. X used = 5 × 2 = 10. Closing X = 0. **No inventory has been created.**

## Step 2: deliveries and what is owed

| Day | Due that day | Arrives | Delivered | Still owed at day end |
|---|---|---|---|---|
| 1 | 0 | 0 | 0 | 0 |
| 2 | 2 | 2 | 2 | 0 |
| 3 | 2 | 0 | 0 | 2 |
| 4 | 3 | 3 | 3 | 2 |

Delivered = 5. Demand 7 = delivered 5 + still owed 2. **Nothing is double counted.**

## Step 3: the money

| Line | Working | Value |
|---|---|---|
| Contribution | 5 × 30 | **150** |
| Delay penalty | owed 2 on day 3 + 2 on day 4 = 4 unit-days × 5 | **20** |
| End-of-horizon cost | 2 owed × (0.5 × 30 lost + 0.5 × 5 × 2 days) = 2 × (15 + 5) | **40** |
| **Net value** | 150 − 20 − 40 | **90** |

## Step 4: revenue at risk, kept apart from confirmed loss

Deliveries clear the oldest order first.

- Day 2: the 2 due are delivered on time.
- Day 3: the 2 due are not delivered, so they are **late**.
- Day 4: 3 arrive. The first 2 clear day 3's order, late. Only 1 of day 4's 3 is on time, so 2 of them are **late**.

Units at risk = 2 + 2 = **4**, so revenue at risk = 4 × 100 = **400**. That splits, with nothing counted twice, into:

| Part | Units | Revenue |
|---|---|---|
| Recovered late, inside the plan (day 3's 2, delivered day 4) | 2 | **200** |
| Still owed at the end, carried over (2 × 0.5) | 1 | **100** |
| Still owed at the end, lost (2 × 0.5) | 1 | **100** |
| **Total** | **4** | **400** |

Only the last row, **100**, is confirmed revenue loss (contribution lost = 1 × 30 = 30). The other 300 is exposure that was recovered or deferred.

## What this proves

1. The engine creates no stock: components in = components used + closing stock.
2. It does not count units twice: demand = delivered + owed, and revenue at risk = recovered + carried + lost.
3. It values the end of the horizon instead of ignoring it.
4. The same rules, run on the full ABC network, pass the same conservation checks in every scenario (`python validate.py`).
