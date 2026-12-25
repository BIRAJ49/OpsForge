import { api, unwrap } from '../../services/api'

export const chatbotApi = {
  async capabilities() { return unwrap(await api.get('/opsmind/capabilities')) },
  async list() { return unwrap(await api.get('/opsmind/conversations')) },
  async create(payload) { return unwrap(await api.post('/opsmind/conversations', payload)) },
  async messages(id) { return unwrap(await api.get(`/opsmind/conversations/${id}/messages`)) },
  async send(id, payload) { return unwrap(await api.post(`/opsmind/conversations/${id}/messages`, payload, { timeout: 120000 })) },
  async remove(id) { return unwrap(await api.delete(`/opsmind/conversations/${id}`)) },
}
