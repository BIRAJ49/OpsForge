import { api, unwrap } from '../../services/api'

/** The server gives this many at a time, the newest first. */
export const PAGE = 50

const after = (known) => (known ? `?offset=${known}` : '')

export const chatbotApi = {
  async capabilities() { return unwrap(await api.get('/opsmind/capabilities')) },
  async list(known) { return unwrap(await api.get(`/opsmind/conversations${after(known)}`)) },
  async create(payload) { return unwrap(await api.post('/opsmind/conversations', payload)) },
  async messages(id, known) { return unwrap(await api.get(`/opsmind/conversations/${id}/messages${after(known)}`)) },
  /** The same in the background, without the loading line. */
  async check(id) { return unwrap(await api.get(`/opsmind/conversations/${id}/messages`, { quiet: true })) },
  async send(id, payload) { return unwrap(await api.post(`/opsmind/conversations/${id}/messages`, payload, { timeout: 120000 })) },
  async remove(id) { return unwrap(await api.delete(`/opsmind/conversations/${id}`)) },
}
