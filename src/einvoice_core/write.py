"""Écriture du modèle EN 16931 en UBL 2.1 et en CII (UN/CEFACT D16B).

Les totaux (BG-22) et la ventilation TVA (BG-23) écrits sont toujours ceux recalculés par
``compute_totals`` : ``Invoice.declared`` n'est jamais recopié. L'ordre des éléments suit
les schémas XSD, qui l'imposent.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from decimal import Decimal

from . import cii, ubl
from .model import AllowanceCharge, Invoice, InvoiceLine, Party, VatCategory
from .totals import DocumentTotals, VatBreakdown, compute_totals, r2

SPEC_ID = "urn:cen.eu:en16931:2017"     # BT-24
_UBL_ROOT = "urn:oasis:names:specification:ubl:schema:xsd:{}-2"


def _num(value: Decimal) -> str:
    return format(value, "f")


def _reason(ac: AllowanceCharge) -> str:
    """BT-97 / BT-104 : motif obligatoire (BR-33, BR-38)."""
    return ac.reason or ("Frais" if ac.is_charge else "Remise")


def _exemption(inv: Invoice, b: VatBreakdown) -> str | None:
    """BT-120 : motif d'exonération, obligatoire hors S et Z (BR-E-10, BR-AE-10…)."""
    if not b.category.requires_exemption_reason:
        return None
    reason = inv.exemption_reasons.get(b.category)
    if not reason:
        raise ValueError(f"motif d'exonération (BT-120) manquant pour la catégorie {b.category.value}")
    return reason


class _Builder:
    """Ajoute des éléments préfixés (``cbc:ID``) en ignorant les valeurs absentes."""

    def __init__(self, ns: dict[str, str]):
        self.ns = ns
        for prefix, uri in ns.items():
            ET.register_namespace(prefix, uri)

    def __call__(self, parent: ET.Element, name: str, text: str | None = None,
                 **attrs: str) -> ET.Element:
        prefix, local = name.split(":")
        el = ET.SubElement(parent, f"{{{self.ns[prefix]}}}{local}", attrs)
        el.text = text
        return el


def _serialize(root: ET.Element) -> bytes:
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# --- UBL 2.1 ---------------------------------------------------------------------------

def write_ubl(inv: Invoice) -> bytes:
    """Sérialise en UBL 2.1 : ``CreditNote`` si BT-3 = 381, ``Invoice`` sinon."""
    totals = compute_totals(inv)
    credit = inv.type_code == "381"
    doc = "CreditNote" if credit else "Invoice"
    add = _Builder(ubl.NS)
    ET.register_namespace("", _UBL_ROOT.format(doc))
    root = ET.Element(f"{{{_UBL_ROOT.format(doc)}}}{doc}")

    add(root, "cbc:CustomizationID", SPEC_ID)
    add(root, "cbc:ID", inv.number)
    add(root, "cbc:IssueDate", inv.issue_date.isoformat())
    if inv.due_date and not credit:
        add(root, "cbc:DueDate", inv.due_date.isoformat())
    add(root, f"cbc:{doc}TypeCode", inv.type_code)
    add(root, "cbc:DocumentCurrencyCode", inv.currency)
    _ubl_party(add, add(root, "cac:AccountingSupplierParty"), inv.seller)
    _ubl_party(add, add(root, "cac:AccountingCustomerParty"), inv.buyer)
    if inv.due_date and credit:
        # L'avoir UBL n'a pas de DueDate : BT-9 passe par PaymentMeans (1 = moyen non défini).
        means = add(root, "cac:PaymentMeans")
        add(means, "cbc:PaymentMeansCode", "1")
        add(means, "cbc:PaymentDueDate", inv.due_date.isoformat())
    if inv.payment_terms:
        add(add(root, "cac:PaymentTerms"), "cbc:Note", inv.payment_terms)

    cur = {"currencyID": inv.currency}
    for ac in inv.allowances_charges:
        el = add(root, "cac:AllowanceCharge")
        add(el, "cbc:ChargeIndicator", str(ac.is_charge).lower())
        add(el, "cbc:AllowanceChargeReason", _reason(ac))
        add(el, "cbc:Amount", _num(r2(ac.amount)), **cur)
        _ubl_tax(add, el, "cac:TaxCategory", ac.vat_category, ac.vat_rate)

    tax = add(root, "cac:TaxTotal")
    add(tax, "cbc:TaxAmount", _num(totals.tax_total), **cur)
    for b in totals.breakdown:
        sub = add(tax, "cac:TaxSubtotal")
        add(sub, "cbc:TaxableAmount", _num(b.taxable_amount), **cur)
        add(sub, "cbc:TaxAmount", _num(b.tax_amount), **cur)
        _ubl_tax(add, sub, "cac:TaxCategory", b.category, b.rate, _exemption(inv, b))

    summary = add(root, "cac:LegalMonetaryTotal")
    for name, value in (
        ("LineExtensionAmount", totals.line_total),
        ("TaxExclusiveAmount", totals.tax_exclusive),
        ("TaxInclusiveAmount", totals.tax_inclusive),
        ("AllowanceTotalAmount", totals.allowance_total or None),
        ("ChargeTotalAmount", totals.charge_total or None),
        ("PrepaidAmount", totals.prepaid or None),
        ("PayableRoundingAmount", totals.rounding or None),
        ("PayableAmount", totals.payable),
    ):
        if value is not None:
            add(summary, f"cbc:{name}", _num(value), **cur)

    for line in inv.lines:
        _ubl_line(add, root, line, cur, credit)
    return _serialize(root)


