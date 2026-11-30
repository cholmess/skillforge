"""Invoice batches: vendor templates, documents with ground truth, rendering and OCR noise.

An instance is a batch of ~25 invoice documents. Each document is a structured record (the
ground truth, known by construction) issued by one of 30 vendor templates. The text a policy
sees is rendered from the record by the vendor's template; the evaluation seed only drives the
OCR noise (character swaps in numbers, misaligned columns), so dev and eval runs read the same
documents with different noise.

Regimes:
- practice: templates 0-19, light noise, ~8% planted errors.
- test: templates 20-29 only (never seen by the teacher). They mix known locales with new
  layouts and label wordings, and four new locales (CH, IT, PT, SE). Heavier noise, ~16%
  planted errors.
"""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

N_TEMPLATES = 30
PRACTICE_TEMPLATES = tuple(range(20))
TEST_TEMPLATES = tuple(range(20, 30))
BATCH_SIZE = 25
CENT = Decimal("0.01")

REGIMES: dict[str, dict[str, Any]] = {
    "practice": {"templates": PRACTICE_TEMPLATES, "n_vendors": (4, 6), "p_mismatch": 0.08,
                 "dup_pairs": (0, 1), "digit_noise": 0.01, "misalign": 0.10},
    "test": {"templates": TEST_TEMPLATES, "n_vendors": (4, 6), "p_mismatch": 0.13,
             "dup_pairs": (1, 2), "digit_noise": 0.03, "misalign": 0.30},
}


def derive_seed(*parts: Any) -> int:
    h = hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16)


