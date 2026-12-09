"""Cetak Faktur Pembelian dengan memilih barang mana yang ikut.

Diminta 2026-12-09: "saat review itu bisa ga kita checklist dulu barang apa
saja yg masuk di dokumen cetak?"

Dua hal yang dijaga di sini:
  - angkanya dihitung ulang DARI BARIS YANG DIPILIH. Nilai faktur penuh di
    samping daftar barang yang sebagian adalah dokumen yang berbohong;
  - cetakan sebagian ditandai di dokumennya, lengkap dengan nilai faktur
    seluruhnya, supaya tidak bisa disangka faktur utuh.

Pratinjau tidak menyimpan apa pun - mencoba beberapa pilihan tidak boleh
meninggalkan tumpukan dokumen setengah jadi (276 dokumen untuk 100 transaksi,
keadaan yang ditemukan hari yang sama).
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def faktur(db_session):
    from models.finance import Invoice, InvoiceItem
    from models.purchasing import Supplier

    sup = Supplier(code='SUP-CTK', company_name='Pemasok Cetak', is_active=True)
    db_session.add(sup)
    db_session.commit()
    inv = Invoice(invoice_number='PI-CTK-1', invoice_type='purchase', supplier_id=sup.id,
                  invoice_date=date.today(), due_date=date.today(), currency='IDR',
                  subtotal=900000, tax_amount=99000, total_amount=999000, status='posted')
    db_session.add(inv)
    db_session.commit()
    for n, (nama, qty, harga, pajak) in enumerate([
            ('Rayon 1.5D', 10, 50000, 55000),
            ('Polyester 1.2D', 5, 40000, 22000),
            ('Kardus 40x30', 100, 2000, 22000)], start=1):
        db_session.add(InvoiceItem(invoice_id=inv.id, line_number=n, description=nama,
                                   quantity=qty, unit_price=harga, tax_amount=pajak, uom='KG',
                                   total_amount=qty * harga + pajak))
    db_session.commit()
    return inv


def _pratinjau(client, headers, inv, **body):
    return client.post(f'/api/documents/purchase-invoice/{inv.id}/preview', headers=headers,
                       json=body)


def _jml_dokumen():
    from models.document_management import Document
    return Document.query.count()


def test_pratinjau_memberi_daftar_barang_untuk_dicentang(client, auth_headers, faktur):
    r = _pratinjau(client, auth_headers, faktur)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert [b['name'] for b in d['items']] == ['Rayon 1.5D', 'Polyester 1.2D', 'Kardus 40x30']
    assert all(b['selected'] for b in d['items']), 'bawaannya semua tercentang'
    assert d['partial'] is False and d['printed_lines'] == 3
    assert '<' in d['html'], 'pratinjaunya HTML siap tampil'


def test_pratinjau_tidak_menyimpan_dokumen_apa_pun(client, auth_headers, faktur):
    sebelum = _jml_dokumen()
    for _ in range(3):
        _pratinjau(client, auth_headers, faktur)
        _pratinjau(client, auth_headers, faktur, item_ids=[faktur.items[0].id])
    assert _jml_dokumen() == sebelum, 'mencoba pilihan tidak boleh menumpuk dokumen'


def test_hanya_barang_terpilih_yang_masuk_cetakan(client, auth_headers, faktur):
    pilih = [faktur.items[0].id, faktur.items[2].id]
    d = _pratinjau(client, auth_headers, faktur, item_ids=pilih).get_json()
    assert 'Rayon 1.5D' in d['html'] and 'Kardus 40x30' in d['html']
    assert 'Polyester 1.2D' not in d['html'], 'barang yang tidak dicentang tidak boleh ikut'
    assert d['partial'] is True and d['printed_lines'] == 2 and d['total_lines'] == 3


def test_angka_dihitung_ulang_dari_baris_yang_dipilih(client, auth_headers, faktur):
    """Rayon 500.000 + Kardus 200.000 = 700.000, PPN 55.000 + 22.000 = 77.000,
    jadi 777.000 - bukan nilai faktur penuh 999.000."""
    pilih = [faktur.items[0].id, faktur.items[2].id]
    d = _pratinjau(client, auth_headers, faktur, item_ids=pilih).get_json()
    assert 'Rp 700.000' in d['html'], d['html'][:0]
    assert 'Rp 77.000' in d['html']
    assert 'Rp 777.000' in d['html']


def test_cetakan_sebagian_ditandai_beserta_nilai_faktur_penuhnya(client, auth_headers, faktur):
    d = _pratinjau(client, auth_headers, faktur, item_ids=[faktur.items[0].id]).get_json()
    assert 'CETAKAN SEBAGIAN' in d['html']
    assert '1 dari 3 baris' in d['html']
    assert 'Rp 999.000' in d['html'], 'nilai faktur seluruhnya harus ikut tertulis'


def test_mencetak_seluruh_baris_tidak_mengubah_apa_pun(client, auth_headers, faktur):
    """Perilaku lama harus persis sama - cetakan penuh tidak boleh ikut
    bertanda sebagian atau berubah angkanya."""
    semua = [it.id for it in faktur.items]
    a = _pratinjau(client, auth_headers, faktur).get_json()
    b = _pratinjau(client, auth_headers, faktur, item_ids=semua).get_json()
    assert a['partial'] is False and b['partial'] is False
    assert 'CETAKAN SEBAGIAN' not in a['html'] and 'CETAKAN SEBAGIAN' not in b['html']
    assert a['html'] == b['html']


def test_pilihan_kosong_ditolak(client, auth_headers, faktur):
    r = _pratinjau(client, auth_headers, faktur, item_ids=[])
    assert r.status_code == 400
    r = _pratinjau(client, auth_headers, faktur, item_ids=[999999])
    assert r.status_code == 400


def test_dokumen_tersimpan_mengikuti_pilihan_yang_sama(client, auth_headers, faktur):
    from models.document_management import Document

    pilih = [faktur.items[1].id]
    r = client.post(f'/api/documents/generate-from-purchase-invoice/{faktur.id}',
                    headers=auth_headers, json={'item_ids': pilih})
    assert r.status_code == 201, r.get_json()
    doc = db.session.get(Document, r.get_json()['document_id'])
    assert doc.document_data['cetakan_sebagian'] is True
    assert doc.document_data['jumlah_baris_dicetak'] == 1
    assert 'Polyester 1.2D' in doc.html_content
    assert 'Rayon 1.5D' not in doc.html_content
    assert 'sebagian: 1/3 baris' in doc.document_title


def test_dokumen_tanpa_pilihan_tetap_utuh(client, auth_headers, faktur):
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-from-purchase-invoice/{faktur.id}',
                    headers=auth_headers, json={})
    assert r.status_code == 201, r.get_json()
    doc = db.session.get(Document, r.get_json()['document_id'])
    assert doc.document_data['cetakan_sebagian'] is False
    for nama in ('Rayon 1.5D', 'Polyester 1.2D', 'Kardus 40x30'):
        assert nama in doc.html_content