def _ubl_party(add: _Builder, parent: ET.Element, party: Party) -> None:
    p = add(parent, "cac:Party")
    country = add(add(p, "cac:PostalAddress"), "cac:Country")
    add(country, "cbc:IdentificationCode", party.country)
    if party.vat_id:
        scheme = add(p, "cac:PartyTaxScheme")
        add(scheme, "cbc:CompanyID", party.vat_id)
        add(add(scheme, "cac:TaxScheme"), "cbc:ID", "VAT")
    legal = add(p, "cac:PartyLegalEntity")
    add(legal, "cbc:RegistrationName", party.name)
    if party.siren:
        add(legal, "cbc:CompanyID", party.siren, schemeID="0002")


def _ubl_tax(add: _Builder, parent: ET.Element, name: str, category: VatCategory,
             rate: Decimal, exemption: str | None = None) -> None:
    el = add(parent, name)
    add(el, "cbc:ID", category.value)
    if category is not VatCategory.OUT_OF_SCOPE:      # BR-O-05 : pas de taux hors champ
        add(el, "cbc:Percent", _num(rate))
    if exemption:
        add(el, "cbc:TaxExemptionReason", exemption)
    add(add(el, "cac:TaxScheme"), "cbc:ID", "VAT")


def _ubl_line(add: _Builder, root: ET.Element, line: InvoiceLine, cur: dict[str, str],
              credit: bool) -> None:
    el = add(root, "cac:CreditNoteLine" if credit else "cac:InvoiceLine")
    add(el, "cbc:ID", line.line_id)
    add(el, "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity",
        _num(line.quantity), unitCode=line.unit_code)
    add(el, "cbc:LineExtensionAmount", _num(r2(line.net_amount)), **cur)
    for is_charge, amount in ((False, line.line_allowances), (True, line.line_charges)):
        if amount:
            ac = add(el, "cac:AllowanceCharge")
            add(ac, "cbc:ChargeIndicator", str(is_charge).lower())
            add(ac, "cbc:AllowanceChargeReason", "Frais" if is_charge else "Remise")
            add(ac, "cbc:Amount", _num(amount), **cur)
    item = add(el, "cac:Item")
    add(item, "cbc:Name", line.name)
    _ubl_tax(add, item, "cac:ClassifiedTaxCategory", line.vat_category, line.vat_rate)
    price = add(el, "cac:Price")
    add(price, "cbc:PriceAmount", _num(line.unit_price), **cur)
    if line.base_quantity != 1:
        add(price, "cbc:BaseQuantity", _num(line.base_quantity), unitCode=line.unit_code)


# --- CII D16B --------------------------------------------------------------------------

def write_cii(inv: Invoice) -> bytes:
    """Sérialise en CII D16B, syntaxe de l'EN 16931 et du XML embarqué dans Factur-X."""
    totals = compute_totals(inv)
    add = _Builder(cii.NS)
    root = ET.Element(f"{{{cii.NS['rsm']}}}CrossIndustryInvoice")

    context = add(root, "rsm:ExchangedDocumentContext")
    add(add(context, "ram:GuidelineSpecifiedDocumentContextParameter"), "ram:ID", SPEC_ID)
    document = add(root, "rsm:ExchangedDocument")
    add(document, "ram:ID", inv.number)
    add(document, "ram:TypeCode", inv.type_code)
    add(add(document, "ram:IssueDateTime"), "udt:DateTimeString",
        inv.issue_date.strftime("%Y%m%d"), format="102")

    tx = add(root, "rsm:SupplyChainTradeTransaction")
    for line in inv.lines:
        _cii_line(add, tx, line)
    agreement = add(tx, "ram:ApplicableHeaderTradeAgreement")
    _cii_party(add, agreement, "ram:SellerTradeParty", inv.seller)
    _cii_party(add, agreement, "ram:BuyerTradeParty", inv.buyer)
    add(tx, "ram:ApplicableHeaderTradeDelivery")
    _cii_settlement(add, add(tx, "ram:ApplicableHeaderTradeSettlement"), inv, totals)
    return _serialize(root)


