# Economics of {{project_name}}

These are scenarios, not forecasts. Nobody can know how many will be sold.

| | |
|---|---|
| Costs before launch | ${{fixed_costs}} |
| Price | {{price}} |
| Largest supply | {{supply}} |
| Must be sold to cover the costs | {{break_even}} |

## Calculate

`python -m poi_node.dev workshop run algorithm:break-even fixed=20000 price=50 variable=2 fee_percent=5`

`python -m poi_node.dev workshop run algorithm:sales-scenarios fixed=20000 price=50 variable=2 fee_percent=5 units=0 units=100 units=1000`

| Case | Sold | Result in dollars | What would have to be true |
|---|---|---|---|
| Nobody buys | 0 | minus ${{fixed_costs}} | The most common failure. Can {{issuer}} bear it? |
| Few buy | | | |
| Costs are covered | {{break_even}} | 0 | |
| It goes well | | | Name the evidence, such as signed orders or a waiting list |

## Decide before you spend

| Question | Answer |
|---|---|
| How many people said in writing that they would buy, before any money was spent? | |
| At which point do you stop, and who decides? | |
| Could the same work be sold as a service or product with less risk? | |

Not done here: buying from yourself to show volume, secret insider shares, paid praise without saying so, and promises of profit. They are fraud or market manipulation.
