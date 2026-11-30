# Invoice data extraction: environment overview

An invoice is a commercial document issued by a seller (the vendor) to a buyer. It records what was sold, in what quantity and at what price, the taxes that apply and the amount to pay. Accounts-payable departments receive invoices from many vendors in many formats, and turning them into structured records is one of the oldest automation problems in business software.

A typical invoice has a header, a table of line items and a totals block. The header identifies the vendor (name, address, tax registration number), the document type (invoice or credit note), the document number and the issue date. It usually also names the customer, under a label such as "Bill to", "Customer" or "Kunde". The customer block is not the vendor: an extractor that takes the first company name it sees can confuse the two when the layout puts the customer first.

The line-item table lists the goods or services. Each line usually has a description, a quantity, a unit price, sometimes a discount, the tax rate and the net amount of the line. Long descriptions may wrap onto a second row that contains no numbers. Some layouts are not tables at all and list each item over two or three lines.

The totals block sits at the bottom. The net amount before tax is often called the subtotal ("Subtotal", "Zwischensumme", "Total HT", "Base imponible"). Then come one or more tax lines, one per tax rate, and finally the grand total ("Total", "Gesamtbetrag", "Total TTC"). A global discount may appear before the subtotal. Footers can contain payment terms, bank details (IBAN numbers full of digits) or a total converted into another currency at an exchange rate.

Credit notes cancel or reduce an earlier invoice. Their amounts are usually shown as negative numbers, written with a leading minus sign, in parentheses, or with a trailing minus sign depending on the accounting system that printed them.

Invoices arrive as scanned images or PDFs and are converted to text by optical character recognition (OCR). OCR makes characteristic mistakes: the letter O read for the digit 0, the letters l or I read for the digit 1, S for 5, and columns that lose their alignment when spaces are added or removed. Robust extraction treats every number as possibly damaged and every column boundary as approximate.
