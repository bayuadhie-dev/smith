"""Alamat endpoint yang dipakai layar Rencana Produksi harus benar-benar ada.

Dilaporkan 2026-12-02: "dropdown di /app/production/planning ga berfungsi".
Sebabnya layar memanggil /api/production-planning/products dan
/api/production-planning/forecasts, sedangkan keduanya terdaftar di bawah
/production-plans/ - jadi 404. Dan karena ketiga panggilan dibungkus
Promise.all, satu 404 mengosongkan dropdown produk DAN mesin sekaligus,
padahal endpoint mesinnya baik-baik saja.

Tes ini menjaga alamatnya, bukan isinya - supaya pemindahan rute berikutnya
ketahuan di sini, bukan dari orang yang menatap dropdown kosong.
"""


def test_daftar_produk_untuk_rencana_ada(client, auth_headers, test_product):
    r = client.get('/api/production-planning/production-plans/products', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    assert any(p['code'] == test_product.code for p in r.get_json()['products'])


def test_daftar_forecast_untuk_rencana_ada(client, auth_headers):
    r = client.get('/api/production-planning/production-plans/forecasts', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    assert 'forecasts' in r.get_json()


def test_alamat_pendek_memang_tidak_ada(client, auth_headers):
    """Perekam keadaan: dua alamat inilah yang dulu dipanggil layar."""
    for jalan in ('/api/production-planning/products', '/api/production-planning/forecasts'):
        assert client.get(jalan, headers=auth_headers).status_code == 404, jalan


def test_daftar_mesin_untuk_rencana_ada(client, auth_headers):
    """Panggilan ketiga di layar yang sama - dulu ikut terkubur oleh 404 di atas."""
    r = client.get('/api/production/machines', headers=auth_headers)

    assert r.status_code == 200
    assert 'machines' in r.get_json()
