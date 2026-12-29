# Method

This document moves from the idea in plain words to the event-driven replay, the exact linear-programming bound, the building background, and five exercises with answers. Prerequisites: basic algebra, integrals and Python. Inline symbols are written as `code`; display formulas are in `math` blocks.

## 1. The idea in plain words

A garage has one connection limit `C` in kW. Several electric cars arrive, ask for `E` kWh, have their own maximum charging power `P`, and leave at a known time. The garage controller decides at every moment how much power each present car receives.

Three simple rules are compared:

- **Equal share** (water-filling): all present cars receive the same power, except a car that cannot take its share because its own maximum is lower. What such a car cannot use goes to the others.
- **First come, first served**: the earliest arrival gets as much power as it can take, the next arrival gets what is left, and so on.
- **Leaving time first**: the car that leaves earliest gets as much power as it can take, then the next earliest, and so on.

A session is **short** when more than 0.1 kWh is still missing at departure.

### A small worked example

Car A is at the garage from hour 0 to hour 2, asks for 4 kWh, and can take at most 2 kW. Car B stays from hour 0 to hour 4, asks for 6 kWh, and can take at most 3 kW. Put the connection at `C = 2.5` kW.

- With **equal share**, both cars get 1.25 kW during hours 0 to 2. A receives `1.25 times 2 = 2.5` kWh, so 1.5 kWh is missing and A is short. B gets 2.5 kWh early and, after A leaves, takes 2.5 kW for 2 h, reaching its 6 kWh exactly.
- With **leaving time first**, A has the earlier departure. A takes 2 kW (its own maximum) for 2 h and receives its 4 kWh. B takes the remaining 0.5 kW for 2 h, then 2.5 kW for 2 h, reaching `0.5 times 2 + 2.5 times 2 = 6` kWh. Neither car is short.

The same 2.5 kW connection succeeds or fails depending only on the rule. With full future knowledge, 2.5 kW is also the best possible: total demand is 10 kWh over 4 h, so no connection below 2.5 kW can deliver it.

## 2. Sessions and notation

For session `i`:

```math
a_i \quad \text{arrival}, \qquad d_i \quad \text{departure}, \qquad T_i = d_i - a_i, \qquad E_i \quad \text{requested energy}, \qquad P_i \quad \text{car power limit}
```

Hours are counted from 2018-01-01 00:00 local clock time. If the source data have `E_i / P_i > T_i`, loading raises the power to `(E_i / T_i) * 1.000001` so that the request is physically possible.

The **slack** of a session is the free time left after charging at full car power:

```math
S_i = T_i - \frac{E_i}{P_i}
```

For a given connection `C`, the controller chooses a draw `p_i(t)` for each present car. The constraints are

```math
0 \le p_i(t) \le P_i, \qquad \sum_i p_i(t) \le C
```

The delivered energy, missing energy and short flag are

```math
D_i = \int_{a_i}^{d_i} p_i(t) \thinspace dt, \qquad M_i = \max(0, E_i - D_i), \qquad \text{short}_i = [M_i \gt 0.1]
```

The **needed connection** for a rule is

```math
C_{\mathrm{need}} = \inf \lbrace C : \max_i M_i(C) \le 10^{-6} \text{ kWh} \rbrace
```

The study finds this value by bisection, which assumes that a larger connection never makes things worse. For ASK this was checked from 21.1 to 64 kW in steps of 0.1 kW with the leaving-first rule: no session is short. This is stricter than the short definition. In real data a few rushed sessions with almost no slack set `C_need`; the median session has 8.69 h of slack and the 25th percentile 1.32 h.

## 3. The three rules

### Equal share (water-filling)

At each instant, let `lambda` be the water level. Every present car gets

```math
p_i = \min(P_i, \lambda), \qquad \sum_i p_i = \min(C, \sum_i P_i)
```

Cars with `P_i < lambda` are capped at their own power and the rest of the connection is shared equally among the remaining cars. This is why a car that cannot use its equal share does not waste it.

### First come, first served

