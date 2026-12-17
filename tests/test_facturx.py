import io
from pathlib import Path

import pytest

from einvoice_core import check_totals, extract_facturx, read_cii, read_facturx

pypdf = pytest.importorskip("pypdf")
CII = (Path(__file__).parent / "fixtures" / "facture_fictive_cii.xml").read_bytes()


def pdf(**files: bytes) -> bytes:
    """PDF d'une page avec pièces jointes ; ``factur_x`` devient ``factur-x.xml``."""
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)
    for name, data in files.items():
        writer.add_attachment(name.replace("_", "-") + ".xml", data)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_read_facturx_from_bytes_and_path(tmp_path):
    data = pdf(annexe=b"<a/>", factur_x=CII)
    assert extract_facturx(data) == CII
    inv = read_facturx(data)
    assert inv == read_cii(CII) and check_totals(inv) == []
    path = tmp_path / "facture.pdf"
    path.write_bytes(data)
    assert read_facturx(path) == inv


def test_zugferd_name_is_accepted():
    assert extract_facturx(pdf(zugferd_invoice=CII)) == CII


def test_pdf_without_invoice_xml_lists_attachments():
    with pytest.raises(ValueError, match="aucune pièce jointe"):
        extract_facturx(pdf())
    with pytest.raises(ValueError, match="annexe.xml"):
        extract_facturx(pdf(annexe=b"<a/>"))


def test_not_a_pdf():
    with pytest.raises(ValueError, match="PDF illisible"):
        extract_facturx(CII)


@pytest.mark.parametrize("urn, label", [
    ("urn:factur-x.eu:1p0:minimum", "MINIMUM"), ("urn:factur-x.eu:1p0:basicwl", "BASIC WL")])
def test_profiles_without_lines_are_refused(urn, label):
    xml = CII.replace(b"urn:cen.eu:en16931:2017", urn.encode())
    with pytest.raises(ValueError, match=label):
        read_facturx(pdf(factur_x=xml))