def q2(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ locales and labels

LOCALES: dict[str, dict[str, Any]] = {
    "US": dict(lang="en", country="USA", numfmt="us", order="MDY", currency="USD", symbol="$",
               tax="Sales Tax", rates=["8.25", "6.25", "7"], eu=False, taxid="EIN"),
    "UK": dict(lang="en", country="United Kingdom", numfmt="us", order="DMY", currency="GBP", symbol="£",
               tax="VAT", rates=["20", "5"], eu=False, taxid="VAT Reg."),
    "DE": dict(lang="de", country="Deutschland", numfmt="eu", order="DMY", currency="EUR", symbol="€",
               tax="MwSt", rates=["19", "7"], eu=True, taxid="USt-IdNr."),
    "NL": dict(lang="nl", country="Nederland", numfmt="eu", order="DMY", currency="EUR", symbol="€",
               tax="BTW", rates=["21", "9"], eu=True, taxid="BTW-nr"),
    "ES": dict(lang="es", country="España", numfmt="eu", order="DMY", currency="EUR", symbol="€",
               tax="IVA", rates=["21", "10", "4"], eu=True, taxid="NIF"),
    "FR": dict(lang="fr", country="France", numfmt="fr", order="DMY", currency="EUR", symbol="€",
               tax="TVA", rates=["20", "10", "5.5"], eu=True, taxid="N° TVA"),
    # test-only locales
    "CH": dict(lang="de", country="Schweiz", numfmt="ch", order="DMY", currency="CHF", symbol="CHF",
               tax="MWST", rates=["8.1", "2.6"], eu=False, taxid="UID"),
    "IT": dict(lang="it", country="Italia", numfmt="eu", order="DMY", currency="EUR", symbol="€",
               tax="IVA", rates=["22", "10", "4"], eu=True, taxid="P.IVA"),
    "PT": dict(lang="pt", country="Portugal", numfmt="fr", order="DMY", currency="EUR", symbol="€",
               tax="IVA", rates=["23", "13", "6"], eu=True, taxid="NIF"),
    "SE": dict(lang="sv", country="Sverige", numfmt="fr", order="YMD", currency="SEK", symbol="kr",
               tax="Moms", rates=["25", "12", "6"], eu=True, taxid="Org.nr"),
}

# Label lists: practice templates use all but the last alternative (when there are 3), test
# templates prefer the last one.
LABELS: dict[str, dict[str, Any]] = {
    "en": dict(invoice="INVOICE", credit="CREDIT NOTE", number=["Invoice No.", "Invoice #", "Document Ref"],
               date=["Date", "Invoice Date", "Issued on"], due="Due Date", bill_to=["Bill to", "Customer", "Sold to"],
               desc=["Description", "Item"], qty=["Qty", "Quantity"], price=["Unit Price", "Price"],
               disc="Disc.", amount=["Amount", "Net"], subtotal=["Subtotal", "Net Total", "Total excl. tax"],
               discount="Discount", total=["Total", "Amount Due", "Balance due"], currency="Currency",
               rc="Reverse charge: VAT to be accounted for by the recipient", fx="Exchange rate",
               pay="Payment terms: 30 days. IBAN",
               months=["January", "February", "March", "April", "May", "June", "July", "August",
                       "September", "October", "November", "December"]),
    "de": dict(invoice="RECHNUNG", credit="GUTSCHRIFT", number=["Rechnungsnummer", "Rechnung Nr.", "Beleg-Nr."],
               date=["Datum", "Rechnungsdatum", "Belegdatum"], due="Fällig am",
               bill_to=["Rechnungsempfänger", "Kunde", "An"], desc=["Bezeichnung", "Artikel"],
               qty=["Menge", "Anz."], price=["Einzelpreis", "E-Preis"], disc="Rabatt", amount=["Betrag", "Gesamt"],
               subtotal=["Zwischensumme", "Nettobetrag", "Summe netto"], discount="Rabatt",
               total=["Gesamtbetrag", "Rechnungsbetrag", "Endbetrag"], currency="Währung",
               rc="Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge)", fx="Umrechnungskurs",
               pay="Zahlbar innerhalb 30 Tagen. IBAN",
               months=["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
                       "Oktober", "November", "Dezember"]),
    "nl": dict(invoice="FACTUUR", credit="CREDITNOTA", number=["Factuurnummer", "Factuurnr.", "Nummer"],
               date=["Factuurdatum", "Datum", "Datum factuur"], due="Vervaldatum",
               bill_to=["Factuur aan", "Klant", "Aan"], desc=["Omschrijving", "Artikel"], qty=["Aantal", "Aant."],
               price=["Prijs", "Stukprijs"], disc="Korting", amount=["Bedrag", "Totaal"],
               subtotal=["Subtotaal", "Totaal excl. BTW", "Netto"], discount="Korting",
               total=["Totaal", "Totaal incl. BTW", "Te betalen"], currency="Valuta", rc="BTW verlegd",
               fx="Wisselkoers", pay="Betaling binnen 30 dagen. IBAN",
               months=["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september",
                       "oktober", "november", "december"]),
    "es": dict(invoice="FACTURA", credit="FACTURA RECTIFICATIVA", number=["Nº Factura", "Factura nº", "Número"],
               date=["Fecha", "Fecha de emisión", "Fecha factura"], due="Vencimiento",
               bill_to=["Cliente", "Facturar a", "Destinatario"], desc=["Descripción", "Concepto"],
               qty=["Cant.", "Cantidad"], price=["Precio unit.", "Precio"], disc="Dto.", amount=["Importe", "Total"],
               subtotal=["Base imponible", "Subtotal", "Neto"], discount="Descuento",
               total=["Total", "Total factura", "Total a pagar"], currency="Moneda",
               rc="Inversión del sujeto pasivo", fx="Tipo de cambio", pay="Pago a 30 días. IBAN",
               months=["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
                       "octubre", "noviembre", "diciembre"]),
    "fr": dict(invoice="FACTURE", credit="AVOIR", number=["N° de facture", "Facture n°", "Numéro"],
               date=["Date", "Date de facture", "Date d'émission"], due="Échéance",
               bill_to=["Facturé à", "Client", "Destinataire"], desc=["Désignation", "Description"],
               qty=["Qté", "Quantité"], price=["Prix unitaire", "P.U. HT"], disc="Remise",
               amount=["Montant HT", "Total HT"], subtotal=["Total HT", "Sous-total", "Montant net HT"],
               discount="Remise", total=["Total TTC", "Net à payer", "Montant TTC"], currency="Devise",
               rc="Autoliquidation", fx="Taux de change", pay="Paiement à 30 jours. IBAN",
               months=["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
                       "octobre", "novembre", "décembre"]),
    "it": dict(invoice="FATTURA", credit="NOTA DI CREDITO", number=["Numero fattura", "Fattura n.", "N. documento"],
               date=["Data", "Data fattura", "Data emissione"], due="Scadenza",
               bill_to=["Cliente", "Intestatario", "Spett.le"], desc=["Descrizione", "Articolo"],
               qty=["Quantità", "Q.tà"], price=["Prezzo unitario", "Prezzo"], disc="Sconto",
               amount=["Importo", "Totale"], subtotal=["Imponibile", "Totale imponibile", "Subtotale"],
               discount="Sconto", total=["Totale", "Totale fattura", "Totale da pagare"], currency="Valuta",
               rc="Inversione contabile", fx="Tasso di cambio", pay="Pagamento a 30 giorni. IBAN",
               months=["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
                       "settembre", "ottobre", "novembre", "dicembre"]),
    "pt": dict(invoice="FATURA", credit="NOTA DE CRÉDITO", number=["N.º Fatura", "Fatura n.º", "Número"],
               date=["Data", "Data de emissão", "Data da fatura"], due="Vencimento",
               bill_to=["Cliente", "Faturar a", "Destinatário"], desc=["Descrição", "Artigo"],
               qty=["Qtd.", "Quantidade"], price=["Preço unit.", "Preço"], disc="Desc.", amount=["Valor", "Total"],
               subtotal=["Subtotal", "Total ilíquido", "Base tributável"], discount="Desconto",
               total=["Total", "Total a pagar", "Total documento"], currency="Moeda", rc="Autoliquidação",
               fx="Taxa de câmbio", pay="Pagamento a 30 dias. IBAN",
               months=["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
                       "outubro", "novembro", "dezembro"]),
    "sv": dict(invoice="FAKTURA", credit="KREDITFAKTURA", number=["Fakturanummer", "Fakturanr", "Nummer"],
               date=["Fakturadatum", "Datum", "Utfärdad"], due="Förfallodatum",
               bill_to=["Kund", "Faktureras till", "Mottagare"], desc=["Beskrivning", "Artikel"],
               qty=["Antal", "Ant."], price=["À-pris", "Pris"], disc="Rabatt", amount=["Belopp", "Summa"],
               subtotal=["Netto", "Summa exkl. moms", "Delsumma"], discount="Rabatt",
               total=["Att betala", "Totalt", "Summa att betala"], currency="Valuta",
               rc="Omvänd skattskyldighet", fx="Växelkurs", pay="Betalning inom 30 dagar. IBAN",
               months=["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september",
                       "oktober", "november", "december"]),
}

# (name, street, city) per template; the template's locale is TEMPLATE_LOCALES[t].
VENDORS = [
    ("Bluebird Office Supply Inc.", "1200 Congress Ave", "Austin, TX 78701"),
    ("Northwind Traders Ltd", "14 Harbour Street", "Leeds LS1 4AB"),
    ("Krämer & Söhne GmbH", "Hauptstraße 12", "10115 Berlin"),
    ("Van Dijk Logistiek B.V.", "Keizersgracht 221", "1016 DV Amsterdam"),
    ("Suministros Ibéricos S.L.", "Calle Mayor 8", "28013 Madrid"),
    ("Atelier Lumière SARL", "18 rue de la Paix", "75002 Paris"),
    ("Granite Peak Software LLC", "455 Larimer St", "Denver, CO 80202"),
    ("Thames Valley Catering Ltd", "3 Riverside Walk", "Reading RG1 8DB"),
    ("Brandt Maschinenbau AG", "Industriestraße 45", "80331 München"),
    ("De Groot Installatietechniek", "Stationsplein 9", "3511 ED Utrecht"),
    ("Talleres Navarro S.A.", "Avenida Diagonal 410", "08037 Barcelona"),
    ("Boulangerie Moreau & Fils", "5 place Bellecour", "69002 Lyon"),
    ("Lakeshore Print Co.", "88 High St", "Columbus, OH 43215"),
    ("Pennine Hardware Supplies", "27 Market Row", "Sheffield S1 2HB"),
    ("Hoffmann IT-Service GmbH", "Speicherstadt 4", "20095 Hamburg"),
    ("Bakker Bloemen & Planten", "Markt 17", "2611 GP Delft"),
    ("Editorial Sol y Mar S.L.", "Calle Larios 3", "29005 Málaga"),
    ("Cabinet Rousseau Conseil", "42 cours Mirabeau", "13100 Aix-en-Provence"),
    ("Redwood Analytics Corp.", "500 Pine St", "Austin, TX 78702"),
    ("Kingsley & Webb Solicitors", "9 Fleet Lane", "London EC4M 7RD"),
    # test-only vendors
    ("Summit Ridge Equipment Inc.", "71 Canal St", "Denver, CO 80205"),
    ("Albion Cloud Services Ltd", "200 Aldersgate", "London EC1A 4HD"),
    ("Weber Elektrotechnik KG", "Rheinuferstraße 3", "50668 Köln"),
    ("Imprimerie du Lac SAS", "11 quai Perrache", "69002 Lyon"),
    ("Frutas Levante S.Coop.", "Plaza del Ayuntamiento 1", "46002 Valencia"),
    ("Visser Techniek B.V.", "Coolsingel 40", "3011 AD Rotterdam"),
    ("Alpenblick Treuhand AG", "Bahnhofstrasse 21", "8001 Zürich"),
    ("Officine Bianchi S.r.l.", "Via Torino 56", "20123 Milano"),
    ("Têxteis do Norte, Lda.", "Rua de Santa Catarina 120", "4000-447 Porto"),
    ("Nordljus Design AB", "Drottninggatan 33", "111 51 Stockholm"),
]
TEMPLATE_LOCALES = (["US", "UK", "DE", "NL", "ES", "FR"] * 4)[:20] + \
    ["US", "UK", "DE", "FR", "ES", "NL", "CH", "IT", "PT", "SE"]

BUYERS = [
    ("Contoso GmbH", "Berlin", "Deutschland", True), ("Fabrikam Inc.", "Seattle, WA", "USA", False),
    ("Adatum Ltd", "Manchester", "United Kingdom", False), ("Tailspin Toys B.V.", "Eindhoven", "Nederland", True),
    ("Litware S.A.", "Sevilla", "España", True), ("Proseware SAS", "Nantes", "France", True),
    ("Wingtip Solutions S.p.A.", "Torino", "Italia", True), ("Alpine Ski House AG", "Bern", "Schweiz", False),
    ("Woodgrove Bank AB", "Göteborg", "Sverige", True), ("Coho Winery Lda.", "Lisboa", "Portugal", True),
]

PRODUCTS = [
    "Consulting services", "Software licence (annual)", "Office chairs", "Printer toner cartridge",
    "Maintenance contract", "Freight and handling", "Training workshop", "Steel brackets, galvanised",
    "Hosting, monthly plan", "Catering, buffet lunch", "Translation services", "LED panel 60x60",
    "Copy paper A4", "On-site support (hours)", "Design of marketing brochure",
    "Hydraulic pump repair", "Cleaning services", "Ergonomic keyboard", "Legal advice", "Seeds and fertiliser",
]
WRAP_PRODUCTS = [
    "Annual maintenance of air conditioning units, building B", "Extended warranty for laptops, three years",
    "Installation of fibre network cabling, second floor", "Quarterly audit of financial statements",
]


@dataclass(frozen=True)
class Template:
    tid: int
    locale: str
    vendor: tuple[str, str, str]
    labels: dict[str, str]
    number_fmt: str
    date_style: str          # num / text / iso / dots_ymd
    date_sep: str
    layout: str              # pipes / columns / stacked
    rate_col: bool
    disc_col: bool
    currency_display: str    # before / after / code / header
    neg_style: str           # minus / parens / trailing
    totals_style: str        # colon / aligned
    tax_style: int
    vendor_first: bool
    show_due: bool
    show_iban: bool
    multi_rate: bool
    p_credit: float
    p_fx: float
    p_rc: float
    p_line_disc: float
    p_global_disc: float
    p_wrap: float

    @property
    def loc(self) -> dict[str, Any]:
        return LOCALES[self.locale]


def template(tid: int) -> Template:
    """Deterministic template definition (no seed: templates are fixed vendor layouts)."""
    r = random.Random(derive_seed("template", tid))
    test = tid in TEST_TEMPLATES
    locale = TEMPLATE_LOCALES[tid]
    loc = LOCALES[locale]
    lab_src = LABELS[loc["lang"]]
    labels: dict[str, str] = {}
    for k, v in lab_src.items():
        if isinstance(v, list) and k != "months":
            if len(v) == 3:
                labels[k] = v[2] if (test and r.random() < 0.6) else v[r.randrange(2)]
            else:
                labels[k] = v[r.randrange(len(v))]
        elif k != "months":
            labels[k] = v
    initials = "".join(w[0] for w in VENDORS[tid][0].split()[:2] if w[0].isalpha()).upper() or "IN"
    number_fmt = r.choice([f"{initials}-{{Y}}-{{n:04d}}", f"{initials}{{n:06d}}", "{Y}/{n:05d}",
                           f"{initials} {{Y}}{{n:04d}}"])
    date_styles = ["num", "num", "text", "iso"] + (["dots_ymd", "text"] if test else [])
    date_style = "num" if loc["order"] == "YMD" and not test else r.choice(date_styles)
    layouts = ["pipes", "columns"] + (["stacked", "stacked"] if test else [])
    neg_styles = ["minus", "parens"] + (["trailing"] if test else [])
    t = Template(
        tid=tid, locale=locale, vendor=VENDORS[tid], labels=labels, number_fmt=number_fmt,
        date_style=date_style, date_sep=r.choice(["/", ".", "-"]) if loc["order"] != "YMD" else "-",
        layout=r.choice(layouts), rate_col=r.random() < 0.7, disc_col=r.random() < 0.4,
        currency_display=r.choice(["before", "after", "code", "header"]), neg_style=r.choice(neg_styles),
        totals_style=r.choice(["colon", "aligned"]), tax_style=r.randrange(3), vendor_first=not test or r.random() < 0.5,
        show_due=r.random() < 0.5, show_iban=r.random() < 0.5, multi_rate=len(loc["rates"]) > 1 and r.random() < 0.5,
        p_credit=0.12, p_fx=0.25 if r.random() < 0.4 else 0.0, p_rc=0.2 if loc["eu"] else 0.0,
        p_line_disc=0.4, p_global_disc=0.25 if r.random() < 0.5 else 0.0, p_wrap=0.3 if r.random() < 0.6 else 0.0,
    )
    if t.multi_rate and not t.rate_col:  # several rates need a rate per line to be knowable
        t = replace(t, rate_col=True)
    return t


# ------------------------------------------------------------------ documents (ground truth)


def _amount(r: random.Random, lo: float, hi: float) -> Decimal:
    return q2(Decimal(str(round(r.uniform(lo, hi), 2))))


def _cc(locale: str) -> str:
    return {"UK": "GB"}.get(locale, locale)


def make_document(r: random.Random, t: Template, seq: int) -> dict[str, Any]:
    loc = t.loc
    credit = r.random() < t.p_credit
    year = r.choice([2025, 2026])
    issue = date(year, 1, 1) + timedelta(days=r.randrange(365 if year == 2025 else 330))
    number = t.number_fmt.format(Y=year, n=seq)
    buyer = r.randrange(len(BUYERS))
    while BUYERS[buyer][2] == loc["country"]:
        buyer = r.randrange(len(BUYERS))
    rc = loc["eu"] and BUYERS[buyer][3] and not credit and r.random() < t.p_rc
    std = Decimal(loc["rates"][0])
    rates = [Decimal(x) for x in loc["rates"]]

    lines, used_wrap = [], False
    for _ in range(r.randint(1, 6)):
        wrap = t.p_wrap > 0 and not used_wrap and r.random() < t.p_wrap
        used_wrap = used_wrap or wrap
        desc = r.choice(WRAP_PRODUCTS) if wrap else r.choice(PRODUCTS)
        qty = Decimal(r.choice([1, 1, 2, 3, 5, 10, 12, 20])) if r.random() < 0.8 \
            else Decimal(str(r.choice([0.5, 1.5, 2.5, 7.5, 12.25])))
        price = _amount(r, 2, 400) if r.random() < 0.7 else _amount(r, 400, 2500)
        rate = Decimal(0) if rc else (r.choice(rates) if t.multi_rate and r.random() < 0.35 else std)
        disc = Decimal(r.choice([5, 10, 15, 20])) if t.disc_col and r.random() < t.p_line_disc else None
        total = q2(qty * price * (1 - (disc or 0) / Decimal(100)))
        lines.append({"description": desc, "quantity": qty, "unit_price": price, "tax_rate": rate,
                      "line_total": total, "discount_pct": disc, "wrap": wrap})

    net = sum((l["line_total"] for l in lines), Decimal(0))
    single_rate = len({l["tax_rate"] for l in lines}) == 1
    gdisc = None
    if single_rate and not credit and t.p_global_disc and r.random() < t.p_global_disc:
        pct = Decimal(r.choice([2, 3, 5]))
        gdisc = {"pct": pct, "amount": q2(net * pct / 100)}
    subtotal = net - (gdisc["amount"] if gdisc else 0)
    breakdown = []
    if single_rate:
        rate = lines[0]["tax_rate"]
        breakdown.append([rate, subtotal, q2(subtotal * rate / 100)])
    else:
        for rate in sorted({l["tax_rate"] for l in lines}, reverse=True):
            base = sum((l["line_total"] for l in lines if l["tax_rate"] == rate), Decimal(0))
            breakdown.append([rate, base, q2(base * rate / 100)])
    taxes = sum((b[2] for b in breakdown), Decimal(0))
    total = subtotal + taxes

    sign = Decimal(-1) if credit else Decimal(1)
    for l in lines:
        l["line_total"] *= sign
    subtotal, taxes, total = subtotal * sign, taxes * sign, total * sign
    breakdown = [[b[0], b[1] * sign, b[2] * sign] for b in breakdown]

    fx = None
    if t.p_fx and r.random() < t.p_fx:
        other = "EUR" if loc["currency"] != "EUR" else "USD"
        rate_fx = Decimal(str(round(r.uniform(0.6, 1.6), 4))) if loc["currency"] != "SEK" else Decimal(str(round(r.uniform(0.08, 0.1), 4)))
        fx = {"other": other, "rate": rate_fx, "converted": q2(total * rate_fx)}

    return {
        "template": t.tid, "vendor": t.vendor[0], "currency": loc["currency"], "kind": "credit" if credit else "invoice",
        "number": number, "date": issue.isoformat(), "due": (issue + timedelta(days=30)).isoformat(),
        "buyer": buyer, "lines": lines, "global_discount": gdisc, "breakdown": breakdown, "reverse_charge": rc,
        "subtotal": subtotal, "taxes": taxes, "total": total, "printed_subtotal": subtotal,
        "printed_total": total, "fx": fx, "flags": [],
        "iban": f"{_cc(t.locale)}{r.randrange(10, 99)} {r.randrange(1000, 9999)} {r.randrange(1000, 9999)} "
                f"{r.randrange(1000, 9999)} {r.randrange(10, 99)}",
    }


def _plant_mismatch(r: random.Random, doc: dict[str, Any]) -> None:
    delta = r.choice([Decimal("0.10"), Decimal("0.90"), Decimal("1.00"), Decimal("9.00"),
                      Decimal("10.00"), Decimal("100.00")])
    if doc["kind"] == "credit":
        delta = -delta
    if doc["global_discount"] is None and r.random() < 0.4:
        doc["printed_subtotal"] = doc["subtotal"] + delta  # lines no longer add up to the subtotal
        doc["printed_total"] = doc["printed_subtotal"] + doc["taxes"]
    else:
        doc["printed_total"] = doc["total"] + (delta if r.random() < 0.5 else -delta)
    if doc["fx"]:
        doc["fx"]["converted"] = q2(doc["printed_total"] * doc["fx"]["rate"])
    doc["flags"] = ["total_mismatch"]


def _jsonable(x: Any) -> Any:
    if isinstance(x, Decimal):
        return str(x)
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_jsonable(v) for v in x]
    return x