Sort present cars by `(a_i, d_i)` ascending. Give the first car `min(P_i, C)`, subtract that from the remaining capacity, and continue down the list. The tie-break by departure time is the convention used in this repository.

### Leaving time first

Sort present cars by `(d_i, a_i)` ascending and allocate sequentially as above. When stated departure times `s_i` are supplied, the sort uses `(s_i, a_i)` while every car still departs at its real `d_i`. This models a garage that trusts the driver's stated time.

### The 6 A minimum

A charger cannot deliver less than 6 A. The minimum non-zero power for a car is

```math
m_i = \min(P_i, 4.14 \text{ kW}) \quad \text{if } P_i \gt 8 \text{ kW}, \qquad m_i = \min(P_i, 1.38 \text{ kW}) \quad \text{otherwise}
```

A car that would receive less than `m_i` waits with zero power. For `first` and `leaving`, a priority car that cannot receive its minimum is skipped and later cars may use the remaining capacity.

For `share` with the 6 A minimum, the controller tracks the cumulative energy `R_i(t)` each present car has received so far. At each renewal it sorts present cars by `R_i(t)` ascending, admits each car whose minimum fits in the remaining capacity, reserves `m_i`, and shares the leftover equally up to each car's `P_i`. The choice is renewed at every arrival, departure or full event, and at least every 0.25 h while any car waits.

## 4. Exact event-driven replay

Between events, every present car's allocation is constant, so the replay jumps from event to event instead of stepping through time. The events are:

1. an arrival at `a_i`;
2. a departure at `d_i`;
3. a car becoming full at `t + r_i / p_i`, where `r_i` is its remaining energy;
4. for `share` with the 6 A minimum, a renewal time `t + 0.25` h while a car waits.

At each event the allocation is recomputed for the present cars, the time to the next event is the minimum over those candidates, and each present car receives `p_i * dt` capped by its remaining energy. The replay is exact for the constant-power battery model. The Python implementation is in `src/evgarage/garage.py`.

## 5. Hand example: sharing fails, leaving first works

For the example from Section 1, `P_A = 2`, `P_B = 3`, `E_A = 4`, `E_B = 6`, `d_A = 2`, `d_B = 4`.

At `C = 2.5` with equal share, during hours 0 to 2 the water level is `2.5 / 2 = 1.25` kW, below both car limits. Thus

```math
D_A = 1.25 \times 2 = 2.5, \qquad M_A = 1.5 \gt 0.1
```

and A is short. With leaving time first, A receives 2 kW and B receives 0.5 kW during the first two hours, then B receives 2.5 kW:

```math
D_A = 2 \times 2 = 4, \qquad D_B = 0.5 \times 2 + 2.5 \times 2 = 6
```

Neither is short. The smallest connection for `share` is 4 kW: the water level becomes 2 kW, A receives its 4 kWh, and B has 4 kWh by hour 2 and takes its last 2 kWh after A has left. The smallest connection for `leaving` is 2.5 kW, equal to the best possible value `(4 + 6) / 4`.

## 6. Why leaving first is not always best possible

When every car has its own power limit, charging the earliest car at its maximum can finish it early and still starve a slower car. Consider:

- Car A: present 0 to 2 h, asks for 20 kWh, car limit 11 kW. It needs on average 10 kW.
- Car B: present 0 to 4 h, asks for 11 kWh, car limit 3 kW.

With leaving time first, A takes 11 kW from hour 0 until it is full at `20 / 11 = 1.818` h. B receives the leftover `C - 11` kW during those 1.818 h, then 3 kW for the remaining `2.182` h. B receives

```math
D_B = (C - 11)\frac{20}{11} + 3(4 - \frac{20}{11})
```

For B to receive 11 kWh, this requires `C` of about 13.45 kW. With full future knowledge, `C = 12.5` kW is enough: give A 10 kW for 2 h (20 kWh) and B 2.5 kW for 2 h plus 3 kW for 2 h (11 kWh). The fast car had spare time, so charging it at its 11 kW limit early was wasteful. The LP knows this; leaving-first does not.

