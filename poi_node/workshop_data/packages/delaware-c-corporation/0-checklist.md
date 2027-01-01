# Forming {{company_name}}: what to do, in order

Amounts and rules were checked against the official pages in January 2027. They change, so look at the linked page before you pay or file.

| Step | What | Who | Official source |
|---|---|---|---|
| 1 | Search the name, and reserve it if you want to hold it: $75 for 120 days, not required | You | [Delaware: how to form](https://corp.delaware.gov/howtoform/) |
| 2 | Engage {{registered_agent}} as registered agent. A street address in Delaware is required; the agent's fee is private | You | [Delaware: agents](https://corp.delaware.gov/agents/) |
| 3 | Have a lawyer review this package | Lawyer | |
| 4 | File `1-certificate-of-incorporation.md`, moved to the official form or your lawyer's. State fee from $109; it rises with the number and par value of shares | Incorporator | [Fee schedule, August 2026](https://corpfiles.delaware.gov/Fee_Schedule/AugustFee2026.pdf) |
| 5 | Sign `2-incorporator-consent.md`, adopt `3-bylaws.md`, sign `4-board-consent.md` | Incorporator, directors | |
| 6 | Apply for the EIN, after the state has formed the company. It is free and comes at once | The responsible party, in person | [IRS: get an EIN](https://www.irs.gov/ein) |
| 7 | Sign `5-stock-purchase-agreement.md` and `6-ip-assignment.md`, and really pay the price | Founder | |
| 8 | File the section 83(b) election, if the shares vest: Form 15620, within **30 days** after the transfer. A late election is not possible | Founder | [Form 15620](https://www.irs.gov/pub/irs-pdf/f15620.pdf) |
| 9 | Open a bank account in the name of the company. Never mix private money with it | Officers | |
| 10 | Register in {{home_state}} when the company works there, with its own fees and taxes | Officers, lawyer | |
| 11 | Ask the lawyer which securities exemption covers the founder shares, and which notice {{home_state}} wants | Lawyer | |
| 12 | Check whether beneficial owners must be reported. Since 2025 this covers companies formed in other countries, not those formed in the United States | You | [FinCEN](https://www.fincen.gov/boi) |

**Personal numbers:** the EIN application and the 83(b) form ask for a Social Security number. Write it only there, yourself. It does not belong in this package, in an email or in a chat with an AI.

## Every year

| By | What |
|---|---|
| March 1 | Delaware annual report ($50) and franchise tax, online. Late: $200 and 1.5% interest a month |
| June 1, September 1, December 1 | Advance payments, only when the yearly franchise tax is $5,000 or more |
| 15th day of the 4th month after {{fiscal_year_end}} | Federal corporate tax return, Form 1120. Ask an accountant |
| Once a year | Meeting or written consent of the stockholders to elect directors |
| As billed | Registered agent; taxes, reports and licences of {{home_state}} |

## Franchise tax: use the cheaper method

Delaware first shows the tax by authorized shares, which is high for a start-up. The method by assumed par value capital is usually far lower, with a minimum of $400. Calculate both:

`python -m poi_node.dev workshop run algorithm:delaware-franchise-tax authorized=10000000 par=0.0001 issued=8000000 assets=10000`