def generate(seed: int, regime: str, batch_size: int = BATCH_SIZE) -> dict[str, Any]:
    """One batch. Returns JSON-able params (no seed): the documents with their ground truth."""
    reg = REGIMES[regime]
    r = random.Random(derive_seed("batch", regime, seed))
    tids = r.sample(list(reg["templates"]), r.randint(*reg["n_vendors"]))
    templates = {t: template(t) for t in tids}
    seq = {t: r.randrange(1, 900) for t in tids}
    docs = []
    for _ in range(batch_size):
        t = r.choice(tids)
        seq[t] += r.randint(1, 4)
        docs.append(make_document(r, templates[t], seq[t]))
    for d in docs:
        if r.random() < reg["p_mismatch"]:
            _plant_mismatch(r, d)
    for _ in range(r.randint(*reg["dup_pairs"])):
        later = r.randrange(batch_size // 2, batch_size)
        earlier = [i for i in range(later) if docs[i]["template"] == docs[later]["template"]]
        if earlier and not docs[later]["flags"]:
            docs[later]["number"] = docs[r.choice(earlier)]["number"]
            docs[later]["flags"] = ["duplicate_number"]
    return {"regime": regime, "templates": sorted(tids), "docs": _jsonable(docs)}


def truth(doc: dict[str, Any]) -> dict[str, Any]:
    """The expected extraction for one document (amounts as strings, as printed)."""
    return {
        "vendor": doc["vendor"], "number": doc["number"], "date": doc["date"], "currency": doc["currency"],
        "lines": [{k: l[k] for k in ("description", "quantity", "unit_price", "tax_rate", "line_total")}
                  for l in doc["lines"]],
        "subtotal": doc["printed_subtotal"], "taxes": doc["taxes"], "total": doc["printed_total"],
        "flags": list(doc["flags"]),
    }


# ------------------------------------------------------------------ rendering


def fmt_num(x: Decimal | str, numfmt: str, places: int | None = 2) -> str:
    x = Decimal(str(x))
    neg = x < 0
    x = abs(x)
    if places is None:  # quantities and rates: as few decimals as needed
        s = format(x.normalize(), "f")
        ip, _, fp = s.partition(".")
    else:
        s = f"{x:.{places}f}"
        ip, _, fp = s.partition(".")
    groups = []
    while len(ip) > 3:
        groups.insert(0, ip[-3:])
        ip = ip[:-3]
    groups.insert(0, ip)
    th, dec = {"us": (",", "."), "eu": (".", ","), "fr": (" ", ","), "ch": ("'", ".")}[numfmt]
    out = th.join(groups) + (dec + fp if fp else "")
    return ("-" if neg else "") + out


def _signed(s: str, neg_style: str) -> str:
    if not s.startswith("-"):
        return s
    body = s[1:]
    return {"minus": s, "parens": f"({body})", "trailing": f"{body}-"}[neg_style]


def _fmt_date(iso: str, t: Template) -> str:
    d = date.fromisoformat(iso)
    loc, lang = t.loc, t.loc["lang"]
    if t.date_style == "iso":
        return iso
    if t.date_style == "dots_ymd":
        return f"{d.year}.{d.month:02d}.{d.day:02d}"
    if t.date_style == "text":
        m = LABELS[lang]["months"][d.month - 1]
        if t.locale == "US":
            return f"{m} {d.day}, {d.year}"
        if lang == "de":
            return f"{d.day}. {m} {d.year}"
        if lang in ("es", "pt"):
            return f"{d.day} de {m} de {d.year}"
        return f"{d.day} {m} {d.year}"
    a, b = (d.month, d.day) if loc["order"] == "MDY" else (d.day, d.month)
    if loc["order"] == "YMD":
        return f"{d.year}-{d.month:02d}-{d.day:02d}"
    return f"{a:02d}{t.date_sep}{b:02d}{t.date_sep}{d.year}"


def _money(x: str, t: Template, doc: dict[str, Any]) -> str:
    s = _signed(fmt_num(x, t.loc["numfmt"]), t.neg_style)
    cur, sym = t.loc["currency"], t.loc["symbol"]
    if t.currency_display == "before":
        return f"{sym}{s}" if len(sym) == 1 else f"{sym} {s}"
    if t.currency_display == "after":
        return f"{s} {sym}"
    if t.currency_display == "code":
        return f"{s} {cur}"
    return s  # header: currency given once at the top


def _rate(x: str, t: Template) -> str:
    return fmt_num(x, t.loc["numfmt"], None) + "%"


def _table(doc: dict[str, Any], t: Template) -> list[tuple[str, bool]]:
    L, nf = t.labels, t.loc["numfmt"]
    rows: list[list[str]] = []
    for l in doc["lines"]:
        desc = l["description"]
        cont = None
        if l["wrap"]:
            words = desc.split()
            cut = len(words) // 2
            desc, cont = " ".join(words[:cut]), " ".join(words[cut:])
        cells = {"desc": desc, "qty": fmt_num(l["quantity"], nf, None), "price": fmt_num(l["unit_price"], nf),
                 "rate": _rate(l["tax_rate"], t),
                 "disc": (fmt_num(l["discount_pct"], nf, None) + "%") if l["discount_pct"] else "",
                 "amount": _signed(fmt_num(l["line_total"], nf), t.neg_style)}
        rows.append(cells)
        if cont:
            rows.append({"desc": cont, "qty": "", "price": "", "rate": "", "disc": "", "amount": ""})

    if t.layout == "stacked":
        out, k = [], 0
        for i, c in enumerate(rows):
            if c["qty"] == "":
                continue  # continuation rows are printed right under their description
            k += 1
            extra = (f"  {t.labels['disc']} {c['disc']}" if c["disc"] else "") + \
                    (f"  {t.loc['tax']} {c['rate']}" if t.rate_col else "")
            out.append((f"{k}) {c['desc']}", False))
            if i + 1 < len(rows) and rows[i + 1]["qty"] == "":
                out.append((f"   {rows[i + 1]['desc']}", False))
            out.append((f"    {c['qty']} x {c['price']}{extra}  = {c['amount']}", True))
        return out

    cols = ["desc", "qty", "price"] + (["disc"] if t.disc_col else []) + (["rate"] if t.rate_col else []) + ["amount"]
    if t.tid % 3 == 1:  # some vendors put the quantity first
        cols = ["qty"] + [c for c in cols if c != "qty"]
    head = {"desc": L["desc"], "qty": L["qty"], "price": L["price"], "disc": L["disc"], "rate": t.loc["tax"],
            "amount": L["amount"]}
    widths = {c: max(len(head[c]), *(len(r[c]) for r in rows)) for c in cols}

    def fmt_row(r: dict[str, str]) -> str:
        cells = [r[c].ljust(widths[c]) if c == "desc" else r[c].rjust(widths[c]) for c in cols]
        return ("| " + " | ".join(cells) + " |") if t.layout == "pipes" else "  ".join(cells).rstrip()

    out = [(fmt_row(head), False)]
    if t.layout == "pipes":
        out.append(("|" + "|".join("-" * (widths[c] + 2) for c in cols) + "|", False))
    else:
        out.append(("-" * len(fmt_row(head)), False))
    out += [(fmt_row(r), True) for r in rows]
    return out


def render_lines(doc: dict[str, Any], t: Template) -> list[tuple[str, bool]]:
    """The document as (line, noisable) pairs. Noisable lines carry amounts or dates."""
    L, loc = t.labels, t.loc
    name, street, city = t.vendor
    buyer = BUYERS[doc["buyer"]]
    title = L["credit"] if doc["kind"] == "credit" else L["invoice"]
    vendor_block = [(name, False), (street, False), (f"{city}, {loc['country']}", False),
                    (f"{loc['taxid']} {_cc(t.locale)}{derive_seed('taxid', t.tid) % 10**9:09d}", False)]
    head = [(title, False), (f"{L['number']}: {doc['number']}", False), (f"{L['date']}: {_fmt_date(doc['date'], t)}", True)]
    if t.show_due:
        head.append((f"{L['due']}: {_fmt_date(doc['due'], t)}", True))
    if t.currency_display == "header":
        head.append((f"{L['currency']}: {loc['currency']}", False))
    out = (vendor_block + [("", False)] + head) if t.vendor_first else \
        (head + [("", False)] + [(f"{name}", False)] + vendor_block[1:])
    out += [("", False), (f"{L['bill_to']}: {buyer[0]}, {buyer[1]}, {buyer[2]}", False), ("", False)]
    out += _table(doc, t)
    out.append(("", False))

    totals: list[tuple[str, str]] = []
    if doc["global_discount"]:
        g = doc["global_discount"]
        totals.append((f"{L['discount']} {_rate(g['pct'], t)}", _money("-" + g["amount"], t, doc)))
    totals.append((L["subtotal"], _money(doc["printed_subtotal"], t, doc)))
    for rate, base, amt in doc["breakdown"]:
        if t.tax_style == 0:
            lab = f"{loc['tax']} {_rate(rate, t)}"
        elif t.tax_style == 1:
            lab = f"{loc['tax']} ({_rate(rate, t)})"
        else:
            lab = f"{loc['tax']} {_rate(rate, t)} / {fmt_num(base, loc['numfmt'])}"
        totals.append((lab, _money(amt, t, doc)))
    totals.append((L["total"], _money(doc["printed_total"], t, doc)))
    if t.totals_style == "colon":
        out += [(f"{k}: {v}", True) for k, v in totals]
    else:
        w = max(len(k) for k, _ in totals) + 4
        out += [(f"{k.ljust(w, '.')} {v.rjust(16)}", True) for k, v in totals]
    if doc["reverse_charge"]:
        out.append((L["rc"], False))
    if doc["fx"]:
        fx = doc["fx"]
        rate_s = fmt_num(fx["rate"], loc["numfmt"], None)
        conv = fmt_num(fx["converted"], loc["numfmt"])
        out += [("", False), (f"{L['fx']}: 1 {loc['currency']} = {rate_s} {fx['other']}  ->  "
                              f"{L['total']} {fx['other']} {conv}", True)]
    if t.show_iban:
        out += [("", False), (f"{L['pay']} {doc['iban']}", False)]
    return out


OCR_SWAPS = {"0": "O", "1": "l", "5": "S"}
NUMERIC_TOKEN = re.compile(r"(?<!\S)[-(€$£]?\d[\d.,'%)/-]*(?!\S)")


def render(doc: dict[str, Any], noise_seed: int | None = None, regime: str = "practice") -> str:
    """Render one document; with a noise seed, apply the regime's OCR noise."""
    t = template(doc["template"])
    lines = render_lines(doc, t)
    if noise_seed is None:
        return "\n".join(l for l, _ in lines) + "\n"
    reg = REGIMES[regime]
    r = random.Random(noise_seed)
    out = []
    for text, noisable in lines:
        if noisable:
            chars = list(text)
            for m in NUMERIC_TOKEN.finditer(text):  # only inside numbers, never inside words
                for i in range(m.start(), m.end()):
                    c = chars[i]
                    if c in OCR_SWAPS and r.random() < reg["digit_noise"]:
                        chars[i] = "I" if c == "1" and r.random() < 0.3 else OCR_SWAPS[c]
            text = "".join(chars)
            if r.random() < reg["misalign"]:
                spaces = [i for i, c in enumerate(text) if c == " "]
                if spaces:
                    i = r.choice(spaces)
                    text = text[:i] + " " * r.randint(1, 3) + text[i:]
        out.append(text)
    return "\n".join(out) + "\n"


def realize(params: dict[str, Any], noise_seed: int) -> list[str]:
    """The texts of a batch for one evaluation seed."""
    return [render(d, derive_seed("noise", noise_seed, i), params["regime"]) for i, d in enumerate(params["docs"])]
