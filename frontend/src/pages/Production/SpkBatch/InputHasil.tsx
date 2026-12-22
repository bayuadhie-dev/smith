import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import axiosInstance from '../../../utils/axiosConfig'
import { PageHeader } from '../../../components/ui/PageKit'
import NumberInput from '../../../components/ui/NumberInput'
import { Skeleton } from '../../../components/ui/Skeleton'
import { showError, showSuccess } from '../../../components/ui'
import { API, Baris, DialogAlasan, ISI, Isi, Kosong, Kotak, Lencana, TD, TH, angka, hariIni, n, persen, pesan, tgl, useAmbil, type Downtime, type Isian, type SpkDetail } from './kit'

const KOSONG = { batch_number: '', expiry_date: '', tanggal: hariIni(), shift: 1, jam_shift: '8' as string | number, karton: '' as string | number, output_mesin: '' as string | number, speed: '' as string | number, shift_leader: '', operator: '', jumlah_orang: '' as string | number, catatan: '', downtime: [] as Downtime[] }

export default function InputHasil() {
  const { id } = useParams()
  const buka = useNavigate()
  const { data: d, muat } = useAmbil<SpkDetail>(`/${id}`)
  const [f, setF] = useState(KOSONG)
  const [ubahId, setUbahId] = useState<number | null>(null)
  const [batal, setBatal] = useState<Isian | null>(null)
  const [simpan, setSimpan] = useState(false)
  const diketik = useRef({ nomor: false, ed: false })
  const setel = (x: Partial<typeof KOSONG>) => setF((l) => ({ ...l, ...x }))

  useEffect(() => {
    if (d?.batch_number) setF((l) => ({ ...l, batch_number: d.batch_number!, expiry_date: d.expiry_date || '' }))
  }, [d?.batch_number, d?.expiry_date])

  // Nomor batch dan ED diusulkan dari tanggal dan shift selama belum diketik sendiri.
  const bernomor = !!d?.batch_number
  useEffect(() => {
    if (!d || bernomor || !f.tanggal) return
    let hidup = true
    axiosInstance.get(`${API}/${id}/usulan-nomor`, { params: { tanggal: f.tanggal, shift: f.shift }, diam: true }).then((r) => {
      if (!hidup) return
      setF((l) => ({ ...l, ...(diketik.current.nomor ? {} : { batch_number: r.data.batch_number || '' }), ...(diketik.current.ed ? {} : { expiry_date: r.data.expiry_date || '' }) }))
    }).catch(() => {})
    return () => { hidup = false }
  }, [d, bernomor, f.tanggal, f.shift, id])

  const lama = d?.isian.find((i) => i.id === ubahId)
  const fg = n(f.karton) * (d?.isi_karton || 1)
  const totalFg = (d?.fg || 0) - (lama?.fg || 0) + fg
  const menit = f.downtime.reduce((t, x) => t + n(x.menit), 0)
  const terencana = f.downtime.filter((x) => x.kategori === 'Terencana').reduce((t, x) => t + n(x.menit), 0)
  const kapasitas = (d?.kapasitas || 0) * n(f.jam_shift)
  const efisiensi = kapasitas && f.output_mesin !== '' ? (n(f.output_mesin) / kapasitas) * 100 : null
  const selisih = d?.target ? ((totalFg - d.target) / d.target) * 100 : null
  const dev = d ? d.jenis !== 'produksi' : false
  const terkunci = lama?.to?.status === 'dikonfirmasi'
  const perluKoreksi = useMemo(() => new Set((d?.isian || []).filter((i) => i.fg > 0 && i.to?.status === 'dibatalkan').map((i) => i.id)), [d])

  const mulaiUbah = (i: Isian) => {
    setUbahId(i.id)
    setel({ tanggal: i.tanggal, shift: i.shift, jam_shift: i.jam_shift ?? 8, karton: i.karton, output_mesin: i.output_mesin ?? '', speed: i.speed ?? '', shift_leader: i.shift_leader || '', operator: i.operator || '', jumlah_orang: i.jumlah_orang ?? '', catatan: i.catatan || '', downtime: i.downtime })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const bersih = () => { setUbahId(null); setF((l) => ({ ...KOSONG, batch_number: l.batch_number, expiry_date: l.expiry_date, tanggal: l.tanggal, shift_leader: l.shift_leader, operator: l.operator, jumlah_orang: l.jumlah_orang })) }

  const kirim = async (lanjut: boolean) => {
    setSimpan(true)
    try {
      const r = ubahId ? await axiosInstance.put(`${API}/hasil/${ubahId}`, f) : await axiosInstance.post(`${API}/${id}/hasil`, f)
      showSuccess(r.data.to ? `Hasil tersimpan. ${r.data.to} menunggu gudang.` : 'Hasil tersimpan')
      if (lanjut) { buka(`/app/production/spk/${id}/tutup`); return }
      bersih()
      muat()
    } catch (e) { showError(pesan(e, 'Hasil gagal disimpan')) } finally { setSimpan(false) }
  }

  if (!d) return <div className="space-y-4 p-6"><Skeleton className="h-10 w-72" /><Skeleton className="h-72 w-full" /></div>
  const tutupan = d.status === 'tutup' || d.status === 'draft' || d.status === 'dibatalkan'

  return (
    <div className="space-y-4 p-6">
      <PageHeader eyebrow={`PRODUKSI · ${d.nomor_spk}`} title="Isi hasil produksi" subtitle={`${d.product_name} · ${d.mesin || '-'} · target ${angka(d.karton)} karton (${angka(d.target)} ${d.uom})`}
        actions={<><Lencana s={d.status} /><Link className="btn-secondary" to="/app/production/spk">Daftar SPK</Link>
          {!tutupan && <><button type="button" className="btn-secondary disabled:opacity-50" disabled={simpan} onClick={() => kirim(true)}>Simpan dan tutup batch</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={simpan} onClick={() => kirim(false)}>{simpan ? 'Menyimpan...' : ubahId ? 'Simpan perubahan' : 'Simpan hasil'}</button></>}</>} />
      {tutupan && <p className="rounded-md bg-gray-100 px-4 py-3 text-sm text-gray-700 dark:bg-gray-700 dark:text-gray-200">{d.status === 'tutup' ? 'Batch ini sudah ditutup. Untuk mengubahnya, pilih Koreksi di daftar SPK.' : 'SPK ini belum terbit atau sudah dibatalkan, hasilnya belum bisa diisi.'}</p>}
      {perluKoreksi.size > 0 && <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">Gudang membatalkan transfer karena jumlahnya tidak cocok. Buka isian yang ditandai merah, perbaiki kartonnya, lalu simpan supaya transfer baru terbit.</p>}

      {!tutupan && <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Kotak judul={ubahId ? `Ubah isian shift ${lama?.shift} tanggal ${tgl(lama?.tanggal)}` : 'Batch dan shift'} aksi={ubahId ? <button type="button" className="text-sm font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={bersih}>Batal ubah</button> : undefined}>
            <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
              <Isi label="Nomor batch" bantu={bernomor ? undefined : 'Diusulkan otomatis, boleh diubah'}><input className={ISI} value={f.batch_number} onChange={(e) => { diketik.current.nomor = true; setel({ batch_number: e.target.value }) }} /></Isi>
              <Isi label="ED" bantu={d.umur_simpan_bulan ? `Umur simpan ${d.umur_simpan_bulan} bulan` : undefined}><input type="date" className={ISI} value={f.expiry_date} onChange={(e) => { diketik.current.ed = true; setel({ expiry_date: e.target.value }) }} /></Isi>
              <Isi label="Tanggal produksi"><input type="date" className={ISI} max={hariIni()} value={f.tanggal} onChange={(e) => setel({ tanggal: e.target.value })} /></Isi>
              <Isi label="Shift"><select className={ISI} value={f.shift} onChange={(e) => setel({ shift: Number(e.target.value) })}><option value={1}>1 (07.00 - 15.00)</option><option value={2}>2 (15.00 - 23.00)</option><option value={3}>3 (23.00 - 07.00)</option></select></Isi>
              <Isi label="Jam shift" bantu="Jam total, tidak dikurangi downtime"><NumberInput className={ISI} min={0} decimals={2} value={f.jam_shift} onChange={(e) => setel({ jam_shift: e.target.value })} /></Isi>
            </div>
          </Kotak>
          <Kotak judul="Hasil">
            <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
              <Isi label="Barang jadi (karton)" bantu={dev ? `SPK ${d.jenis_nama} tidak menghasilkan barang jadi` : terkunci ? 'Sudah diterima gudang' : `= ${angka(fg)} ${d.uom}`}><NumberInput className={ISI} min={0} decimals={0} disabled={dev || terkunci} value={dev ? 0 : f.karton} onChange={(e) => setel({ karton: e.target.value })} /></Isi>
              <Isi label={`Output mesin (${d.uom})`} bantu="Angka penghitung di mesin"><NumberInput className={ISI} min={0} decimals={2} value={f.output_mesin} onChange={(e) => setel({ output_mesin: e.target.value })} /></Isi>
              <Isi label="Speed mesin"><NumberInput className={ISI} min={0} decimals={2} value={f.speed} onChange={(e) => setel({ speed: e.target.value })} /></Isi>
              <Isi label="Jumlah orang"><NumberInput className={ISI} min={0} decimals={0} value={f.jumlah_orang} onChange={(e) => setel({ jumlah_orang: e.target.value })} /></Isi>
              <Isi label="Shift leader" className="sm:col-span-2"><input className={ISI} value={f.shift_leader} onChange={(e) => setel({ shift_leader: e.target.value })} /></Isi>
              <Isi label="Operator" className="sm:col-span-2"><input className={ISI} value={f.operator} onChange={(e) => setel({ operator: e.target.value })} /></Isi>
              <Isi label="Catatan" className="sm:col-span-2 lg:col-span-4"><textarea rows={2} className={ISI} value={f.catatan} onChange={(e) => setel({ catatan: e.target.value })} /></Isi>
            </div>
          </Kotak>
          <Kotak judul="Downtime" aksi={<button type="button" className="btn-secondary" onClick={() => setel({ downtime: [...f.downtime, { kategori: 'Mesin', keterangan: '', frekuensi: 1, menit: '', no_wo: '' }] })}>Tambah downtime</button>}>
            <div className="overflow-x-auto"><table className="min-w-full"><thead><tr><th className={TH}>Kategori</th><th className={TH}>Keterangan</th><th className={TH}>Frekuensi</th><th className={TH}>Menit</th><th className={TH}>No. WO maintenance</th><th /></tr></thead>
              <tbody>
                {f.downtime.length === 0 && <Kosong kolom={6}>Tidak ada downtime di shift ini</Kosong>}
                {f.downtime.map((x, i) => {
                  const u = (p: Partial<Downtime>) => setel({ downtime: f.downtime.map((y, k) => (k === i ? { ...y, ...p } : y)) })
                  return <tr key={i}>
                    <td className={TD}><select aria-label="Kategori" className={`${ISI} !w-36`} value={x.kategori} onChange={(e) => u({ kategori: e.target.value })}>{d.kategori_downtime.map((k) => <option key={k}>{k}</option>)}</select></td>
                    <td className={TD}><input aria-label="Keterangan" className={`${ISI} min-w-[180px]`} value={x.keterangan} onChange={(e) => u({ keterangan: e.target.value })} /></td>
                    <td className={TD}><NumberInput aria-label="Frekuensi" className={`${ISI} !w-20 text-right`} min={0} decimals={0} value={x.frekuensi} onChange={(e) => u({ frekuensi: e.target.value })} /></td>
                    <td className={TD}><NumberInput aria-label="Menit" className={`${ISI} !w-24 text-right`} min={0} decimals={0} value={x.menit} onChange={(e) => u({ menit: e.target.value })} /></td>
                    <td className={TD}><input aria-label="Nomor WO maintenance" className={`${ISI} !w-36`} value={x.no_wo || ''} onChange={(e) => u({ no_wo: e.target.value })} /></td>
                    <td className={TD}><button type="button" className="text-sm text-red-600 hover:underline dark:text-red-400" onClick={() => setel({ downtime: f.downtime.filter((_, k) => k !== i) })}>Hapus</button></td>
                  </tr>
                })}
              </tbody></table></div>
          </Kotak>
        </div>
        <Kotak judul="Ringkasan">
          <div className="p-4">
            <Baris label="Efisiensi mesin">{efisiensi === null ? (d.kapasitas ? '-' : 'Kapasitas belum disetel') : persen(efisiensi)}</Baris>
            <p className="pb-2 text-xs text-gray-500 dark:text-gray-400">{d.kapasitas ? `Output mesin / (${angka(d.kapasitas)} x ${angka(n(f.jam_shift))} jam)` : 'Isi kapasitas per jam di Setelan Produksi'}</p>
            <Baris label="Downtime terencana">{angka(terencana)} menit</Baris>
            <Baris label="Downtime lainnya">{angka(menit - terencana)} menit</Baris>
            {!dev && <><hr className="my-2 border-gray-200 dark:border-gray-700" />
            <Baris label="FG sampai shift ini">{angka(totalFg)} {d.uom}</Baris>
            <Baris label="Target SPK">{angka(d.target)} {d.uom}</Baris>
            <Baris label="Selisih" merah={selisih !== null && selisih > d.toleransi}>{selisih === null ? '-' : `${selisih > 0 ? '+' : ''}${persen(selisih)}`}</Baris>
            <p className="pt-2 text-xs text-gray-500 dark:text-gray-400">Barang jadi masuk ke Staging FG. Gudang menghitung fisiknya lalu mengonfirmasi transfernya.</p></>}
          </div>
        </Kotak>
      </div>}

      <Kotak judul="Isian yang sudah tersimpan">
        <div className="overflow-x-auto"><table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-50 dark:bg-gray-900"><tr><th className={TH}>Tanggal</th><th className={TH}>Shift</th><th className={`${TH} text-right`}>Karton</th><th className={`${TH} text-right`}>FG</th><th className={`${TH} text-right`}>Output mesin</th><th className={`${TH} text-right`}>Efisiensi</th><th className={`${TH} text-right`}>Downtime</th><th className={TH}>Transfer ke gudang</th><th className={TH}>Tindakan</th></tr></thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {d.isian.length === 0 && <Kosong kolom={9}>Belum ada hasil untuk SPK ini</Kosong>}
            {d.isian.map((i) => (
              <tr key={i.id} className={perluKoreksi.has(i.id) ? 'bg-red-50 dark:bg-red-900/20' : ''}>
                <td className={TD}>{tgl(i.tanggal)}</td><td className={TD}>{i.shift}</td><td className={`${TD} text-right tabular-nums`}>{angka(i.karton)}</td><td className={`${TD} text-right tabular-nums`}>{angka(i.fg)}</td>
                <td className={`${TD} text-right tabular-nums`}>{angka(i.output_mesin)}</td><td className={`${TD} text-right tabular-nums`}>{persen(i.efisiensi)}</td><td className={`${TD} text-right tabular-nums`}>{angka(i.downtime_menit)} menit</td>
                <td className={TD}>{i.to ? <>{i.to.nomor}<div className="text-xs text-gray-500">{{ menunggu: 'Menunggu gudang', kurang: `Kurang: fisik ${angka(i.to.fisik_karton)} dari ${angka(i.to.karton)} karton`, dikonfirmasi: 'Diterima gudang', dibatalkan: `Dibatalkan gudang${i.to.fisik_karton !== null ? `, fisik ${angka(i.to.fisik_karton)} karton` : ''}` }[i.to.status]}{i.to.catatan ? `. ${i.to.catatan}` : ''}</div></> : '-'}</td>
                <td className={TD}>{!tutupan && <div className="flex gap-3"><button type="button" className="font-medium text-primary-700 hover:underline dark:text-primary-400" onClick={() => mulaiUbah(i)}>Ubah</button>{i.to?.status !== 'dikonfirmasi' && <button type="button" className="text-red-600 hover:underline dark:text-red-400" onClick={() => setBatal(i)}>Batalkan</button>}</div>}</td>
              </tr>
            ))}
          </tbody></table></div>
      </Kotak>
      {batal && <DialogAlasan judul={`Batalkan isian shift ${batal.shift}, ${tgl(batal.tanggal)}`} keterangan="Barang jadinya dikeluarkan dari Staging FG dan transfernya dibatalkan." tombol="Batalkan isian" onTutup={() => setBatal(null)}
        onKirim={async (alasan) => { try { await axiosInstance.post(`${API}/hasil/${batal.id}/batalkan`, { alasan }); showSuccess('Isian dibatalkan'); if (ubahId === batal.id) bersih(); setBatal(null); muat() } catch (e) { showError(pesan(e, 'Pembatalan gagal')) } }} />}
    </div>
  )
}
