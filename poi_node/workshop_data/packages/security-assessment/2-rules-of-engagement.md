# Rules of Engagement

| | |
|---|---|
| Lead tester | {{tester_contact}} |
| Contact of the owner at any hour | {{emergency_contact}} |
| Time | {{start}} to {{end}}, {{allowed_hours}} |
| Tests come from | {{source_addresses}} |

## Before

- The signed authorization is in the hands of the lead tester. Without it, no test starts.
- Each target is compared with the list in the authorization. A name that now points to another owner is out of scope.
- Blockchain contracts are tested on a local fork of the chain. Nothing is sent to the live chain.

## During

- Every action on a target is logged with time, source, target and command.
- A critical weakness is reported to the owner by telephone within 24 hours, before the report.
- When something breaks, testing stops, the contact of the owner is called, and the last actions are handed over.
- A weakness is shown with the smallest harmless proof. Data of real people is not copied.

## After

- Test accounts, files and access are removed and listed in the report.
- Data: {{data_rule}}
