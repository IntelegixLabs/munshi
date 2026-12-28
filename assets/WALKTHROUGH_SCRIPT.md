# Munshi walkthrough video script

About 3 minutes. Team base234, Innovision Hackathon by BharatGen, Track 3: Zero silent errors.

## Before you record

1. Start from a clean demo shop. These commands delete all current Munshi data. Run them in `backend/`:

   ```bash
   docker compose down -v
   docker compose up -d --build
   docker compose exec backend alembic upgrade head
   docker compose exec backend python -m seeds.seed
   docker compose exec backend python -m seeds.prepare_walkthrough --phone YOUR_NUMBER
   ```

   The last command adds your phone number to the supplier and a sample customer, so the WhatsApp buttons appear. It also adds one udhaar sale and a reorder level for Moong Dal.

2. Keep `EXTRACTOR=ai` in `backend/.env` so BharatGen's Patram 1.5 reads the bills on camera. If you use `EXTRACTOR=replay`, upload the files with their original names and leave out the lines that say Patram is reading the bill live.

3. Keep these three files in one folder:
   - `backend/seeds/sample_bills/bill_TI-26-27-0555.png` (clean bill)
   - `backend/seeds/sample_bills/bill_TI-26-27-0556.png` (bill with a wrong total)
   - `backend/seeds/sample_gstr2b/2026-10_without_0555.json` (GSTR-2B file missing the clean bill)

4. Record in Chrome at a phone-sized window. Sign in as `lakshmi` before you start, and allow camera access so the Scan screen opens cleanly.

5. Do one practice run, then reset again before the real take.

The amounts below assume Patram reads the bills exactly as printed. If the screen shows something different, say what is on the screen.

## 1. The problem (0:00 to 0:25)

**On screen:** The title slide of `assets/Munshi_Presentation.pptx`, then a few bills from `assets/demo_bills/`.

**Say:**
> Meet Lakshmi. She runs a kirana shop in Hyderabad, and every day suppliers hand her bills. One wrong total, one short delivery, one bill a supplier never reports, and her money quietly slips away. This is Munshi, from team base234. It turns a photo of a bill into checked books and tells her what to do next.

## 2. Scan a bill (0:25 to 0:50)

**On screen:**
- Tap the blue Scan button at the bottom.
- Tap the upload icon on the right and choose `bill_TI-26-27-0555.png`. You can also photograph a printed copy and tap **Continue**.
- Wait for the green **Posted** badge.
- Tap **Close**, then tap **Open** on the **Pay Om Sai Provisions** card.
- Scroll through **Bill details**, **Amounts** and **Items**.

**Say:**
> Lakshmi takes a photo of the bill at the delivery door. BharatGen's Patram 1.5 reads the supplier, the GSTIN, every item and the tax. If a field can't be read, Patram leaves it empty. Then ten fixed GST checks verify the math. Everything adds up, so this bill goes straight into her books.

## 3. Catch a mistake (0:50 to 1:20)

**On screen:**
- Go back to Scan and upload `bill_TI-26-27-0556.png`.
- When it shows **Needs a look**, tap **Review**.
- Scroll to **These checks failed**.
- Tap **हि** at the top, pause, then switch back to **EN**.
- Tap **Post** to show that a reason is required, tap **Cancel**, then tap **Reject**.

**Say:**
> This next bill has its total printed five hundred rupees too high. Patram rereads just that part, and when it still doesn't match, Munshi stops the bill. The reason appears in plain English, or Hindi with one tap. To post it anyway, the owner must give a reason. That is our approach to zero silent errors.

## 4. Check the delivery (1:20 to 1:45)

**On screen:**
- Open Scan, tap the receipt icon on the left, and tap **Check delivery** on the posted bill.
- Tap **−** twice on Moong Dal so it shows 10.
- Tap **Save delivery**.
- Show the suggested amount to pay and the debit note.

**Say:**
> The bill says twelve kilos of moong dal, but only ten arrived. Lakshmi taps minus twice. Munshi drafts a debit note for two hundred forty-seven rupees eighty paise and tells her exactly what to pay. One tap opens WhatsApp with the message ready, and she presses send herself.

## 5. Protect the tax credit (1:45 to 2:15)

**On screen:**
- Tap **Lakshmi Kirana** at the top left, then **GSTR-2B**.
- Set **Month** to October 2026.
- Tap **Upload GSTR-2B file** and choose `2026-10_without_0555.json`.
- Tap **Only in your books**, then scroll to **Messages to suppliers**.

**Say:**
> At month end, she uploads her GSTR-2B file. Munshi compares it with her books and finds that Om Sai Provisions never reported this bill. Seven hundred and three rupees forty paise of tax credit is at risk, and the message to the supplier is already written. Munshi prepares the work. The owner still files on the GST portal.

## 6. Prices and books (2:15 to 2:35)

**On screen:**
- Tap **Lakshmi Kirana**, then **Price watch**.
- Enter `140` in **Your selling price** and tap **Save**.
- Tap the book icon at the bottom, set **Month** to October 2026, and scroll to **Download for your accountant**.

**Say:**
> Moong dal went up from one hundred twelve to one hundred eighteen rupees. Munshi shows how that cuts her margin and suggests a new selling price. And for her accountant, the month's purchases are ready as a CSV or a Tally file.

## 7. Ask Munshi and close (2:35 to 3:00)

**On screen:**
- Tap the home icon and then **Ask anything about your shop**.
- Tap the microphone and say "Kisko paise dene hain?", or tap that suggestion.
- Close the chat and slowly scroll through **Things to do**.
- End on the title slide.

**Say:**
> She can even just ask, "Kisko paise dene hain?" Who do I owe? The answer comes straight from her own records. Every morning, the Today screen puts one number in front of her: the money that needs her attention, with the next step for each problem. Munshi. Patram reads. Rules check. You look only where it matters.

## Optional extra scenes

Use these if you have more time. Add each one before scene 7.

**Supplier link (15 seconds).** On the debit note, tap **Create supplier link**, copy it and open it in a new tab. Type a reply and tap **Send reply**.

> The supplier can answer through a secure link that needs no login and expires in seven days. They see only this dispute, and they can accept it, reply or attach a credit note.

**Stock (10 seconds).** Open **Stock** from the shop name menu and tap **Sold 5** on Moong Dal.

> Only what actually arrived goes into stock. When an item runs low, Munshi builds a reorder list for that supplier.

**Udhaar (10 seconds).** Open **Udhaar** and tap **Show message**.

> Customer credit lives here too. Munshi tracks how old each udhaar is and writes a polite reminder in the customer's language.

**Pay calendar (10 seconds).** Open **Pay calendar**.

> The pay calendar shows every unpaid bill and what is overdue, and warns about the 180-day tax credit limit and MSME payment deadlines when they apply.

## Recording tips

- Record the screen first and add the voiceover afterward, so you can cut the waiting time while a bill is being read.
- If the camera shows a black screen, point it at a printed bill or crop that part out.
- Add short captions for each scene, such as "Scan", "Check", "Deliver" and "Act".
- If Patram flags the clean bill, reset the demo data and record that scene again.
