# Lift maintenance: work order application
Invented document, written for this project.

## 1 Background
Montelift maintains 1,150 lifts with 38 technicians. Work orders are sent by telephone, and reports come back on paper several days later.

## 2 Users
- Dispatcher: creates and assigns work orders.
- Technician: carries out the work on site.
- Customer: reports faults and reads reports.

## 3 Functions
### 3.1 Fault reports
A customer reports a fault with the lift number and a description. If people are trapped, the fault is urgent and a technician must be on site within 45 minutes.

### 3.2 Planning
The dispatcher assigns a work order to a technician according to area, skills and working hours. The technician accepts or refuses it with a reason.

### 3.3 Work on site
The technician follows a checklist, records the parts used, takes photos and collects the customer's signature. Everything must also work without a network connection and synchronise later.

### 3.4 Reports
A PDF report is sent to the customer within 24 hours after the work.

### 3.5 Preventive maintenance
Each lift receives a visit every 6 weeks. Visits are planned automatically.

## 4 Response times
| Priority | On site within |
|---|---|
| Urgent | 60 minutes |
| High | 4 hours |
| Normal | 3 days |

## 5 Integration
Customers, lifts and spare parts come from the existing ERP system. Its interface is not documented yet.

## 6 Quality
- The application is available 99.5 % of the time.
- Only the technicians concerned can see the access codes of buildings.
- Response must be good on the technicians' current phones.

## 7 Excluded
Invoicing stays in the ERP.
