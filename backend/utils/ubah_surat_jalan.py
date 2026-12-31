"""Changing a delivery note: the change is asked for with a reason and only applied once approved (2026-12-31).

The request keeps the old and new value of every changed field, so the approver decides on the change
itself. Goods and quantities are not changeable at all: their stock is already out.
"""
from datetime import datetime

from models import db
from models.shipping import DeliveryNotePrint, LogisticsProvider
from utils.cetak_surat_jalan import CetakError, _alasan, _kabari, _nama, _surat_jalan, penyetuju
from utils.timezone import get_local_now

KOLOM = {
    'shipping_date': 'Tanggal kirim', 'expected_delivery_date': 'Perkiraan tiba', 'shipping_address': 'Alamat kirim',
    'driver_name': 'Sopir', 'driver_phone': 'Telepon sopir', 'vehicle_number': 'No. kendaraan', 'vehicle_type': 'Jenis kendaraan',
    'delivery_method': 'Cara kirim', 'logistics_provider_id': 'Ekspedisi', 'tracking_number': 'No. resi',
    'total_weight': 'Total berat (kg)', 'total_volume': 'Total kubikasi (m³)', 'number_of_packages': 'Jumlah koli',
    'shipping_cost': 'Ongkos kirim', 'notes': 'Catatan',
}
TANGGAL = ('shipping_date', 'expected_delivery_date')
ANGKA = ('total_weight', 'total_volume', 'number_of_packages', 'shipping_cost')
CARA = {'expedition': 'Lewat ekspedisi', 'own': 'Kirim sendiri', 'self_pickup': 'Diambil pelanggan'}


def _baku(kolom, nilai):
    """A value as it is kept in the request: comparable and JSON-safe."""
    if kolom in TANGGAL:
        return str(nilai.isoformat() if hasattr(nilai, 'isoformat') else nilai)[:10] if nilai else None
    if kolom in ANGKA:
        return float(nilai or 0)
    if kolom == 'logistics_provider_id':
        return int(nilai) if nilai else None
    return (str(nilai).strip() if nilai is not None else '') or None


def _teks(kolom, nilai):
    if nilai in (None, ''):
        return '-'
    if kolom in TANGGAL:
        return datetime.fromisoformat(nilai).strftime('%d/%m/%Y')
    if kolom in ANGKA:
        return f'{nilai:,.3f}'.rstrip('0').rstrip('.').replace(',', '_').replace('.', ',').replace('_', '.')
    if kolom == 'delivery_method':
        return CARA.get(nilai, nilai)
    if kolom == 'logistics_provider_id':
        p = db.session.get(LogisticsProvider, nilai)
        return p.company_name if p else '-'
    return nilai


def menunggu(sj):
    return next((c for c in reversed(sj.cetakan) if c.perubahan is not None and c.status == 'menunggu'), None)


def ajukan(shipping_id, data, user_id):
    sj = _surat_jalan(shipping_id, kunci=True)
    if sj.status == 'cancelled':
        raise CetakError('Surat jalan yang sudah dibatalkan tidak bisa diubah')
    if menunggu(sj):
        raise CetakError('Perubahan surat jalan ini masih menunggu persetujuan', 409)
    beda = []
    try:
        for kolom, nama in KOLOM.items():
            if kolom not in data:
                continue
            lama, baru = _baku(kolom, getattr(sj, kolom)), _baku(kolom, data[kolom])
            if kolom == 'shipping_date' and not baru:
                raise CetakError('Tanggal kirim harus diisi')
            if lama != baru:
                beda.append({'kolom': kolom, 'nama': nama, 'lama': _teks(kolom, lama), 'baru': _teks(kolom, baru), 'nilai': baru})
    except CetakError:
        raise
    except (TypeError, ValueError):
        raise CetakError('Tanggal atau angka tidak valid')
    if not beda:
        raise CetakError('Belum ada yang diubah')
    alasan = _alasan(data.get('alasan'), 'Alasan perubahan')
    # Whoever asks cannot approve their own request.
    orang = [u.id for u in penyetuju() if u.id != int(user_id)]
    if not orang:
        raise CetakError('Belum ada penyetuju surat jalan yang aktif selain kamu. Hubungi admin sistem.', 409)
    c = DeliveryNotePrint(shipping_order=sj, status='menunggu', perubahan=beda, alasan=alasan,
                          diminta_oleh=int(user_id), diminta_pada=get_local_now())
    db.session.add(c)
    db.session.commit()
    _kabari(orang, f'Perubahan {sj.shipping_number}',
            f"{_nama(c.peminta)} minta mengubah {', '.join(b['nama'] for b in beda)}. Alasan: {alasan}", sj,
            url='/app/shipping/cetak-ulang')
    return c


def terapkan(c):
    """Write the approved change to the delivery note. No commit."""
    sj = _surat_jalan(c.shipping_id, kunci=True)
    if sj.status == 'cancelled':
        raise CetakError('Surat jalan ini sudah dibatalkan, jadi perubahannya tidak bisa diterapkan. Tolak saja permintaannya.', 409)
    for b in c.perubahan:
        nilai = b['nilai']
        setattr(sj, b['kolom'], datetime.fromisoformat(nilai) if b['kolom'] in TANGGAL and nilai else nilai)
    sj.updated_at = get_local_now()
