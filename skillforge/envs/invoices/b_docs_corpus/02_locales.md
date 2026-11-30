# Number, date and currency conventions

Countries write numbers differently. In the United States and the United Kingdom the decimal mark is a point and thousands are separated by commas: 1,234.56. In Germany, the Netherlands, Spain and Italy the roles are swapped: 1.234,56. France, Portugal and Sweden separate thousands with a space: 1 234,56. Switzerland commonly uses an apostrophe: 1'234.56. A number such as 1.234 is therefore ambiguous on its own; the convention of the document, visible in the other amounts that have two decimals, resolves it.

Dates are just as varied. ISO 8601 writes year, month and day: 2025-03-04. Most of Europe writes day before month (04/03/2025, 04.03.2025), while the United States writes month before day (03/04/2025). When both numbers are 12 or less the date cannot be read without knowing the convention of the issuer, so the vendor's country matters more than the customer's. Dates also appear with month names in the local language, such as "4. März 2025", "4 mars 2025" or "March 4, 2025".

Currencies are written as ISO 4217 codes (EUR, USD, GBP, CHF, SEK) or as symbols (€, $, £, kr). The symbol may come before or after the amount, and some documents state the currency only once in the header. When an invoice shows a converted total in a second currency, the invoice currency is the one in which the line items and the main totals are expressed.

Tax names differ by country: VAT in the United Kingdom, MwSt or USt in Germany, MWST in Switzerland, BTW in the Netherlands, IVA in Spain, Italy and Portugal, TVA in France, Moms in Sweden and sales tax in the United States. Rates can have decimals, for example 5.5 percent in France or 8.1 percent in Switzerland, and are then written with the local decimal mark.

Within the European Union, services sold between businesses in different member states are often invoiced under the reverse-charge mechanism: the vendor charges no VAT and the customer accounts for it. Such invoices show a tax rate of zero and a note such as "Reverse charge", "Steuerschuldnerschaft des Leistungsempfängers", "Autoliquidation" or "BTW verlegd".
