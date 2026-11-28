"""Brief import: .txt / .docx / .pdf files generated in memory, error cases, summary route."""
import io

import docx
import pytest

from app import summary

TEXT = ("Brief projet Aqua Sport. Nous lançons un gel douche pour les sportifs, vendu en Europe. "
        "Nous voulons une fragrance énergisante et fraîche, autour de la bergamote et de la menthe. "
        "Formule vegan et naturelle, intensité modérée. Volume annuel : 5 tonnes. Lancement dans 8 mois.")


def make_pdf(text: str) -> bytes:
    """Minimal one-page PDF with a text layer (ASCII only)."""
    stream = f"BT /F1 11 Tf 40 780 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def make_docx(text: str) -> bytes:
    d = docx.Document()
    d.add_heading("Brief Aqua Sport", 1)
    for sentence in text.split(". "):
        d.add_paragraph(sentence)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def upload(brief_client, name, data, mime="application/octet-stream"):
    return brief_client.post("/atelier/brief/import", files={"file": (name, data, mime)})


def check_demo_fields(j):
    assert set(j) == {"fileName", "summary", "projectName", "fields", "found", "missing"}
    f = j["fields"]
    assert set(f) == {"product", "target", "ambiance", "notes", "constraints", "intensity", "market", "volume", "launch"}
    assert f["product"] == "Gel douche" and f["target"] == "Sportifs" and f["market"] == "Europe"
    assert "Énergie" in f["ambiance"] and "Fraîcheur" in f["ambiance"]
    assert set(f["constraints"]) == {"Vegan", "Naturel"}
    assert f["intensity"] == "Modérée" and f["volume"] == "1 à 10 t" and f["launch"] == "6 à 12 mois"
    assert "Agrumes" in f["notes"] and "Menthe" in f["notes"]
    assert set(j["found"]) | set(j["missing"]) == set(f)


def test_txt(brief_client):
    j = upload(brief_client, "brief.txt", TEXT.encode("utf-8"), "text/plain").json()
    check_demo_fields(j)
    assert j["fileName"] == "brief.txt" and j["missing"] == []
    assert j["summary"].startswith("Un gel douche pour sportifs, vendu en Europe. Vous recherchez une fragrance")


def test_txt_latin1(brief_client):
    j = upload(brief_client, "brief.txt", TEXT.encode("latin-1"), "text/plain").json()
    check_demo_fields(j)


def test_docx(brief_client):
    r = upload(brief_client, "Brief.docx", make_docx(TEXT))
    assert r.status_code == 200, r.text
    check_demo_fields(r.json())


def test_pdf(brief_client):
    ascii_text = ("Brief Aqua Sport: gel douche pour les sportifs, vendu en Europe. Fragrance fraiche et tonique, "
                  "bergamote et menthe. Formule vegan. Volume 12 tonnes, lancement dans 4 mois.")
    r = upload(brief_client, "Brief.pdf", make_pdf(ascii_text), "application/pdf")
    assert r.status_code == 200, r.text
    f = r.json()["fields"]
    assert f["product"] == "Gel douche" and f["volume"] == "Plus de 10 t" and f["launch"] == "Moins de 6 mois"
    assert f["constraints"] == ["Vegan"]


def test_missing_fields_and_notes_from_ambiance(brief_client):
    j = upload(brief_client, "court.txt", "Une bougie douce et chaleureuse pour l'hiver.".encode()).json()
    f = j["fields"]
    assert f["product"] == "Bougie" and f["market"] is None and f["volume"] is None
    assert f["notes"]  # derived from the ambiance like the site
    assert {"market", "volume", "launch", "target"} <= set(j["missing"])
    assert j["projectName"] == "Bougie Douceur"


def test_llm_project_name_mocked(brief_client, fake_llm):
    fake_llm({TEXT: {"project_name": "Aqua Sport", "product": "Gel douche"}})
    j = upload(brief_client, "brief.txt", TEXT.encode()).json()
    assert j["projectName"] == "Aqua Sport"


@pytest.mark.parametrize("name", ["ancien.doc", "image.png", "sans_extension"])
def test_unsupported_format(brief_client, name):
    r = upload(brief_client, name, b"abc")
    assert r.status_code == 415
    assert r.json()["detail"] == "Ce format n'est pas pris en charge. Déposez un PDF, un fichier Word (.docx) ou un texte."


def test_too_big(brief_client):
    r = upload(brief_client, "gros.txt", b"a" * (10 * 1024 * 1024 + 1))
    assert r.status_code == 413 and r.json()["detail"] == "Ce fichier dépasse 10 Mo."


def test_empty_file(brief_client):
    r = upload(brief_client, "vide.txt", b"")
    assert r.status_code == 422 and r.json()["detail"] == "Ce fichier est vide."


def test_pdf_without_text(brief_client):
    r = upload(brief_client, "scan.pdf", make_pdf(" "))
    assert r.status_code == 422
    assert r.json()["detail"] == "Nous n'avons pas pu lire de texte dans ce document. S'agit-il d'un scan ?"


def test_summary_route_voices(brief_client):
    fields = {"product": "Gel douche", "target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"],
              "notes": ["Agrumes", "Menthe", "Notes vertes"], "constraints": ["Naturel", "Vegan"], "market": "Europe"}
    client_text = ("Un gel douche pour sportifs, vendu en Europe. Vous recherchez une fragrance énergisante et "
                   "fraîche, autour des agrumes et de la menthe, avec une formule naturelle et vegan.")
    assert summary.build_brief_summary(fields) == client_text
    r = brief_client.post("/atelier/summary", json={"fields": fields, "voice": "sales"})
    assert r.json()["summary"] == client_text.replace("Vous recherchez", "Le client recherche")
    assert summary.build_brief_summary({"product": "Bougie", "market": "Monde"}) == "Une bougie, vendue dans le monde entier."