## 7. Exact lower bound with full future knowledge

Divide time at every arrival and departure, giving intervals `k` of length `dt_k` and a set of present cars. The variable `p_{ik}` is car `i`'s power in interval `k`, and `C` is the connection. The linear program is

```math
\min C
```

subject to

```math
0 \le p_{ik} \le P_i, \qquad \sum_i p_{ik} \le C \quad \forall k, \qquad \sum_k \Delta t_k p_{ik} = E_i \quad \forall i
```

Only intervals inside car `i`'s stay appear for that car. The implementation builds sparse matrices and solves with HiGHS through `scipy.optimize.linprog`. Because the LP can see the entire future and may use non-causal allocations, no causal rule can need less than its value. For ASK the LP gives 19.20 kW; leaving-first needs 21.0 kW and equal share needs 47.5 kW.

## 8. Reading the results

The study in `results/study.json` replays all 12 garages, sweeps connection sizes with and without the 6 A minimum, perturbs stated leaving times with normal errors of 0.5, 1, 2 and 4 h over 20 seeds, builds synthetic garages of 5 to 80 cars from four-week windows, and tests two what-if scenarios. The main practical finding is that at 24 kW in ASK, leaving-first leaves no short session while equal share leaves 64 sessions short, yet equal share still delivers 99.8 % of the energy. The gap is concentrated in the rushed sessions with little slack.

## 9. Exercises with answers

**Exercise 1.** Two cars with limits 3.5 kW and 11 kW share a 9 kW connection. What does water-filling give each?

*Answer.* Total capacity 9 kW is below `3.5 + 11 = 14.5` kW. The water level is `9 / 2 = 4.5` kW, above the first car's limit, so the first car is capped at 3.5 kW and the second receives `9 - 3.5 = 5.5` kW, below its 11 kW limit. Shares: 3.5 kW and 5.5 kW.

**Exercise 2.** In the hand example of Section 5, what connection does equal share need for zero missing energy, and why?

*Answer.* 4 kW. At `C = 4`, the water level during hours 0 to 2 is 2 kW, which fills A with 4 kWh by hour 2. B also receives 4 kWh by then and gets its last 2 kWh after A has left. Below 4 kW both cars share the connection for the whole two hours, so A receives `(C / 2) * 2 = C` kWh and misses `4 - C > 0`.

**Exercise 3.** In the same example, why is 2.5 kW the best possible connection?

*Answer.* Total requested energy is `4 + 6 = 10` kWh and the occupied span is 4 h, so any connection `C` must satisfy `4C >= 10`, giving `C >= 2.5`. At `C = 2.5`, give A 2 kW for 2 h (4 kWh) and B 0.5 kW for 2 h plus 2.5 kW for 2 h (6 kWh), which respects both car limits.

**Exercise 4.** A single car has 11 kW car limit, requests 20 kWh and stays 10 h. What connection is needed under equal share without and with the 6 A minimum?

*Answer.* Without the 6 A minimum, the average need is `20 / 10 = 2` kW; at `C = 2` kW the car receives 2 kW for 10 h, so the needed connection is 2.0 kW. With the 6 A minimum, a car above 8 kW has `m = 4.14` kW. Any connection below 4.14 kW leaves the car waiting with zero power, so the needed connection is 4.14 kW. Once admitted at 4.14 kW, the car fills in `20 / 4.14 = 4.83` h and then stops drawing.

## 10. The garage behind a building

The garage of Sections 1 to 9 stands alone. Now a building of homes shares the same connection. Let `d(t)` be the building demand in kW, constant within each half hour, and let `C` be the shared connection. Homes are served first, so the power available to the cars is

```math
C_{\mathrm{cars}}(t) = \max(0, C - d(t)), \qquad p_i(t) \le P_i, \qquad \sum_i p_i(t) \le C_{\mathrm{cars}}(t)
```

The replay of Section 4 adds every half-hour border as an event, so the allocation stays constant between events. Without a background, or with `d(t) = 0`, the replay is unchanged. The connection must satisfy `C >= max d(t)`. `plug_and_charge` with a background is

