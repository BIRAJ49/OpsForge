import { api } from '../services/api'

const name = 'opsforge-reporter'

/** The address of OpsForge as another computer has to call it. */
export const publicApi = () => new URL(api.defaults.baseURL, window.location.href).href

export const isNamespace = (text) => /^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$/.test(text)

export const manifestAddress = (namespace) => `${publicApi()}/monitoring/reporter/${namespace}.yaml`

/** Running it again is fine: it then only replaces the token. */
export function installCommand(namespace, { projectId, token }) {
  const address = `${publicApi()}/monitoring/external/${projectId}/snapshots`
  return [
    `kubectl -n ${namespace} create secret generic ${name} --from-literal=token=${token} --from-literal=url=${address} --dry-run=client -o yaml | kubectl apply -f -`,
    `kubectl apply -f ${manifestAddress(namespace)}`,
  ].join('\n')
}

export const removeCommand = (namespace) => `kubectl -n ${namespace} delete deployment,configmap,secret,rolebinding,role,serviceaccount ${name}`
