"""A delivery note prints once; again only with a reason and an approval."""
import pytest

from tests.test_invoice_dp_penjualan import siap, so  # noqa: F401
from tests.test_izin_master_barang import _login, _user_peran
from tests.test_rantai_dokumen_cetak import pesanan  # noqa: F401

GUDANG = ['documents.view', 'documents.print', 'shipping.create', 'shipping.view', 'shipping.edit']


@pytest.fixture
def kirim(client, app, auth_headers, db_session, pesanan):  # noqa: F811
    p = pesanan['so'].items[0].product
    p.item_length_m, p.item_width_m, p.item_height_m, p.item_weight_kg = 0.378, 0.278, 0.186, 4.61
    db_session.commit()
    _user_peran(app, db_session, 'gudanguji', GUDANG)
    _user_peran(app, db_session, 'hizkia.wijaya', ['sales.view'])
    return {'sj': pesanan['sj'], 'p': p, 'gudang': _login(client, 'gudanguji'), 'bos': _login(client, 'hizkia.wijaya')}


@pytest.fixture(autouse=True)
def lembar(monkeypatch):
    """HTML of every sheet put into a PDF (there is no PDF reader in the test environment)."""
    from utils import cetak_surat_jalan as c
    daftar, asli = [], c._tempel
    monkeypatch.setattr(c, '_tempel', lambda html, atas='', cap='': daftar.append(asli(html, atas, cap)) or daftar[-1])
    return daftar


def _halaman(r, lembar):
    import os
    assert r.status_code == 200 and r.data[:4] == b'%PDF', r.get_json()
    if os.environ.get('SIMPAN_CETAKAN'):
        n = len(os.listdir(os.environ['SIMPAN_CETAKAN']))
        with open(os.path.join(os.environ['SIMPAN_CETAKAN'], f'sj{n}.pdf'), 'wb') as f:
            f.write(r.data)
    hasil = list(lembar)
    lembar.clear()
    return hasil


def test_cetak_sekali_lalu_perlu_persetujuan(client, kirim, db_session, lembar):
    url, g, b = f"/api/shipping/orders/{kirim['sj'].id}/cetak", kirim['gudang'], kirim['bos']
    assert client.post(url, headers=g, json={}).status_code == 400
    assert client.post(url + '-ulang', headers=g, json={'alasan': 'kertas macet'}).status_code == 400  # never printed yet
    r = client.post(url, headers=g, json={'kertas': 'a4'})
    assert r.status_code == 200, r.get_json()
    hal = _halaman(r, lembar)
    assert len(hal) == 3 and all(f'Rangkap {n} dari 3' in h for n, h in enumerate(hal, 1))
    assert 'CETAK ULANG' not in hal[0]

    for kertas in ('a4', '9.5x11'):
        r = client.post(url, headers=g, json={'kertas': kertas})
        assert r.status_code == 409 and 'sudah dicetak' in r.get_json()['error']
    assert client.post(url + '-ulang', headers=g, json={'alasan': '  '}).status_code == 400
    r = client.post(url + '-ulang', headers=g, json={'alasan': 'Kertas macet di printer'})
    assert r.status_code == 201, r.get_json()
    cid = r.get_json()['permintaan']['id']
    assert client.post(url + '-ulang', headers=g, json={'alasan': 'Minta sekali lagi'}).status_code == 409
    assert client.post(url, headers=g, json={'kertas': 'a4'}).status_code == 409  # still waiting

    from models.notification import Notification
    n = Notification.query.filter(Notification.title.like('Cetak ulang SHP%')).one()
    assert 'Kertas macet' in n.message and n.user.username == 'hizkia.wijaya'

    putus = f'/api/shipping/cetak-ulang/{cid}/putuskan'
    assert client.post(putus, headers=g, json={'setuju': True}).status_code == 403
    d = client.get('/api/shipping/cetak-ulang', headers=b).get_json()
    assert d['saya_penyetuju'] and d['permintaan'][0]['alasan'] == 'Kertas macet di printer'
    assert client.post(putus, headers=b, json={'setuju': 'ya'}).status_code == 400
    assert client.post(putus, headers=b, json={'setuju': True}).status_code == 200
    assert client.post(putus, headers=b, json={'setuju': False, 'catatan': 'berubah pikiran'}).status_code == 409

    r = client.post(url, headers=g, json={'kertas': '9.5x11'})
    hal = _halaman(r, lembar)
    assert len(hal) == 1 and 'CETAK ULANG (cetakan ke-2)' in hal[0]
    assert client.post(url, headers=g, json={'kertas': '9.5x11'}).status_code == 409  # one approval, one print
    s = client.get(url, headers=g).get_json()
    assert s['sudah_dicetak'] == 2 and not s['boleh_cetak'] and [x['cetakan_ke'] for x in s['riwayat']] == [2, 1]

    from models.document_management import Document
    d = Document.query.filter_by(document_type='surat_jalan').one()  # one document, not one per click
    assert d.print_count == 2


