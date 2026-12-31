import axiosInstance from '../../utils/axiosConfig'

/** Server message of a failed request, also when the answer was asked for as a file. */
export async function pesanGagal(e: any, bawaan: string): Promise<string> {
  const d = e?.response?.data
  if (d instanceof Blob) {
    try { return JSON.parse(await d.text()).error || bawaan } catch { return bawaan }
  }
  return d?.error || bawaan
}

export function simpanBlob(isi: Blob, nama: string) {
  const url = window.URL.createObjectURL(new Blob([isi], { type: 'application/pdf' }))
  const a = document.createElement('a')
  a.href = url
  a.download = nama
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.URL.revokeObjectURL(url)
}

/** Packing list and exit permit have no print limit: make the paper and download it in one go. */
export async function unduhPengiring(jenis: 'packing-list' | 'exit-permit', shippingId: number, nama: string) {
  const r = await axiosInstance.post(`/api/documents/generate-${jenis}/${shippingId}`)
  const pdf = await axiosInstance.get(`/api/documents/${r.data.document_id}/pdf`, { responseType: 'blob' })
  simpanBlob(pdf.data, nama)
}
