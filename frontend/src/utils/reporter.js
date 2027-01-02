import { api } from '../services/api'

const name = 'opsforge-reporter'

/** The address of OpsForge as another computer has to call it. */
export const publicApi = () => new URL(api.defaults.baseURL, window.location.href).href

export const isNamespace = (text) => /^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$/.test(text)

export const manifestAddress = (namespace) => `${publicApi()}/monitoring/reporter/${namespace}.yaml`

/**
 * Asks for the token instead of containing it, so that it stays out of the history of the terminal.
 * The brackets make it one command: otherwise the next line would be taken for the token.
 * Running it again is fine: it then only replaces the token.
 */
export function installCommand(namespace, projectId) {
  return [
    "(printf 'Token: '; read -rs token; echo",
    `kubectl apply -f - <<YAML && kubectl apply -f ${manifestAddress(namespace)}`,
    'apiVersion: v1',
    'kind: Secret',
    'metadata:',
    `  name: ${name}`,
    `  namespace: ${namespace}`,
    'stringData:',
    '  token: "$token"',
    `  url: ${publicApi()}/monitoring/external/${projectId}/snapshots`,
    'YAML',
    ')',
  ].join('\n')
}

const chosenNamespace = (projectId) => `opsforge_reporter_namespace_${projectId}`

/** Where the reporter was installed from this browser. The command that removes it needs the same namespace. */
export const installedIn = (projectId) => localStorage.getItem(chosenNamespace(projectId))

export function rememberNamespace(projectId, namespace) {
  if (isNamespace(namespace)) localStorage.setItem(chosenNamespace(projectId), namespace)
}

export const removeCommand = (namespace) => `kubectl -n ${namespace} delete deployment,configmap,secret,rolebinding,role,serviceaccount ${name}`