def test_ditolak_harus_beralasan_dan_bisa_diajukan_lagi(client, kirim):
    url, g, b = f"/api/shipping/orders/{kirim['sj'].id}/cetak", kirim['gudang'], kirim['bos']
    client.post(url, headers=g, json={'kertas': 'a4'})
    cid = client.post(url + '-ulang', headers=g, json={'alasan': 'Lembar hilang'}).get_json()['permintaan']['id']
    putus = f'/api/shipping/cetak-ulang/{cid}/putuskan'
    assert client.post(putus, headers=b, json={'setuju': False}).status_code == 400
    assert client.post(putus, headers=b, json={'setuju': False, 'catatan': 'Cari dulu lembarnya'}).status_code == 200
    assert client.post(url, headers=g, json={'kertas': 'a4'}).status_code == 409
    assert client.post(url + '-ulang', headers=g, json={'alasan': 'Sudah dicari, tidak ada'}).status_code == 201


def test_penyetuju_dari_setelan_dan_tidak_menyetujui_sendiri(client, app, db_session, kirim):
    from models.settings import SystemSetting
    db_session.add(SystemSetting(setting_key='shipping.reprint_approvers', setting_category='general', setting_name='x',
                                 setting_value='gudanguji', data_type='string'))
    db_session.commit()
    url, g = f"/api/shipping/orders/{kirim['sj'].id}/cetak", kirim['gudang']
    client.post(url, headers=g, json={'kertas': 'a4'})
    r = client.post(url + '-ulang', headers=g, json={'alasan': 'Lembar hilang'})
    assert r.status_code == 409 and 'penyetuju' in r.get_json()['error']
    assert client.get('/api/shipping/cetak-ulang', headers=kirim['bos']).status_code == 403  # no longer an approver


def test_jalan_lain_ke_file_ditutup_dan_pratinjau_bertanda(client, kirim, auth_headers):
    sid, g = kirim['sj'].id, kirim['gudang']
    assert client.post(f'/api/documents/generate-from-shipping-order/{sid}', headers=g).status_code == 409
    client.post(f'/api/shipping/orders/{sid}/cetak', headers=g, json={'kertas': 'a4'})
    from models.document_management import Document
    d = Document.query.filter_by(document_type='surat_jalan').one()
    for m, u in (('get', 'pdf'), ('get', 'excel'), ('post', 'print')):
        assert getattr(client, m)(f'/api/documents/{d.id}/{u}', headers=auth_headers).status_code == 409, u
    assert 'ARSIP' in client.get(f'/api/documents/{d.id}/preview', headers=g).get_json()['document']['html_content']
    r = client.get(f'/api/shipping/orders/{sid}/cetak/pratinjau?kertas=9.5x11', headers=g)
    assert r.status_code == 200 and 'PRATINJAU' in r.get_json()['html']
    assert client.get(f'/api/shipping/orders/{sid}/cetak', headers=g).get_json()['sudah_dicetak'] == 1


def test_batal_tidak_bisa_dicetak(client, kirim, db_session):
    kirim['sj'].status = 'cancelled'
    db_session.commit()
    r = client.post(f"/api/shipping/orders/{kirim['sj'].id}/cetak", headers=kirim['gudang'], json={'kertas': 'a4'})
    assert r.status_code == 400