```math
C_{\mathrm{plug}} = \max_t \left( d(t) + \sum_i p_i^{\mathrm{uncontrolled}}(t) \right)
```

where each car draws its maximum power from arrival until full. The LP of Section 7 adds the half-hour borders to its time grid and, on every interval where at least one car is parked, replaces `sum over i of p_ik <= C` by

```math
\sum_i p_{ik} \le C - d_k, \qquad C \ge \max_t d(t)
```

Only intervals where cars are parked carry that constraint. `needed` bisects over the same replay with `C` at least the building peak.

### Hand example

One car stays for two half hours, from hour 0 to hour 1, asks for 2 kWh and can take 3 kW. The homes draw 3 kW in the first half hour and 1 kW in the second. At `C = 4` kW, the car receives 1 kW for 0.5 h and then 3 kW for 0.5 h:

```math
D = 0.5 \times 1 + 0.5 \times 3 = 2 \text{ kWh}
```

In general, for `3 <= C <= 4`, the available energy is `0.5 (C - 3) + 0.5 (C - 1) = C - 2`, which reaches 2 kWh only at `C = 4` kW. This is above the 3 kW peak of the homes, so the needed connection is 4 kW. At that connection the whole connection is used in both half hours: 3 + 1 = 4 kW and then 1 + 3 = 4 kW. With everyone at once, the car draws 3 kW at hour 0 and the total is 3 + 3 = 6 kW. The best possible connection is also 4 kW, because the car must receive its 2 kWh under the same two half-hour limits.

### Calendar mapping

The homes are half-hourly London smart-meter demand for 2013 and the cars are Norwegian sessions from 2018 to 2020. They are joined by calendar, not measured in one building. Local garage time `t` maps to the London table by shifting back 261 weeks in 2018, 313 weeks in 2019 and 365 weeks in 2020. For example, 2019-01-14 is a Monday that maps to Monday 2013-01-14. Then the London local clock is converted to GMT by moving one hour earlier while British Summer Time holds, that is for GMT instants from 2013-03-31 01:00 inclusive to before 2013-10-27 01:00. For example, 2019-07-01 18:00 local time maps to 17:00 GMT. The row in the 17,520-row table is

```math
r = \left\lfloor \frac{\text{seconds since 2013-01-01 00:00 GMT}}{1800} \right\rfloor \bmod 17520
```

The mapping covers local half hours from 2018-11-12 00:00 to 2020-02-08 00:00; times outside that range raise `ValueError`.

### Why a time window gives a valid bound

The full LP over fifteen months is large. For the study, leaving-first is replayed at 0.3 kW below its needed connection. For every session that then misses more than `1e-6` kWh, all sessions arriving within 60 h of it form one window `W`. Any feasible schedule for the whole record uses connection `C`, meets every session's energy within its stay and respects every instantaneous limit. Restricting that schedule to the sessions in `W` is feasible for the LP on `W`, so the optimal LP value of `W` cannot exceed `C`. Each window is therefore a valid lower bound for the whole record, and the largest window value is also a lower bound. Sessions outside `W` are omitted, so the window bound can be below the full-record LP value.

### Exercise 5

One car stays for one hour (two half hours), asks for 2 kWh and can take at most 3 kW. The homes draw 2 kW in the first half hour and 1 kW in the second. What connection is needed, what is the peak with everyone at once, and what is the best possible connection?

*Answer.* For `2 <= C <= 4`, the car can draw `C - 2` kW in the first half hour and `C - 1` kW in the second, so its energy is `0.5 (C - 2) + 0.5 (C - 1) = C - 1.5` kWh. This reaches 2 kWh at `C = 3.5` kW, where the car gets 1.5 kW then 2.5 kW, both below its 3 kW limit, and 3.5 kW is above the 2 kW homes peak. The needed connection is 3.5 kW. With everyone at once the car draws 3 kW while the homes draw 2 kW, so the peak is 5 kW. The best possible connection is also 3.5 kW because the car's 2 kWh requirement gives the same lower bound.