def _cii_party(add: _Builder, parent: ET.Element, name: str, party: Party) -> None:
    p = add(parent, name)
    add(p, "ram:Name", party.name)
    if party.siren:
        add(add(p, "ram:SpecifiedLegalOrganization"), "ram:ID", party.siren, schemeID="0002")
    add(add(p, "ram:PostalTradeAddress"), "ram:CountryID", party.country)
    if party.vat_id:
        add(add(p, "ram:SpecifiedTaxRegistration"), "ram:ID", party.vat_id, schemeID="VA")


def _cii_tax(add: _Builder, parent: ET.Element, name: str, category: VatCategory,
             rate: Decimal) -> None:
    el = add(parent, name)
    add(el, "ram:TypeCode", "VAT")
    add(el, "ram:CategoryCode", category.value)
    if category is not VatCategory.OUT_OF_SCOPE:
        add(el, "ram:RateApplicablePercent", _num(rate))


def _cii_line(add: _Builder, tx: ET.Element, line: InvoiceLine) -> None:
    el = add(tx, "ram:IncludedSupplyChainTradeLineItem")
    add(add(el, "ram:AssociatedDocumentLineDocument"), "ram:LineID", line.line_id)
    add(add(el, "ram:SpecifiedTradeProduct"), "ram:Name", line.name)
    price = add(add(el, "ram:SpecifiedLineTradeAgreement"), "ram:NetPriceProductTradePrice")
    add(price, "ram:ChargeAmount", _num(line.unit_price))
    if line.base_quantity != 1:
        add(price, "ram:BasisQuantity", _num(line.base_quantity), unitCode=line.unit_code)
    add(add(el, "ram:SpecifiedLineTradeDelivery"), "ram:BilledQuantity", _num(line.quantity),
        unitCode=line.unit_code)
    settlement = add(el, "ram:SpecifiedLineTradeSettlement")
    _cii_tax(add, settlement, "ram:ApplicableTradeTax", line.vat_category, line.vat_rate)
    for is_charge, amount in ((False, line.line_allowances), (True, line.line_charges)):
        if amount:
            ac = add(settlement, "ram:SpecifiedTradeAllowanceCharge")
            add(add(ac, "ram:ChargeIndicator"), "udt:Indicator", str(is_charge).lower())
            add(ac, "ram:ActualAmount", _num(amount))
            add(ac, "ram:Reason", "Frais" if is_charge else "Remise")
    summary = add(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation")
    add(summary, "ram:LineTotalAmount", _num(r2(line.net_amount)))


def _cii_settlement(add: _Builder, el: ET.Element, inv: Invoice, totals: DocumentTotals) -> None:
    add(el, "ram:InvoiceCurrencyCode", inv.currency)
    for b in totals.breakdown:
        exemption = _exemption(inv, b)
        tax = add(el, "ram:ApplicableTradeTax")
        add(tax, "ram:CalculatedAmount", _num(b.tax_amount))
        add(tax, "ram:TypeCode", "VAT")
        if exemption:
            add(tax, "ram:ExemptionReason", exemption)
        add(tax, "ram:BasisAmount", _num(b.taxable_amount))
        add(tax, "ram:CategoryCode", b.category.value)
        if b.category is not VatCategory.OUT_OF_SCOPE:
            add(tax, "ram:RateApplicablePercent", _num(b.rate))
    for ac in inv.allowances_charges:
        node = add(el, "ram:SpecifiedTradeAllowanceCharge")
        add(add(node, "ram:ChargeIndicator"), "udt:Indicator", str(ac.is_charge).lower())
        add(node, "ram:ActualAmount", _num(r2(ac.amount)))
        add(node, "ram:Reason", _reason(ac))
        _cii_tax(add, node, "ram:CategoryTradeTax", ac.vat_category, ac.vat_rate)
    if inv.payment_terms or inv.due_date:
        terms = add(el, "ram:SpecifiedTradePaymentTerms")
        if inv.payment_terms:
            add(terms, "ram:Description", inv.payment_terms)
        if inv.due_date:
            add(add(terms, "ram:DueDateDateTime"), "udt:DateTimeString",
                inv.due_date.strftime("%Y%m%d"), format="102")
    summary = add(el, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    add(summary, "ram:LineTotalAmount", _num(totals.line_total))
    if totals.charge_total:
        add(summary, "ram:ChargeTotalAmount", _num(totals.charge_total))
    if totals.allowance_total:
        add(summary, "ram:AllowanceTotalAmount", _num(totals.allowance_total))
    add(summary, "ram:TaxBasisTotalAmount", _num(totals.tax_exclusive))
    add(summary, "ram:TaxTotalAmount", _num(totals.tax_total), currencyID=inv.currency)
    if totals.rounding:
        add(summary, "ram:RoundingAmount", _num(totals.rounding))
    add(summary, "ram:GrandTotalAmount", _num(totals.tax_inclusive))
    if totals.prepaid:
        add(summary, "ram:TotalPrepaidAmount", _num(totals.prepaid))
    add(summary, "ram:DuePayableAmount", _num(totals.payable))