def test_berat_kubikasi_dari_master_dan_ekspedisi(client, kirim, db_session, lembar):
    from models.shipping import LogisticsProvider
    g, p, sj = kirim['gudang'], kirim['p'], kirim['sj']
    item = {'product_id': p.id, 'quantity': 900000, 'uom': 'PCS'}   # 1.200 cartons of 750
    r = client.post('/api/shipping/berat-kubikasi', headers=g, json={'items': [item]}).get_json()
    assert r == {'total_weight': 5532.0, 'total_volume': pytest.approx(0.378 * 0.278 * 0.186 * 1200, abs=.001), 'belum_lengkap': []}
    r = client.post('/api/shipping/berat-kubikasi', headers=g, json={'items': [{**item, 'uom': 'KG'}]}).get_json()
    assert r['total_weight'] == 0 and r['belum_lengkap'] == [p.name]

    r = client.post('/api/shipping/providers', headers=g, json={'name': 'PT Kirim Cepat', 'contact_person': 'Rudi', 'phone': '0812'})
    assert r.status_code == 201
    assert client.post('/api/shipping/providers', headers=g, json={'name': 'pt kirim cepat'}).status_code == 400
    pid = r.get_json()['provider_id']
    u = f'/api/shipping/orders/{sj.id}'
    assert client.put(u, headers=g, json={'delivery_method': 'expedition', 'logistics_provider_id': None}).status_code == 400
    assert client.put(u, headers=g, json={'total_weight': -1}).status_code == 400
    r = client.put(u, headers=g, json={'delivery_method': 'expedition', 'logistics_provider_id': pid, 'total_weight': 5532,
                                       'total_volume': 23.455, 'alasan': 'Berat belum terisi'})
    assert r.status_code == 202, r.get_json()
    assert client.post(f"/api/shipping/cetak-ulang/{r.get_json()['permintaan']['id']}/putuskan", headers=kirim['bos'],
                       json={'setuju': True}).status_code == 200
    hal = _halaman(client.post(u + '/cetak', headers=g, json={'kertas': 'a4'}), lembar)
    for teks in ('PT Kirim Cepat', '5.532 kg', '23,455 m³'):
        assert teks in hal[0], teks
    assert db_session.get(LogisticsProvider, pid).contact_person == 'Rudi'


def test_perubahan_baru_berlaku_setelah_disetujui(client, kirim, db_session, lembar):
    from models.shipping import ShippingOrder
    sid, g, b = kirim['sj'].id, kirim['gudang'], kirim['bos']
    u = f'/api/shipping/orders/{sid}'
    asal = kirim['sj'].driver_name

    def sopir():
        db_session.expire_all()
        return db_session.get(ShippingOrder, sid).driver_name
    isi = {'driver_name': 'Sopir Baru', 'shipping_date': '2027-01-06'}
    assert client.put(u, headers=g, json=isi).status_code == 400                                    # no reason
    assert client.put(u, headers=g, json={'driver_name': asal, 'alasan': 'Tidak ada beda'}).status_code == 400
    assert client.put(u, headers=g, json={'status': 'delivered', 'alasan': 'Lewat belakang'}).status_code == 400
    r = client.put(u, headers=g, json={**isi, 'alasan': 'Sopir diganti'})
    assert r.status_code == 202, r.get_json()
    p = r.get_json()['permintaan']
    assert {x['nama'] for x in p['perubahan']} == {'Sopir', 'Tanggal kirim'} and sopir() == asal
    assert next(x for x in p['perubahan'] if x['nama'] == 'Tanggal kirim')['baru'] == '06/01/2027'
    assert client.put(u, headers=g, json={**isi, 'alasan': 'Sekali lagi'}).status_code == 409
    # The old contents must not be printed while a change is waiting.
    assert client.post(u + '/cetak', headers=g, json={'kertas': 'a4'}).status_code == 409
    s = client.get(u + '/cetak', headers=g).get_json()
    assert s['ubah_menunggu']['id'] == p['id'] and s['menunggu'] is None and not s['boleh_cetak']

    putus = f"/api/shipping/cetak-ulang/{p['id']}/putuskan"
    assert client.post(putus, headers=g, json={'setuju': True}).status_code == 403
    assert client.post(putus, headers=b, json={'setuju': True}).status_code == 200
    assert sopir() == 'Sopir Baru'
    hal = _halaman(client.post(u + '/cetak', headers=g, json={'kertas': 'a4'}), lembar)
    assert 'Sopir Baru' in hal[0]
    # An approved change is not a permit to print again.
    assert client.post(u + '/cetak', headers=g, json={'kertas': 'a4'}).status_code == 409


def test_perubahan_ditolak_atau_dibatalkan_tidak_menyentuh_surat_jalan(client, kirim, db_session):
    from models.shipping import ShippingOrder
    sid, g, b = kirim['sj'].id, kirim['gudang'], kirim['bos']
    u, asal = f'/api/shipping/orders/{sid}', kirim['sj'].driver_name
    ajukan = lambda: client.put(u, headers=g, json={'driver_name': 'Lain', 'alasan': 'Sopir diganti'}).get_json()['permintaan']['id']
    putus = lambda i, **d: client.post(f'/api/shipping/cetak-ulang/{i}/putuskan', headers=b, json=d).status_code
    assert putus(ajukan(), setuju=False, catatan='Tidak perlu') == 200
    i = ajukan()
    kirim['sj'].status = 'cancelled'
    db_session.commit()
    assert putus(i, setuju=True) == 409
    db_session.expire_all()
    assert db_session.get(ShippingOrder, sid).driver_name == asal
