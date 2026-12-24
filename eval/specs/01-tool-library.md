# Tool Library: client specification
Invented document, written for this project.

## 1 Context
The neighbourhood association "Les Outils Partagés" lends tools to its 340 members. Today, loans are written in a paper notebook. Tools are lost and nobody knows what is available.

## 2 Users
- Member: borrows tools.
- Volunteer: works at the desk, hands out tools and takes them back.
- Manager: maintains the catalogue and follows the activity.

## 3 Functions
### 3.1 Catalogue
Members search tools by name or category and see whether each tool is available. The manager adds, edits and withdraws tools. Each tool has a name, a category, a photo, a condition and a deposit amount.

### 3.2 Reservations
A member reserves an available tool for a start date. A member may have at most 3 active loans or reservations. A reservation that is not collected within 48 hours is cancelled automatically.

### 3.3 Loans and returns
The volunteer records the hand-over and the return. A loan lasts 14 days and may be extended once if nobody else reserved the tool. When a tool comes back damaged, the volunteer records the damage and the tool becomes unavailable.

### 3.4 Reminders
The system sends an e-mail 2 days before the due date and when a loan is late. Late members must be penalised.

## 4 Loan rules
| Category | Maximum duration | Deposit |
|---|---|---|
| Hand tools | 14 days | 0 EUR |
| Power tools | 7 days | 50 EUR |
| Garden machines | 3 days | 100 EUR |

## 5 Quality and constraints
- The pages must load fast, including on a phone.
- Members' personal data must comply with the GDPR.
- The budget is 6,000 EUR and the first version is expected in 3 months.
- The site is hosted in the European Union.

## 6 Out of scope
Online payment of deposits and a native mobile application are not part of the first version.
