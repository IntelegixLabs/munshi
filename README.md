# Munshi - books for kirana shops

Munshi is a **phone-first Progressive Web App** for Indian kirana shops, wholesalers and distributors. A photo of a purchase bill becomes checked, GST-ready books and then tells the owner **where money is leaking and what to do today**.

It uses **BharatGen's Patram 1.5** AI.

Youtube Video Link: [https://youtu.be/ufPTDKdoU7E](https://youtu.be/ufPTDKdoU7E)

---
### Meaning

#### munshi (/ˈmuːnʃiː/)


Munshi is a South Asian word for a clerk, secretary, accountant, or language teacher.


Hindi (हिन्दी): मुंशी का मतलब दफ़्तर या अदालत का क्लर्क, हिसाब-किताब रखने वाला (मुनीम), लेखक, या भाषा सिखाने वाला शिक्षक होता है; यह एक सम्मानजनक उपाधि और उपनाम भी है.


---

## Long story short

Lakshmi runs **Lakshmi Kirana**, a kirana shop in Hyderabad. Dozens of suppliers hand her bills.

The bills are in:

- printed,
- thermal, dot-matrix,
- handwritten
- and Hindi-English.

At month end someone types them in.

Money slips away quietly because:

- One mistyped GSTIN character, and the bill does not match GSTR-2B.
- The bill says 12 kg of moong dal, but only 10 kg arrived.
- The rate went up and nobody noticed, so she still sells at the old margin.
- A supplier never reported the bill, so her tax credit is stuck.
- She forgets who must be paid when, and who owes her.

**Munshi** is the accountant she cannot afford. She takes a photo at the delivery door, and Munshi says:
- *Pay OM Sai Provisions*,
- *Dispute Mustard Oil rate, up by ₹5/L*
- *Call supplier Prem Chand General Stock*
- *raise sugar price by ₹1 per kg (+2.27%)*
- *reduce Wheat Flour by ₹2 per kg (-4.55%)*

OR Ask using voice, like "Kisko paise dene hain?" and get an response pulled straight from your shop.

---

## Features

- **Scan & Read** — camera or file upload (JPG, PNG, PDF); extracts supplier, GSTIN, line items, taxes (SGST, CGST, IGST) and totals using AI or OCR
- **Rules Engine** — 10 deterministic GST checks run on every bill includes GSTIN checksum, tax-type, line math, taxable sum, total math, future date, duplicates and more
- **Delivery Check** — confirm received quantities. Short or damaged items automatically create a debit note ready to share on WhatsApp
- **GSTR-2B Matching** — upload the portal JSON or a CSV for any month; instantly see matched bills, mismatches and credit at risk per supplier
- **Books & Exports** — monthly purchase register (CSV) and Tally-ready XML where debits equal credits
- **Price Watch** — spot rate increases per item, see the margin impact and get a suggested selling price
- **Pay Calendar** — upcoming due dates, 180-day ITC reversal warnings and MSME payment-limit alerts
- **Udhaar Khata** — customer credit sales, part payments, ageing buckets and polite WhatsApp reminders
- **Stock & Reorder** — received quantities flow into stock; different bill spellings map to one item; reorder list grouped by supplier
- **Supplier Link** — share an expiring, login-free secure link so a supplier can respond to a dispute or missing invoice
- **Voice** — ask "Kisko paise dene hain?" and get an answer pulled straight from the database

---

## Setup

The backend and MySQL both run in **Docker**. Run all `docker compose` commands from the `backend/` folder.

## Prerequisites

- Docker (for the backend)
- Node 18+

## Steps

#### Pull the repo
```bash
git clone
```

### After pulling the repo

First, setup your .env from the .env.example inside both the **backend** and **frontend** directories.

Then open 2 terminals and navigate to **frontend** in one and **backend** in the other.

**Note:** Make sure your spin up the docker before moving to next steps.

## Setup - backend

```bash
docker compose up --build
```

```bash
docker compose exec backend alembic upgrade head
```

```bash
docker compose exec backend python -m seeds.seed
```

```bash
docker compose exec backend python -m scripts.check_ai
```

```bash
docker compose exec backend pytest
```

The backend API is now available at **http://localhost:8000**.

### Switching AI Provider

Change only three variables in backend `.env`

# Example: switch to BharatGen Patram 1.5
```bash
AI_PROVIDER=bharatgen
AI_MODEL=patram1.5-7B
AI_API_KEY=sk-...
AI_BASE_URL=        # leave empty for SDK default
```

Then restart: `docker compose up --build`

---

## Setup — frontend

### Steps

```bash
npm install
```
```bash
npm run dev
```

The app opens at **http://localhost:5173**.

---

## Demo Credentials and details

After running the seed script:

| Field | Value |
|-------|-------|
| **Username** | `lakshmi` |
| **Password** | `lakshmi` |
| **Shop Name** | Lakshmi Kirana |
| **GSTIN** | `36RUCPK1142D2ZQ` |

A sample bill image is included in `backend/seeds/sample_bills/` — scan it in the app to see the full extraction and rules flow.

## Additional details (not required, but just in case)

### Full reset and wipe the volume (basically reset the app to play with and test)
```bash
docker compose down -v
```
```bash
docker compose up -d --build
```
```bash
docker compose exec backend alembic upgrade head
```
```bash
docker compose exec backend python -m seeds.seed
```
---

## Screenshots

| Today Screen: Money Needing Your Attention | Scan & Upload a Bill | Bill Review |
|:---:|:---:|:---:|
| <img src="assets/screenshots/screenshot01.png" alt="Today screen" width="100%"> | <img src="assets/screenshots/screenshot04.png" alt="Scan screen" width="100%"> | <img src="assets/screenshots/screenshot05.png" alt="Bill review" width="100%"> |

| Bill Review: Rules Engine Results | Needs a Look: Failed Checks Highlighted | Delivery Check: Confirm Quantities |
|:---:|:---:|:---:|
| <img src="assets/screenshots/screenshot06.png" alt="Bill review rules results" width="100%"> | <img src="assets/screenshots/screenshot07.png" alt="Needs a look" width="100%"> | <img src="assets/screenshots/screenshot02.png" alt="Delivery check" width="100%"> |

| GSTR-2B Matching | Pay Calendar | Price Watch |
|:---:|:---:|:---:|
| <img src="assets/screenshots/screenshot08.png" alt="GSTR-2B matching" width="100%"> | <img src="assets/screenshots/screenshot09.png" alt="Pay calendar" width="100%"> | <img src="assets/screenshots/screenshot10.png" alt="Price watch" width="100%"> |

| More |   |   |
|:---:|:---:|:---:|
| <img src="assets/screenshots/screenshot13.png" alt="More menu" width="100%"> |   |   |
